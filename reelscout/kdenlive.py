from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

WIDTH = 1920
HEIGHT = 1080
FPS = 30
FRAME_RATE_NUM = 30
FRAME_RATE_DEN = 1


def _timecode(frames: int) -> str:
    frames = max(0, int(frames))
    total_ms = round(frames * 1000 / FPS)
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def _frame(seconds: float) -> int:
    return max(0, int(round(float(seconds) * FPS)))


def _duration_frames(seconds: float) -> int:
    return max(1, _frame(seconds))


def _edge_crop_rect(item) -> tuple[float, float, float, float]:
    left = max(0.0, min(0.45, float(item["crop_left"] or 0.0)))
    top = max(0.0, min(0.45, float(item["crop_top"] or 0.0)))
    right = max(0.0, min(0.45, float(item["crop_right"] or 0.0)))
    bottom = max(0.0, min(0.45, float(item["crop_bottom"] or 0.0)))
    zoom = max(1.0, min(3.0, float(item["zoom"] or 1.0)))
    crop_width = max(0.1, 1.0 - left - right)
    crop_height = max(0.1, 1.0 - top - bottom)
    visible_width = crop_width / zoom
    visible_height = crop_height / zoom
    image_width = WIDTH / visible_width
    image_height = HEIGHT / visible_height
    x = -(left + (crop_width - visible_width) / 2) * image_width
    y = -(top + (crop_height - visible_height) / 2) * image_height
    rotation = int(round(float(item["rotation"] or 0.0) / 90.0) * 90) % 360
    if rotation in (90, 270):
        factor = max(WIDTH / HEIGHT, HEIGHT / WIDTH)
        image_width *= factor
        image_height *= factor
        x = (WIDTH - image_width) / 2
        y = (HEIGHT - image_height) / 2
    return x, y, image_width, image_height


def _has_edits(item) -> bool:
    return bool(
        int(round(float(item["rotation"] or 0.0) / 90.0) * 90) % 360
        or abs(float(item["zoom"] or 1.0) - 1.0) > 1e-6
        or float(item["crop_left"] or 0.0) > 1e-6
        or float(item["crop_top"] or 0.0) > 1e-6
        or float(item["crop_right"] or 0.0) > 1e-6
        or float(item["crop_bottom"] or 0.0) > 1e-6
    )


def _property(parent: ET.Element, name: str, value) -> ET.Element:
    element = ET.SubElement(parent, "property", {"name": name})
    element.text = str(value)
    return element


def _filter(parent: ET.Element, index: int, item) -> None:
    if not _has_edits(item):
        return
    rotation = int(round(float(item["rotation"] or 0.0) / 90.0) * 90) % 360
    x, y, width, height = _edge_crop_rect(item)
    element = ET.SubElement(parent, "filter", {"id": f"filter{index}"})
    _property(element, "mlt_service", "affine")
    _property(element, "kdenlive:filter_id", "affine")
    _property(element, "kdenlive:collapsed", 0)
    _property(element, "transition.rect", f"{x:.2f}/{y:.2f}:{width:.2f}x{height:.2f}:100")
    _property(element, "transition.distort", 0)
    _property(element, "transition.fill", 1)
    _property(element, "transition.halign", "center")
    _property(element, "transition.valign", "middle")
    _property(element, "transition.b_alpha", 1)
    _property(element, "transition.keyed", 1)
    _property(element, "transition.fix_rotate_z", rotation)
    _property(element, "transition.repeat_off", 1)
    _property(element, "transition.mirror_off", 1)
    _property(element, "producer.resource", "0x00000000")
    _property(element, "use_normalised", 0)


def _safe_name(name: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._ -]+", "", name or "").strip()
    return value or "rough-cut"


def build_project(project, items, root: Path | None = None) -> tuple[str, str]:
    entries = list(items)
    if not entries:
        raise ValueError("rough cut has no selected clips")
    project_name = str(project["name"])
    root_path = Path(root or Path(entries[0]["source_path"]).anchor or "/")
    total_frames = sum(_duration_frames(float(item["end_s"]) - float(item["start_s"])) for item in entries)
    total_frames = max(1, total_frames)

    mlt = ET.Element(
        "mlt",
        {
            "LC_NUMERIC": "C",
            "producer": "main_bin",
            "root": str(root_path),
            "version": "7.38.0",
        },
    )
    ET.SubElement(
        mlt,
        "profile",
        {
            "colorspace": "709",
            "description": f"{WIDTH}x{HEIGHT} {FPS:.2f}fps",
            "display_aspect_den": "9",
            "display_aspect_num": "16",
            "frame_rate_den": str(FRAME_RATE_DEN),
            "frame_rate_num": str(FRAME_RATE_NUM),
            "height": str(HEIGHT),
            "progressive": "1",
            "sample_aspect_den": "1",
            "sample_aspect_num": "1",
            "width": str(WIDTH),
        },
    )

    chains = []
    playlist = ET.SubElement(mlt, "playlist", {"id": "playlist0"})
    _property(playlist, "kdenlive:audio_track", 0)
    playhead = 0
    for index, item in enumerate(entries):
        chain_id = f"chain{index}"
        source_duration = max(
            float(item["end_s"]),
            float(
                item["source_duration_s"]
                if "source_duration_s" in item.keys()
                else item["end_s"]
            ),
        )
        chain = ET.SubElement(
            mlt,
            "chain",
            {
                "id": chain_id,
                "in": "00:00:00.000",
                "out": _timecode(max(0, _frame(source_duration) - 1)),
            },
        )
        _property(chain, "length", _frame(source_duration) + 1)
        _property(chain, "eof", "pause")
        _property(chain, "resource", item["source_path"])
        _property(chain, "mlt_service", "avformat-novalidate")
        _property(chain, "seekable", 1)
        _property(chain, "kdenlive:id", 100 + index)
        _property(chain, "kdenlive:clip_type", 0)
        _property(chain, "kdenlive:folderid", -1)
        _property(chain, "kdenlive:clipname", f"{index + 1:02d} · {item['label']}")
        _property(chain, "meta.media.width", item["source_width"])
        _property(chain, "meta.media.height", item["source_height"])
        _property(chain, "meta.media.progressive", 1)
        _property(chain, "meta.attr.title.markup", item["label"])
        _property(
            chain,
            "meta.attr.comment.markup",
            f"ReelScout #{item['window_id']} · {item['relpath']} · "
            f"{float(item['start_s']):.2f}s–{float(item['end_s']):.2f}s",
        )
        _filter(chain, index, item)
        start = _frame(float(item["start_s"]))
        end = max(start + 1, _frame(float(item["end_s"])))
        entry = ET.SubElement(
            playlist,
            "entry",
            {
                "in": _timecode(start),
                "out": _timecode(end - 1),
                "producer": chain_id,
            },
        )
        _property(entry, "kdenlive:id", 100 + index)
        chains.append(chain_id)
        playhead += end - start

    timeline = ET.SubElement(
        mlt,
        "tractor",
        {"id": "tractor0", "in": "00:00:00.000", "out": _timecode(total_frames - 1)},
    )
    _property(timeline, "kdenlive:duration", _timecode(total_frames))
    _property(timeline, "kdenlive:maxduration", total_frames)
    _property(timeline, "kdenlive:clipname", "Sequence 1")
    _property(timeline, "kdenlive:producer_type", 17)
    _property(timeline, "kdenlive:id", 1)
    _property(timeline, "kdenlive:clip_type", 0)
    _property(timeline, "kdenlive:sequenceproperties.activeTrack", 0)
    _property(timeline, "kdenlive:sequenceproperties.audioTarget", 0)
    _property(timeline, "kdenlive:sequenceproperties.disablepreview", 0)
    _property(timeline, "kdenlive:sequenceproperties.hasAudio", 1)
    _property(timeline, "kdenlive:sequenceproperties.hasVideo", 1)
    _property(timeline, "kdenlive:sequenceproperties.position", 1)
    _property(timeline, "kdenlive:sequenceproperties.tracks", 1)
    _property(timeline, "kdenlive:sequenceproperties.tracksCount", 1)
    _property(timeline, "kdenlive:sequenceproperties.videoTarget", 0)
    _property(timeline, "kdenlive:sequenceproperties.zonein", 0)
    _property(timeline, "kdenlive:sequenceproperties.zoneout", 75)
    ET.SubElement(timeline, "track", {"producer": "playlist0"})

    project_tractor = ET.SubElement(
        mlt,
        "tractor",
        {"id": "tractor1", "in": "00:00:00.000", "out": _timecode(total_frames - 1)},
    )
    _property(project_tractor, "kdenlive:projectTractor", 1)
    _property(
        project_tractor,
        "kdenlive:documentnotes",
        f"Generated by ReelScout for rough cut “{project_name}”.\n"
        f"{len(entries)} selected pieces, {total_frames / FPS:.1f}s total.\n"
        "Source files are referenced directly; proxy files are not used.",
    )
    ET.SubElement(project_tractor, "track", {"producer": "tractor0"})

    main_bin = ET.SubElement(mlt, "playlist", {"id": "main_bin"})
    _property(main_bin, "kdenlive:docproperties.version", "1.1")
    _property(
        main_bin,
        "kdenlive:docproperties.uuid",
        "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"reelscout:{int(project['id'])}")) + "}",
    )
    _property(main_bin, "kdenlive:docproperties.kdenliveversion", "26.04.3")
    _property(main_bin, "kdenlive:docproperties.profile", f"{WIDTH}x{HEIGHT} {FPS:.2f}fps")
    for index, chain_id in enumerate(chains):
        entry = ET.SubElement(main_bin, "entry", {"producer": chain_id})
        _property(entry, "kdenlive:id", 100 + index)
    ET.SubElement(main_bin, "entry", {"producer": "tractor0"})

    ET.indent(mlt, space=" ")
    body = ET.tostring(mlt, encoding="unicode", short_empty_elements=True)
    text = "<?xml version='1.0' encoding='utf-8'?>\n" + body + "\n"
    filename = f"{_safe_name(project_name)}.kdenlive"
    return filename, text
