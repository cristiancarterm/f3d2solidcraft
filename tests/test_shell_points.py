"""A shell whose removed faces the file locates by a point inside each: shelled by those points."""

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.shell import map_shell
from f3d2solidcraft.model import Design, Feature, Shell


def test_the_face_a_point_lies_in_is_the_one_removed(tools, tmp_path):
    # Only the point names the face: no bounding edges are given.
    shell = Shell(1.0, False, face_points=((5.0, 5.0, 10.0),))
    feature = Feature(
        ordinal=2,
        name="Shell1",
        tag="Shell",
        definition_kind="shell",
        suppressed=False,
        outputs=("b",),
        shell=shell,
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        body = eng.execute("solid.box", {"length": "10 mm", "width": "10 mm", "height": "10 mm"})[
            "created_bodies"
        ][0]
        ctx = Context(eng, design, {}, {}, {}, {"b": body}, {})
        warnings = map_shell(feature, ctx)
        measured = next(b for b in eng.measure()["bodies"] if b["name"] == body)
    # Open at the top: 1000 - 8 * 8 * 9.
    assert round(measured["volume_mm3"], 3) == 1000 - 576
    assert "point inside" in " ".join(warnings)
