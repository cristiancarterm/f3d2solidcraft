"""A Fusion base feature: the B-rep the file holds right after it, imported at its place and checked."""

import dataclasses
import json
from pathlib import Path

import pytest
from test_cadir11 import EXTRUDE_F, _xyz, body, document, feature, fid

from f3d2solidcraft.mappers import Context, NoGeometry, Unsupported
from f3d2solidcraft.mappers.records import map_base_feature
from f3d2solidcraft.model import Design, Feature, FrozenPiece
from f3d2solidcraft.reader import freeze
from f3d2solidcraft.reader.cadir import parse_cadir
from f3d2solidcraft.tools import ToolFailed

BASE_F = fid("Base Feature", 1, 20)
ONE, TWO = "f3d:brep:entity#1", "f3d:brep:entity#2"


def _lump(n: int, owner: str) -> dict:
    """A lump of `owner`: one face on its own surface, with one edge between two vertices."""
    line = {"kind": "line", "origin": _xyz(0, 0, n), "direction": _xyz(1, 0, 0)}
    return {
        "regions": [{"id": f"r{n}", "body": owner, "shells": [f"s{n}"]}],
        "shells": [{"id": f"s{n}", "region": f"r{n}"}],
        "faces": [
            {
                "id": f"f{n}",
                "shell": f"s{n}",
                "surface": f"u{n}",
                "loops": {"kind": "unspecified", "loops": [f"l{n}"]},
            }
        ],
        "loops": [{"id": f"l{n}", "face": f"f{n}", "boundary": {"kind": "ring", "coedges": [f"k{n}"]}}],
        "coedges": [{"id": f"k{n}", "owner_loop": f"l{n}", "edge": f"e{n}"}],
        "edges": [
            {
                "id": f"e{n}",
                "carrier": {"curve": f"c{n}", "param_range": [0.0, 4.0]},
                "ends": {"start": f"v{n}", "end": f"v{n}"},
            }
        ],
        "vertices": [{"id": f"v{n}", "point": f"p{n}"}],
        "points": [{"id": f"p{n}", "position": _xyz(0, 0, n)}],
        "curves": [{"id": f"c{n}", "geometry": {"kind": "solved", "value": line}}],
        "surfaces": [{"id": f"u{n}", "geometry": {"kind": "solved", "value": {"kind": "unknown"}}}],
        "procedural_surfaces": [{"id": f"q{n}", "surface": f"u{n}", "definition": {"support": f"u{n}s"}}],
    }


def _geometry(bodies: list[dict], *lumps: dict) -> dict:
    out: dict = {"bodies": bodies}
    for lump in lumps:
        for arena, records in lump.items():
            out.setdefault(arena, []).extend(records)
    return out


def _doc(now: dict, then: dict, removed: list[tuple[str, str]], named: tuple[str, ...] = (ONE,)) -> dict:
    """A base feature then an extrude: `now` is the current model, `then` what the state before it adds."""
    evaluation = {
        "id": "ev1",
        "of": {"kind": "state", "value": {"kind": "after", "value": {"kind": "feature", "value": BASE_F}}},
        "content": {
            "base": {
                "kind": "current",
                "value": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}},
            },
            "delta": {"removed": [{"kind": k, "value": i} for k, i in removed], "records": then},
        },
    }
    stored = {"bodies": list(named), "tessellations": [], "origin": {"kind": "base"}}
    doc = document(
        [
            feature(BASE_F, "Base Feature1", "stored", stored),
            feature(EXTRUDE_F, "Extrude1", "extrude", {}),
        ],
        geometry=now,
        evaluations=[evaluation],
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    return doc


def _two_lumps(second_owner: str, *others: dict) -> dict:
    """Two lumps of body 1 after the base feature; after the extrude the second lies on `second_owner`."""
    now = _geometry(
        [body(1), *others, *([body(2)] if second_owner == TWO else [])], _lump(1, ONE), _lump(2, second_owner)
    )
    then = {"regions": _lump(2, ONE)["regions"]}
    return _doc(now, then, [("body", TWO)] if second_owner == TWO and not others else [])


def test_the_state_right_after_the_base_feature_is_what_it_holds():
    """The extrude adds body 2: the base feature's document is body 1 alone, without the later one."""
    doc = _doc(
        _geometry([body(1), body(2)], _lump(1, ONE), _lump(2, TWO)), {}, [("body", TWO), ("face", "f2")]
    )
    base = parse_cadir(doc).features[0]
    assert base.outputs == (ONE,)
    (piece,) = base.frozen
    assert (piece.of, piece.body, piece.faces) == (ONE, ONE, 1)
    geometry = piece.document["geometry"]
    assert {a: [r["id"] for r in records] for a, records in geometry.items() if records} == {
        "bodies": [ONE],
        "regions": ["r1"],
        "shells": ["s1"],
        "faces": ["f1"],
        "loops": ["l1"],
        "coedges": ["k1"],
        "edges": ["e1"],
        "vertices": ["v1"],
        "points": ["p1"],
        "surfaces": ["u1"],
        "curves": ["c1"],
        "procedural_surfaces": ["q1"],
    }
    assert piece.document["design"]["features"] == [] and piece.document["ir_version"] == "11"
    assert piece.document["model"]["product_definitions"][0]["bodies"] == [ONE]


def test_a_lump_a_later_feature_lets_go_carries_the_body_it_becomes():
    base = parse_cadir(_two_lumps(TWO)).features[0]
    assert base.output_shells == ()  # two shells of one body there, a body of its own each here
    assert base.outputs == (ONE,)
    assert [(p.of, p.body) for p in base.frozen] == [(ONE, ONE), (ONE, TWO)]


def test_a_lump_that_stays_keeps_its_body():
    assert [p.body for p in parse_cadir(_two_lumps(ONE)).features[0].frozen] == [ONE, ONE]


def test_a_lump_joined_into_a_body_already_standing_does_not_take_its_id():
    """Body 2 stands beside the base feature's body from the start, and the extrude joins the lump to it."""
    doc = _two_lumps(TWO, body(2))
    doc["geometry"]["bodies"] = [body(1), body(2)]
    assert [p.body for p in parse_cadir(doc).features[0].frozen] == [ONE, ONE]


def test_a_faceless_body_the_feature_does_not_name_is_not_its_output():
    cage = {"id": "cage", "kind": "sheet"}
    doc = _doc(_geometry([body(1), cage], _lump(1, ONE)), {}, [])
    assert parse_cadir(doc).features[0].outputs == (ONE,)


def _bodiless(**held) -> Feature:
    """A base feature cadmpeg gives neither a body nor a mesh for, with Fusion's own record of it."""
    stored = {"bodies": [], "tessellations": [], "origin": {"kind": "base"}}
    doc = document([{**feature(BASE_F, "Base Feature1", "stored", stored), "native_ref": "scope#1"}])
    lists = {"body_reference_records": [], "body_entity_suffixes": [], "result_records": []}
    scope = {"id": "scope#1", "base_feature_construction": {**lists, **held}, "result_sketches": [7, 8]}
    doc["native"] = {"f3d": {"design_parameter_scopes": [scope]}}
    return parse_cadir(doc).features[0]


def test_a_base_feature_that_only_holds_sketches_makes_no_geometry():
    base = _bodiless()
    assert (base.definition_kind, base.outputs, base.sketches_held) == ("base_feature", (), 2)
    with pytest.raises(NoGeometry, match="2 sketch"):
        _map(_Engine(), base)


def test_a_base_feature_whose_bodies_were_not_read_stays_opaque():
    base = _bodiless(result_records=[41])
    assert (base.definition_kind, base.sketches_held) == ("native", None)


def _report(**over) -> dict:
    measured = {
        "surface_kinds": {"plane": 6},
        "area": {"status": "measured", "value": 600.0},
        "volume": {"status": "measured", "value": 1000.0},
        "bbox": {"status": "measured", "min": _xyz(0, 0, 0), "max": _xyz(10, 10, 10)},
    }
    return {"measure": {"bodies": [{**measured, **over}]}}


def _frozen_by(monkeypatch, tmp_path, report: dict, fails: str | None = None) -> FrozenPiece:
    def run(args, timeout):
        if args[1] == fails:
            raise ToolFailed(f"cadmpeg {fails} failed")
        if args[1] == "measure":
            Path(args[args.index("--report") + 1]).write_text(json.dumps(report))
        return ""

    monkeypatch.setattr(freeze, "run_tool", run)
    base = _feature(FrozenPiece(ONE, ONE, 6, {"ir_version": "11"}))
    ((piece,),) = [f.frozen for f in freeze.freeze_base_features([base], Path("cadmpeg"), tmp_path)]
    assert not list(tmp_path.glob("*.json")) and piece.document == {}
    return piece


def test_the_lump_is_written_as_step_and_measured_from_the_file(monkeypatch, tmp_path):
    piece = _frozen_by(monkeypatch, tmp_path, _report())
    assert piece.step == tmp_path / "base-0-1.step"
    assert (piece.area, piece.volume, piece.box) == (600.0, 1000.0, ((0.0, 0.0, 0.0), (10.0, 10.0, 10.0)))


def test_an_open_body_has_no_volume_and_an_unread_surface_is_counted(monkeypatch, tmp_path):
    report = _report(volume={"status": "unavailable"}, surface_kinds={"plane": 4, "unknown": 2})
    piece = _frozen_by(monkeypatch, tmp_path, report)
    assert piece.volume is None and piece.unread_faces == 2


def test_a_lump_cadmpeg_cannot_write_says_so(monkeypatch, tmp_path):
    piece = _frozen_by(monkeypatch, tmp_path, _report(), fails="convert")
    assert piece.step is None and "convert failed" in piece.refused


CUBE = FrozenPiece(
    ONE, ONE, 6, step=Path("cube.step"), area=600.0, volume=1000.0, box=((0.0, 0.0, 0.0), (10.0, 10.0, 10.0))
)


def _feature(*pieces: FrozenPiece, outputs: tuple[str, ...] = (ONE,)) -> Feature:
    return Feature(
        ordinal=0,
        name="Base Feature1",
        tag="Base Feature",
        definition_kind="base_feature",
        suppressed=False,
        outputs=outputs,
        frozen=pieces,
    )


class _Engine:
    """Imports each STEP as one 10 mm cube, unless told otherwise."""

    def __init__(self, bodies: int = 1, **over):
        self.bodies, self.over, self.calls = bodies, over, []

    def execute(self, command, params):
        self.calls.append((command, params))
        if command == "file.insert_step":
            n = sum(c == command for c, _ in self.calls)
            return {"created_bodies": [f"Import{n}-{i}" for i in range(self.bodies)]}
        assert command == "component.move_bodies"
        return {}

    def body_readings(self, names):
        reading = {
            "area_mm2": 600.0,
            "volume_mm3": 1000.0,
            "faces": 6,
            "kernel": {"faces": 6},
            "bbox": {"min": [0.0, 0.0, 0.0], "max": [10.0, 10.0, 10.0]},
        }
        return [{**reading, **self.over, "name": name} for name in names]


def _map(engine: _Engine, base: Feature, component: object = None) -> tuple[list[str], Context]:
    design = Design(source="", parameters=[], sketches={}, features=[base], bodies=[])
    ctx = Context(engine, design, {}, {}, {}, {}, {}, active_component=component)
    return map_base_feature(base, ctx), ctx


def test_the_body_is_imported_unlinked_checked_and_put_in_the_root():
    engine = _Engine()
    warnings, ctx = _map(engine, _feature(CUBE))
    assert engine.calls == [
        ("file.insert_step", {"path": "cube.step", "name": "Base Feature1", "link": False}),
        ("component.move_bodies", {"bodies": ["Import1-0"], "component": "root"}),
    ]
    assert ctx.body_names == {ONE: "Import1-0"}
    assert "right after this feature" in warnings[0]


def test_a_component_s_base_feature_goes_into_that_component():
    engine = _Engine()
    _map(engine, _feature(CUBE), component=7)
    assert engine.calls[-1][1]["component"] == 7


def test_each_lump_is_named_for_the_body_it_becomes():
    engine = _Engine()
    warnings, ctx = _map(engine, _feature(CUBE, dataclasses.replace(CUBE, body=TWO)))
    assert ctx.body_names == {ONE: "Import1-0", TWO: "Import2-0"}
    assert "1 of them are lumps" in warnings[0]


def test_an_open_body_is_checked_without_a_volume():
    sheet = dataclasses.replace(CUBE, volume=None)
    _map(_Engine(volume_mm3=None), _feature(sheet))
    with pytest.raises(Unsupported, match="volume 1000.0 against None"):
        _map(_Engine(), _feature(sheet))


@pytest.mark.parametrize(
    ("over", "said"),
    [
        ({"volume_mm3": 1000.1}, "volume"),
        ({"area_mm2": 599.0}, "area"),
        ({"faces": 5, "kernel": {"faces": 5}}, "5 faces against 6"),
        ({"bbox": {"min": [0.0, 0.0, 0.0], "max": [10.0, 10.0, 10.1]}}, "box"),
        ({"bbox": None}, "a box could not be measured"),
    ],
)
def test_an_import_that_is_not_the_file_s_body_is_refused(over, said):
    with pytest.raises(Unsupported, match=said):
        _map(_Engine(**over), _feature(CUBE))


def test_an_import_that_comes_in_several_bodies_is_refused():
    with pytest.raises(Unsupported, match="made 2 bodies of one lump"):
        _map(_Engine(bodies=2), _feature(CUBE))


@pytest.mark.parametrize(
    ("base", "said"),
    [
        (_feature(outputs=()), "lists no body and no mesh"),
        (_feature(), "holds 0 of its 1 body"),
        (_feature(CUBE, outputs=(ONE, TWO)), "holds 1 of its 2 body"),
        (_feature(dataclasses.replace(CUBE, unread_faces=2)), "the surface of 2 of the 6 faces"),
        (_feature(dataclasses.replace(CUBE, step=None, refused="cadmpeg said no")), "cadmpeg said no"),
        (_feature(dataclasses.replace(CUBE, area=None)), "could not measure"),
        (_feature(CUBE, CUBE), "separate lumps that no later feature lets go"),
    ],
)
def test_what_the_file_does_not_settle_is_refused_before_anything_is_imported(base, said):
    engine = _Engine()
    with pytest.raises(Unsupported, match=said):
        _map(engine, base)
    assert engine.calls == []
