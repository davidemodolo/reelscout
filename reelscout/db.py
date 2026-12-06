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

CREATE TABLE IF NOT EXISTS rough_cuts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rough_cut_windows (
    rough_cut_id INTEGER NOT NULL REFERENCES rough_cuts(id) ON DELETE CASCADE,
    window_id INTEGER NOT NULL,
    decision TEXT NOT NULL DEFAULT 'pending',
    position INTEGER NOT NULL,
    updated_at TEXT,
    PRIMARY KEY (rough_cut_id, window_id)
);

CREATE INDEX IF NOT EXISTS rough_cut_windows_order
ON rough_cut_windows (rough_cut_id, position);

CREATE TABLE IF NOT EXISTS rough_cut_items (
    id INTEGER PRIMARY KEY,
    rough_cut_id INTEGER NOT NULL REFERENCES rough_cuts(id) ON DELETE CASCADE,
    window_id INTEGER NOT NULL,
    subwindow_id INTEGER,
    source_id INTEGER NOT NULL,
    start_s REAL NOT NULL,
    end_s REAL NOT NULL,
    peak_s REAL,
    label TEXT NOT NULL,
    kind TEXT,
    variant TEXT NOT NULL,
    position INTEGER NOT NULL,
    rotation REAL NOT NULL DEFAULT 0,
    zoom REAL NOT NULL DEFAULT 1,
    crop_left REAL NOT NULL DEFAULT 0,
    crop_top REAL NOT NULL DEFAULT 0,
    crop_right REAL NOT NULL DEFAULT 0,
    crop_bottom REAL NOT NULL DEFAULT 0,
    created_at TEXT,
    updated_at TEXT
);

CREATE INDEX IF NOT EXISTS rough_cut_items_order
ON rough_cut_items (rough_cut_id, position);

CREATE UNIQUE INDEX IF NOT EXISTS rough_cut_item_full
ON rough_cut_items (rough_cut_id, window_id) WHERE subwindow_id IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS rough_cut_item_sub
ON rough_cut_items (rough_cut_id, subwindow_id) WHERE subwindow_id IS NOT NULL;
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


ROUGH_CUT_EDIT_FIELDS = (
    "rotation",
    "zoom",
    "crop_left",
    "crop_top",
    "crop_right",
    "crop_bottom",
)

ROUGH_CUT_LABELS = {
    "best": "Best",
    "short": "Short",
    "wide": "Wide",
    "alt": "Another moment",
}


def create_rough_cut(conn: sqlite3.Connection, name: str, window_ids: list[int]) -> int:
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    cursor = conn.execute(
        "INSERT INTO rough_cuts (name, created_at, updated_at) VALUES (?, ?, ?)",
        (name, now, now),
    )
    rough_cut_id = int(cursor.lastrowid)
    conn.executemany(
        """
        INSERT INTO rough_cut_windows
            (rough_cut_id, window_id, decision, position, updated_at)
        VALUES (?, ?, 'pending', ?, ?)
        """,
        [
            (rough_cut_id, int(window_id), position, now)
            for position, window_id in enumerate(window_ids)
        ],
    )
    conn.commit()
    return rough_cut_id


def rough_cut_list(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT rc.id, rc.name, rc.created_at, rc.updated_at,
               COUNT(w.id) AS windows
        FROM rough_cuts rc
        LEFT JOIN rough_cut_windows rcw ON rcw.rough_cut_id = rc.id
        LEFT JOIN windows w ON w.id = rcw.window_id AND w.suppressed = 0
        GROUP BY rc.id
        ORDER BY rc.updated_at DESC, rc.id DESC
        """
    ).fetchall()


def get_rough_cut(conn: sqlite3.Connection, rough_cut_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT id, name, created_at, updated_at FROM rough_cuts WHERE id = ?",
        (rough_cut_id,),
    ).fetchone()


def rough_cut_counts(conn: sqlite3.Connection, rough_cut_id: int) -> dict:
    row = conn.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN decision = 'pending' THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN decision = 'discard' THEN 1 ELSE 0 END) AS discard,
               SUM(CASE WHEN decision = 'full' THEN 1 ELSE 0 END) AS full,
               SUM(CASE WHEN decision = 'subclips' THEN 1 ELSE 0 END) AS subclips
        FROM rough_cut_windows rcw
        JOIN windows w ON w.id = rcw.window_id AND w.suppressed = 0
        WHERE rcw.rough_cut_id = ?
        """,
        (rough_cut_id,),
    ).fetchone()
    items = conn.execute(
        """
        SELECT COUNT(*) AS items, COALESCE(SUM(end_s - start_s), 0.0) AS duration_s
        FROM rough_cut_items
        WHERE rough_cut_id = ?
        """,
        (rough_cut_id,),
    ).fetchone()
    return {
        "total": int(row["total"] or 0),
        "pending": int(row["pending"] or 0),
        "discard": int(row["discard"] or 0),
        "full": int(row["full"] or 0),
        "subclips": int(row["subclips"] or 0),
        "decided": int(row["total"] or 0) - int(row["pending"] or 0),
        "items": int(items["items"] or 0),
        "duration_s": round(float(items["duration_s"] or 0.0), 3),
    }


def rough_cut_queue(
    conn: sqlite3.Connection, rough_cut_id: int, pending_only: bool = False
) -> list[sqlite3.Row]:
    columns = ", ".join(f"w.{field}" for field in WINDOW_FIELDS)
    decision_filter = " AND rcw.decision = 'pending'" if pending_only else ""
    return conn.execute(
        f"""
        SELECT rcw.decision, rcw.position AS rough_position, {columns},
               s.relpath, s.recorded_at,
               f.label AS feedback, n.label AS nsfw_label
        FROM rough_cut_windows rcw
        JOIN windows w ON w.id = rcw.window_id
        JOIN sources s ON s.id = w.source_id
        LEFT JOIN feedback f ON f.window_id = w.id
        LEFT JOIN nsfw n ON n.window_id = w.id
        WHERE rcw.rough_cut_id = ? AND w.suppressed = 0{decision_filter}
        ORDER BY rcw.position, w.id
        """,
        (rough_cut_id,),
    ).fetchall()


def rough_cut_items(conn: sqlite3.Connection, rough_cut_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT rci.*, s.path AS source_path, s.relpath, s.width AS source_width,
               s.height AS source_height, s.fps AS source_fps,
               s.duration_s AS source_duration_s, s.rotation AS source_rotation
        FROM rough_cut_items rci
        JOIN sources s ON s.id = rci.source_id
        WHERE rci.rough_cut_id = ?
        ORDER BY rci.position, rci.id
        """,
        (rough_cut_id,),
    ).fetchall()


def rough_cut_items_for_window(
    conn: sqlite3.Connection, rough_cut_id: int, window_id: int
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT * FROM rough_cut_items
        WHERE rough_cut_id = ? AND window_id = ?
        ORDER BY position, id
        """,
        (rough_cut_id, window_id),
    ).fetchall()


def set_rough_cut_decision(
    conn: sqlite3.Connection,
    rough_cut_id: int,
    window_id: int,
    decision: str,
    subwindow_ids: list[int] | None = None,
) -> None:
    if decision not in {"pending", "discard", "full", "subclips"}:
        raise ValueError("invalid rough-cut decision")
    window = conn.execute(
        """
        SELECT id, source_id, start_s, end_s
        FROM windows WHERE id = ? AND suppressed = 0
        """,
        (window_id,),
    ).fetchone()
    if window is None:
        raise LookupError("window not found")
    assigned = conn.execute(
        """
        SELECT position FROM rough_cut_windows
        WHERE rough_cut_id = ? AND window_id = ?
        """,
        (rough_cut_id, window_id),
    ).fetchone()
    if assigned is None:
        raise LookupError("window is not in this rough cut")

    selected = sorted({int(value) for value in (subwindow_ids or [])})
    pieces = []
    if decision == "subclips":
        if not selected:
            raise ValueError("choose at least one subclip")
        for subwindow_id in selected:
            piece = get_subwindow(conn, subwindow_id)
            if piece is None or int(piece["parent_id"]) != int(window_id):
                raise ValueError("subclip does not belong to this window")
            if piece["suppressed"]:
                raise ValueError("subclip belongs to a suppressed window")
            pieces.append(piece)
        pieces.sort(key=lambda piece: (int(piece["rank"]), float(piece["start_s"])))

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    base = int(assigned["position"]) * 1000
    # Keep per-piece edits (rotation, zoom, crop) when a decision is changed
    # or repeated: pieces that survive the new decision get them back.
    previous_edits = {
        row["subwindow_id"]: tuple(row[key] for key in ROUGH_CUT_EDIT_FIELDS)
        for row in conn.execute(
            f"""
            SELECT subwindow_id, {", ".join(ROUGH_CUT_EDIT_FIELDS)}
            FROM rough_cut_items WHERE rough_cut_id = ? AND window_id = ?
            """,
            (rough_cut_id, window_id),
        ).fetchall()
    }
    default_edits = (0.0, 1.0, 0.0, 0.0, 0.0, 0.0)
    conn.execute(
        """
        UPDATE rough_cut_windows SET decision = ?, updated_at = ?
        WHERE rough_cut_id = ? AND window_id = ?
        """,
        (decision, now, rough_cut_id, window_id),
    )
    conn.execute(
        "DELETE FROM rough_cut_items WHERE rough_cut_id = ? AND window_id = ?",
        (rough_cut_id, window_id),
    )
    if decision == "full":
        conn.execute(
            """
            INSERT INTO rough_cut_items (
                rough_cut_id, window_id, subwindow_id, source_id, start_s, end_s,
                peak_s, label, kind, variant, position, created_at, updated_at,
                rotation, zoom, crop_left, crop_top, crop_right, crop_bottom
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, 'Full clip', 'window', 'full', ?, ?, ?,
                      ?, ?, ?, ?, ?, ?)
            """,
            (
                rough_cut_id,
                window_id,
                int(window["source_id"]),
                float(window["start_s"]),
                float(window["end_s"]),
                (float(window["start_s"]) + float(window["end_s"])) / 2,
                base,
                now,
                now,
                *previous_edits.get(None, default_edits),
            ),
        )
    elif decision == "subclips":
        for index, piece in enumerate(pieces):
            variant = str(piece["variant"])
            conn.execute(
                """
                INSERT INTO rough_cut_items (
                    rough_cut_id, window_id, subwindow_id, source_id, start_s,
                    end_s, peak_s, label, kind, variant, position, created_at,
                    updated_at, rotation, zoom, crop_left, crop_top, crop_right,
                    crop_bottom
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rough_cut_id,
                    window_id,
                    int(piece["id"]),
                    int(piece["source_id"]),
                    float(piece["start_s"]),
                    float(piece["end_s"]),
                    float(piece["peak_s"]),
                    ROUGH_CUT_LABELS.get(variant, "Highlight"),
                    piece["kind"],
                    variant,
                    base + index,
                    now,
                    now,
                    *previous_edits.get(int(piece["id"]), default_edits),
                ),
            )
    conn.execute(
        "UPDATE rough_cuts SET updated_at = ? WHERE id = ?",
        (now, rough_cut_id),
    )
    conn.commit()


def update_rough_cut_item(
    conn: sqlite3.Connection,
    rough_cut_id: int,
    item_id: int,
    values: dict,
) -> sqlite3.Row | None:
    allowed = {
        "rotation": float,
        "zoom": float,
        "crop_left": float,
        "crop_top": float,
        "crop_right": float,
        "crop_bottom": float,
    }
    updates = {}
    for key, caster in allowed.items():
        if key in values and values[key] is not None:
            updates[key] = caster(values[key])
    if not updates:
        return conn.execute(
            """
            SELECT * FROM rough_cut_items WHERE rough_cut_id = ? AND id = ?
            """,
            (rough_cut_id, item_id),
        ).fetchone()
    updates["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    assignments = ", ".join(f"{key} = ?" for key in updates)
    conn.execute(
        f"""
        UPDATE rough_cut_items SET {assignments}
        WHERE rough_cut_id = ? AND id = ?
        """,
        [*updates.values(), rough_cut_id, item_id],
    )
    conn.execute(
        "UPDATE rough_cuts SET updated_at = ? WHERE id = ?",
        (updates["updated_at"], rough_cut_id),
    )
    conn.commit()
    return conn.execute(
        "SELECT * FROM rough_cut_items WHERE rough_cut_id = ? AND id = ?",
        (rough_cut_id, item_id),
    ).fetchone()


def delete_rough_cut(conn: sqlite3.Connection, rough_cut_id: int) -> None:
    conn.execute("DELETE FROM rough_cut_items WHERE rough_cut_id = ?", (rough_cut_id,))
    conn.execute("DELETE FROM rough_cut_windows WHERE rough_cut_id = ?", (rough_cut_id,))
    conn.execute("DELETE FROM rough_cuts WHERE id = ?", (rough_cut_id,))
    conn.commit()


def rename_rough_cut(conn: sqlite3.Connection, rough_cut_id: int, name: str) -> None:
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "UPDATE rough_cuts SET name = ?, updated_at = ? WHERE id = ?",
        (name, now, rough_cut_id),
    )
    conn.commit()


def get_feedback(conn: sqlite3.Connection, window_id: int) -> int | None:
    row = conn.execute(
        "SELECT label FROM feedback WHERE window_id = ?", (window_id,)
    ).fetchone()
    return None if row is None else int(row["label"])


def subwindows_for_rough_cut(conn: sqlite3.Connection, rough_cut_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT sw.*, w.source_id, w.start_s AS window_start_s,
               w.end_s AS window_end_s, w.nsfw_score, w.nsfw_reason,
               s.path AS source_path, s.relpath
        FROM subwindows sw
        JOIN windows w ON w.id = sw.window_id
        JOIN sources s ON s.id = w.source_id
        WHERE w.suppressed = 0
          AND w.id IN (
              SELECT window_id FROM rough_cut_windows WHERE rough_cut_id = ?
          )
        ORDER BY sw.window_id, sw.rank, sw.start_s
        """,
        (rough_cut_id,),
    ).fetchall()


def get_rough_cut_item(
    conn: sqlite3.Connection, rough_cut_id: int, item_id: int
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM rough_cut_items WHERE rough_cut_id = ? AND id = ?",
        (rough_cut_id, item_id),
    ).fetchone()
