from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from reelscout import config, db
from reelscout.web import app as web_app


def _seed() -> None:
    conn = db.connect()
    try:
        db.upsert_source(
            conn,
            {
                "path": "/media/trip/day1.mp4",
                "relpath": "trip/day1.mp4",
                "size_bytes": 1000,
                "duration_s": 3600.0,
                "width": 1920,
                "height": 1080,
                "fps": 30.0,
                "vcodec": "h264",
                "acodec": "aac",
                "rotation": 0.0,
                "recorded_at": "2025-04-03 09:15:00",
            },
        )
        db.upsert_source(
            conn,
            {
                "path": "/media/trip/day2.mp4",
                "relpath": "trip/day2.mp4",
                "size_bytes": 2000,
                "duration_s": 1800.0,
                "width": 1920,
                "height": 1080,
                "fps": 30.0,
                "vcodec": "h264",
                "acodec": None,
                "rotation": 0.0,
                "recorded_at": "2025-04-04 18:30:00",
            },
        )
        conn.execute("UPDATE sources SET processed_at = '2025-04-05 00:00:00'")
        conn.executemany(
            """
            INSERT INTO windows (
                id, source_id, start_s, end_s, score, novelty, novelty_raw,
                category, category_raw, cat_landmark, cat_interaction,
                cat_food_shop, top_category, best_prompt, audio, audio_raw,
                dwell, blur_ratio, kinds, embedding, nsfw_score, nsfw_reason,
                suppressed, created_at
            ) VALUES (
                :id, :source_id, :start_s, :end_s, :score, :novelty, :novelty_raw,
                :category, :category_raw, :cat_landmark, :cat_interaction,
                :cat_food_shop, :top_category, :best_prompt, :audio, :audio_raw,
                :dwell, :blur_ratio, :kinds, :embedding, :nsfw_score, :nsfw_reason,
                :suppressed, :created_at
            )
            """,
            [
                {
                    "id": 1,
                    "source_id": 1,
                    "start_s": 10.0,
                    "end_s": 40.0,
                    "score": 0.90,
                    "novelty": 0.80,
                    "novelty_raw": 0.80,
                    "category": 0.70,
                    "category_raw": 0.70,
                    "cat_landmark": 0.80,
                    "cat_interaction": 0.10,
                    "cat_food_shop": 0.10,
                    "top_category": "landmark",
                    "best_prompt": "A temple at sunset",
                    "audio": 0.50,
                    "audio_raw": 0.50,
                    "dwell": 0.90,
                    "blur_ratio": 0.10,
                    "kinds": "visual",
                    "embedding": sqlite3.Binary(b"\x00"),
                    "nsfw_score": 0.10,
                    "nsfw_reason": None,
                    "suppressed": 0,
                    "created_at": "2025-04-05 00:00:00",
                },
                {
                    "id": 2,
                    "source_id": 1,
                    "start_s": 60.0,
                    "end_s": 90.0,
                    "score": 0.80,
                    "novelty": 0.60,
                    "novelty_raw": 0.60,
                    "category": 0.60,
                    "category_raw": 0.60,
                    "cat_landmark": 0.10,
                    "cat_interaction": 0.80,
                    "cat_food_shop": 0.10,
                    "top_category": "interaction",
                    "best_prompt": "People dancing at a festival",
                    "audio": 0.40,
                    "audio_raw": 0.40,
                    "dwell": 0.70,
                    "blur_ratio": 0.20,
                    "kinds": "visual,audio",
                    "embedding": sqlite3.Binary(b"\x01"),
                    "nsfw_score": 0.95,
                    "nsfw_reason": "visible adult content",
                    "suppressed": 0,
                    "created_at": "2025-04-05 00:00:00",
                },
                {
                    "id": 3,
                    "source_id": 2,
                    "start_s": 20.0,
                    "end_s": 50.0,
                    "score": 0.70,
                    "novelty": 0.50,
                    "novelty_raw": 0.50,
                    "category": 0.80,
                    "category_raw": 0.80,
                    "cat_landmark": 0.10,
                    "cat_interaction": 0.10,
                    "cat_food_shop": 0.80,
                    "top_category": "food_shop",
                    "best_prompt": "Night market food stall",
                    "audio": 0.20,
                    "audio_raw": 0.20,
                    "dwell": 0.80,
                    "blur_ratio": 0.30,
                    "kinds": "visual",
                    "embedding": sqlite3.Binary(b"\x02"),
                    "nsfw_score": 0.90,
                    "nsfw_reason": "adult shop sign",
                    "suppressed": 0,
                    "created_at": "2025-04-05 00:00:00",
                },
                {
                    "id": 4,
                    "source_id": 2,
                    "start_s": 100.0,
                    "end_s": 130.0,
                    "score": 0.60,
                    "novelty": 0.70,
                    "novelty_raw": 0.70,
                    "category": 0.50,
                    "category_raw": 0.50,
                    "cat_landmark": 0.10,
                    "cat_interaction": 0.80,
                    "cat_food_shop": 0.10,
                    "top_category": "interaction",
                    "best_prompt": "A crowd at the station",
                    "audio": 0.60,
                    "audio_raw": 0.60,
                    "dwell": 0.60,
                    "blur_ratio": 0.40,
                    "kinds": "visual",
                    "embedding": sqlite3.Binary(b"\x03"),
                    "nsfw_score": 0.85,
                    "nsfw_reason": "crowd with adult content",
                    "suppressed": 0,
                    "created_at": "2025-04-05 00:00:00",
                },
                {
                    "id": 5,
                    "source_id": 2,
                    "start_s": 200.0,
                    "end_s": 230.0,
                    "score": 0.50,
                    "novelty": 0.40,
                    "novelty_raw": 0.40,
                    "category": 0.40,
                    "category_raw": 0.40,
                    "cat_landmark": 0.70,
                    "cat_interaction": 0.10,
                    "cat_food_shop": 0.10,
                    "top_category": "landmark",
                    "best_prompt": "Hidden moment",
                    "audio": 0.10,
                    "audio_raw": 0.10,
                    "dwell": 0.50,
                    "blur_ratio": 0.50,
                    "kinds": "visual",
                    "embedding": sqlite3.Binary(b"\x04"),
                    "nsfw_score": 0.10,
                    "nsfw_reason": None,
                    "suppressed": 1,
                    "created_at": "2025-04-05 00:00:00",
                },
            ],
        )
        conn.commit()
        db.set_feedback(conn, 1, 1)
        db.set_feedback(conn, 3, -1)
        db.set_feedback(conn, 4, 1)
        db.set_nsfw(conn, 3, -1)
        db.replace_subwindows(
            conn,
            1,
            [
                {
                    "start_s": 12.0,
                    "end_s": 22.0,
                    "peak_s": 15.0,
                    "score": 0.90,
                    "kind": "visual",
                    "variant": "best",
                    "rank": 0,
                },
                {
                    "start_s": 25.0,
                    "end_s": 37.0,
                    "peak_s": 30.0,
                    "score": 0.80,
                    "kind": "audio",
                    "variant": "short",
                    "rank": 1,
                },
            ],
        )
    finally:
        conn.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in (
        "CACHE_DIR",
        "AUDIO_DIR",
        "PARQUET_DIR",
        "EMBED_DIR",
        "PLOTS_DIR",
        "THUMB_DIR",
        "CLIP_DIR",
    ):
        monkeypatch.setattr(config, name, tmp_path / name.lower())
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "index.db")
    monkeypatch.setattr(web_app, "NSFW_THRESHOLD", 0.5)
    _seed()
    with TestClient(web_app.app) as test_client:
        yield test_client
