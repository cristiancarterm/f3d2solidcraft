"""Delete Face with the faces CADIR 11 resolves, found on the rebuilt body."""

import pytest

from f3d2solidcraft.mappers import MAPPERS, Context, Unsupported
from f3d2solidcraft.model import Design, FaceMotion, Feature

# Two faces of the body on the plane z = 0: the file's point inside its own face says which.
WALL = {"kind": "plane", "origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0), "inside": (5.0, 5.0, 0.0)}
FACES = [
    {"index": 0, "point": [1.0, 1.0, 0.0], "surface_type": "plane", "plane_normal": [0.0, 0.0, -1.0]},
    {"index": 1, "point": [30.0, 1.0, 0.0], "surface_type": "plane", "plane_normal": [0.0, 0.0, -1.0]},
]


class _Engine:
    def __init__(self, faces):
        self.faces, self.ran = faces, []

    def query(self, command, params):
        return {"body": params["body"], "faces": self.faces}

    def execute(self, command, params):
        self.ran.append((command, params))
        return {"changed_bodies": ["Body1"]}


def _run(engine, surface=WALL, heal=False):
    motion = FaceMotion(
        kind="delete",
        distance_mm=None,
        faces_kind="named",
        state_faces=6,
        state_bodies=1,
        faces=("f1",),
        face_surfaces=(surface,),
        face_bodies=("b1",),
        heal=heal,
    )
    feature = Feature(
        ordinal=7,
        name="SurfaceDeleteFace1",
        tag="SurfaceDeleteFace",
        definition_kind="delete_faces",
        suppressed=False,
        outputs=("b1",),
        face_motion=motion,
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    return MAPPERS["SurfaceDeleteFace"](feature, Context(engine, design, {}, {}, {}, {"b1": "Body1"}, {}))


def test_the_face_is_picked_by_the_point_inside_it_and_left_open_as_the_file_says():
    engine = _Engine(FACES)
    _run(engine)
    ((command, params),) = engine.ran
    assert command == "face.delete"
    assert (params["faces"], params["body"], params["heal"]) == ([[5.0, 5.0, 0.0]], "Body1", False)


def test_a_plane_no_face_of_the_body_lies_on_is_refused():
    with pytest.raises(Unsupported, match="0 faces of Body1"):
        _run(_Engine(FACES), surface={**WALL, "origin": (0.0, 0.0, 4.0), "inside": (5.0, 5.0, 4.0)})


def test_deleting_every_face_left_of_a_sheet_removes_the_body_as_fusion_does():
    # Fusion lets a Delete Face take a body's last faces, and the body is gone; SolidCraft 0.75.0
    # refuses that ("select the body itself and delete it"), so the body is removed instead.
    engine = _Engine(FACES[:1])
    _run(engine, surface={**WALL, "inside": (1.0, 1.0, 0.0)})
    ((command, params),) = engine.ran
    assert command == "solid.remove" and params["bodies"] == ["Body1"]
