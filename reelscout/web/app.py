import csv
import io
import os
import subprocess
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from reelscout import config, db, media, ranking

STATIC_DIR = Path(__file__).parent / "static"
ASSET_NAMES = ("app.js", "style.css")
NSFW_THRESHOLD = config.NSFW_THRESHOLD


class NoCacheStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


app = FastAPI(title="ReelScout")
app.mount("/static", NoCacheStaticFiles(directory=STATIC_DIR), name="static")

_MEDIA_LOCKS: dict[str, threading.Lock] = {}
_MEDIA_LOCKS_GUARD = threading.Lock()


def _media_lock(key: str) -> threading.Lock:
    with _MEDIA_LOCKS_GUARD:
        lock = _MEDIA_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _MEDIA_LOCKS[key] = lock
        return lock


def _window_or_404(window_id: int):
    conn = db.connect()
    try:
        row = db.get_window(conn, window_id)
    finally:
        conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="window not found")
    return row


def _subwindow_or_404(subwindow_id: int):
    conn = db.connect()
    try:
        row = db.get_subwindow(conn, subwindow_id)
    finally:
        conn.close()
    if row is None or row["suppressed"]:
        raise HTTPException(status_code=404, detail="subclip not found")
    return row


def _render(path: Path, build_cmd) -> None:
    unique = f"{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp{path.suffix}"
    tmp = path.parent / unique
    try:
        subprocess.run(build_cmd(tmp), check=True)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _thumb_response(source_id: int, start_s: float, end_s: float, source_path: str) -> FileResponse:
    config.THUMB_DIR.mkdir(parents=True, exist_ok=True)
    key = media.media_key(source_id, start_s, end_s)
    path = media.thumb_path(key)
    if not path.exists():
        lock = _media_lock(f"thumb:{key}")
        with lock:
            if not path.exists():
                midpoint = float(start_s) + (float(end_s) - float(start_s)) / 2
                try:
                    _render(
                        path,
                        lambda out: [
                            "ffmpeg", "-nostdin", "-v", "error", "-y",
                            "-ss", str(midpoint), "-i", source_path,
                            "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(out),
                        ],
                    )
                except subprocess.CalledProcessError as exc:
                    raise HTTPException(status_code=500, detail="thumbnail generation failed") from exc
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"}
    )


def _clip_response(source_id: int, start_s: float, end_s: float, source_path: str) -> FileResponse:
    config.CLIP_DIR.mkdir(parents=True, exist_ok=True)
    key = media.media_key(source_id, start_s, end_s)
    path = media.clip_path(key)
    if not path.exists():
        lock = _media_lock(f"clip:{key}")
        with lock:
            if not path.exists():
                duration = float(end_s) - float(start_s)
                try:
                    _render(
                        path,
                        lambda out: [
                            "ffmpeg", "-nostdin", "-v", "error", "-y",
                            "-ss", str(start_s), "-i", source_path,
                            "-t", str(duration), "-vf", "scale=640:-2,format=yuv420p",
                            "-pix_fmt", "yuv420p", "-profile:v", "high",
                            "-c:v", "libx264", "-crf", "28", "-preset", "veryfast",
                            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out),
                        ],
                    )
                except subprocess.CalledProcessError as exc:
                    raise HTTPException(status_code=500, detail="clip generation failed") from exc
    return FileResponse(
        path, media_type="video/mp4", headers={"Cache-Control": "public, max-age=86400"}
    )


def _hms(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


class FeedbackPayload(BaseModel):
    label: str


class NsfwPayload(BaseModel):
    label: str


def _effective_nsfw(row) -> bool:
    label = row["nsfw_label"] if "nsfw_label" in row.keys() else None
    if label == 1:
        return True
    if label == -1:
        return False
    return float(row["nsfw_score"] or 0.0) >= NSFW_THRESHOLD


@app.get("/")
def index() -> HTMLResponse:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    version = int(max((STATIC_DIR / name).stat().st_mtime for name in ASSET_NAMES) * 1000)
    return HTMLResponse(
        html.replace("__ASSET_VERSION__", str(version)),
        headers={"Cache-Control": "no-cache, must-revalidate"},
    )


@app.get("/api/stats")
def api_stats() -> dict:
    conn = db.connect()
    try:
        sources = db.sources(conn)
        processed = sum(1 for source in sources if source.processed_at)
        windows = conn.execute("SELECT COUNT(*) AS n FROM windows WHERE suppressed = 0").fetchone()["n"]
        good = conn.execute(
            """
            SELECT COUNT(*) AS n FROM feedback f
            JOIN windows w ON w.id = f.window_id
            WHERE f.label = 1 AND w.suppressed = 0
            """
        ).fetchone()["n"]
        bad = conn.execute(
            """
            SELECT COUNT(*) AS n FROM feedback f
            JOIN windows w ON w.id = f.window_id
            WHERE f.label = -1 AND w.suppressed = 0
            """
        ).fetchone()["n"]
        days = conn.execute(
            """
            SELECT substr(s.recorded_at, 1, 10) AS day, COUNT(*) AS n
            FROM windows w JOIN sources s ON s.id = w.source_id
            WHERE w.suppressed = 0 AND s.recorded_at IS NOT NULL
            GROUP BY day ORDER BY day
            """
        ).fetchall()
        nsfw_rows = conn.execute(
            """
            SELECT w.nsfw_score, n.label AS nsfw_label
            FROM windows w LEFT JOIN nsfw n ON n.window_id = w.id
            WHERE w.suppressed = 0
            """
        ).fetchall()
    finally:
        conn.close()
    nsfw_count = sum(1 for row in nsfw_rows if _effective_nsfw(row))
    return {
        "sources": len(sources),
        "processed": processed,
        "hours": round(sum(source.duration_s for source in sources) / 3600, 1),
        "windows": windows,
        "good": good,
        "bad": bad,
        "nsfw": nsfw_count,
        "days": [dict(row) for row in days],
    }


@app.get("/api/windows")
def api_windows(
    category: str | None = None,
    label: str | None = None,
    day: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_score: float = 0.0,
    sort: str = "score",
    group_by_file: int = 0,
    nsfw_filter: str = "hide",
    hide_nsfw: int | None = None,
    q: str | None = None,
    limit: int = 80,
    offset: int = 0,
) -> dict:
    if nsfw_filter not in {"hide", "show", "only"}:
        raise HTTPException(status_code=400, detail="nsfw_filter must be hide, show or only")
    if hide_nsfw is not None:
        nsfw_filter = "hide" if hide_nsfw else "show"
    conn = db.connect()
    try:
        rows = db.window_rows(conn)
        weights = db.get_weights(conn)
        sub_counts = db.subwindow_counts(conn)
    finally:
        conn.close()
    items = [dict(row) for row in rows]
    if category:
        items = [item for item in items if item["top_category"] == category]
    if day:
        items = [item for item in items if (item["recorded_at"] or "").startswith(day)]
    if q and q.strip():
        needle = q.strip().lower()
        items = [
            item
            for item in items
            if needle in (item["relpath"] or "").lower()
            or needle in (item["best_prompt"] or "").lower()
        ]
    items = [item for item in items if item["score"] >= min_score]
    if date_from:
        items = [item for item in items if item["recorded_at"] and item["recorded_at"][:10] >= date_from]
    if date_to:
        items = [item for item in items if item["recorded_at"] and item["recorded_at"][:10] <= date_to]
    for item in items:
        item.pop("source_path", None)
        item["media_key"] = media.media_key(item["source_id"], item["start_s"], item["end_s"])
        item["media_version"] = config.PROXY_VERSION
        item["subclip_count"] = sub_counts.get(int(item["id"]), 0)
        auto = float(item["nsfw_score"] or 0.0) >= NSFW_THRESHOLD
        override = item["nsfw_label"]
        item["nsfw_auto"] = auto
        item["nsfw"] = True if override == 1 else (False if override == -1 else auto)
    if nsfw_filter == "hide":
        items = [item for item in items if not item["nsfw"]]
    elif nsfw_filter == "only":
        items = [item for item in items if item["nsfw"]]
    counts = {
        "all": len(items),
        "good": sum(1 for item in items if item["feedback"] == 1),
        "bad": sum(1 for item in items if item["feedback"] == -1),
        "none": sum(1 for item in items if item["feedback"] is None),
    }
    if label == "good":
        items = [item for item in items if item["feedback"] == 1]
    elif label == "bad":
        items = [item for item in items if item["feedback"] == -1]
    elif label == "none":
        items = [item for item in items if item["feedback"] is None]
    if sort == "learned" and weights:
        scores = ranking.learned_scores(weights, items)
        for item, value in zip(items, scores):
            item["learned_score"] = round(float(value), 4)
        items.sort(key=lambda item: item["learned_score"], reverse=True)
    elif sort == "recent":
        items.sort(key=lambda item: (item["recorded_at"] or "", item["start_s"]), reverse=True)
    else:
        items.sort(key=lambda item: item["score"], reverse=True)
    if group_by_file:
        if sort == "recent":
            items.sort(key=lambda item: item["start_s"])
        items.sort(key=lambda item: (item["recorded_at"] or "", item["relpath"]), reverse=True)
    limit = max(0, min(int(limit), 2000))
    offset = max(0, int(offset))
    return {
        "total": len(items),
        "items": items[offset : offset + limit],
        "weights": weights,
        "sort": sort,
        "nsfw_filter": nsfw_filter,
        "counts": counts,
    }


@app.get("/api/export.csv")
def api_export(label: str = "good") -> Response:
    conn = db.connect()
    try:
        rows = db.window_rows(conn)
    finally:
        conn.close()
    wanted = {"good": 1, "bad": -1}.get(label)
    if wanted is not None:
        rows = [row for row in rows if row["feedback"] == wanted]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["relpath", "start_s", "end_s", "start_hms", "end_hms", "score", "category", "prompt"])
    for row in rows:
        start = float(row["start_s"])
        end = float(row["end_s"])
        writer.writerow(
            [
                row["relpath"],
                f"{start:.2f}",
                f"{end:.2f}",
                _hms(start),
                _hms(end),
                f"{row['score']:.4f}",
                row["top_category"],
                row["best_prompt"] or "",
            ]
        )
    return Response(
        buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=highlights.csv"},
    )


@app.get("/api/windows/{window_id}")
def api_window(window_id: int) -> dict:
    row = _window_or_404(window_id)
    item = dict(row)
    item["media_key"] = media.media_key(item["source_id"], item["start_s"], item["end_s"])
    item["media_version"] = config.PROXY_VERSION
    auto = float(item["nsfw_score"] or 0.0) >= NSFW_THRESHOLD
    override = item["nsfw_label"]
    item["nsfw_auto"] = auto
    item["nsfw"] = True if override == 1 else (False if override == -1 else auto)
    item.pop("embedding", None)
    item.pop("source_path", None)
    return item


@app.get("/api/windows/{window_id}/subclips")
def api_subclips(window_id: int) -> dict:
    row = _window_or_404(window_id)
    if row["suppressed"]:
        raise HTTPException(status_code=404, detail="window not found")
    conn = db.connect()
    try:
        rows = db.subwindows_for_window(conn, window_id)
    finally:
        conn.close()
    labels = {
        "best": "Best",
        "short": "Short",
        "wide": "Wide",
        "alt": "Another moment",
    }
    items = []
    for subrow in rows:
        item = dict(subrow)
        item["label"] = labels.get(item["variant"], "Highlight")
        item["duration"] = round(float(item["end_s"]) - float(item["start_s"]), 3)
        item["offset_s"] = round(float(item["start_s"]) - float(item["window_start_s"]), 3)
        item["media_key"] = media.media_key(
            item["source_id"], item["start_s"], item["end_s"]
        )
        item["media_version"] = config.PROXY_VERSION
        item.pop("source_path", None)
        items.append(item)
    return {
        "window_id": window_id,
        "window_start_s": float(row["start_s"]),
        "window_end_s": float(row["end_s"]),
        "items": items,
    }


@app.post("/api/windows/{window_id}/feedback")
def api_feedback(window_id: int, payload: FeedbackPayload) -> dict:
    if payload.label not in {"good", "bad", "clear"}:
        raise HTTPException(status_code=400, detail="label must be good, bad or clear")
    conn = db.connect()
    try:
        row = db.get_window(conn, window_id)
        if row is None:
            raise HTTPException(status_code=404, detail="window not found")
        if row["suppressed"]:
            raise HTTPException(status_code=400, detail="window is suppressed")
        if payload.label == "clear":
            db.delete_feedback(conn, window_id)
        else:
            db.set_feedback(conn, window_id, 1 if payload.label == "good" else -1)
    finally:
        conn.close()
    return {"window_id": window_id, "label": payload.label}


@app.post("/api/windows/{window_id}/nsfw")
def api_nsfw(window_id: int, payload: NsfwPayload) -> dict:
    if payload.label not in {"yes", "safe", "clear"}:
        raise HTTPException(status_code=400, detail="label must be yes, safe or clear")
    conn = db.connect()
    try:
        row = db.get_window(conn, window_id)
        if row is None:
            raise HTTPException(status_code=404, detail="window not found")
        if row["suppressed"]:
            raise HTTPException(status_code=400, detail="window is suppressed")
        if payload.label == "clear":
            db.delete_nsfw(conn, window_id)
        else:
            db.set_nsfw(conn, window_id, 1 if payload.label == "yes" else -1)
    finally:
        conn.close()
    return {"window_id": window_id, "label": payload.label}


@app.post("/api/retrain")
def api_retrain() -> dict:
    conn = db.connect()
    try:
        rows = [
            row
            for row in db.window_rows(conn)
            if row["feedback"] in (1, -1) and not _effective_nsfw(row)
        ]
        labels = [int(row["feedback"]) for row in rows]
        if len(rows) < 4 or len(set(labels)) < 2:
            return {
                "trained": False,
                "message": "need at least 4 reviewed windows with both good and bad labels",
                "reviewed": len(rows),
            }
        payload = ranking.train(rows, labels)
        db.set_weights(conn, payload)
    finally:
        conn.close()
    return {"trained": True, **payload}


@app.get("/api/weights")
def api_weights() -> dict:
    conn = db.connect()
    try:
        weights = db.get_weights(conn)
    finally:
        conn.close()
    return {"weights": weights}


@app.get("/api/media/{window_id}/thumb.jpg")
def api_thumb(window_id: int) -> FileResponse:
    row = _window_or_404(window_id)
    if row["suppressed"]:
        raise HTTPException(status_code=404, detail="window not found")
    return _thumb_response(
        int(row["source_id"]), row["start_s"], row["end_s"], row["source_path"]
    )


@app.get("/api/media/{window_id}/clip.mp4")
def api_clip(window_id: int) -> FileResponse:
    row = _window_or_404(window_id)
    if row["suppressed"]:
        raise HTTPException(status_code=404, detail="window not found")
    return _clip_response(
        int(row["source_id"]), row["start_s"], row["end_s"], row["source_path"]
    )


@app.get("/api/subclips/{subwindow_id}/thumb.jpg")
def api_subclip_thumb(subwindow_id: int) -> FileResponse:
    row = _subwindow_or_404(subwindow_id)
    return _thumb_response(
        int(row["source_id"]), row["start_s"], row["end_s"], row["source_path"]
    )


@app.get("/api/subclips/{subwindow_id}/clip.mp4")
def api_subclip_clip(subwindow_id: int) -> FileResponse:
    row = _subwindow_or_404(subwindow_id)
    return _clip_response(
        int(row["source_id"]), row["start_s"], row["end_s"], row["source_path"]
    )
