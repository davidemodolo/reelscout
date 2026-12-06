import csv
import io
import math
import os
import subprocess
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from reelscout import config, db, kdenlive, media, ranking

STATIC_DIR = Path(__file__).parent / "static"
ASSET_NAMES = ("app.js", "style.css")
NSFW_THRESHOLD = config.NSFW_THRESHOLD
SUBCLIP_LABELS = {
    "best": "Best",
    "short": "Short",
    "wide": "Wide",
    "alt": "Another moment",
}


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


class RoughCutCreate(BaseModel):
    name: str | None = None
    window_ids: list[int]


class RoughCutRenamePayload(BaseModel):
    name: str


class RoughCutDecisionPayload(BaseModel):
    decision: str
    subwindow_ids: list[int] | None = None


class RoughCutItemPayload(BaseModel):
    rotation: float | None = None
    zoom: float | None = None
    crop_left: float | None = None
    crop_top: float | None = None
    crop_right: float | None = None
    crop_bottom: float | None = None


def _effective_nsfw(row) -> bool:
    label = row["nsfw_label"] if "nsfw_label" in row.keys() else None
    if label == 1:
        return True
    if label == -1:
        return False
    return float(row["nsfw_score"] or 0.0) >= NSFW_THRESHOLD


def _window_item(row, sub_counts: dict[int, int]) -> dict:
    item = dict(row)
    item.pop("source_path", None)
    item["media_key"] = media.media_key(item["source_id"], item["start_s"], item["end_s"])
    item["media_version"] = config.PROXY_VERSION
    item["subclip_count"] = sub_counts.get(int(item["id"]), 0)
    auto = float(item["nsfw_score"] or 0.0) >= NSFW_THRESHOLD
    override = item["nsfw_label"]
    item["nsfw_auto"] = auto
    item["nsfw"] = True if override == 1 else (False if override == -1 else auto)
    return item


def _subclip_item(row) -> dict:
    item = dict(row)
    item["label"] = SUBCLIP_LABELS.get(item["variant"], "Highlight")
    item["duration"] = round(float(item["end_s"]) - float(item["start_s"]), 3)
    item["offset_s"] = round(float(item["start_s"]) - float(item["window_start_s"]), 3)
    item["media_key"] = media.media_key(
        item["source_id"], item["start_s"], item["end_s"]
    )
    item["media_version"] = config.PROXY_VERSION
    item.pop("source_path", None)
    return item


def _rough_cut_404() -> HTTPException:
    return HTTPException(status_code=404, detail="rough cut not found")


def _rough_cut_summary(conn, row) -> dict:
    return {**dict(row), "counts": db.rough_cut_counts(conn, int(row["id"]))}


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
    order: str = "desc",
    group_by_file: int = 0,
    nsfw_filter: str = "hide",
    hide_nsfw: int | None = None,
    q: str | None = None,
    limit: int = 80,
    offset: int = 0,
) -> dict:
    if nsfw_filter not in {"hide", "show", "only"}:
        raise HTTPException(status_code=400, detail="nsfw_filter must be hide, show or only")
    if order not in {"asc", "desc"}:
        raise HTTPException(status_code=400, detail="order must be asc or desc")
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
    items = [_window_item(item, sub_counts) for item in items]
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
    descending = order == "desc"
    if sort == "learned" and weights:
        scores = ranking.learned_scores(weights, items)
        for item, value in zip(items, scores):
            item["learned_score"] = round(float(value), 4)
        items.sort(key=lambda item: item["learned_score"], reverse=descending)
    elif sort == "recent":
        items.sort(
            key=lambda item: (item["recorded_at"] or "", item["start_s"]),
            reverse=descending,
        )
    else:
        items.sort(key=lambda item: item["score"], reverse=descending)
    if group_by_file:
        if sort == "recent":
            items.sort(key=lambda item: item["start_s"], reverse=descending)
        items.sort(
            key=lambda item: (item["recorded_at"] or "", item["relpath"]),
            reverse=descending,
        )
    limit = max(0, min(int(limit), 2000))
    offset = max(0, int(offset))
    return {
        "total": len(items),
        "items": items[offset : offset + limit],
        "weights": weights,
        "sort": sort,
        "order": order,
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
    items = [_subclip_item(subrow) for subrow in rows]
    return {
        "window_id": window_id,
        "window_start_s": float(row["start_s"]),
        "window_end_s": float(row["end_s"]),
        "items": items,
    }


def _rough_cut_item_payload(item) -> dict:
    data = dict(item)
    data.pop("source_path", None)
    data["edits"] = {
        "rotation": float(data["rotation"] or 0),
        "zoom": float(data["zoom"] or 1),
        "crop_left": float(data["crop_left"] or 0),
        "crop_top": float(data["crop_top"] or 0),
        "crop_right": float(data["crop_right"] or 0),
        "crop_bottom": float(data["crop_bottom"] or 0),
    }
    data["media_key"] = media.media_key(
        data["source_id"], data["start_s"], data["end_s"]
    )
    data["media_version"] = config.PROXY_VERSION
    data["duration"] = round(float(data["end_s"]) - float(data["start_s"]), 3)
    return data


@app.get("/api/roughcuts")
def api_rough_cuts() -> dict:
    conn = db.connect()
    try:
        rows = db.rough_cut_list(conn)
        items = [_rough_cut_summary(conn, row) for row in rows]
    finally:
        conn.close()
    return {"items": items}


@app.post("/api/roughcuts")
def api_create_rough_cut(payload: RoughCutCreate) -> dict:
    window_ids = list(dict.fromkeys(int(value) for value in payload.window_ids))
    if not window_ids:
        raise HTTPException(status_code=400, detail="choose at least one window")
    name = (payload.name or "").strip()[:120] or "Rough cut"
    conn = db.connect()
    try:
        placeholders = ", ".join("?" for _ in window_ids)
        rows = conn.execute(
            f"""
            SELECT id FROM windows
            WHERE suppressed = 0 AND id IN ({placeholders})
            """,
            window_ids,
        ).fetchall()
        found = {int(row["id"]) for row in rows}
        missing = [window_id for window_id in window_ids if window_id not in found]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"windows not available: {', '.join(map(str, missing[:5]))}",
            )
        rough_cut_id = db.create_rough_cut(conn, name, window_ids)
        row = db.get_rough_cut(conn, rough_cut_id)
        return _rough_cut_summary(conn, row)
    finally:
        conn.close()


@app.get("/api/roughcuts/{rough_cut_id}")
def api_rough_cut(rough_cut_id: int) -> dict:
    conn = db.connect()
    try:
        row = db.get_rough_cut(conn, rough_cut_id)
        if row is None:
            raise _rough_cut_404()
        items = db.rough_cut_items(conn, rough_cut_id)
        return {
            **_rough_cut_summary(conn, row),
            "items": [_rough_cut_item_payload(item) for item in items],
        }
    finally:
        conn.close()


@app.patch("/api/roughcuts/{rough_cut_id}")
def api_rename_rough_cut(rough_cut_id: int, payload: RoughCutRenamePayload) -> dict:
    name = payload.name.strip()[:120]
    if not name:
        raise HTTPException(status_code=400, detail="name must not be empty")
    conn = db.connect()
    try:
        if db.get_rough_cut(conn, rough_cut_id) is None:
            raise _rough_cut_404()
        db.rename_rough_cut(conn, rough_cut_id, name)
        return _rough_cut_summary(conn, db.get_rough_cut(conn, rough_cut_id))
    finally:
        conn.close()


@app.delete("/api/roughcuts/{rough_cut_id}")
def api_delete_rough_cut(rough_cut_id: int) -> dict:
    conn = db.connect()
    try:
        if db.get_rough_cut(conn, rough_cut_id) is None:
            raise _rough_cut_404()
        db.delete_rough_cut(conn, rough_cut_id)
    finally:
        conn.close()
    return {"deleted": rough_cut_id}


@app.get("/api/roughcuts/{rough_cut_id}/queue")
def api_rough_cut_queue(rough_cut_id: int, pending: int = 0) -> dict:
    conn = db.connect()
    try:
        row = db.get_rough_cut(conn, rough_cut_id)
        if row is None:
            raise _rough_cut_404()
        rows = db.rough_cut_queue(conn, rough_cut_id, pending_only=bool(pending))
        sub_counts = db.subwindow_counts(conn)
        pieces = db.subwindows_for_rough_cut(conn, rough_cut_id)
        selected_items = db.rough_cut_items(conn, rough_cut_id)
        by_window: dict[int, list] = {}
        for piece in pieces:
            by_window.setdefault(int(piece["window_id"]), []).append(_subclip_item(piece))
        selected_by_window: dict[int, list] = {}
        for item in selected_items:
            selected_by_window.setdefault(int(item["window_id"]), []).append(item)
        queue = []
        for queue_row in rows:
            window_id = int(queue_row["id"])
            chosen = selected_by_window.get(window_id, [])
            queue.append(
                {
                    "decision": queue_row["decision"],
                    "position": int(queue_row["rough_position"]),
                    "window": _window_item(queue_row, sub_counts),
                    "subclips": by_window.get(window_id, []),
                    "selected_subwindow_ids": [
                        int(item["subwindow_id"])
                        for item in chosen
                        if item["subwindow_id"] is not None
                    ],
                    "selected_item_ids": [int(item["id"]) for item in chosen],
                    "kept_as_full": any(item["subwindow_id"] is None for item in chosen),
                }
            )
        return {
            "project": _rough_cut_summary(conn, row),
            "total": len(queue),
            "items": queue,
        }
    finally:
        conn.close()


@app.post("/api/roughcuts/{rough_cut_id}/windows/{window_id}/decision")
def api_rough_cut_decision(
    rough_cut_id: int, window_id: int, payload: RoughCutDecisionPayload
) -> dict:
    if payload.decision not in {"pending", "discard", "full", "subclips"}:
        raise HTTPException(
            status_code=400, detail="decision must be pending, discard, full or subclips"
        )
    conn = db.connect()
    try:
        row = db.get_rough_cut(conn, rough_cut_id)
        if row is None:
            raise _rough_cut_404()
        try:
            db.set_rough_cut_decision(
                conn,
                rough_cut_id,
                window_id,
                payload.decision,
                payload.subwindow_ids,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # Keeping a clip in a cut is a positive signal: approve it in the
        # library when it has no review yet. Discarding never rejects, since a
        # clip can be dropped from one cut and still be good.
        approved = False
        if payload.decision in {"full", "subclips"} and db.get_feedback(conn, window_id) is None:
            db.set_feedback(conn, window_id, 1)
            approved = True
        items = db.rough_cut_items_for_window(conn, rough_cut_id, window_id)
        return {
            "window_id": window_id,
            "decision": payload.decision,
            "approved": approved,
            "items": [_rough_cut_item_payload(item) for item in items],
            "counts": db.rough_cut_counts(conn, rough_cut_id),
        }
    finally:
        conn.close()


@app.patch("/api/roughcuts/{rough_cut_id}/items/{item_id}")
def api_update_rough_cut_item(
    rough_cut_id: int, item_id: int, payload: RoughCutItemPayload
) -> dict:
    values = payload.model_dump(exclude_none=True)
    if "rotation" in values:
        rotation = float(values["rotation"])
        if not math.isfinite(rotation):
            raise HTTPException(status_code=400, detail="rotation must be finite")
        values["rotation"] = int(round(rotation / 90.0) * 90) % 360
    if "zoom" in values:
        zoom = float(values["zoom"])
        if not math.isfinite(zoom) or not 1.0 <= zoom <= 3.0:
            raise HTTPException(status_code=400, detail="zoom must be between 1 and 3")
        values["zoom"] = zoom
    for key in ("crop_left", "crop_top", "crop_right", "crop_bottom"):
        if key in values:
            value = float(values[key])
            if not math.isfinite(value) or not 0.0 <= value <= 0.45:
                raise HTTPException(
                    status_code=400, detail=f"{key} must be between 0 and 0.45"
                )
            values[key] = value
    conn = db.connect()
    try:
        if db.get_rough_cut(conn, rough_cut_id) is None:
            raise _rough_cut_404()
        current = db.get_rough_cut_item(conn, rough_cut_id, item_id)
        if current is None:
            raise HTTPException(status_code=404, detail="rough-cut item not found")
        merged = {**dict(current), **values}
        if float(merged["crop_left"]) + float(merged["crop_right"]) >= 0.9:
            raise HTTPException(status_code=400, detail="horizontal crop is too large")
        if float(merged["crop_top"]) + float(merged["crop_bottom"]) >= 0.9:
            raise HTTPException(status_code=400, detail="vertical crop is too large")
        item = db.update_rough_cut_item(conn, rough_cut_id, item_id, values)
        return _rough_cut_item_payload(item)
    finally:
        conn.close()


@app.get("/api/roughcuts/{rough_cut_id}/export.kdenlive")
def api_export_kdenlive(rough_cut_id: int) -> Response:
    conn = db.connect()
    try:
        project = db.get_rough_cut(conn, rough_cut_id)
        if project is None:
            raise _rough_cut_404()
        items = db.rough_cut_items(conn, rough_cut_id)
    finally:
        conn.close()
    if not items:
        raise HTTPException(status_code=400, detail="rough cut has no selected clips")
    try:
        filename, content = kdenlive.build_project(project, items)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=content,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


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
    row = _window_or_404(window_id)
    return {
        "window_id": window_id,
        "label": payload.label,
        "nsfw": _effective_nsfw(row),
        "nsfw_label": row["nsfw_label"],
    }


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
