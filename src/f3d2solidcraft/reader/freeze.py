"""The B-rep a base feature holds, written as STEP and measured from the file's own state.

cadmpeg gives the state of the design right after each feature, so a base feature's bodies are read
there, before anything later changes them. `cadir11` keeps each lump of them as a CADIR document of
its own; here cadmpeg writes that document as STEP, for SolidCraft to insert, and measures it, so the
import can be checked against the file rather than against itself.
"""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path

from f3d2solidcraft.model import Feature, FrozenPiece
from f3d2solidcraft.tools import ToolFailed, run_tool


def _value(quantity: object) -> float | None:
    """A quantity cadmpeg measured, or None where it says it could not."""
    q = quantity if isinstance(quantity, dict) else {}
    value = q.get("value")
    if q.get("status") != "measured" or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _readings(report: dict) -> dict:
    """What `cadmpeg measure --json` says of the one body of a lump's document, as `FrozenPiece` holds it."""
    (body,) = report["measure"]["bodies"]
    box = body.get("bbox") or {}
    corners = None
    if box.get("status") == "measured":
        corners = tuple(tuple(float(box[end][axis]) for axis in "xyz") for end in ("min", "max"))
    return {
        "unread_faces": int((body.get("surface_kinds") or {}).get("unknown", 0)),
        "area": _value(body.get("area")),
        "volume": _value(body.get("volume")),
        "box": corners,
    }


def _freeze(piece: FrozenPiece, cadmpeg: Path, stem: Path) -> FrozenPiece:
    source = stem.with_suffix(".cadir.json")
    step, report = stem.with_suffix(".step"), stem.with_suffix(".measure.json")
    source.write_text(json.dumps(piece.document), encoding="utf-8")
    try:
        run_tool([str(cadmpeg), "convert", str(source), "-o", str(step), "--force"], 600)
        run_tool([str(cadmpeg), "measure", str(source), "--report", str(report), "--force"], 600)
        readings = _readings(json.loads(report.read_text(encoding="utf-8")))
    except (ToolFailed, ValueError, KeyError, TypeError) as exc:
        return dataclasses.replace(piece, document={}, refused=str(exc))
    finally:
        source.unlink(missing_ok=True)
        report.unlink(missing_ok=True)
    return dataclasses.replace(piece, document={}, step=step, **readings)


def freeze_base_features(features: list[Feature], cadmpeg: Path, workdir: Path) -> list[Feature]:
    """The features with each lump a base feature holds written as STEP in `workdir` and measured."""
    return [
        dataclasses.replace(
            f,
            frozen=tuple(
                _freeze(piece, cadmpeg, workdir / f"base-{f.ordinal}-{number}")
                for number, piece in enumerate(f.frozen, start=1)
            ),
        )
        if f.frozen and not f.suppressed
        else f
        for f in features
    ]
