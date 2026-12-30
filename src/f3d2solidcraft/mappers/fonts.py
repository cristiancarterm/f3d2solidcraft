"""A font SolidCraft cannot read by name, drawn from a file of the same font it can read."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from f3d2solidcraft.engine import CommandRefused
from f3d2solidcraft.model import Design

Box = tuple[list[float], list[float]]

# How far a side of a text's outline may be from Fusion's and be the same font, in mm: what the
# verification allows a finished body's surface (`verify.SHAPE_TOLERANCE`).
OUTLINE_TOLERANCE = 0.01
# Where applications keep fonts they do not install: a font macOS has only as a suitcase, which
# SolidCraft does not read, is often there as a file. `F3D2SC_FONTS` names other folders, first.
_FOLDERS = ("/Applications/*.app/Contents/Resources/DFonts", "/Applications/*.app/Contents/Resources/Fonts")
_SUFFIXES = {".ttf", ".otf"}


def scaled(box: Box, side: tuple[float, float]) -> tuple[float, float]:
    """The one scale that brings an outline to Fusion's size, and how far its sides are then from it."""
    wide, tall = (box[1][i] - box[0][i] for i in range(2))
    scale = sum(side) / (wide + tall)
    return scale, max(abs(wide * scale - side[0]), abs(tall * scale - side[1]))


def readable(family: str) -> list[Path]:
    """The font files named as this family, and as it alone: `Stencil Std` is not `Stencil`."""
    named = [Path(f).expanduser() for f in os.environ.get("F3D2SC_FONTS", "").split(os.pathsep) if f]
    folders = [*named, *(f for pattern in _FOLDERS for f in sorted(Path("/").glob(pattern[1:])))]
    wanted = _plain(family)
    return [
        file
        for folder in folders
        if folder.is_dir()
        for file in sorted(folder.iterdir())
        if file.suffix.lower() in _SUFFIXES and _plain(file.stem) == wanted
    ]


def folders_for(design: Design) -> list[Path]:
    """The folders the engine must be allowed to read for this design's texts, and no other."""
    texts = (e.geometry for s in design.sketches.values() for e in s.entities if e.kind == "text")
    families = {g["font"] for g in texts if g.get("font")}
    return sorted({file.parent for family in families for file in readable(family)})


def _plain(name: str) -> str:
    return "".join(c for c in name.casefold() if c.isalnum())


def drawn(
    family: str, measure: Callable[[str], Box], side: tuple[float, float]
) -> tuple[str, Box, list[str]]:
    """The font to draw a text in, its outline by `measure`, and what to say of it.

    The family itself wherever SolidCraft has it. Else a file of that name whose outline is Fusion's:
    a name proves nothing, two fonts can share one. With none, SolidCraft's own refusal stands.
    """
    try:
        return family, measure(family), []
    except CommandRefused:
        for file in readable(family):
            try:
                box = measure(str(file))
            except CommandRefused:
                continue
            if scaled(box, side)[1] <= OUTLINE_TOLERANCE:
                said = f"font {family} is not one SolidCraft reads here: drawn from {file}, same outline as Fusion's"
                return str(file), box, [said]
        raise
