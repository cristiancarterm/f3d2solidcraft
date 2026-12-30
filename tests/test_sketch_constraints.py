"""Constraints and dimensions that make a sketch answer to a parameter as Fusion's does.

Each case is a small sketch drawn from synthetic records; what is checked is where its curves are once
the parameter has changed, not only that the engine took the command.
"""

import math

import pytest

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.params import add_parameters
from f3d2solidcraft.mappers.sketch import build_sketch
from f3d2solidcraft.model import (
    Design,
    Frame,
    Parameter,
    Sketch,
    SketchConstraint,
    SketchDimension,
    SketchEntity,
)

FRAME = Frame(origin=(0.0, 0.0, 0.0), normal=(0.0, 0.0, 1.0), u_axis=(1.0, 0.0, 0.0))


def _uv(at):
    return {"u": float(at[0]), "v": float(at[1])}


def _line(name, start, end, construction=False):
    return SketchEntity(name, "line", construction, {"start": _uv(start), "end": _uv(end)})


def _circle(name, center, radius):
    return SketchEntity(name, "circle", False, {"center": _uv(center), "radius": float(radius)})


def _point(name, at):
    return SketchEntity(name, "point", False, {"position": _uv(at)})


def _entity(name):
    return {"kind": "entity", "entity": name}


ORIGIN = {"kind": "frame", "frame": "origin"}


def _held(kind, **definition):
    return SketchConstraint(kind, {"kind": kind, **definition})


def _coincident(a, b):
    return _held("coincident", entities=[a, b])


def _distance(parameter, a, b, driven=False):
    return SketchDimension("distance", parameter, {"entities": [a, b]}, driven=driven)


def _changed(tools, entities, constraints, dimensions, values, change):
    """The sketch's curves by the file's names, its freedom and the warnings, once `change` is made."""
    parameters = [Parameter(n, f"{v} mm", "", "mm", v) for n, v in values.items()]
    sketch = Sketch(
        id="s",
        frame=FRAME,
        entities=tuple(entities),
        profiles=(),
        constraints=tuple(constraints),
        typed_dimensions=tuple(dimensions),
    )
    design = Design(source="", parameters=parameters, sketches={"s": sketch}, features=[], bodies=[])
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        ctx = Context(eng, design, {}, {}, {}, {}, {})
        add_parameters(ctx)
        warnings = build_sketch(sketch, "probe", ctx)
        for name, value in change.items():
            eng.execute("parameters.change", {"name": ctx.param_names[name], "expression": f"{value} mm"})
        told = eng.query("sketch.inspect", {"sketch": "probe"})
        dof = eng.query("sketch.solve", {"sketch": "probe"})["dof"]
    curves = {c["id"]: c for c in told["curves"]}
    drawn = {e: curves[ids[0]] for e, ids in ctx.curve_ids.items()}
    return drawn, dof, warnings


def test_an_outline_follows_the_construction_corners_that_lie_on_it(tools):
    """A line whose ends a fillet cut away: the dimension is between the corners, off the line's ends."""
    entities = [
        _line("side", (10, -3), (10, 3)),
        _line("axis", (0, -8), (0, 8), construction=True),
        _line("diagonal", (0, 5), (10, 5), construction=True),
        _point("corner", (10, 5)),
        _point("middle", (0, 5)),
    ]
    constraints = [
        _held("vertical", entity="side"),
        _held("vertical", entity="axis"),
        _held("horizontal", entity="diagonal"),
        _coincident("side", "corner"),
        _coincident("middle", "axis"),
        _held("coincident_loci", loci=[ORIGIN, _entity("axis")]),
    ]
    drawn, _, warnings = _changed(
        tools, entities, constraints, [_distance("d1", "middle", "corner")], {"d1": 10.0}, {"d1": 12.0}
    )
    assert drawn["axis"]["start_at"][0] == pytest.approx(0)
    assert drawn["side"]["start_at"][0] == pytest.approx(12)
    assert not [w for w in warnings if "constraint" in w]


def test_a_point_of_its_own_is_drawn_when_something_is_held_to_it(tools):
    """The middle of a line is a point no curve brings; the line stays centred on it."""
    entities = [_line("l", (-5, 2), (5, 2)), _point("m", (0, 2)), _point("a", (-5, 2)), _point("b", (5, 2))]
    constraints = [
        _held("horizontal", entity="l"),
        _held("midpoint", point="m", entity="l"),
        _held("fixed", entity="m"),
    ]
    drawn, dof, warnings = _changed(
        tools, entities, constraints, [_distance("d1", "a", "b")], {"d1": 10.0}, {"d1": 14.0}
    )
    assert sorted([drawn["l"]["start_at"][0], drawn["l"]["end_at"][0]]) == pytest.approx([-7, 7])
    assert dof == 0
    assert not [w for w in warnings if "constraint" in w]


def test_a_point_the_file_has_off_the_curve_is_not_held_on_it(tools):
    entities = [_line("l", (0, 1), (10, 1)), _point("p", (5, 4))]
    drawn, _, warnings = _changed(tools, entities, [_coincident("p", "l")], [], {}, {})
    assert drawn["l"]["start_at"] == pytest.approx([0, 1])
    assert [w for w in warnings if "3 mm away" in w]


def test_two_points_mirrored_about_a_line_stay_so(tools):
    entities = [
        _line("axis", (0, 0), (0, 10), construction=True),
        _line("l", (-4, 3), (4, 3)),
        _point("a", (-4, 3)),
        _point("b", (4, 3)),
    ]
    constraints = [
        _held("fixed", entity="axis"),
        _held("symmetric", first=_entity("a"), second=_entity("b"), axis="axis"),
    ]
    drawn, _, warnings = _changed(
        tools, entities, constraints, [_distance("d1", "a", "b")], {"d1": 8.0}, {"d1": 9.0}
    )
    assert sorted([drawn["l"]["start_at"][0], drawn["l"]["end_at"][0]]) == pytest.approx([-4.5, 4.5])
    assert not [w for w in warnings if "constraint" in w]


def test_the_distance_between_concentric_circles_drives_the_free_one(tools):
    entities = [_circle("inner", (0, 0), 10), _circle("outer", (0, 0), 14)]
    constraints = [_held("fixed", entity="inner"), _held("concentric", first="inner", second="outer")]
    drawn, dof, warnings = _changed(
        tools, entities, constraints, [_distance("d1", "inner", "outer")], {"d1": 4.0}, {"d1": 5.0}
    )
    assert drawn["outer"]["radius"] == pytest.approx(15)
    assert dof == 0
    assert not [w for w in warnings if "dimension" in w]


def test_a_dimension_fusion_only_measures_with_never_drives(tools):
    """Two dimensions of one line in the file, the first driven: the second must stay free to change it."""
    entities = [_line("l", (0, 0), (10, 0)), _point("a", (0, 0)), _point("b", (10, 0))]
    dimensions = [
        _distance("d1", "a", "b", driven=True),
        SketchDimension("horizontal_distance", "d2", {"first": _entity("a"), "second": _entity("b")}),
    ]
    drawn, _, _ = _changed(
        tools,
        entities,
        [_held("horizontal", entity="l")],
        dimensions,
        {"d1": 10.0, "d2": 10.0},
        {"d2": 13.0},
    )
    assert drawn["l"]["end_at"][0] == pytest.approx(13)


def test_an_offset_keeps_every_curve_at_the_one_distance(tools):
    entities = [
        _line("s1", (0, 0), (10, 0)),
        _circle("s2", (30, 0), 5),
        _line("r1", (0, 2), (10, 2)),
        _circle("r2", (30, 0), 7),
    ]
    pairs = [{"source": "s1", "result": "r1"}, {"source": "s2", "result": "r2"}]
    drawn, _, warnings = _changed(
        tools,
        entities,
        [_held("fixed", entity="s1"), _held("fixed", entity="s2")],
        [SketchDimension("offset", "d1", {"kind": "offset", "pairs": pairs})],
        {"d1": 2.0},
        {"d1": 3.0},
    )
    assert drawn["r1"]["start_at"][1] == pytest.approx(3)
    assert drawn["r2"]["radius"] == pytest.approx(8)
    assert not [w for w in warnings if "dimension" in w]


def test_several_curves_made_equal_change_together(tools):
    entities = [_circle(n, (x, 0), 3) for n, x in (("a", 0), ("b", 10), ("c", 20))]
    drawn, _, _ = _changed(
        tools,
        entities,
        [_held("equal_many", entities=["a", "b", "c"])],
        [SketchDimension("radius", "d1", {"entity": "a"})],
        {"d1": 3.0},
        {"d1": 3.5},
    )
    assert [drawn[n]["radius"] for n in "abc"] == pytest.approx([3.5] * 3)


@pytest.mark.parametrize("turn", [math.pi / 2, math.pi])
def test_an_outline_through_an_arc_of_an_ellipse_stays_closed_when_it_moves(tools, turn):
    """The engine joins the lines it draws and not the conics: the arc's ends are joined to theirs."""
    arc = {"center": _uv((0, 0)), "major": [1.0, 0.0], "radii": [10.0, 6.0], "range": [0.0, turn]}
    end = (10 * math.cos(turn), 6 * math.sin(turn))
    entities = [
        SketchEntity("arc", "ellipse", False, arc),
        _line("a", (10, 0), (10, -8)),
        _line("b", (10, -8), (end[0], -8)),
        _line("c", (end[0], -8), end),
        _point("p", (10, 0)),
        _point("q", (10, -8)),
    ]
    constraints = [_held("vertical", entity=n) for n in "ac"] + [
        _held("fixed", entity="b"),
        _held("horizontal", entity="b"),
    ]
    drawn, _, _ = _changed(
        tools, entities, constraints, [_distance("d1", "p", "q")], {"d1": 8.0}, {"d1": 9.0}
    )
    assert drawn["a"]["start_at"] == pytest.approx([10, 1])
    assert drawn["arc"]["start_at"] == pytest.approx([10, 1])


@pytest.mark.parametrize("off", [0.0, 1e-6])
@pytest.mark.parametrize("turns", [1, 2, 3])
def test_an_arc_of_an_ellipse_keeps_its_axes_and_answers_to_them(tools, turns, off):
    """Drawn as conics, it is still one ellipse: each half axis changes it as a whole ellipse's does.

    Its ends are where a solver left them, so on the axes to its own precision.
    """
    span = [off, turns * math.pi / 2 + off]
    arc = {"center": _uv((0, 0)), "major": [1.0, 0.0], "radii": [10.0, 6.0], "range": span}
    entities = [
        SketchEntity("arc", "ellipse", False, arc),
        _point("c", (0, 0)),
        _point("a", (10 * math.cos(off), 6 * math.sin(off))),
        _point("b", (0, 6) if turns > 1 else (-10 * math.sin(off), 6 * math.cos(off))),
    ]
    constraints = [
        _held("coincident_loci", loci=[ORIGIN, _entity("c")]),
        _held("horizontal_points", first=_entity("c"), second=_entity("a")),
    ]
    dimensions = [_distance("d1", "c", "a"), _distance("d2", "c", "b")]
    drawn, _, warnings = _changed(
        tools, entities, constraints, dimensions, {"d1": 10.0, "d2": 6.0}, {"d1": 12.0, "d2": 5.0}
    )
    first = drawn["arc"]
    assert first["start_at"] == pytest.approx([12, 0], abs=1e-4)
    assert first["end_at"] == pytest.approx([0, 5], abs=1e-4)
    assert first["apex_at"] == pytest.approx([12, 5], abs=1e-4)
    assert first["rho"] == pytest.approx(math.sqrt(2) - 1)
    assert not [w for w in warnings if "dimension" in w]


def test_a_point_on_an_arc_of_an_ellipse_at_the_end_of_an_axis_sizes_it(tools):
    """Fusion has no dimension of the short axis there but one to a point on the arc and on that axis."""
    arc = {"center": _uv((0, 0)), "major": [1.0, 0.0], "radii": [10.0, 6.0], "range": [0.0, math.pi]}
    entities = [
        SketchEntity("arc", "ellipse", False, arc),
        _point("c", (0, 0)),
        _point("a", (10, 0)),
        # Where a solver left it, not where the arc has it.
        _point("b", (2e-6, 6 - 3e-6)),
    ]
    constraints = [
        _held("coincident_loci", loci=[ORIGIN, _entity("c")]),
        _held("horizontal_points", first=_entity("c"), second=_entity("a")),
        _coincident("b", "arc"),
    ]
    drawn, _, warnings = _changed(
        tools, entities, constraints, [_distance("d1", "c", "b")], {"d1": 6 - 3e-6}, {"d1": 5.0}
    )
    assert math.dist(drawn["arc"]["end_at"], (0, 0)) == pytest.approx(5, abs=1e-4)
    assert not [w for w in warnings if "constraint" in w]


def test_a_dimension_of_the_whole_axis_of_an_arc_of_an_ellipse_drives_it(tools):
    arc = {"center": _uv((0, 0)), "major": [1.0, 0.0], "radii": [10.0, 6.0], "range": [0.0, math.pi]}
    entities = [SketchEntity("arc", "ellipse", False, arc), _point("c", (0, 0)), _point("a", (10, 0))]
    constraints = [_held("coincident_loci", loci=[ORIGIN, _entity("c")])]
    dimensions = [SketchDimension("major_axis", "d1", {"entity": "arc"})]
    drawn, _, warnings = _changed(tools, entities, constraints, dimensions, {"d1": 20.0}, {"d1": 24.0})
    assert math.dist(drawn["arc"]["start_at"], (0, 0)) == pytest.approx(12)
    assert not [w for w in warnings if "dimension" in w]


def test_a_polygon_stays_regular_when_one_size_changes(tools):
    corners = [(5 * math.cos(math.radians(a)), 5 * math.sin(math.radians(a))) for a in range(0, 360, 60)]
    entities = [_line(f"e{i}", corners[i], corners[(i + 1) % 6]) for i in range(6)]
    entities += [_point("center", (0, 0)), _point("a", corners[0]), _point("d", corners[3])]
    constraints = [
        _held("polygon", center="center", edges=[f"e{i}" for i in range(6)]),
        _held("coincident_loci", loci=[ORIGIN, _entity("center")]),
    ]
    drawn, _, warnings = _changed(
        tools, entities, constraints, [_distance("d1", "a", "d")], {"d1": 10.0}, {"d1": 12.0}
    )
    lengths = [math.dist(c["start_at"], c["end_at"]) for c in drawn.values()]
    assert lengths == pytest.approx([6] * 6)
    assert [w for w in warnings if "construction circle" in w]


def test_a_constraint_that_would_move_the_sketch_is_left_out_and_the_others_kept(tools):
    """The file has the sketch solved: a record that disagrees with it was read wrong."""
    entities = [_line("sloped", (0, 0), (10, 4)), _line("flat", (0, 8), (10, 8))]
    constraints = [_held("horizontal", entity="sloped"), _held("horizontal", entity="flat")]
    drawn, dof, warnings = _changed(tools, entities, constraints, [], {}, {})
    assert drawn["sloped"]["end_at"] == pytest.approx([10, 4])
    assert [w for w in warnings if "it moves the sketch" in w]
    free = _changed(tools, entities, [], [], {}, {})[1]
    assert dof == free - 1


def test_an_offset_of_a_closed_outline_is_one_dimension_and_nothing_to_warn_of(tools):
    """With the corners joined, the first distances settle the last ones."""

    def outline(prefix, low, high):
        corners = [(low, low), (high, low), (high, high), (low, high)]
        return [_line(f"{prefix}{i}", corners[i], corners[(i + 1) % 4]) for i in range(4)]

    entities = outline("s", 0, 10) + outline("r", 2, 8)
    pairs = [{"source": f"s{i}", "result": f"r{i}"} for i in range(4)]
    drawn, _, warnings = _changed(
        tools,
        entities,
        [_held("fixed", entity=f"s{i}") for i in range(4)],
        [SketchDimension("offset", "d1", {"kind": "offset", "pairs": pairs})],
        {"d1": 2.0},
        {"d1": 3.0},
    )
    assert sorted(c["start_at"] for n, c in drawn.items() if n.startswith("r")) == [
        pytest.approx(p) for p in ([3, 3], [3, 7], [7, 3], [7, 7])
    ]
    assert not [w for w in warnings if "dimension" in w]


def test_a_distance_between_two_lines_fusion_left_barely_out_of_parallel_drives(tools):
    entities = [_line("low", (0, 0), (20, 0)), _line("high", (0, 8), (20, 8 + 5e-7))]
    drawn, _, warnings = _changed(
        tools,
        entities,
        [_held("fixed", entity="low")],
        [_distance("d1", "low", "high")],
        {"d1": 8.0},
        {"d1": 9.0},
    )
    assert drawn["high"]["start_at"][1] == pytest.approx(9)
    assert drawn["high"]["end_at"][1] == pytest.approx(9)
    assert not [w for w in warnings if "dimension" in w]
