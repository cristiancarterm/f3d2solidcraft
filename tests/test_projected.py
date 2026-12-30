"""A projected curve follows the edge or the sketch curve it is projected from."""

import dataclasses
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
    ProjectionSource,
    Sketch,
    SketchConstraint,
    SketchDimension,
    SketchEntity,
)


def _frame(z):
    return Frame(origin=(0.0, 0.0, z), normal=(0.0, 0.0, 1.0), u_axis=(1.0, 0.0, 0.0))


def _line(name, start, end, derived=False):
    ends = {k: {"u": float(p[0]), "v": float(p[1])} for k, p in (("start", start), ("end", end))}
    return SketchEntity(name, "line", False, ends, derived=derived)


def _circle(name, center, radius, derived=False):
    at = {"u": float(center[0]), "v": float(center[1])}
    return SketchEntity(name, "circle", False, {"center": at, "radius": float(radius)}, derived=derived)


def _sketch(name, z, entities, constraints=()):
    return Sketch(id=name, frame=_frame(z), entities=entities, profiles=(), constraints=constraints)


def _built(eng, *sketches, bodies=()):
    """The sketches drawn in order over bodies the replay is said to have built."""
    design = Design(source="", parameters=[], sketches={s.id: s for s in sketches}, features=[], bodies=[])
    ctx = Context(eng, design, {}, {}, {}, {b: b for b in bodies}, {})
    warnings = [w for s in sketches for w in build_sketch(s, s.id, ctx)]
    return ctx, warnings


def _curve(eng, ctx, sketch, entity):
    (drawn,) = ctx.curve_ids[entity]
    curves = eng.query("sketch.inspect", {"sketch": sketch})["curves"]
    return next(c for c in curves if c["id"] == drawn)


def _grow(eng, value):
    eng.execute("parameters.change", {"name": "W", "expression": f"{value} mm"})


def test_a_line_projected_from_an_edge_moves_with_the_body_and_takes_what_joins_it(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "20 mm"})
        eng.execute("solid.box", {"length": "W", "width": 10, "height": 5, "corner": [0, 0, 0]})
        edge = _line("edge", (20, 0), (20, 10), derived=True)
        ctx, warnings = _built(eng, _sketch("s", 5.0, (edge, _line("l", (20, 0), (30, 0)))), bodies=["Body1"])
        _grow(eng, 24)
        assert _curve(eng, ctx, "s", "edge")["start_at"][0] == pytest.approx(24)
        assert _curve(eng, ctx, "s", "l")["start_at"][0] == pytest.approx(24)
    assert not [w for w in warnings if "do not follow" in w]


def test_a_circle_projected_from_a_bore_keeps_its_size(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "5 mm"})
        eng.execute("solid.cylinder", {"radius": "W", "height": 8, "base": [3, 0, 0]})
        ctx, _ = _built(eng, _sketch("s", 8.0, (_circle("c", (3, 0), 5, derived=True),)), bodies=["Body1"])
        _grow(eng, 6)
        assert _curve(eng, ctx, "s", "c")["radius"] == pytest.approx(6)


@pytest.mark.parametrize("stated", [True, False])
def test_a_circle_whose_source_fusion_states_follows_it_through_a_solver_s_rounding(tools, stated):
    """A circle tangent to the projected one it lies on is as wide as it, and grows with it."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "20 mm"})
        eng.execute("solid.cylinder", {"base": [0, 0, 0], "diameter": "W", "height": 5})
        rim = dataclasses.replace(
            _circle("rim", (0, 0), 10 + 2e-7, derived=True),
            source=ProjectionSource("edge", (-10.0, 0.0, 5.0)) if stated else None,
        )
        held = [
            SketchConstraint(
                "coincident_loci",
                {"loci": [{"kind": "frame", "frame": "origin"}, {"kind": "entity", "entity": "c"}]},
            ),
            SketchConstraint("tangent", {"first": "drawn", "second": "rim"}),
        ]
        centre = SketchEntity("c", "point", False, {"position": {"u": 0.0, "v": 0.0}})
        seen = (_circle("drawn", (0, 0), 10 + 2e-7), rim, centre)
        ctx, warnings = _built(eng, _sketch("s", 5.0, seen, held), bodies=["Body1"])
        assert any("do not follow" in w for w in warnings) is not stated
        _grow(eng, 24)
        assert _curve(eng, ctx, "s", "drawn")["radius"] == pytest.approx(12 if stated else 10, abs=1e-5)


def test_a_curve_projected_from_an_earlier_sketch_follows_it(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "5 mm"})
        first = _sketch("a", 0.0, (_circle("c", (1, 2), 5),))
        ctx, _ = _built(eng, first, _sketch("b", 30.0, (_circle("p", (1, 2), 5, derived=True),)))
        drawn = ctx.curve_ids["c"][0]
        eng.execute("sketch.dimension", {"sketch": "a", "entities": [drawn], "type": "radius", "value": "W"})
        _grow(eng, 7)
        assert _curve(eng, ctx, "b", "p")["radius"] == pytest.approx(7)


def test_a_projected_curve_with_no_source_in_the_design_is_fixed_and_said(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("solid.box", {"length": 20, "width": 10, "height": 5, "corner": [0, 0, 0]})
        stray = _line("stray", (20, 0), (20, 9.99), derived=True)
        ctx, warnings = _built(eng, _sketch("s", 5.0, (stray,)), bodies=["Body1"])
        assert _curve(eng, ctx, "s", "stray")["fixed"]
    assert [w for w in warnings if "do not follow" in w]


def test_a_constraint_on_a_projected_curve_is_applied(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "20 mm"})
        eng.execute("solid.box", {"length": "W", "width": 10, "height": 5, "corner": [0, 0, 0]})
        entities = (
            _line("edge", (20, 0), (20, 10), derived=True),
            _line("l", (12, 4), (17, 4)),
            SketchEntity("p", "point", False, {"position": {"u": 17.0, "v": 4.0}}),
            _line("m", (20, 4), (25, 4)),
            SketchEntity("q", "point", False, {"position": {"u": 20.0, "v": 4.0}}),
        )
        held = SketchConstraint("coincident", {"kind": "coincident", "entities": ["q", "edge"]})
        ctx, _ = _built(eng, _sketch("s", 5.0, entities, (held,)), bodies=["Body1"])
        _grow(eng, 22)
        assert _curve(eng, ctx, "s", "m")["start_at"][0] == pytest.approx(22)
        assert _curve(eng, ctx, "s", "l")["end_at"][0] == pytest.approx(17)


def _corner(name, u, v, derived=True):
    return SketchEntity(name, "point", False, {"position": {"u": float(u), "v": float(v)}}, derived=derived)


def test_a_projected_point_holds_what_meets_it_and_follows_its_vertex(tools):
    """The line's end and the projected point are one place in the file, joined by a coincidence."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "20 mm"})
        eng.execute("solid.box", {"length": "W", "width": 10, "height": 5, "corner": [0, 0, 0]})
        entities = (_line("l", (20, 10), (30, 14)), _corner("p", 20, 10), _corner("e", 20, 10, derived=False))
        held = SketchConstraint("coincident", {"kind": "coincident", "entities": ["e", "p"]})
        ctx, _ = _built(eng, _sketch("s", 5.0, entities, (held,)), bodies=["Body1"])
        _grow(eng, 23)
        assert _curve(eng, ctx, "s", "l")["start_at"] == pytest.approx([23, 10])


def test_a_projected_point_with_no_source_stays_where_it_is(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        entities = (_line("l", (2, 1), (9, 1)), _corner("p", 2, 1), _corner("e", 2, 1, derived=False))
        held = SketchConstraint("coincident", {"kind": "coincident", "entities": ["e", "p"]})
        level = SketchConstraint("horizontal", {"kind": "horizontal", "entity": "l"})
        ctx, _ = _built(eng, _sketch("s", 0.0, entities, (held, level)))
        assert _curve(eng, ctx, "s", "l")["start_at"] == pytest.approx([2, 1])
        assert eng.query("sketch.solve", {"sketch": "s"})["dof"] == 1


@pytest.mark.parametrize("ends", [((20, 0), (20, 10)), ((20, 10), (20, 0))], ids=["one way", "the other"])
def test_the_ends_of_a_projected_line_are_told_apart_whichever_way_it_runs(tools, ends):
    """The engine's copy runs as the edge does, not as the file's line: its `start` can be the file's end."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("solid.box", {"length": 20, "width": 10, "height": 5, "corner": [0, 0, 0]})
        entities = (
            _line("edge", *ends, derived=True),
            _line("l", (0, 14), (30, 14)),
            _corner("top", 20, 10, derived=False),
        )
        level = SketchConstraint("horizontal", {"kind": "horizontal", "entity": "l"})
        sketch = _sketch("s", 5.0, entities, (level,))
        size = SketchDimension("distance", "d1", {"entities": ["top", "l"]})
        sketch = dataclasses.replace(sketch, typed_dimensions=(size,))
        design = Design(
            source="",
            parameters=[Parameter("d1", "4 mm", "", "mm", 4.0)],
            sketches={"s": sketch},
            features=[],
            bodies=[],
        )
        ctx = Context(eng, design, {}, {}, {}, {"b": "Body1"}, {})
        add_parameters(ctx)
        build_sketch(sketch, "s", ctx)
        eng.execute("parameters.change", {"name": "fusion_d1", "expression": "6 mm"})
        assert _curve(eng, ctx, "s", "l")["start_at"][1] == pytest.approx(16)


STACKED = {
    "none": (None, 24.0),  # the file alone: the nearest to the plane
    "edge": (ProjectionSource("edge", (20.0, 5.0, 0.0)), 22.0),
    "face": (ProjectionSource("face", (3.0, 3.0, 0.0), (0.0, 0.0, -1.0)), 22.0),
    "upper face": (ProjectionSource("face", (3.0, 3.0, 5.0), (0.0, 0.0, 1.0)), 24.0),
    "gone": (ProjectionSource("edge", (20.0, 5.0, 2.0)), 20.0),
}


@pytest.mark.parametrize(("source", "at"), STACKED.values(), ids=STACKED)
def test_of_two_edges_one_above_the_other_the_one_fusion_states_is_followed(tools, source, at):
    """A box whose side can lean: its top edge goes to 24 and its bottom one to 22, both at 20 before."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "Low", "expression": "20 mm"})
        eng.execute("parameters.add", {"name": "Up", "expression": "20 mm"})
        eng.execute("sketch.create", {"plane": "XZ", "name": "side"})
        corners = [[0, 0], [20, 0], [20, -5], [0, -5]]  # this plane's v runs down
        eng.execute("sketch.line", {"points": corners, "closed": True})
        for line in ("l1", "l3"):
            eng.execute("sketch.constraint.horizontal", {"line": line})
        eng.execute("sketch.constraint.vertical", {"line": "l4"})
        for line, size in (("l1", "Low"), ("l3", "Up"), ("l4", "5 mm")):
            eng.execute("sketch.dimension", {"entities": [line], "value": size})
        eng.execute("sketch.finish", {})
        eng.execute("solid.extrude", {"sketch": "side", "distance": 10})
        edge = dataclasses.replace(_line("edge", (20, 0), (20, 10), derived=True), source=source)
        box = eng.body_readings()[0]["bbox"]
        assert (box["min"], box["max"]) == (pytest.approx([0, 0, 0]), pytest.approx([20, 10, 5]))
        ctx, warnings = _built(eng, _sketch("s", 9.0, (edge,)), bodies=["Body1"])
        eng.execute("parameters.change", {"name": "Low", "expression": "22 mm"})
        eng.execute("parameters.change", {"name": "Up", "expression": "24 mm"})
        assert _curve(eng, ctx, "s", "edge")["start_at"][0] == pytest.approx(at)
    assert bool([w for w in warnings if "one above the other" in w]) is (source is None)


def test_a_line_of_a_sketch_at_a_right_angle_is_followed(tools):
    """Seen from above, the upright sketch's level line is the projected one."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "8 mm"})
        upright = Frame(origin=(0.0, 3.0, 0.0), normal=(0.0, -1.0, 0.0), u_axis=(1.0, 0.0, 0.0))
        first = dataclasses.replace(_sketch("a", 0.0, (_line("l", (0, 6), (8, 6)),)), frame=upright)
        seen = dataclasses.replace(
            _line("p", (0, 3), (8, 3), derived=True), source=ProjectionSource("curve", sketch="a", entity="l")
        )
        ctx, warnings = _built(eng, first, _sketch("b", 0.0, (seen,)))
        drawn = ctx.curve_ids["l"][0]
        eng.execute("sketch.constraint.fix", {"sketch": "a", "entities": [f"{drawn}.start"]})
        eng.execute("sketch.dimension", {"sketch": "a", "entities": [drawn], "value": "W"})
        _grow(eng, 11)
        ends = _curve(eng, ctx, "b", "p")
        assert sorted([ends["start_at"][0], ends["end_at"][0]]) == pytest.approx([0, 11])
    assert not [w for w in warnings if "do not follow" in w]


def _top_of_a_box(eng, missing=()):
    """A box, and the edges of its top as Fusion projects them: all from the one face."""
    eng.execute("parameters.add", {"name": "W", "expression": "20 mm"})
    eng.execute("solid.box", {"length": "W", "width": 10, "height": 5, "corner": [0, 0, 0]})
    face = ProjectionSource("face", (10.0, 5.0, 5.0), (0.0, 0.0, 1.0))
    corners = [(0, 0), (20, 0), (20, 10), (0, 10)]
    lines = [_line(f"e{i}", corners[i], corners[(i + 1) % 4], derived=True) for i in range(4)]
    return tuple(dataclasses.replace(line, source=face) for line in lines if line.id not in missing)


def test_a_face_fusion_projects_whole_is_one_link(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        ctx, warnings = _built(eng, _sketch("s", 5.0, _top_of_a_box(eng)), bodies=["Body1"])
        links = eng.query("sketch.inspect", {"sketch": "s"})["links"]
        assert [link["source"]["type"] for link in links] == ["face"]
        _grow(eng, 23)
        ends = [_curve(eng, ctx, "s", f"e{i}")["start_at"][0] for i in range(4)]
        assert max(ends) == pytest.approx(23)
    assert not [w for w in warnings if "do not follow" in w]


def test_the_curves_of_a_face_are_read_off_the_sketch_and_not_off_the_reply(tools):
    """Read on a private design: the reply named a circle whole that the sketch has as two arcs."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        seen = _top_of_a_box(eng)
        run = eng.execute

        def renamed(command, params=None):
            out = run(command, params)
            if command == "sketch.project":
                for link in out["links"]:
                    link["curves"] = ["c1", *link["curves"][1:]]
            return out

        eng.execute = renamed
        ctx, _ = _built(eng, _sketch("s", 5.0, seen), bodies=["Body1"])
        links = eng.query("sketch.inspect", {"sketch": "s"})["links"]
        assert [link["source"]["type"] for link in links] == ["face"] and len(ctx.curve_ids) == 4


def test_a_face_that_gives_more_than_the_file_has_is_linked_edge_by_edge(tools):
    """The designer deleted one of the curves: the whole face would bring it back."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        ctx, _ = _built(eng, _sketch("s", 5.0, _top_of_a_box(eng, missing=("e3",))), bodies=["Body1"])
        told = eng.query("sketch.inspect", {"sketch": "s"})
        assert [link["source"]["type"] for link in told["links"]] == ["edge"] * 3
        assert len(told["curves"]) == 3 and len(ctx.curve_ids) == 3


def test_a_corner_seen_edge_on_is_the_line_it_projects_to(tools):
    """The top arc of a rounded corner, in a sketch on the side: a line that the arc's middle does not halve."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "20 mm"})
        eng.execute("solid.box", {"length": "W", "width": 10, "height": 5, "corner": [0, 0, 0]})
        eng.execute("solid.fillet", {"edges": [[20, 0, 2.5]], "radius": "3 mm"})
        side = Frame(origin=(0.0, -1.0, 0.0), normal=(0.0, -1.0, 0.0), u_axis=(1.0, 0.0, 0.0))
        seen = _line("p", (17, 5), (20, 5), derived=True)
        ctx, warnings = _built(
            eng, dataclasses.replace(_sketch("s", 0.0, (seen,)), frame=side), bodies=["Body1"]
        )
        _grow(eng, 24)
        ends = _curve(eng, ctx, "s", "p")
        assert sorted([ends["start_at"][0], ends["end_at"][0]]) == pytest.approx([21, 24])
    assert not [w for w in warnings if "do not follow" in w]


def test_a_face_of_a_long_outline_is_one_link(tools):
    """Of many curves the engine's reply holds the count, and names them in the link alone."""
    teeth = 12
    comb = [(0.0, 0.0), (2.0 * teeth, 0.0)]
    for i in reversed(range(teeth)):
        comb += [(2.0 * i + 2, 5.0), (2.0 * i + 1, 8.0)]
    comb.append((0.0, 5.0))
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("sketch.create", {"plane": "xy", "name": "comb"})
        eng.execute("sketch.line", {"points": comb, "closed": True})
        eng.execute("sketch.finish", {})
        eng.execute("solid.extrude", {"sketch": "comb", "distance": 5})
        face = ProjectionSource("face", (1.0, 1.0, 5.0), (0.0, 0.0, 1.0))
        around = zip(comb, comb[1:] + comb[:1])
        seen = tuple(
            dataclasses.replace(_line(f"e{i}", a, b, derived=True), source=face)
            for i, (a, b) in enumerate(around)
        )
        ctx, _ = _built(eng, _sketch("s", 5.0, seen), bodies=["Body1"])
        links = eng.query("sketch.inspect", {"sketch": "s"})["links"]
        assert [link["source"]["type"] for link in links] == ["face"]
        assert len({ctx.curve_ids[e.id] for e in seen}) == len(comb)


def test_a_face_whose_outline_the_engine_cuts_otherwise_is_still_one_link(tools):
    """A rounded corner is two arcs in the file and one in the engine: they are the same stretch."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "W", "expression": "20 mm"})
        eng.execute("solid.box", {"length": "W", "width": 10, "height": 5, "corner": [0, 0, 0]})
        eng.execute("solid.fillet", {"edges": [[20, 0, 2.5]], "radius": "3 mm"})
        sides = [((0, 0), (17, 0)), ((20, 3), (20, 10)), ((20, 10), (0, 10)), ((0, 10), (0, 0))]
        turn = math.pi / 4
        corner = [
            SketchEntity(
                f"a{i}",
                "arc",
                False,
                {
                    "center": {"u": 17.0, "v": 3.0},
                    "radius": 3.0,
                    "start_angle": -math.pi / 2 + i * turn,
                    "end_angle": -math.pi / 2 + (i + 1) * turn,
                },
                derived=True,
            )
            for i in range(2)
        ]
        lines = [_line(f"e{i}", a, b, derived=True) for i, (a, b) in enumerate(sides)]
        face = ProjectionSource("face", (10.0, 5.0, 5.0), (0.0, 0.0, 1.0))
        seen = tuple(dataclasses.replace(e, source=face) for e in (*lines, *corner))
        ctx, warnings = _built(eng, _sketch("s", 5.0, seen), bodies=["Body1"])
        links = eng.query("sketch.inspect", {"sketch": "s"})["links"]
        assert [link["source"]["type"] for link in links] == ["face"]
        assert ctx.curve_ids["a0"] == ctx.curve_ids["a1"]
        _grow(eng, 24)
        ends = _curve(eng, ctx, "s", "a0")
        assert sorted([ends["start_at"][0], ends["end_at"][0]]) == pytest.approx([21, 24])
    assert not [w for w in warnings if "do not follow" in w]
