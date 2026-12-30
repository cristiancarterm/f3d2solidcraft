"""A midpoint constraint: a sketch point held at the middle of a line, as Fusion records it.

The record pairs a `point` entity with a line. SolidCraft names its points by what they belong to
(`c1.center`, `l2.start`), so the point is found where the drawn sketch has one, the way a dimension
on a point is; a point the drawn sketch does not have is reported and skipped, never guessed.
"""

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.sketch import build_sketch
from f3d2solidcraft.model import Design, Frame, Sketch, SketchConstraint, SketchEntity

FRAME = Frame(origin=(0.0, 0.0, 0.0), normal=(0.0, 0.0, 1.0), u_axis=(1.0, 0.0, 0.0))
LINE = SketchEntity("l", "line", False, {"start": {"u": 0.0, "v": 0.0}, "end": {"u": 10.0, "v": 0.0}})
CIRCLE = SketchEntity("c", "circle", False, {"center": {"u": 5.0, "v": 0.0}, "radius": 2.0})


def _point(name: str, u: float, v: float) -> SketchEntity:
    return SketchEntity(name, "point", False, {"position": {"u": u, "v": v}})


def _dof(tools, tmp_path, entities, constraints) -> tuple[int, list[str]]:
    sketch = Sketch(id="s", frame=FRAME, entities=entities, profiles=(), constraints=constraints)
    design = Design(source="", parameters=[], sketches={"s": sketch}, features=[], bodies=[])
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        ctx = Context(eng, design, {}, {}, {}, {}, {})
        warnings = build_sketch(sketch, "probe", ctx)
        return eng.execute("sketch.solve", {"sketch": "probe"})["dof"], warnings


def test_the_point_is_held_at_the_middle_of_the_line(tools, tmp_path):
    entities = (LINE, CIRCLE, _point("p", 5.0, 0.0))
    free, _ = _dof(tools, tmp_path, entities, ())
    held, warnings = _dof(
        tools,
        tmp_path,
        entities,
        (SketchConstraint("midpoint", {"kind": "midpoint", "point": "p", "entity": "l"}),),
    )
    assert not [w for w in warnings if "midpoint" in w], warnings
    assert held == free - 2


def test_a_point_the_drawn_sketch_does_not_have_is_skipped_and_said():
    entities = (LINE, _point("p", 5.0, 3.0))
    sketch = Sketch(id="s", frame=FRAME, entities=entities, profiles=(), constraints=())
    ctx = Context(
        None,
        Design(source="", parameters=[], sketches={}, features=[], bodies=[]),
        {},
        {},
        {"l": ("l1",)},
        {},
        {},
    )
    from f3d2solidcraft.mappers.sketch import _midpoint

    said = _midpoint(
        ctx, sketch, [], SketchConstraint("midpoint", {"kind": "midpoint", "point": "p", "entity": "l"})
    )
    assert said and "midpoint skipped" in said[0] and "(5.0, 3.0)" in said[0]


def test_a_derived_curve_is_fixed_where_fusion_has_it(tools, tmp_path):
    """A projected curve follows its source in Fusion, never the solver: here it is fixed in place."""
    derived = SketchEntity("l", "line", False, LINE.geometry, derived=True)
    free, _ = _dof(tools, tmp_path, (LINE,), ())
    held, warnings = _dof(tools, tmp_path, (derived,), ())
    assert free > 0 and held == 0
    assert any("fixed where Fusion has" in w for w in warnings), warnings
