"""A circular pattern of faces: the faces found on the rebuilt body, about the axis the file resolves."""

import math

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.pattern import map_pattern
from f3d2solidcraft.model import Design, Feature, Parameter, Pattern

BOSS = {"kind": "plane", "origin": (0.0, 0.0, 3.0), "normal": (0.0, 0.0, 1.0), "inside": (5.0, 5.0, 3.0)}
FACES = [{"index": 2, "point": [1.0, 1.0, 3.0], "surface_type": "plane", "plane_normal": [0.0, 0.0, 1.0]}]


class _Engine:
    def __init__(self):
        self.ran = []

    def query(self, command, params):
        assert command == "model.faces"
        return {"body": params["body"], "faces": FACES}

    def execute(self, command, params):
        self.ran.append((command, params))
        return {"changed_bodies": ["Body1"]}


def _run(engine, **more):
    fields = {
        "form": "circular",
        "pattern_kind": "resolved",
        "seed_kind": "faces",
        "seed_bodies": (),
        "seed_faces": ("f9",),
        "seed_face_surfaces": (BOSS,),
        "seed_face_bodies": ("b1",),
        "axis_origin": (0.0, 1.5, 0.0),
        "axis_direction": (0.0, 1.0, 0.0),
        "count": 4.0,
        "count_param": "d8",
        "angle_rad": 2 * math.pi,
        "angle_param": "d9",
    }
    feature = Feature(
        ordinal=7,
        name="CircularPattern1",
        tag="CircularPattern",
        definition_kind="pattern",
        suppressed=False,
        outputs=("b1",),
        pattern=Pattern(**{**fields, **more}),
    )
    parameters = [Parameter("d8", "4", "", "", None), Parameter("d9", "360 deg", "", "deg", None)]
    design = Design(source="", parameters=parameters, sketches={}, features=[feature], bodies=[])
    ctx = Context(engine, design, {"d8": "fusion_d8", "d9": "fusion_d9"}, {}, {}, {"b1": "Body1"}, {})
    ctx.param_values.update({"d8": (4.0, ""), "d9": (360.0, "deg")})
    return map_pattern(feature, ctx)


def test_the_faces_are_patterned_about_the_resolved_axis_by_the_parameters_the_file_names():
    engine = _Engine()
    _run(engine)
    ((command, params),) = engine.ran
    assert command == "solid.pattern.circular"
    assert params["faces"] == [[5.0, 5.0, 3.0]] and params["body"] == "Body1"
    assert params["axis"] == {"origin": [0.0, 1.5, 0.0], "dir": [0.0, 1.0, 0.0]}
    assert (params["count"], params["angle"]) == ("fusion_d8", "fusion_d9")


def test_a_count_with_no_parameter_is_the_number_and_a_missing_axis_is_refused():
    engine = _Engine()
    _run(engine, count_param=None, angle_param=None)
    assert (engine.ran[0][1]["count"], engine.ran[0][1]["angle"]) == (4, "360 deg")
    with pytest.raises(Unsupported, match="axis"):
        _run(_Engine(), axis_origin=None)
