from __future__ import annotations

import re

from reelscout import config, db


def _ids(response) -> list[int]:
    return [item["id"] for item in response.json()["items"]]


def test_index_and_static_assets(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "__ASSET_VERSION__" not in response.text
    assert re.search(r'app\.js\?v=\d+', response.text)
    assert 'id="filterDrawer"' in response.text

    asset = client.get("/static/app.js")
    assert asset.status_code == 200
    assert asset.headers["cache-control"] == "no-cache, must-revalidate"
    assert "const state" in asset.text


def test_stats_excludes_suppressed_and_respects_nsfw_overrides(client):
    conn = db.connect()
    try:
        db.set_feedback(conn, 5, 1)
    finally:
        conn.close()

    data = client.get("/api/stats").json()
    assert data["sources"] == 2
    assert data["processed"] == 2
    assert data["hours"] == 1.5
    assert data["windows"] == 4
    assert data["good"] == 2
    assert data["bad"] == 1
    assert data["nsfw"] == 2
    assert data["days"] == [
        {"day": "2025-04-03", "n": 2},
        {"day": "2025-04-04", "n": 2},
    ]


def test_windows_default_hides_nsfw_and_honours_safe_override(client):
    data = client.get("/api/windows").json()
    assert data["total"] == 2
    assert data["counts"] == {"all": 2, "good": 1, "bad": 1, "none": 0}
    assert [item["id"] for item in data["items"]] == [1, 3]
    assert all("source_path" not in item for item in data["items"])
    safe = next(item for item in data["items"] if item["id"] == 3)
    assert safe["nsfw_auto"] is True
    assert safe["nsfw"] is False
    assert safe["nsfw_label"] == -1


def test_windows_nsfw_filters(client):
    only = client.get("/api/windows?nsfw_filter=only").json()
    assert only["total"] == 2
    assert only["counts"] == {"all": 2, "good": 1, "bad": 0, "none": 1}
    assert [item["id"] for item in only["items"]] == [2, 4]

    shown = client.get("/api/windows?nsfw_filter=show").json()
    assert shown["total"] == 4
    assert shown["counts"] == {"all": 4, "good": 2, "bad": 1, "none": 1}
    assert [item["id"] for item in shown["items"]] == [1, 2, 3, 4]

    legacy = client.get("/api/windows?hide_nsfw=0&limit=1").json()
    assert legacy["total"] == 4
    assert legacy["nsfw_filter"] == "show"


def test_windows_search_matches_filename_and_prompt(client):
    assert _ids(client.get("/api/windows?q=temple")) == [1]
    assert _ids(client.get("/api/windows?q=TEMPLE")) == [1]
    assert _ids(client.get("/api/windows?q=market")) == [3]
    assert _ids(client.get("/api/windows?q=festival&nsfw_filter=show")) == [2]
    assert _ids(client.get("/api/windows?q=day1&nsfw_filter=show")) == [1, 2]
    assert _ids(client.get("/api/windows?q=DAY2.MP4&nsfw_filter=show")) == [3, 4]
    assert _ids(client.get("/api/windows?q=missing")) == []


def test_windows_label_and_combined_filters(client):
    good = client.get("/api/windows?label=good").json()
    assert good["total"] == 1
    assert good["counts"] == {"all": 2, "good": 1, "bad": 1, "none": 0}
    assert [item["id"] for item in good["items"]] == [1]

    good_shown = client.get("/api/windows?label=good&nsfw_filter=show").json()
    assert good_shown["total"] == 2
    assert good_shown["counts"] == {"all": 4, "good": 2, "bad": 1, "none": 1}
    assert [item["id"] for item in good_shown["items"]] == [1, 4]

    assert _ids(client.get("/api/windows?label=none&nsfw_filter=show")) == [2]
    assert _ids(client.get("/api/windows?label=bad&nsfw_filter=show")) == [3]

    filtered = client.get(
        "/api/windows?min_score=0.75&nsfw_filter=show&sort=recent"
    ).json()
    assert filtered["counts"] == {"all": 2, "good": 1, "bad": 0, "none": 1}
    assert [item["id"] for item in filtered["items"]] == [2, 1]


def test_windows_dates_pagination_and_grouping(client):
    recent = client.get("/api/windows?sort=recent&nsfw_filter=show").json()
    assert [item["id"] for item in recent["items"]] == [4, 3, 2, 1]

    dated = client.get(
        "/api/windows?date_from=2025-04-04&date_to=2025-04-04&nsfw_filter=show"
    ).json()
    assert [item["id"] for item in dated["items"]] == [3, 4]

    page = client.get("/api/windows?limit=2&offset=2&nsfw_filter=show").json()
    assert page["total"] == 4
    assert [item["id"] for item in page["items"]] == [3, 4]

    grouped = client.get("/api/windows?group_by_file=1&nsfw_filter=show").json()
    assert [item["id"] for item in grouped["items"]] == [3, 4, 1, 2]


def test_windows_rejects_invalid_nsfw_filter(client):
    assert client.get("/api/windows?nsfw_filter=wat").status_code == 400


def test_window_detail_hides_internal_fields(client):
    item = client.get("/api/windows/1").json()
    assert "embedding" not in item
    assert "source_path" not in item
    assert item["media_key"] == "1-10000-40000"
    assert item["nsfw"] is False

    assert client.get("/api/windows/2").json()["nsfw"] is True
    assert client.get("/api/windows/3").json()["nsfw"] is False
    assert client.get("/api/windows/404").status_code == 404


def test_subclips_are_mapped_and_parent_suppression_is_enforced(client):
    data = client.get("/api/windows/1/subclips").json()
    assert data["window_start_s"] == 10.0
    assert data["window_end_s"] == 40.0
    assert [item["label"] for item in data["items"]] == ["Best", "Short"]
    assert [item["duration"] for item in data["items"]] == [10.0, 12.0]
    assert [item["offset_s"] for item in data["items"]] == [2.0, 15.0]
    assert all("source_path" not in item for item in data["items"])
    assert data["items"][0]["media_key"] == "1-12000-22000"

    assert client.get("/api/windows/5/subclips").status_code == 404


def test_feedback_validation_and_review_state(client):
    assert client.post("/api/windows/1/feedback", json={"label": "wat"}).status_code == 400
    assert client.post("/api/windows/5/feedback", json={"label": "good"}).status_code == 400
    assert client.post("/api/windows/404/feedback", json={"label": "good"}).status_code == 404

    assert client.post("/api/windows/1/feedback", json={"label": "clear"}).status_code == 200
    assert client.get("/api/windows/1").json()["feedback"] is None
    assert client.post("/api/windows/1/feedback", json={"label": "bad"}).status_code == 200
    assert client.get("/api/windows/1").json()["feedback"] == -1


def test_nsfw_validation_and_override_flow(client):
    assert client.post("/api/windows/1/nsfw", json={"label": "wat"}).status_code == 400
    assert client.post("/api/windows/5/nsfw", json={"label": "yes"}).status_code == 400
    assert client.post("/api/windows/404/nsfw", json={"label": "yes"}).status_code == 404

    assert client.post("/api/windows/3/nsfw", json={"label": "clear"}).status_code == 200
    assert client.get("/api/stats").json()["nsfw"] == 3
    item = client.get("/api/windows/3").json()
    assert item["nsfw"] is True
    assert item["nsfw_auto"] is True
    assert item["nsfw_label"] is None

    assert client.post("/api/windows/3/nsfw", json={"label": "safe"}).status_code == 200
    assert client.get("/api/stats").json()["nsfw"] == 2
    assert client.get("/api/windows/3").json()["nsfw"] is False


def test_export_csv(client):
    response = client.get("/api/export.csv?label=good")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "highlights.csv" in response.headers["content-disposition"]
    lines = response.text.strip().splitlines()
    assert lines[0] == "relpath,start_s,end_s,start_hms,end_hms,score,category,prompt"
    assert len(lines) == 3
    assert "trip/day1.mp4" in response.text
    assert "trip/day2.mp4" in response.text


def test_retrain_requires_enough_non_nsfw_labels_then_trains(client):
    blocked = client.post("/api/retrain").json()
    assert blocked["trained"] is False
    assert blocked["reviewed"] == 2

    conn = db.connect()
    try:
        conn.execute("UPDATE windows SET nsfw_score = 0 WHERE id IN (2, 4)")
        conn.commit()
    finally:
        conn.close()
    assert client.post("/api/windows/2/feedback", json={"label": "bad"}).status_code == 200

    trained = client.post("/api/retrain").json()
    assert trained["trained"] is True
    assert trained["n"] == 4
    assert 0.0 <= trained["accuracy"] <= 1.0
    assert client.get("/api/weights").json()["weights"]["features"] == [
        "novelty",
        "category",
        "audio",
        "dwell",
    ]

    learned = client.get("/api/windows?sort=learned&nsfw_filter=show").json()
    assert learned["total"] == 4
    assert all("learned_score" in item for item in learned["items"])
