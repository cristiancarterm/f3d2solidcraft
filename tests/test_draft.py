"""Draft: the faces of each set in the input state, its angle, the pull and the neutral plane."""

import math

import pytest
from test_cadir11 import EXTRUDE_F, _face_geometry, _xyz, document, extrude, feature, fid, parameter, pid

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.draft import map_draft
from f3d2solidcraft.model import Design, Draft, DraftSet, Feature, Parameter
from f3d2solidcraft.reader.cadir import parse_cadir

DRAFT_F = fid("Draft", 1, 90)


def _draft_doc(angle: dict) -> dict:
    faces = {
        "at": {"kind": "input"},
        "picks": {
            "kind": "rule",
            "value": {
                "terms": [],
                "excluded": [],
                "resolved": [
                    {"target": {"kind": "native", "value": {}}, "resolved": [{"kind": "face", "value": "f9"}]}
                ],
            },
        },
    }
    draft = {
        "sets": [{"faces": faces, "angle": angle}],
        "pull": {"inputs": [], "resolved": _xyz(0, 0, 1)},
        "neutral": {
            "inputs": [],
            "resolved": {"origin": _xyz(0, 0, 3), "normal": _xyz(0, 0, 1), "x_axis": _xyz(1, 0, 0)},
        },
    }
    doc = document(
        [feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])), feature(DRAFT_F, "Draft1", "draft", draft)],
        parameters=[parameter(30, "d30", math.radians(15), DRAFT_F, length=0)],
        geometry=_face_geometry(),
    )
    doc["design"]["parameters"][-1]["kind"]["value"]["angle"] = 1
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    return doc


def test_a_draft_reads_its_faces_angle_parameter_pull_and_neutral_plane():
    d = parse_cadir(_draft_doc({"kind": "one", "value": {"kind": "parameter", "value": pid(30)}})).features[1]
    assert d.definition_kind == "draft"
    (s,) = d.draft.sets
    assert (s.faces, s.face_bodies, s.angle_form, s.angle_param) == (
        ("f9",),
        ("f3d:brep:entity#1",),
        "one",
        "d30",
    )
    assert s.angle_rad == pytest.approx(math.radians(15))
    # A planar face carries a point inside it (the square from 0 to 10 at z = 3) to pick it by.
    x, y, z = s.face_surfaces[0]["inside"]
    assert s.face_surfaces[0]["kind"] == "plane" and 0 < x < 10 and 0 < y < 10 and z == 3.0
    assert (d.draft.pull, d.draft.neutral) == ((0.0, 0.0, 1.0), ((0.0, 0.0, 3.0), (0.0, 0.0, 1.0)))


def test_a_two_sided_angle_keeps_its_form_and_no_angle():
    d = parse_cadir(_draft_doc({"kind": "two", "value": {}})).features[1].draft
    assert (d.sets[0].angle_form, d.sets[0].angle_rad) == ("two", None)


CYLINDER = {"kind": "cylinder", "origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0}
FACE = {
    "index": 2,
    "point": [5.0, 0.0, 4.0],
    "surface_type": "cylinder",
    "cylinder": {"origin": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "radius": 5.0},
}


class _Engine:
    def __init__(self):
        self.calls = []

    def query(self, command, params):
        assert command == "model.faces" and params == {"body": "Body1"}
        return {"faces": [FACE]}

    def execute(self, command, params):
        self.calls.append((command, params))
        return {"changed_bodies": ["Body1"]}


def _run(engine, form="one", computed=(15.0, "deg")):
    draft = Draft(
        sets=(DraftSet(("f2",), (CYLINDER,), ("b1",), form, math.radians(15), "d30"),),
        pull=(0.0, 0.0, 1.0),
        neutral=((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    )
    feature = Feature(
        ordinal=4,
        name="Draft1",
        tag="Draft",
        definition_kind="draft",
        suppressed=False,
        outputs=("b1",),
        draft=draft,
    )
    design = Design(
        source="",
        parameters=[Parameter("d30", "15 deg", "", "deg", 15.0)],
        sketches={},
        features=[feature],
        bodies=[],
    )
    ctx = Context(engine, design, {"d30": "fusion_d30"}, {}, {}, {"b1": "Body1"}, {})
    ctx.param_values["d30"] = computed
    return map_draft(feature, ctx)


def test_each_face_is_found_by_its_surface_and_the_angle_follows_its_parameter():
    engine = _Engine()
    assert _run(engine) == []
    ((command, params),) = engine.calls
    assert command == "solid.draft"
    assert params == {
        "faces": [[5.0, 0.0, 4.0]],
        "angle": "fusion_d30",
        "neutral": {"origin": [0.0, 0.0, 0.0], "normal": [0.0, 0.0, 1.0]},
        "pull": [0.0, 0.0, 1.0],
        "body": "Body1",
        "name": "Draft1",
    }


def test_an_angle_whose_parameter_the_engine_computed_otherwise_is_given_as_a_number():
    engine = _Engine()
    _run(engine, computed=(20.0, "deg"))
    assert engine.calls[0][1]["angle"] == "15 deg"


def test_a_two_sided_draft_is_refused_before_any_command():
    engine = _Engine()
    with pytest.raises(Unsupported, match="one angle is read"):
        _run(engine, form="two")
    assert engine.calls == []
