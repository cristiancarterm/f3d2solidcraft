"""Shells and offset planes keep following the parameter that sizes them."""

import pytest

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.params import add_parameters, follows
from f3d2solidcraft.mappers.planes import map_work_plane
from f3d2solidcraft.mappers.shell import map_shell
from f3d2solidcraft.mappers.sketch import build_sketch
from f3d2solidcraft.model import Design, Feature, Frame, Lift, Parameter, Shell, Sketch, SketchEntity


def _context(eng, feature, parameter):
    design = Design(source="", parameters=[parameter], sketches={}, features=[feature], bodies=[])
    ctx = Context(eng, design, {}, {}, {}, {"b": "Body1"}, {})
    add_parameters(ctx)
    return ctx


def test_a_shell_follows_its_thickness(tools):
    feature = Feature(
        ordinal=1,
        name="Shell1",
        tag="Shell",
        definition_kind="shell",
        suppressed=False,
        outputs=("b",),
        shell=Shell(1.0, False, closed=True),
        parameters=("d1",),
    )
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("solid.box", {"length": "10 mm", "width": "10 mm", "height": "10 mm"})
        ctx = _context(eng, feature, Parameter("d1", "1 mm", "innerThickness", "mm", 1.0))
        map_shell(feature, ctx)
        eng.execute("parameters.change", {"name": "fusion_d1", "expression": "2 mm"})
        assert eng.measure()["total"]["volume_mm3"] == pytest.approx(1000 - 6**3)


@pytest.mark.parametrize(
    ("normal", "at", "changed"),
    [(1.0, 12.0, 14.0), (-1.0, 12.0, 10.0), (1.0, 5.0, 7.0)],
    ids=["along the axis", "against it", "from the origin plane"],
)
def test_an_offset_plane_follows_its_distance_from_where_its_base_is(tools, normal, at, changed):
    """The distance is 5 mm, along the plane's normal; the rest of its place is its base's."""
    frame = Frame(origin=(0.0, 0.0, at), normal=(0.0, 0.0, normal), u_axis=(1.0, 0.0, 0.0))
    feature = Feature(
        ordinal=1,
        name="Plane1",
        tag="WorkPlane",
        definition_kind="datum_plane",
        suppressed=False,
        outputs=(),
        frame=frame,
        parameters=("d1",),
    )
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        ctx = _context(eng, feature, Parameter("d1", "5 mm", "AlongDistance", "mm", 5.0))
        map_work_plane(feature, ctx)
        eng.execute("parameters.change", {"name": "fusion_d1", "expression": "7 mm"})
        eng.execute("sketch.create", {"plane": "Plane1", "name": "S"})
        eng.execute("sketch.finish", {})
        drawn = eng.call("inspect_design", {})["sketches"][0]["plane"]
    assert drawn["origin"][2] == pytest.approx(changed)


def test_a_feature_that_owns_one_name_twice_follows_it(tools):
    """A fillet of two sets of edges owns a radius for each, and both restate one of the designer's."""
    parameters = [
        Parameter("Round", "3 mm", "", "mm", 3.0),
        Parameter("d1", "Round", "Radius", "mm", 3.0),
        Parameter("d2", "Round", "Radius", "mm", 3.0),
        Parameter("d3", "2 mm", "Radius", "mm", 2.0),
        Parameter("d4", "4 mm", "Radius", "mm", 4.0),
        Parameter("d5", "4 mm", "Radius", "mm", 4.0),
    ]
    feature = Feature(
        ordinal=1,
        name="Fillet1",
        tag="Fillet",
        definition_kind="fillet",
        suppressed=False,
        outputs=(),
        parameters=("d1", "d2", "d3", "d4", "d5"),
    )
    design = Design(source="", parameters=parameters, sketches={}, features=[feature], bodies=[])
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        ctx = Context(eng, design, {}, {}, {}, {}, {})
        add_parameters(ctx)
    assert follows(ctx, feature, "Radius", 3.0, "mm") == "Round"
    assert follows(ctx, feature, "Radius", 2.0, "mm") == "fusion_d3"
    assert follows(ctx, feature, "Radius", 4.0, "mm") is None, "two names of one value"


def test_a_plane_and_the_sketch_on_it_share_one_parameter(tools):
    """Its offset restates a name of the designer's; written out in both, they would part at a change."""
    parameters = [
        Parameter("Wall", "2 mm", "", "mm", 2.0),
        Parameter("d1", "Wall + 3 mm", "AlongDistance", "mm", 5.0),
        Parameter("d2", "Wall * 2", "AlongDistance", "mm", 4.0),
    ]
    frame = Frame(origin=(0.0, 0.0, 5.0), normal=(0.0, 0.0, 1.0), u_axis=(1.0, 0.0, 0.0))
    line = {"start": {"u": 0.0, "v": 0.0}, "end": {"u": 4.0, "v": 0.0}}
    sketch = Sketch(
        id="s",
        frame=frame,
        entities=(SketchEntity("l", "line", False, line),),
        profiles=(),
        constraints=(),
        lifted_by=(Lift("d1", 5.0),),
    )
    design = Design(source="", parameters=parameters, sketches={"s": sketch}, features=[], bodies=[])
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        ctx = Context(eng, design, {}, {}, {}, {}, {})
        add_parameters(ctx)
        build_sketch(sketch, "s", ctx)
        assert ctx.param_names["d1"] == "fusion_d1"
        assert ctx.param_names["d2"] == "Wall * 2", "written in one place, so as the designer wrote it"
        eng.execute("parameters.change", {"name": "fusion_d1", "expression": "9 mm"})
        assert eng.query("sketch.inspect", {"sketch": "s"})["plane"]["origin"][2] == pytest.approx(9)
