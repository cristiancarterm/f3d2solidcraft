"""A picked region with holes: matched to the engine region whose outer curves and holes are its own."""

import math

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.extrude import _trimmed_picks
from f3d2solidcraft.model import Design, Sketch, SketchEntity, TrimmedSegment

CORNERS = [(0, 0), (10, 0), (10, 10), (0, 10)]


def _sketch() -> Sketch:
    lines = [
        SketchEntity(
            f"l{i}",
            "line",
            False,
            {
                "kind": "line",
                "start": dict(zip("uv", CORNERS[i])),
                "end": dict(zip("uv", CORNERS[(i + 1) % 4])),
            },
        )
        for i in range(4)
    ]
    circle = SketchEntity("c", "circle", False, {"kind": "circle", "center": {"u": 5, "v": 5}, "radius": 2.0})
    return Sketch(id="s", frame=None, entities=(*lines, circle), profiles=(), constraints=())


def _ctx() -> Context:
    design = Design(source="", parameters=[], sketches={}, features=[], bodies=[])
    curve_ids = {f"l{i}": (f"L{i}",) for i in range(4)} | {"c": ("C",)}
    return Context(None, design, {}, {}, curve_ids, {}, {})


SQUARE = tuple(TrimmedSegment(f"l{i}", 0.0, 1.0, False) for i in range(4))
HOLE = (TrimmedSegment("c", 0.0, 2 * math.pi, False),)
DISC = math.pi * 4.0
# What the engine reports: the square with the disc as a hole, the disc, and a square without it.
PROFILES = [
    {"curves": ["L3", "L2", "L1", "L0"], "holes": [], "area_mm2": 100.0},
    {"curves": ["L0", "L1", "L2", "L3"], "holes": [["C"]], "area_mm2": 100.0 - DISC},
    {"curves": ["C"], "holes": [], "area_mm2": DISC},
]


def test_the_region_with_its_hole_is_the_one_whose_holes_match():
    picks, warnings = _trimmed_picks(_ctx(), _sketch(), (SQUARE,), PROFILES, [], holes=((HOLE,),))
    assert picks == [1]
    assert "1 hole(s)" in warnings[0]


def test_without_holes_the_region_without_them_is_picked():
    picks, _ = _trimmed_picks(_ctx(), _sketch(), (SQUARE,), PROFILES, [], holes=((),))
    assert picks == [0]


def test_a_hole_no_region_has_is_refused():
    other = (TrimmedSegment("l0", 0.0, 1.0, False),)
    with pytest.raises(Unsupported, match="match 0 of SolidCraft's 3 regions"):
        _trimmed_picks(_ctx(), _sketch(), (SQUARE,), PROFILES, [], holes=((other,),))


def test_an_area_the_holes_do_not_account_for_is_refused():
    shrunk = [dict(p) for p in PROFILES]
    shrunk[1]["area_mm2"] = 50.0
    with pytest.raises(Unsupported, match="describes"):
        _trimmed_picks(_ctx(), _sketch(), (SQUARE,), shrunk, [], holes=((HOLE,),))


def test_regions_with_the_same_curves_are_told_apart_by_where_their_centre_lies():
    # A line across a circle makes two regions bounded by the same two curves; the file's boundary
    # is the half below the line, and only its centre tells which engine region that is.
    circle = SketchEntity("c", "circle", False, {"kind": "circle", "center": {"u": 0, "v": 0}, "radius": 2.0})
    chord = SketchEntity(
        "l", "line", False, {"kind": "line", "start": {"u": 2, "v": 0}, "end": {"u": -2, "v": 0}}
    )
    sketch = Sketch(id="s", frame=None, entities=(circle, chord), profiles=(), constraints=())
    lower = (TrimmedSegment("c", math.pi, 2 * math.pi, False), TrimmedSegment("l", 0.0, 1.0, False))
    half = math.pi * 2.0
    profiles = [
        {"curves": ["C", "L"], "holes": [], "area_mm2": half, "centroid_sketch": [0.0, 0.8488]},
        {"curves": ["C", "L"], "holes": [], "area_mm2": half, "centroid_sketch": [0.0, -0.8488]},
    ]
    design = Design(source="", parameters=[], sketches={}, features=[], bodies=[])
    ctx = Context(None, design, {}, {}, {"c": ("C",), "l": ("L",)}, {}, {})
    picks, _ = _trimmed_picks(ctx, sketch, (lower,), profiles, [])
    assert picks == [1]
