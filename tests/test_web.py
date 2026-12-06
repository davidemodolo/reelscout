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


def test_windows_sort_order(client):
    ascending = client.get("/api/windows?nsfw_filter=show&sort=score&order=asc").json()
    assert ascending["order"] == "asc"
    assert [item["id"] for item in ascending["items"]] == [4, 3, 2, 1]

    recent_asc = client.get("/api/windows?nsfw_filter=show&sort=recent&order=asc").json()
    assert [item["id"] for item in recent_asc["items"]] == [1, 2, 3, 4]

    grouped_asc = client.get(
        "/api/windows?nsfw_filter=show&group_by_file=1&order=asc"
    ).json()
    assert [item["id"] for item in grouped_asc["items"]] == [2, 1, 4, 3]

    assert client.get("/api/windows?order=wat").status_code == 400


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


def _create_rough_cut(client, window_ids=None, name="Trip"):
    response = client.post(
        "/api/roughcuts",
        json={"name": name, "window_ids": window_ids or [1, 3]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_rough_cut_create_queue_and_list(client):
    project = _create_rough_cut(client)
    assert project["name"] == "Trip"
    assert project["counts"] == {
        "total": 2,
        "pending": 2,
        "discard": 0,
        "full": 0,
        "subclips": 0,
        "decided": 0,
        "items": 0,
        "duration_s": 0.0,
    }

    queue = client.get(f"/api/roughcuts/{project['id']}/queue").json()
    assert queue["total"] == 2
    assert [entry["window"]["id"] for entry in queue["items"]] == [1, 3]
    assert all(entry["decision"] == "pending" for entry in queue["items"])
    assert [piece["id"] for piece in queue["items"][0]["subclips"]] == [1, 2]
    assert queue["items"][0]["subclips"][0]["label"] == "Best"
    assert queue["items"][0]["selected_subwindow_ids"] == []
    assert queue["project"]["counts"]["pending"] == 2
    pending_queue = client.get(f"/api/roughcuts/{project['id']}/queue?pending=1").json()
    assert pending_queue["total"] == 2
    assert all(entry["decision"] == "pending" for entry in pending_queue["items"])

    listed = client.get("/api/roughcuts").json()["items"]
    assert len(listed) == 1
    assert listed[0]["id"] == project["id"]
    assert listed[0]["counts"]["total"] == 2


def test_rough_cut_counts_and_queue_ignore_unavailable_windows(client):
    project = _create_rough_cut(client, [1, 3])
    cut = project["id"]
    conn = db.connect()
    try:
        conn.execute("UPDATE windows SET suppressed = 1 WHERE id = 3")
        conn.execute(
            """
            INSERT INTO rough_cut_windows (rough_cut_id, window_id, decision, position)
            VALUES (?, 999, 'pending', 99)
            """,
            (cut,),
        )
        conn.commit()
    finally:
        conn.close()

    detail = client.get(f"/api/roughcuts/{cut}").json()
    assert detail["counts"]["total"] == 1
    assert detail["counts"]["pending"] == 1
    assert detail["counts"]["decided"] == 0

    queue = client.get(f"/api/roughcuts/{cut}/queue").json()
    assert queue["total"] == 1
    assert [entry["window"]["id"] for entry in queue["items"]] == [1]
    assert queue["project"]["counts"]["total"] == 1

    listed = client.get("/api/roughcuts").json()["items"]
    assert listed[0]["windows"] == 1

    selected = client.post(
        f"/api/roughcuts/{cut}/windows/1/decision",
        json={"decision": "subclips", "subwindow_ids": [1, 2]},
    )
    assert selected.status_code == 200
    conn = db.connect()
    try:
        conn.execute("UPDATE windows SET suppressed = 1 WHERE id = 1")
        conn.commit()
    finally:
        conn.close()
    detail = client.get(f"/api/roughcuts/{cut}").json()
    assert detail["counts"]["total"] == 0
    assert detail["counts"]["pending"] == 0
    assert detail["counts"]["items"] == 2
    assert client.get(f"/api/roughcuts/{cut}/queue").json()["total"] == 0


def test_rough_cut_accepts_subclips_full_and_discard(client):
    project = _create_rough_cut(client)
    cut = project["id"]

    selected = client.post(
        f"/api/roughcuts/{cut}/windows/1/decision",
        json={"decision": "subclips", "subwindow_ids": [2, 1]},
    )
    assert selected.status_code == 200, selected.text
    body = selected.json()
    assert [item["subwindow_id"] for item in body["items"]] == [1, 2]
    assert [item["label"] for item in body["items"]] == ["Best", "Short"]
    assert [item["duration"] for item in body["items"]] == [10.0, 12.0]
    assert all("source_path" not in item for item in body["items"])
    assert body["counts"]["subclips"] == 1
    assert body["counts"]["items"] == 2

    full = client.post(
        f"/api/roughcuts/{cut}/windows/3/decision", json={"decision": "full"}
    )
    assert full.status_code == 200, full.text
    full_item = full.json()["items"][0]
    assert full_item["subwindow_id"] is None
    assert full_item["label"] == "Full clip"
    assert full_item["start_s"] == 20.0
    assert full_item["end_s"] == 50.0
    project_detail = client.get(f"/api/roughcuts/{cut}").json()
    assert project_detail["items"]
    assert all("source_path" not in item for item in project_detail["items"])

    queue = client.get(f"/api/roughcuts/{cut}/queue").json()
    assert queue["project"]["counts"] == {
        "total": 2,
        "pending": 0,
        "discard": 0,
        "full": 1,
        "subclips": 1,
        "decided": 2,
        "items": 3,
        "duration_s": 52.0,
    }
    assert queue["items"][0]["selected_subwindow_ids"] == [1, 2]
    assert queue["items"][1]["kept_as_full"] is True
    assert client.get(f"/api/roughcuts/{cut}/queue?pending=1").json()["total"] == 0

    discarded = client.post(
        f"/api/roughcuts/{cut}/windows/3/decision", json={"decision": "discard"}
    )
    assert discarded.status_code == 200, discarded.text
    assert discarded.json()["items"] == []
    assert discarded.json()["counts"]["discard"] == 1
    assert discarded.json()["counts"]["items"] == 2

    pending = client.post(
        f"/api/roughcuts/{cut}/windows/1/decision", json={"decision": "pending"}
    )
    assert pending.status_code == 200
    assert pending.json()["items"] == []
    assert pending.json()["counts"]["pending"] == 1


def test_rough_cut_export_order_follows_candidates_not_decisions(client):
    project = _create_rough_cut(client, [1, 3])
    cut = project["id"]
    assert (
        client.post(
            f"/api/roughcuts/{cut}/windows/3/decision", json={"decision": "full"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/roughcuts/{cut}/windows/1/decision", json={"decision": "full"}
        ).status_code
        == 200
    )
    detail = client.get(f"/api/roughcuts/{cut}").json()
    assert [item["window_id"] for item in detail["items"]] == [1, 3]


def test_rough_cut_rejects_bad_decisions_and_items(client):
    project = _create_rough_cut(client)
    cut = project["id"]
    assert (
        client.post(
            f"/api/roughcuts/{cut}/windows/1/decision",
            json={"decision": "wat"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/roughcuts/{cut}/windows/1/decision",
            json={"decision": "subclips"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/roughcuts/{cut}/windows/3/decision",
            json={"decision": "subclips", "subwindow_ids": [1]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/roughcuts/{cut}/windows/1/decision",
            json={"decision": "subclips", "subwindow_ids": [999]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/roughcuts/{cut}/windows/5/decision",
            json={"decision": "discard"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/roughcuts/999/windows/1/decision",
            json={"decision": "discard"},
        ).status_code
        == 404
    )
    assert client.get("/api/roughcuts/999").status_code == 404
    assert client.get("/api/roughcuts/999/queue").status_code == 404

    assert client.post("/api/roughcuts", json={"window_ids": []}).status_code == 400
    assert (
        client.post("/api/roughcuts", json={"window_ids": [5]}).status_code == 400
    )


def test_rough_cut_item_edits_are_normalized_and_validated(client):
    project = _create_rough_cut(client, [1])
    cut = project["id"]
    decision = client.post(
        f"/api/roughcuts/{cut}/windows/1/decision", json={"decision": "full"}
    ).json()
    item_id = decision["items"][0]["id"]

    edited = client.patch(
        f"/api/roughcuts/{cut}/items/{item_id}",
        json={
            "rotation": 95,
            "zoom": 1.5,
            "crop_left": 0.1,
            "crop_top": 0.05,
            "crop_right": 0.1,
            "crop_bottom": 0.05,
        },
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["edits"] == {
        "rotation": 90.0,
        "zoom": 1.5,
        "crop_left": 0.1,
        "crop_top": 0.05,
        "crop_right": 0.1,
        "crop_bottom": 0.05,
    }

    assert (
        client.patch(
            f"/api/roughcuts/{cut}/items/{item_id}", json={"zoom": 4}
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/roughcuts/{cut}/items/{item_id}", json={"crop_left": 0.5}
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/roughcuts/{cut}/items/{item_id}", json={"rotation": "nan"}
        ).status_code
        == 400
    )
    assert (
        client.patch(
            "/api/roughcuts/999/items/1", json={"zoom": 1.2}
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/roughcuts/{cut}/items/999", json={"zoom": 1.2}
        ).status_code
        == 404
    )


def test_rough_cut_kdenlive_export_uses_original_media_and_edits(client):
    import xml.etree.ElementTree as ET

    project = _create_rough_cut(client, [1, 3])
    cut = project["id"]
    assert client.get(f"/api/roughcuts/{cut}/export.kdenlive").status_code == 400

    client.post(f"/api/roughcuts/{cut}/windows/3/decision", json={"decision": "full"})
    selected = client.post(
        f"/api/roughcuts/{cut}/windows/1/decision",
        json={"decision": "subclips", "subwindow_ids": [1]},
    ).json()
    item_id = selected["items"][0]["id"]
    client.patch(
        f"/api/roughcuts/{cut}/items/{item_id}",
        json={"rotation": 90, "zoom": 1.25, "crop_left": 0.1, "crop_right": 0.1},
    )

    response = client.get(f"/api/roughcuts/{cut}/export.kdenlive")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/xml")
    assert "Trip.kdenlive" in response.headers["content-disposition"]
    assert "/proxies/" not in response.text
    root = ET.fromstring(response.text)
    assert root.tag == "mlt"
    assert root.attrib["producer"] == "main_bin"
    assert root.find("profile").attrib["width"] == "1920"
    resources = [
        prop.text
        for prop in root.findall("./chain/property")
        if prop.attrib.get("name") == "resource"
    ]
    assert resources == ["/media/trip/day1.mp4", "/media/trip/day2.mp4"]
    entries = root.findall("./playlist[@id='playlist0']/entry")
    assert len(entries) == 2
    assert entries[0].attrib["in"] == "00:00:12.000"
    assert entries[0].attrib["out"] == "00:00:21.967"
    assert entries[1].attrib["in"] == "00:00:20.000"
    assert entries[1].attrib["out"] == "00:00:49.967"
    filters = root.findall("./chain/filter")
    assert len(filters) == 1
    values = {prop.attrib["name"]: prop.text for prop in filters[0].findall("property")}
    assert values["mlt_service"] == "affine"
    assert values["transition.fix_rotate_z"] == "90"
    assert values["transition.rect"].endswith(":100")
    assert root.find("./tractor[@id='tractor1']/property[@name='kdenlive:projectTractor']").text == "1"


def test_rough_cut_redecision_keeps_piece_edits(client):
    cut = _create_rough_cut(client, [1])["id"]
    first = client.post(
        f"/api/roughcuts/{cut}/windows/1/decision",
        json={"decision": "subclips", "subwindow_ids": [1, 2]},
    ).json()
    by_sub = {item["subwindow_id"]: item["id"] for item in first["items"]}
    client.patch(
        f"/api/roughcuts/{cut}/items/{by_sub[1]}",
        json={"rotation": 90, "zoom": 1.4, "crop_left": 0.1},
    )

    # Same decision again, then a narrower one: piece 1 keeps its edits.
    for subwindow_ids in ([1, 2], [1]):
        again = client.post(
            f"/api/roughcuts/{cut}/windows/1/decision",
            json={"decision": "subclips", "subwindow_ids": subwindow_ids},
        ).json()
        kept = next(item for item in again["items"] if item["subwindow_id"] == 1)
        assert kept["edits"]["rotation"] == 90
        assert kept["edits"]["zoom"] == 1.4
        assert kept["edits"]["crop_left"] == 0.1

    # A full clip edited, discarded and kept again gets its edits back too.
    full = client.post(
        f"/api/roughcuts/{cut}/windows/1/decision", json={"decision": "full"}
    ).json()["items"][0]
    assert full["edits"]["rotation"] == 0
    client.patch(f"/api/roughcuts/{cut}/items/{full['id']}", json={"rotation": 180})
    refull = client.post(
        f"/api/roughcuts/{cut}/windows/1/decision", json={"decision": "full"}
    ).json()["items"][0]
    assert refull["edits"]["rotation"] == 180


def test_rough_cut_keep_approves_unreviewed_windows_only(client):
    unreviewed = client.get("/api/windows?label=none&nsfw_filter=show").json()["items"]
    target = unreviewed[0]["id"]
    cut = _create_rough_cut(client, [target, 3])["id"]

    kept = client.post(
        f"/api/roughcuts/{cut}/windows/{target}/decision", json={"decision": "full"}
    ).json()
    assert kept["approved"] is True
    assert client.get(f"/api/windows/{target}").json()["feedback"] == 1

    # Window 3 is rejected in the library: keeping it does not override that,
    # and discarding never rejects.
    kept_rejected = client.post(
        f"/api/roughcuts/{cut}/windows/3/decision", json={"decision": "full"}
    ).json()
    assert kept_rejected["approved"] is False
    assert client.get("/api/windows/3").json()["feedback"] == -1
    client.post(f"/api/roughcuts/{cut}/windows/{target}/decision", json={"decision": "discard"})
    assert client.get(f"/api/windows/{target}").json()["feedback"] == 1


def test_rough_cut_rename_and_delete(client):
    cut = _create_rough_cut(client, [1])["id"]
    client.post(f"/api/roughcuts/{cut}/windows/1/decision", json={"decision": "full"})

    assert client.patch(f"/api/roughcuts/{cut}", json={"name": "  "}).status_code == 400
    assert client.patch("/api/roughcuts/999", json={"name": "x"}).status_code == 404
    renamed = client.patch(f"/api/roughcuts/{cut}", json={"name": "  Lisbon  "})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Lisbon"
    assert client.get("/api/roughcuts").json()["items"][0]["name"] == "Lisbon"

    assert client.delete(f"/api/roughcuts/{cut}").status_code == 200
    assert client.get(f"/api/roughcuts/{cut}").status_code == 404
    assert client.delete(f"/api/roughcuts/{cut}").status_code == 404
    assert client.get("/api/roughcuts").json()["items"] == []
    # Library reviews are untouched.
    assert client.get("/api/windows/1").json()["feedback"] == 1


def test_nsfw_response_reports_effective_state(client):
    body = client.post("/api/windows/3/nsfw", json={"label": "clear"}).json()
    assert body["nsfw"] is True
    assert body["nsfw_label"] is None
    body = client.post("/api/windows/3/nsfw", json={"label": "safe"}).json()
    assert body["nsfw"] is False
    assert body["nsfw_label"] == -1
