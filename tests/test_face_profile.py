"""An extrude whose profile is a planar face of a body: built from a point inside the face."""

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.extrude import map_extrude
from f3d2solidcraft.model import Design, Extrude, Feature


class _Engine:
    def __init__(self):
        self.extruded = []

    def execute(self, command, params):
        self.extruded.append((command, params))
        return {"created_bodies": ["Body2"]}


def _run(engine, **more):
    extrude = Extrude(
        **{
            "profile_kind": "historical_faces",
            "sketch": None,
            "profiles": (),
            "op": "new_body",
            "reversed": False,
            "extent_kind": "one_sided",
            "termination": "blind",
            "length_mm": 5.0,
            "face_points": ((5.0, 5.0, 3.0),),
            "face_normals": ((0.0, 0.0, 1.0),),
            "face_bodies": ("b1",),
            **more,
        }
    )
    feature = Feature(
        ordinal=3,
        name="Extrude2",
        tag="Extrude",
        definition_kind="extrude",
        suppressed=False,
        outputs=("b2",),
        extrude=extrude,
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    return map_extrude(feature, Context(engine, design, {}, {}, {}, {"b1": "Body1"}, {}))


def test_the_face_is_picked_by_a_point_inside_it_and_extruded_its_outward_way():
    engine = _Engine()
    _run(engine)
    ((command, params),) = engine.extruded
    assert command == "solid.extrude"
    assert (params["faces"], params["distance"], params["direction"]) == (
        [[5.0, 5.0, 3.0]],
        "5.0 mm",
        "positive",
    )
    assert "sketch" not in params
    assert params["face_body"] == "Body1"  # named, so a point on two bodies' boundary is not ambiguous


def test_faces_the_reader_could_not_draw_are_refused():
    with pytest.raises(Unsupported, match="could not draw"):
        _run(_Engine(), face_points=(), face_normals=(), face_bodies=())
