import json
import sqlite3
import time
from dataclasses import dataclass

from reelscout import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    relpath TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    duration_s REAL NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    fps REAL NOT NULL,
    vcodec TEXT NOT NULL,
    acodec TEXT,
    rotation REAL NOT NULL DEFAULT 0,
    recorded_at TEXT,
    processed_at TEXT
);

CREATE TABLE IF NOT EXISTS windows (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id),
    start_s REAL NOT NULL,
    end_s REAL NOT NULL,
    score REAL NOT NULL,
    novelty REAL NOT NULL,
    novelty_raw REAL NOT NULL,
    category REAL NOT NULL,
    category_raw REAL NOT NULL,
    cat_landmark REAL NOT NULL,
    cat_interaction REAL NOT NULL,
    cat_food_shop REAL NOT NULL,
    top_category TEXT NOT NULL,
    best_prompt TEXT,
    audio REAL NOT NULL,
    audio_raw REAL NOT NULL,
    dwell REAL NOT NULL,
    blur_ratio REAL NOT NULL,
    kinds TEXT,
    embedding BLOB NOT NULL,
    nsfw_score REAL NOT NULL DEFAULT 0,
    nsfw_reason TEXT,
    suppressed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT
);

CREATE INDEX IF NOT EXISTS windows_source ON windows (source_id);

CREATE TABLE IF NOT EXISTS subwindows (
    id INTEGER PRIMARY KEY,
    window_id INTEGER NOT NULL REFERENCES windows(id),
    start_s REAL NOT NULL,
    end_s REAL NOT NULL,
    peak_s REAL NOT NULL,
    score REAL NOT NULL,
    kind TEXT,
    variant TEXT NOT NULL,
    rank INTEGER NOT NULL DEFAULT 0,
    created_at TEXT
);

CREATE INDEX IF NOT EXISTS subwindows_window ON subwindows (window_id);

CREATE TABLE IF NOT EXISTS feedback (
    window_id INTEGER PRIMARY KEY REFERENCES windows(id),
    label INTEGER NOT NULL,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS nsfw (
    window_id INTEGER PRIMARY KEY REFERENCES windows(id),
    label INTEGER NOT NULL,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS weights (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    payload TEXT NOT NULL,
    updated_at TEXT
);
"""

WINDOW_FIELDS = (
    "id",
    "source_id",
    "start_s",
    "end_s",
    "score",
    "novelty",
    "novelty_raw",
    "category",
    "cat_landmark",
    "cat_interaction",
    "cat_food_shop",
    "top_category",
    "best_prompt",
    "audio",
    "audio_raw",
    "dwell",
    "blur_ratio",
    "kinds",
    "nsfw_score",
    "nsfw_reason",
    "suppressed",
)


@dataclass
class Source:
    id: int
    path: str
    relpath: str
    duration_s: float
    width: int
    height: int
    fps: float
    vcodec: str
    acodec: str | None
    recorded_at: str | None
    processed_at: str | None
    rotation: float = 0.0


def connect() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(sources)")}
    if "rotation" not in columns:
        conn.execute("ALTER TABLE sources ADD COLUMN rotation REAL NOT NULL DEFAULT 0")
        conn.commit()
    window_columns = {row["name"] for row in conn.execute("PRAGMA table_info(windows)")}
    if "nsfw_score" not in window_columns:
        conn.execute("ALTER TABLE windows ADD COLUMN nsfw_score REAL NOT NULL DEFAULT 0")
        conn.commit()
    if "nsfw_reason" not in window_columns:
        conn.execute("ALTER TABLE windows ADD COLUMN nsfw_reason TEXT")
        conn.commit()
    return conn


def upsert_source(conn: sqlite3.Connection, info: dict) -> int:
    conn.execute(
        """
        INSERT INTO sources (path, relpath, size_bytes, duration_s, width, height, fps, vcodec, acodec, rotation, recorded_at)
        VALUES (:path, :relpath, :size_bytes, :duration_s, :width, :height, :fps, :vcodec, :acodec, :rotation, :recorded_at)
        ON CONFLICT(path) DO UPDATE SET
            relpath=excluded.relpath,
            size_bytes=excluded.size_bytes,
            duration_s=excluded.duration_s,
            width=excluded.width,
            height=excluded.height,
            fps=excluded.fps,
            vcodec=excluded.vcodec,
            acodec=excluded.acodec,
            rotation=excluded.rotation,
            recorded_at=excluded.recorded_at
        """,
        info,
    )
    row = conn.execute("SELECT id FROM sources WHERE path = ?", (info["path"],)).fetchone()
    return int(row["id"])


def sources(
    conn: sqlite3.Connection,
    pattern: str | None = None,
    limit: int | None = None,
    unprocessed_only: bool = False,
) -> list[Source]:
    query = "SELECT * FROM sources"
    clauses = []
    params: list[object] = []
    if pattern:
        clauses.append("relpath LIKE ?")
        params.append(f"%{pattern}%")
    if unprocessed_only:
        clauses.append("processed_at IS NULL")
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY relpath"
    if limit:
        query += " LIMIT ?"
        params.append(limit)
    rows = conn.execute(query, params).fetchall()
    return [
        Source(
            id=row["id"],
            path=row["path"],
            relpath=row["relpath"],
            duration_s=row["duration_s"],
            width=row["width"],
            height=row["height"],
            fps=row["fps"],
            vcodec=row["vcodec"],
            acodec=row["acodec"],
            recorded_at=row["recorded_at"],
            processed_at=row["processed_at"],
            rotation=row["rotation"],
        )
        for row in rows
    ]


def mark_processed(conn: sqlite3.Connection, source_id: int, when: str) -> None:
    conn.execute("UPDATE sources SET processed_at = ? WHERE id = ?", (when, source_id))
    conn.commit()


def window_rows(
    conn: sqlite3.Connection, suppressed: bool | None = False, with_embedding: bool = False
) -> list[sqlite3.Row]:
    columns = ", ".join(f"w.{field}" for field in WINDOW_FIELDS)
    if with_embedding:
        columns += ", w.embedding"
    query = f"""
        SELECT {columns}, s.relpath, s.recorded_at, s.path AS source_path,
               f.label AS feedback, n.label AS nsfw_label
        FROM windows w
        JOIN sources s ON s.id = w.source_id
        LEFT JOIN feedback f ON f.window_id = w.id
        LEFT JOIN nsfw n ON n.window_id = w.id
    """
    params: list[object] = []
    if suppressed is not None:
        query += " WHERE w.suppressed = ?"
        params.append(int(suppressed))
    query += " ORDER BY w.score DESC"
    return conn.execute(query, params).fetchall()


def replace_subwindows(conn: sqlite3.Connection, window_id: int, rows: list[dict]) -> None:
    conn.execute("DELETE FROM subwindows WHERE window_id = ?", (window_id,))
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    for row in rows:
        values = {**row, "window_id": window_id, "created_at": now}
        columns = ", ".join(values)
        placeholders = ", ".join(f":{key}" for key in values)
        conn.execute(
            f"INSERT INTO subwindows ({columns}) VALUES ({placeholders})", values
        )
    conn.commit()


def subwindows_for_window(conn: sqlite3.Connection, window_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT sw.*, w.source_id, w.start_s AS window_start_s,
               w.end_s AS window_end_s, w.nsfw_score, w.nsfw_reason,
               s.path AS source_path, s.relpath
        FROM subwindows sw
        JOIN windows w ON w.id = sw.window_id
        JOIN sources s ON s.id = w.source_id
        WHERE sw.window_id = ? AND w.suppressed = 0
        ORDER BY sw.rank
        """,
        (window_id,),
    ).fetchall()


def get_subwindow(conn: sqlite3.Connection, subwindow_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT sw.*, w.id AS parent_id, w.source_id, w.start_s AS window_start_s,
               w.end_s AS window_end_s, w.suppressed, w.nsfw_score, w.nsfw_reason,
               s.path AS source_path, s.relpath
        FROM subwindows sw
        JOIN windows w ON w.id = sw.window_id
        JOIN sources s ON s.id = w.source_id
        WHERE sw.id = ?
        """,
        (subwindow_id,),
    ).fetchone()


def subwindow_counts(conn: sqlite3.Connection) -> dict[int, int]:
    rows = conn.execute(
        """
        SELECT sw.window_id, COUNT(*) AS n
        FROM subwindows sw JOIN windows w ON w.id = sw.window_id
        WHERE w.suppressed = 0
        GROUP BY sw.window_id
        """
    ).fetchall()
    return {int(row["window_id"]): int(row["n"]) for row in rows}


def get_window(conn: sqlite3.Connection, window_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT w.*, s.relpath, s.recorded_at, s.path AS source_path,
               f.label AS feedback, n.label AS nsfw_label
        FROM windows w
        JOIN sources s ON s.id = w.source_id
        LEFT JOIN feedback f ON f.window_id = w.id
        LEFT JOIN nsfw n ON n.window_id = w.id
        WHERE w.id = ?
        """,
        (window_id,),
    ).fetchone()


def set_feedback(conn: sqlite3.Connection, window_id: int, label: int) -> None:
    conn.execute(
        """
        INSERT INTO feedback (window_id, label, updated_at) VALUES (?, ?, datetime('now'))
        ON CONFLICT(window_id) DO UPDATE SET label=excluded.label, updated_at=excluded.updated_at
        """,
        (window_id, label),
    )
    conn.commit()


def delete_feedback(conn: sqlite3.Connection, window_id: int) -> None:
    conn.execute("DELETE FROM feedback WHERE window_id = ?", (window_id,))
    conn.commit()


def set_nsfw(conn: sqlite3.Connection, window_id: int, label: int) -> None:
    conn.execute(
        """
        INSERT INTO nsfw (window_id, label, updated_at) VALUES (?, ?, datetime('now'))
        ON CONFLICT(window_id) DO UPDATE SET label=excluded.label, updated_at=excluded.updated_at
        """,
        (window_id, label),
    )
    conn.commit()


def delete_nsfw(conn: sqlite3.Connection, window_id: int) -> None:
    conn.execute("DELETE FROM nsfw WHERE window_id = ?", (window_id,))
    conn.commit()


def get_weights(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT payload FROM weights WHERE id = 1").fetchone()
    return json.loads(row["payload"]) if row else None


def set_weights(conn: sqlite3.Connection, payload: dict) -> None:
    conn.execute(
        """
        INSERT INTO weights (id, payload, updated_at) VALUES (1, ?, datetime('now'))
        ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at
        """,
        (json.dumps(payload),),
    )
    conn.commit()
