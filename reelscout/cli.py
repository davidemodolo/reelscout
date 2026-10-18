import argparse
import subprocess
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from tqdm import tqdm

from reelscout import (
    config,
    db,
    extract,
    media,
    novelty,
    plot,
    probe,
    score,
    signals,
    windows as window_builder,
)


def _fit(values: np.ndarray, seconds: int, pad: float = 0.0) -> np.ndarray:
    values = np.asarray(values)
    if len(values) >= seconds:
        return values[:seconds]
    return np.pad(values, (0, seconds - len(values)), constant_values=pad)


def cmd_index(args: argparse.Namespace) -> None:
    conn = db.connect()
    files = list(probe.iter_videos(config.FOOTAGE_DIR))
    for path in tqdm(files, unit="file"):
        db.upsert_source(conn, probe.probe(path, config.FOOTAGE_DIR))
    conn.commit()
    rows = db.sources(conn)
    hours = sum(row.duration_s for row in rows) / 3600
    print(f"indexed {len(rows)} files, {hours:.1f} hours")


def _process_source(source, use_novelty: bool, force: bool, with_plot: bool) -> str:
    import torch

    torch.set_num_threads(4)
    conn = db.connect()
    try:
        current = conn.execute(
            "SELECT processed_at FROM sources WHERE id = ?", (source.id,)
        ).fetchone()
        if current and current["processed_at"] and not force:
            return f"[{source.id}] {source.relpath} already processed, skipped"
        started = time.time()
        seconds = max(1, int(np.ceil(source.duration_s)))
        audio_path = config.AUDIO_DIR / f"{source.id}.wav"
        device = novelty.device()
        if source.acodec and (not audio_path.exists() or force):
            extract.extract_audio(Path(source.path), audio_path)
        data = {}
        for key, values in signals.video_signals(source, device).items():
            pad = float(values[-1]) if len(values) else 0.0
            data[key] = _fit(values, seconds, pad=pad)
        data["rms_db"] = np.full(seconds, -140.0, dtype=np.float32)
        data["flux"] = np.zeros(seconds, dtype=np.float32)
        data["speech"] = np.zeros(seconds, dtype=np.float32)
        if source.acodec and audio_path.exists():
            for key, values in signals.process_audio(audio_path, device).items():
                pad = -140.0 if key == "rms_db" else 0.0
                data[key] = _fit(values, seconds, pad=pad)
        if use_novelty:
            embeddings, times = novelty.embed_source(source)
            np.save(config.EMBED_DIR / f"{source.id}.npy", embeddings.astype(np.float16))
            values = novelty.rolling_novelty(embeddings, times, config.NOVELTY_WINDOW_SEC)
            data["novelty"] = _fit(values, seconds, pad=0.0)
        data["t"] = np.arange(seconds, dtype=np.float32)
        table = pa.table({key: pa.array(values) for key, values in data.items()})
        pq.write_table(table, config.PARQUET_DIR / f"{source.id}.parquet")
        db.mark_processed(conn, source.id, time.strftime("%Y-%m-%d %H:%M:%S"))
        elapsed = time.time() - started
        message = (
            f"[{source.id}] {source.relpath} "
            f"({source.duration_s / 60:.1f} min, {elapsed:.0f}s)"
        )
        if with_plot:
            out_path = config.PLOTS_DIR / f"{source.id}.png"
            plot.plot_source(config.PARQUET_DIR / f"{source.id}.parquet", out_path, source.relpath)
        return message
    finally:
        conn.close()


def cmd_process(args: argparse.Namespace) -> None:
    conn = db.connect()
    rows = db.sources(
        conn, pattern=args.pattern, limit=args.limit, unprocessed_only=not args.force
    )
    conn.close()
    if not rows:
        print("nothing to process")
        return
    if args.workers > 1:
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor, as_completed

        context = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=args.workers, mp_context=context) as pool:
            futures = {
                pool.submit(_process_source, source, args.novelty, args.force, args.plot): source
                for source in rows
            }
            for future in as_completed(futures):
                source = futures[future]
                try:
                    print(future.result(), flush=True)
                except Exception as exc:  # noqa: BLE001
                    print(f"[{source.id}] {source.relpath} FAILED: {exc!r}", flush=True)
    else:
        for source in rows:
            print(_process_source(source, args.novelty, args.force, args.plot), flush=True)


def cmd_plot(args: argparse.Namespace) -> None:
    conn = db.connect()
    for source in db.sources(conn, pattern=args.pattern, limit=args.limit):
        parquet_path = config.PARQUET_DIR / f"{source.id}.parquet"
        if not parquet_path.exists():
            continue
        out_path = config.PLOTS_DIR / f"{source.id}.png"
        plot.plot_source(parquet_path, out_path, source.relpath)
        print(out_path, flush=True)


def _clean_media(conn) -> tuple[int, int, int, int]:
    keys = {
        media.media_key(row["source_id"], row["start_s"], row["end_s"])
        for row in conn.execute("SELECT source_id, start_s, end_s FROM windows")
    }
    keys.update(
        media.media_key(row["source_id"], row["start_s"], row["end_s"])
        for row in conn.execute(
            """
            SELECT w.source_id, sw.start_s, sw.end_s
            FROM subwindows sw JOIN windows w ON w.id = sw.window_id
            """
        )
    )
    removed = 0
    for directory, suffix in ((config.THUMB_DIR, ".jpg"), (config.CLIP_DIR, ".mp4")):
        if not directory.exists():
            continue
        for path in directory.glob(f"*{suffix}"):
            if path.stem not in keys:
                path.unlink(missing_ok=True)
                removed += 1
    orphan_subwindows = conn.execute(
        "DELETE FROM subwindows WHERE window_id NOT IN (SELECT id FROM windows)"
    ).rowcount
    orphan_feedback = conn.execute(
        "DELETE FROM feedback WHERE window_id NOT IN (SELECT id FROM windows)"
    ).rowcount
    orphan_nsfw = conn.execute(
        "DELETE FROM nsfw WHERE window_id NOT IN (SELECT id FROM windows)"
    ).rowcount
    conn.commit()
    return removed, orphan_subwindows, orphan_feedback, orphan_nsfw


def cmd_windows(args: argparse.Namespace) -> None:
    conn = db.connect()
    try:
        built = 0
        skipped = 0
        for source in db.sources(conn, pattern=args.pattern, limit=args.limit):
            parquet_path = config.PARQUET_DIR / f"{source.id}.parquet"
            embed_path = config.EMBED_DIR / f"{source.id}.npy"
            if not parquet_path.exists() or not embed_path.exists():
                skipped += 1
                continue
            table = pq.read_table(parquet_path)
            if "novelty" not in table.column_names:
                skipped += 1
                continue
            embeddings = np.load(embed_path).astype(np.float32)
            cats, probs, rows = score.score_frames(embeddings)
            source_windows = window_builder.build_windows(source, table, embeddings, cats, probs, rows)
            window_builder.replace_windows(conn, source.id, source_windows)
            built += len(source_windows)
            print(f"[{source.id}] {source.relpath}: {len(source_windows)} windows", flush=True)
        kept, suppressed = window_builder.global_nms(conn, args.nms_threshold)
        removed, orphan_subwindows, orphan_feedback, orphan_nsfw = _clean_media(conn)
    finally:
        conn.close()
    print(
        f"{built} windows built, {skipped} sources skipped, global NMS kept {kept} "
        f"(suppressed {suppressed}); removed {removed} stale media files, "
        f"{orphan_subwindows} orphan subwindows, {orphan_feedback} orphan feedback, "
        f"{orphan_nsfw} orphan NSFW labels"
    )


def cmd_subwindows(args: argparse.Namespace) -> None:
    from reelscout import subwindows

    conn = db.connect()
    try:
        built = 0
        windows_built = 0
        skipped = 0
        for source in db.sources(conn, pattern=args.pattern, limit=args.limit):
            parquet_path = config.PARQUET_DIR / f"{source.id}.parquet"
            embed_path = config.EMBED_DIR / f"{source.id}.npy"
            if not parquet_path.exists() or not embed_path.exists():
                skipped += 1
                continue
            table = pq.read_table(parquet_path)
            embeddings = np.load(embed_path).astype(np.float32)
            rows = conn.execute(
                """
                SELECT id, start_s, end_s, embedding
                FROM windows
                WHERE source_id = ? AND suppressed = 0
                ORDER BY id
                """,
                (source.id,),
            ).fetchall()
            if not rows:
                continue
            source_cuts = 0
            for row in rows:
                pieces = subwindows.build_subwindows(row, table, embeddings)
                db.replace_subwindows(conn, int(row["id"]), pieces)
                source_cuts += len(pieces)
                windows_built += bool(pieces)
            built += source_cuts
            print(
                f"[{source.id}] {source.relpath}: {source_cuts} cuts "
                f"for {len(rows)} windows",
                flush=True,
            )
        removed, orphan_subwindows, _orphan_feedback, _orphan_nsfw = _clean_media(conn)
    finally:
        conn.close()
    print(
        f"{built} subwindows for {windows_built} parent windows, {skipped} sources skipped; "
        f"removed {removed} stale media files, {orphan_subwindows} orphan subwindows"
    )


def cmd_thumbs(args: argparse.Namespace) -> None:
    from concurrent.futures import ThreadPoolExecutor

    conn = db.connect()
    rows = db.window_rows(conn, suppressed=False)
    conn.close()
    config.THUMB_DIR.mkdir(parents=True, exist_ok=True)

    def generate(row) -> int:
        path = media.thumb_path(media.key_for_row(row))
        if path.exists():
            return 0
        midpoint = row["start_s"] + (row["end_s"] - row["start_s"]) / 2
        try:
            subprocess.run(
                [
                    "ffmpeg", "-nostdin", "-v", "error", "-y",
                    "-ss", str(midpoint), "-i", row["source_path"],
                    "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(path),
                ],
                check=True,
            )
            return 1
        except subprocess.CalledProcessError:
            return -1

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(generate, rows))
    print(
        f"thumbnails: {results.count(1)} generated, {results.count(0)} already present, "
        f"{results.count(-1)} failed"
    )


def cmd_nsfw(args: argparse.Namespace) -> None:
    from reelscout import nsfw

    conn = db.connect()
    try:
        rows = conn.execute(
            """
            SELECT w.id, w.start_s, w.end_s, s.path AS source_path, s.relpath
            FROM windows w JOIN sources s ON s.id = w.source_id
            WHERE w.suppressed = 0 ORDER BY w.id
            """
        ).fetchall()
    finally:
        conn.close()
    if args.pattern:
        needle = args.pattern.lower()
        rows = [row for row in rows if needle in row["relpath"].lower()]
    if args.offset:
        rows = rows[args.offset :]
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        print("nothing to score")
        return
    conn = db.connect()
    scored = 0
    flagged = 0
    failed = 0
    try:
        for batch in nsfw.score_rows(rows, batch_windows=args.batch_windows, frames=args.frames):
            conn.executemany(
                "UPDATE windows SET nsfw_score = ?, nsfw_reason = ? WHERE id = ?",
                [(score, reason, window_id) for window_id, score, reason in batch],
            )
            conn.commit()
            scored += len(batch)
            flagged += sum(1 for _wid, score, _reason in batch if score >= args.threshold)
            failed += sum(
                1 for _wid, _score, reason in batch if reason == "frame extraction failed"
            )
            print(
                f"scored {scored}/{len(rows)} · flagged {flagged} · extraction failures {failed}",
                flush=True,
            )
    finally:
        conn.close()
    print(
        f"done: {scored} windows, {flagged} flagged at {args.threshold}, "
        f"{failed} extraction failures"
    )


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("reelscout.web.app:app", host=args.host, port=args.port)


def main() -> None:
    parser = argparse.ArgumentParser(prog="reelscout")
    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index")
    p_index.set_defaults(func=cmd_index)

    p_process = sub.add_parser("process")
    p_process.add_argument("--pattern")
    p_process.add_argument("--limit", type=int)
    p_process.add_argument("--force", action="store_true")
    p_process.add_argument("--novelty", action="store_true")
    p_process.add_argument("--plot", action="store_true")
    p_process.add_argument("--workers", type=int, default=1)
    p_process.set_defaults(func=cmd_process)

    p_plot = sub.add_parser("plot")
    p_plot.add_argument("--pattern")
    p_plot.add_argument("--limit", type=int)
    p_plot.set_defaults(func=cmd_plot)

    p_windows = sub.add_parser("windows")
    p_windows.add_argument("--pattern")
    p_windows.add_argument("--limit", type=int)
    p_windows.add_argument("--nms-threshold", type=float, default=0.95)
    p_windows.set_defaults(func=cmd_windows)

    p_subwindows = sub.add_parser("subwindows")
    p_subwindows.add_argument("--pattern")
    p_subwindows.add_argument("--limit", type=int)
    p_subwindows.set_defaults(func=cmd_subwindows)

    p_thumbs = sub.add_parser("thumbs")
    p_thumbs.add_argument("--workers", type=int, default=8)
    p_thumbs.set_defaults(func=cmd_thumbs)

    p_nsfw = sub.add_parser("nsfw")
    p_nsfw.add_argument("--pattern")
    p_nsfw.add_argument("--offset", type=int, default=0)
    p_nsfw.add_argument("--limit", type=int)
    p_nsfw.add_argument("--batch-windows", type=int, default=12)
    p_nsfw.add_argument("--frames", type=int, default=5)
    p_nsfw.add_argument("--threshold", type=float, default=config.NSFW_THRESHOLD)
    p_nsfw.set_defaults(func=cmd_nsfw)

    p_serve = sub.add_parser("serve")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.set_defaults(func=cmd_serve)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
