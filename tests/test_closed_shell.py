"""A shell that removes no face: Fusion hollows the body into a closed wall, an empty set of faces."""

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.shell import map_shell
from f3d2solidcraft.model import Design, Feature, Shell
from f3d2solidcraft.reader.cadir import _shell


def test_an_empty_set_of_removed_faces_is_read_as_a_closed_shell():
    named = {"thickness": 1.0, "removed_faces": {"kind": "historical", "value": {"state": "s", "faces": []}}}
    assert _shell(named).closed is True
    opaque = {"thickness": 1.0, "removed_faces": {"kind": "native"}}
    assert _shell(opaque).closed is False


def test_a_closed_shell_hollows_the_body_inside_its_walls(tools, tmp_path):
    feature = Feature(
        ordinal=1,
        name="Shell1",
        tag="Shell",
        definition_kind="shell",
        suppressed=False,
        outputs=("b",),
        shell=Shell(1.0, False, closed=True),
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        out = eng.execute("solid.box", {"length": "10 mm", "width": "10 mm", "height": "10 mm"})
        body = out["created_bodies"][0]
        ctx = Context(eng, design, {}, {}, {}, {"b": body}, {})
        map_shell(feature, ctx)
        measured = next(b for b in eng.measure()["bodies"] if b["name"] == body)
    assert round(measured["volume_mm3"], 3) == 1000 - 512
    assert [round(v, 6) for v in measured["bbox"]["max"]] == [10.0, 10.0, 10.0]
