"""A loft the file does not tell how to pair is built the first way that gives the file's body.

The body each is held to is worked out here, apart from the engine: straight walls between the circle
and the outline, both run through by their length from the outline's first corner. That this is how
Fusion pairs them was read on one private loft; what is tested is the choice, whatever the body.
"""

import math
from itertools import pairwise

import pytest

from f3d2solidcraft import choices
from f3d2solidcraft.engine import CommandRefused, Engine
from f3d2solidcraft.fallback import same_body
from f3d2solidcraft.mappers import MAPPERS
from f3d2solidcraft.model import (
    BoundaryUse,
    Design,
    Feature,
    Frame,
    Loft,
    LoftSection,
    RegionPick,
    Sketch,
    SketchEntity,
)
from f3d2solidcraft.replay import replay

UP, ALONG = (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
FINE = 20000


def _line(a, b) -> SketchEntity:
    return SketchEntity("", "line", False, {"start": dict(zip("uv", a)), "end": dict(zip("uv", b))})


def _arc(centre, radius, first, last) -> SketchEntity:
    turned = {"start_angle": math.radians(first), "end_angle": math.radians(last)}
    return SketchEntity("", "arc", False, {"center": dict(zip("uv", centre)), "radius": radius, **turned})


def _rounded(wide, tall, r, x=0.0, y=0.0) -> list[SketchEntity]:
    w, h = wide / 2, tall / 2
    return [
        _line((x - w + r, y - h), (x + w - r, y - h)),
        _arc((x + w - r, y - h + r), r, -90, 0),
        _line((x + w, y - h + r), (x + w, y + h - r)),
        _arc((x + w - r, y + h - r), r, 0, 90),
        _line((x + w - r, y + h), (x - w + r, y + h)),
        _arc((x - w + r, y + h - r), r, 90, 180),
        _line((x - w, y + h - r), (x - w, y - h + r)),
        _arc((x - w + r, y - h + r), r, 180, 270),
    ]


def _slot(length, r) -> list[SketchEntity]:
    a = length / 2
    return [
        _line((-a, -r), (a, -r)),
        _arc((a, 0.0), r, -90, 90),
        _line((a, r), (-a, r)),
        _arc((-a, 0.0), r, 90, 270),
    ]


def _cut_circle(r, half) -> list[SketchEntity]:
    """A disc with a flat on its left: one long arc and one line."""
    end = (r * math.cos(math.radians(180 - half)), r * math.sin(math.radians(180 - half)))
    return [_arc((0.0, 0.0), r, half - 180, 180 - half), _line(end, (end[0], -end[1]))]


def _points(e: SketchEntity, count: int) -> list[tuple[float, float]]:
    g = e.geometry
    if e.kind == "line":
        (a, b), (c, d) = (tuple(g[k].values()) for k in ("start", "end"))
        return [(a + (c - a) * i / count, b + (d - b) * i / count) for i in range(count)]
    (x, y), r, turn = g["center"].values(), g["radius"], g["end_angle"] - g["start_angle"]
    at = [g["start_angle"] + turn * i / count for i in range(count)]
    return [(x + r * math.cos(t), y + r * math.sin(t)) for t in at]


def _size(e: SketchEntity) -> float:
    g = e.geometry
    if e.kind == "line":
        return math.dist(tuple(g["start"].values()), tuple(g["end"].values()))
    return g["radius"] * (g["end_angle"] - g["start_angle"])


def _moments(ring) -> tuple[float, float, float]:
    area = mx = my = 0.0
    for (a, b), (c, d) in pairwise([*ring, ring[0]]):
        k = a * d - c * b
        area, mx, my = area + k / 2, mx + (a + c) * k / 6, my + (b + d) * k / 6
    return area, mx, my


def _measured(radius, outline, height) -> dict:
    """What Fusion would measure of the body: `volume`, `centre` and `box`, as a sidecar gives them."""
    whole = sum(_size(e) for e in outline)
    ring, run = [], []
    done = 0.0
    for e in outline:
        count = max(1, round(FINE * _size(e) / whole))
        ring += _points(e, count)
        run += [(done + _size(e) * i / count) / whole for i in range(count)]
        done += _size(e)
    area, mx, my = _moments(ring)
    start = math.atan2(ring[0][1] - my / area, ring[0][0] - mx / area)
    circle = [
        (radius * math.cos(start + 2 * math.pi * s), radius * math.sin(start + 2 * math.pi * s)) for s in run
    ]
    # Simpson's rule is exact: a level's moments are of the third degree in its height at most.
    volume, centre = 0.0, [0.0, 0.0, 0.0]
    for t, weight in ((0.0, 1 / 6), (0.5, 4 / 6), (1.0, 1 / 6)):
        level = [((1 - t) * a + t * c, (1 - t) * b + t * d) for (a, b), (c, d) in zip(circle, ring)]
        area, mx, my = _moments(level)
        volume += weight * height * area
        for i, m in enumerate((mx, my, area * height * t)):
            centre[i] += weight * height * m
    both = [*ring, (radius, 0.0), (-radius, 0.0), (0.0, radius), (0.0, -radius)]
    low, high = ([f(p[i] for p in both) for i in range(2)] for f in (min, max))
    return {"volume": volume, "centre": [c / volume for c in centre], "box": [[*low, 0.0], [*high, height]]}


def _design(radius, outline, height, measured, *after: Feature) -> Design:
    ring = SketchEntity("c", "circle", False, {"center": {"u": 0.0, "v": 0.0}, "radius": radius})
    sides = tuple(SketchEntity(f"s{i}", e.kind, False, e.geometry) for i, e in enumerate(outline))
    sketches = {
        "r": Sketch("r", Frame((0.0, 0.0, 0.0), UP, ALONG), (ring,), (), ()),
        "o": Sketch("o", Frame((0.0, 0.0, height), UP, ALONG), sides, (), ()),
    }
    sections = (
        LoftSection("sketch", "r", (RegionPick("r", (BoundaryUse("c"),)),)),
        LoftSection("sketch", "o", (RegionPick("o", tuple(BoundaryUse(e.id) for e in sides)),)),
    )
    loft = Loft(sections, "none", 0, "new_body", False, True, False, False)
    features = [
        Feature(0, "Round", "Sketch", "sketch", False, (), sketch="r"),
        Feature(1, "Outline", "Sketch", "sketch", False, (), sketch="o"),
        Feature(2, "Loft1", "Loft", "loft", False, ("b",), loft=loft),
        *after,
    ]
    return Design("", [], sketches, features, [], measured_by_fusion=measured)


def _built(tools, tmp_path, design):
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        result, ctx = replay(design, eng)
        return result, ctx, eng.measure()["bodies"], eng.timeline_errors()


SHAPES = {
    "a slot": (4.0, _slot(20.0, 5.0), 15.0),
    "a long slot": (4.0, _slot(60.0, 5.0), 15.0),
    "a rounded box": (10.0, _rounded(40.0, 16.0, 5.0), 12.0),
    "a disc with a flat": (6.0, _cut_circle(14.0, 50.0), 20.0),
    "a rounded box to one side": (8.0, _rounded(30.0, 30.0, 12.0, x=9.0, y=4.0), 25.0),
}


@pytest.mark.parametrize("shape", SHAPES)
def test_a_loft_is_built_the_first_way_that_gives_the_file_s_body(tools, tmp_path, shape):
    truth = _measured(*SHAPES[shape])
    wanted = {"volume_mm3": truth["volume"], "center_of_mass": truth["centre"]}
    wanted["bbox"] = dict(zip(("min", "max"), truth["box"]))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        result, ctx = replay(_design(*SHAPES[shape], [truth]), eng)

        def fits() -> bool:
            (body,) = eng.measure()["bodies"]
            return same_body(wanted, body, faces=False)

        row, (choice,), kept = result.features[2], ctx.choices, ctx.choices[0].at
        assert row.status == "inferred" and "the first of" in row.warnings[-1]
        assert fits() and eng.timeline_errors() == {}
        # Every way before it was rightly passed over.
        assert not any(choices.take(ctx, choice, at) and fits() for at in range(kept))
    # The corners alone are not enough for this one: how near an arc must be held is the shape's to say.
    assert kept > 1 or shape != "a long slot"


def test_a_loft_no_way_of_which_gives_the_file_s_body_is_refused_and_says_so(tools, tmp_path):
    truth = _measured(*SHAPES["a slot"])
    truth["volume"] *= 1.05
    result, *_ = _built(tools, tmp_path, _design(*SHAPES["a slot"], [truth]))
    row = result.features[2]
    assert row.status == "fallback"
    assert "none of the" in row.detail and "gives the body the file measures" in row.detail
    assert "b" in result.fallback_bodies


def test_a_loft_nothing_measures_stands_and_is_said_not_to_be_measured(tools, tmp_path):
    result, ctx, *_ = _built(tools, tmp_path, _design(*SHAPES["a slot"], []))
    assert result.features[2].status == "inferred"
    assert result.features[2].warnings[-1].endswith("never measured")
    assert ctx.choices[0].at == 0


@pytest.mark.parametrize(("takes", "status"), [(3, "exact"), (None, "fallback")])
def test_a_later_feature_that_refuses_a_loft_is_given_the_next_way(
    tools, tmp_path, monkeypatch, takes, status
):
    """As a join the kernel cannot make with some walls. With none it takes, the first way is back."""
    seen = []

    def picky(feature, ctx):
        seen.append(ctx.choices[0].at)
        if ctx.choices[0].at != takes:
            raise CommandRefused("solid.combine", "these walls do not join")
        return []

    monkeypatch.setitem(MAPPERS, "Picky", picky)
    after = Feature(3, "Join1", "Picky", "picky", False, ("b",))
    result, ctx, (body,), _ = _built(tools, tmp_path, _design(*SHAPES["a slot"], [], after))
    assert result.features[3].status == status
    assert seen == (list(range(4)) if takes else list(range(len(ctx.choices[0].ways))))
    assert ctx.choices[0].at == (takes or 0)
    _, _, (first,), _ = _built(tools, tmp_path, _design(*SHAPES["a slot"], []))
    # Back to the first way is back to its walls too.
    assert (body["volume_mm3"] == pytest.approx(first["volume_mm3"], rel=1e-12)) is (takes is None)


def test_ways_that_do_not_give_the_same_parameters_are_a_mistake_of_ours():
    with pytest.raises(ValueError, match="same parameters"):
        choices.offer(None, None, "solid.loft", [("one", {"a": 1}), ("two", {"a": 1, "b": 2})])
