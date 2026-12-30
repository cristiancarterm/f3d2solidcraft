"""OffsetFaces with the faces CADIR 11 resolves: found on the rebuilt body by the surface each lies on."""

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.faces import map_offset_faces
from f3d2solidcraft.model import Design, FaceMotion, Feature, Parameter

SOCKET = {"kind": "sphere", "center": (0.0, 0.0, 7.0), "radius": 2.0}


class _Engine:
    def __init__(self, faces):
        self.faces, self.moved = faces, []

    def query(self, command, params):
        assert command == "model.faces" and params == {"body": "Body1"}
        return {"body": "Body1", "faces": self.faces}

    def execute(self, command, params):
        self.moved.append((command, params))
        return {"changed_bodies": ["Body1"]}


def _face(index, point, **surface):
    return {"index": index, "point": point, **surface}


SPHERE = _face(3, [0.0, 0.0, 5.0], surface_type="sphere", sphere={"center": [0.0, 0.0, 7.0], "radius": 2.0})
PLANE = _face(0, [5.0, 5.0, 0.0], surface_type="plane", plane_normal=[0.0, 0.0, -1.0])


def _run(engine, surfaces=(SOCKET,)):
    motion = FaceMotion(
        kind="offset",
        distance_mm=-0.3,
        faces_kind="named",
        state_faces=12,
        state_bodies=1,
        faces=("f8",),
        distance_param="d8",
        face_surfaces=surfaces,
        face_bodies=("b1",),
    )
    feature = Feature(
        ordinal=5,
        name="OffsetFaces1",
        tag="OffsetFaces",
        definition_kind="move_face",
        suppressed=False,
        outputs=("b1",),
        face_motion=motion,
        parameters=("d8",),
    )
    parameters = [Parameter("d8", "-0.3 mm", "", "mm", -0.3)]
    design = Design(source="", parameters=parameters, sketches={}, features=[feature], bodies=[])
    ctx = Context(engine, design, {"d8": "fusion_d8"}, {}, {}, {"b1": "Body1"}, {})
    ctx.param_values["d8"] = (-0.3, "mm")
    return map_offset_faces(feature, ctx)


def test_each_face_is_the_one_of_the_body_on_the_same_surface_and_the_distance_follows_its_parameter():
    engine = _Engine([PLANE, SPHERE])
    _run(engine)
    ((command, params),) = engine.moved
    assert command == "solid.offset_face"
    assert (params["faces"], params["distance"], params["body"]) == ([[0.0, 0.0, 5.0]], "fusion_d8", "Body1")


def test_a_surface_two_faces_of_the_body_share_is_refused():
    with pytest.raises(Unsupported, match="2 faces of Body1"):
        _run(_Engine([SPHERE, {**SPHERE, "index": 4}]))


def test_a_surface_kind_this_does_not_identify_is_refused():
    with pytest.raises(Unsupported, match="torus"):
        _run(_Engine([PLANE]), surfaces=({"kind": "torus"},))


def test_two_faces_of_one_cylinder_are_told_apart_by_how_far_along_its_axis_they_run():
    """Read on a private design: a tab's rounded side lies on the cylinder of the wall under it."""
    round_ = {"axis": [0.0, 0.0, 1.0], "origin": [0.0, 0.0, 0.0], "radius": 4.0}
    wall = _face(1, [4.0, 0.0, 2.0], surface_type="cylinder", cylinder=round_)
    tab = _face(2, [0.0, 4.0, 9.0], surface_type="cylinder", cylinder=round_)
    side = {"kind": "cylinder", "origin": (0.0, 0.0, 20.0), "axis": (0.0, 0.0, -2.0), "radius": 4.0}
    engine = _Engine([wall, tab])
    _run(engine, surfaces=({**side, "span": (8.0, 14.0)},))
    assert engine.moved[0][1]["faces"] == [[0.0, 4.0, 9.0]]
    with pytest.raises(Unsupported, match="2 faces of Body1"):
        _run(_Engine([wall, tab]), surfaces=(side,))
