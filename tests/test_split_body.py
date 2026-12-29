"""Split Body along a plane: CADIR 11 resolves the target, the plane and the pieces it leaves."""

import pytest
from test_cadir11 import _xyz, body, document, feature, fid, picked

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.bodies import map_split_body
from f3d2solidcraft.model import BodyOp, Design, Feature
from f3d2solidcraft.reader.cadir import parse_cadir

DATUM_F = fid("Plane", 1, 40)
SPLIT_F = fid("Split", 1, 41)


def _line(n: int, z: float) -> tuple[dict, dict]:
    curve = {
        "id": f"c{n}",
        "geometry": {
            "kind": "solved",
            "value": {"kind": "line", "origin": _xyz(0, 0, z), "direction": _xyz(1, 0, 0)},
        },
    }
    return curve, {"id": f"e{n}", "carrier": {"curve": f"c{n}", "param_range": [0.0, 4.0]}}


def _pieces() -> dict:
    """Two bodies left by the split: body 1 with an edge at z = 5, body 2 with one at z = -5."""
    (c1, e1), (c2, e2) = _line(1, 5.0), _line(2, -5.0)
    return {
        "bodies": [body(1), body(2)],
        "regions": [{"id": "r1", "body": "f3d:brep:entity#1"}, {"id": "r2", "body": "f3d:brep:entity#2"}],
        "shells": [{"id": "s1", "region": "r1"}, {"id": "s2", "region": "r2"}],
        "faces": [
            {"id": "f1", "shell": "s1", "loops": {"kind": "unspecified", "loops": ["l1"]}},
            {"id": "f2", "shell": "s2", "loops": {"kind": "unspecified", "loops": ["l2"]}},
        ],
        "loops": [
            {"id": "l1", "boundary": {"kind": "ring", "coedges": ["k1"]}},
            {"id": "l2", "boundary": {"kind": "ring", "coedges": ["k2"]}},
        ],
        "coedges": [{"id": "k1", "edge": "e1"}, {"id": "k2", "edge": "e2"}],
        "edges": [e1, e2],
        "curves": [c1, c2],
    }


def _split_doc(tool_target: dict) -> dict:
    datum = {
        "element": {
            "kind": "plane",
            "value": {
                "resolved": {"origin": _xyz(0, 0, 1), "normal": _xyz(0, 0, 1), "x_axis": _xyz(1, 0, 0)}
            },
        }
    }
    split = {
        "mode": {
            "kind": "by_tools",
            "targets": picked("body", "f3d:brep:entity#1"),
            "tools": {
                "kind": "plane",
                "inputs": [
                    {
                        "role": {"subject": "whole", "relation": {"kind": "coincident"}},
                        "reference": {
                            "kind": "picks",
                            "value": {
                                "at": {"kind": "input"},
                                "picks": {"kind": "named", "value": [{"target": tool_target}]},
                            },
                        },
                    }
                ],
                "after": [],
                "resolved_in": {},
            },
            "kept": {"kind": "all", "value": {"form": "bodies"}},
        },
        "source_settings": {
            "f3d:extend_splitting_tool": {"kind": "bool", "value": {"kind": "literal", "value": True}}
        },
    }
    doc = document(
        [feature(DATUM_F, "Plane1", "datum", datum), feature(SPLIT_F, "Split1", "split", split)],
        geometry=_pieces(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": SPLIT_F}}}
    ]
    return doc


def test_a_split_by_a_datum_plane_reads_its_target_the_plane_and_a_point_of_each_piece():
    split = parse_cadir(_split_doc({"kind": "datum", "value": {"feature": DATUM_F}})).features[1]
    op = split.body_op
    assert (split.definition_kind, op.tool_kind, op.targets) == (
        "split_body",
        "plane",
        ("f3d:brep:entity#1",),
    )
    assert op.tool_frame == ((0.0, 0.0, 1.0), (0.0, 0.0, 1.0))
    assert op.pieces == (("f3d:brep:entity#1", (2.0, 0.0, 5.0)), ("f3d:brep:entity#2", (2.0, 0.0, -5.0)))


def test_a_split_by_an_origin_plane_reads_that_plane():
    op = parse_cadir(_split_doc({"kind": "principal", "value": {"entity": "xz_plane"}})).features[1].body_op
    assert op.tool_frame == ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0))


class _Engine:
    def __init__(self, created):
        self.created, self.calls = created, []

    def execute(self, command, params):
        self.calls.append((command, params))
        return {"changed_bodies": ["Body1"], "created_bodies": self.created}


def _run(engine, pieces=(("b1", (2.0, 0.0, 5.0)), ("b2", (2.0, 0.0, -5.0))), names=None):
    op = BodyOp(
        kind="split_body",
        operand_kind="resolved",
        operand_bodies=1,
        tool_kind="plane",
        targets=("b1",),
        tool_frame=((0.0, 0.0, 1.0), (0.0, 0.0, 1.0)),
        pieces=pieces,
    )
    feature = Feature(
        ordinal=3,
        name="Split1",
        tag="Split",
        definition_kind="split_body",
        suppressed=False,
        outputs=("b1", "b2"),
        body_op=op,
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    ctx = Context(engine, design, {}, {}, {}, dict(names or {"b1": "Body1"}), {})
    return map_split_body(feature, ctx), ctx


def test_the_target_keeps_its_name_on_its_own_piece_and_the_new_piece_takes_the_other_id():
    engine = _Engine(["Body2"])
    warnings, ctx = _run(engine)
    ((command, params),) = engine.calls
    assert command == "solid.split_body"
    assert params == {
        "body": "Body1",
        "plane": {"origin": [0.0, 0.0, 1.0], "normal": [0.0, 0.0, 1.0]},
        "keep_name_at": [2.0, 0.0, 5.0],
        "name": "Split1",
    }
    assert warnings == [] and ctx.body_names == {"b1": "Body1", "b2": "Body2"}


def test_a_split_whose_pieces_are_not_two_with_a_point_each_is_refused_before_any_command():
    engine = _Engine(["Body2"])
    with pytest.raises(Unsupported, match="one point on each of two pieces"):
        _run(engine, pieces=(("b1", (2.0, 0.0, 5.0)), ("b2", None)))
    assert engine.calls == []


def test_a_split_that_makes_more_pieces_than_the_file_is_refused():
    with pytest.raises(Unsupported, match="made 2 new bodies where the file has one"):
        _run(_Engine(["Body2", "Body3"]))


def test_a_split_of_a_body_not_rebuilt_is_refused():
    with pytest.raises(Unsupported, match="not rebuilt natively"):
        _run(_Engine(["Body2"]), names={"b9": "Body9"})
