"""A trimmed region that other curves of the sketch split: the engine regions it is made of."""

import math
from types import SimpleNamespace

import pytest

from f3d2solidcraft.mappers import Context, Unsupported, extrude
from f3d2solidcraft.mappers.extrude import _split_trimmed
from f3d2solidcraft.model import Design, Sketch, SketchEntity

SQUARE = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]


def _line(name, a, b):
    return SketchEntity(name, "line", False, {"start": {"u": a[0], "v": a[1]}, "end": {"u": b[0], "v": b[1]}})


def _circle(name, r):
    return SketchEntity(name, "circle", False, {"center": {"u": 5.0, "v": 5.0}, "radius": r})


def _ctx():
    lines = [_line(f"e{i}", SQUARE[i], SQUARE[(i + 1) % 4]) for i in range(4)]
    # The file's region is the square less the hole of r 1; a circle of r 3 between them splits it.
    entities = (*lines, _circle("hole", 1.0), _circle("splitter", 3.0), _line("outside", (12, 0), (12, 10)))
    sketch = Sketch("s1", None, entities, (), ())
    design = Design(source="", parameters=[], sketches={"s1": sketch}, features=[], bodies=[])
    ids = {f"e{i}": (f"l{i}",) for i in range(4)} | {"hole": ("c1",), "splitter": ("c3",), "outside": ("l9",)}
    return Context(None, design, {}, {"s1": "Sketch1"}, ids, {}, {}), sketch


def _hole_polygon(r):
    return [
        (5 + r * math.cos(2 * math.pi * i / 96), 5 + r * math.sin(2 * math.pi * i / 96)) for i in range(96)
    ]


def _profiles():
    ring, disc = 100 - math.pi * 9, math.pi * 9 - math.pi
    return [
        {"curves": ["l0", "l1", "l2", "l3"], "holes": [["c3"]], "area_mm2": ring},
        {"curves": ["c3"], "holes": [["c1"]], "area_mm2": disc},
        {"curves": ["c1"], "holes": [], "area_mm2": math.pi},
        # bounded by the square's own curves and one outside it: not part of the region
        {"curves": ["l1", "l9"], "holes": [], "area_mm2": 20.0},
    ]


def test_the_regions_an_inside_curve_splits_the_trimmed_region_into_are_its_pieces():
    ctx, sketch = _ctx()
    own = frozenset({"l0", "l1", "l2", "l3", "c1"})
    described = 100 - math.pi
    assert _split_trimmed(
        ctx, sketch, SQUARE, [_hole_polygon(1.0)], own, {frozenset({"c1"})}, _profiles(), described
    ) == [0, 1]


def test_pieces_whose_areas_do_not_add_up_to_the_region_are_not_taken():
    ctx, sketch = _ctx()
    own = frozenset({"l0", "l1", "l2", "l3", "c1"})
    assert (
        _split_trimmed(ctx, sketch, SQUARE, [_hole_polygon(1.0)], own, {frozenset({"c1"})}, _profiles(), 90.0)
        is None
    )


def test_no_curve_inside_the_region_splits_nothing():
    ctx, sketch = _ctx()
    own = frozenset({"l0", "l1", "l2", "l3", "c1", "c3"})
    assert (
        _split_trimmed(
            ctx, sketch, SQUARE, [_hole_polygon(1.0)], own, {frozenset({"c1"})}, _profiles(), 100 - math.pi
        )
        is None
    )


def test_a_hole_of_the_file_no_piece_has_splits_nothing():
    ctx, sketch = _ctx()
    own = frozenset({"l0", "l1", "l2", "l3", "c1"})
    holes = {frozenset({"l0"})}
    assert (
        _split_trimmed(ctx, sketch, SQUARE, [_hole_polygon(1.0)], own, holes, _profiles(), 100 - math.pi)
        is None
    )


def test_the_region_cap_for_inference_is_a_setting_of_the_run(monkeypatch):
    ctx, _ = _ctx()
    ctx.max_regions = 2
    ctx.oracle = SimpleNamespace(bodies=[])
    monkeypatch.setattr(extrude, "declared_reference", lambda *_: None)
    monkeypatch.setattr(extrude, "_engine_regions", lambda *_: [{}] * 3)
    feature = SimpleNamespace(extrude=SimpleNamespace(reversed=False))
    with pytest.raises(Unsupported, match=r"3 regions in one sketch \(limit 2"):
        extrude._infer_regions(ctx, feature, "Sketch1", {}, "new", [])
