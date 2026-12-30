"""Surface Patch and Surface Stitch: what CADIR 11 resolves for each, and the commands they become."""

import dataclasses
import math

import pytest
from test_cadir11 import (
    _face_geometry,
    _xyz,
    body,
    document,
    feature,
    fid,
    literal,
    param,
    parameter,
    picked,
)

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.surface import map_patch, map_stitch
from f3d2solidcraft.model import Design, Feature, Patch, Stitch
from f3d2solidcraft.reader.cadir import parse_cadir

SHEET_F, PATCH_F, STITCH_F = fid("Extrude", 1, 50), fid("SurfacePatch", 1, 51), fid("SurfaceStitch", 1, 52)
ONE, TWO, THREE = (f"f3d:brep:entity#{n}" for n in (1, 2, 3))


def _after(ident: str) -> dict:
    return {"kind": "after", "value": {"kind": "feature", "value": ident}}


def _patch(**over) -> dict:
    segment = {"curve": picked("edge", "e9"), "condition": {"kind": "tangent", "value": {}}}
    return {
        "bounds": {"kind": "loops", "outer": [segment], "inner": []},
        "output": {"solid": "sheet", "boolean": {"kind": "new_body"}},
        **over,
    }


def _patch_doc(patch: dict, surface: str = "plane") -> dict:
    """Body 1 before the patch, whose circular edge e9 it closes; body 2, one face, after it."""
    geometry = _face_geometry()
    geometry["bodies"].append({**body(2), "kind": "sheet"})
    geometry["regions"].append({"id": "r2", "body": TWO})
    geometry["shells"].append({"id": "s2", "region": "r2"})
    geometry["faces"].append({"id": "f2", "shell": "s2", "surface": "u2", "loops": {}})
    value = {"kind": surface, "origin": _xyz(0, 0, 7), "normal": _xyz(0, 0, 1), "u_axis": _xyz(1, 0, 0)}
    geometry["surfaces"].append({"id": "u2", "geometry": {"kind": "solved", "value": value}})
    before = {
        "id": "ev1",
        "of": {"kind": "state", "value": _after(SHEET_F)},
        "content": {
            "base": {"kind": "current", "value": _after(PATCH_F)},
            "delta": {
                "removed": [{"kind": "body", "value": TWO}, {"kind": "face", "value": "f2"}],
                "records": {},
            },
        },
    }
    doc = document(
        [
            feature(SHEET_F, "Extrude1", "native", {}),
            feature(PATCH_F, "SurfacePatch1", "patch", patch),
        ],
        geometry=geometry,
        evaluations=[before],
    )
    doc["design"]["scopes"][0]["current"] = [{"at": _after(PATCH_F)}]
    return doc


def _read_patch(patch: dict, surface: str = "plane") -> Patch:
    f = parse_cadir(_patch_doc(patch, surface)).features[1]
    assert (f.definition_kind, f.outputs) == ("patch", (TWO,))
    return f.patch


def test_a_patch_reads_points_along_each_edge_its_body_and_the_face_it_made():
    patch = _read_patch(_patch())
    (along,) = patch.edge_points
    assert len(along) == len(set(along)) == 16
    assert all(math.hypot(x, y) == pytest.approx(2.0) and z == 7.0 for x, y, z in along)
    assert patch == Patch("loops", (along,), (ONE,), 0, False, "plane")
    assert _read_patch(_patch(), surface="nurbs").surface == "nurbs"


def test_an_edge_the_state_does_not_hold_keeps_its_place_in_the_loop():
    segments = [{"curve": picked("edge", e)} for e in ("e9", "gone")]
    patch = _read_patch(_patch(bounds={"kind": "loops", "outer": segments, "inner": [segments]}))
    assert len(patch.edge_points) == 2 and patch.edge_points[1] == () and patch.edge_bodies[1] is None
    assert patch.inner_loops == 1


def test_a_patch_of_sketch_regions_or_through_other_geometry_says_so():
    assert _read_patch(_patch(bounds={"kind": "profile", "picks": {}})).bounds == "profile"
    assert _read_patch(_patch(passing=picked("edge", "e0"))).passing is True


def _read_stitch(kind: str = "solid", **over) -> Stitch:
    knit = {"elements": picked("body", TWO, ONE), "tolerance": param(5), "output": {"solid": "if_closed"}}
    doc = document(
        [feature(STITCH_F, "SurfaceStitch1", "knit", {**knit, **over})],
        parameters=[parameter(5, "d5", 0.1)],
        geometry={**_face_geometry(), "bodies": [{**body(1), "kind": kind}]},
    )
    doc["design"]["scopes"][0]["current"] = [{"at": _after(STITCH_F)}]
    (f,) = parse_cadir(doc).features
    assert f.definition_kind == "knit"
    return f.stitch


def test_a_stitch_reads_its_bodies_in_order_its_tolerance_and_what_it_leaves():
    assert _read_stitch() == Stitch((TWO, ONE), 0.1, "d5", True)
    assert _read_stitch(kind="sheet", tolerance=literal(0.2)) == Stitch((TWO, ONE), 0.2, None, False)


def test_a_stitch_with_a_body_the_file_does_not_resolve_reads_none():
    assert _read_stitch(elements={"picks": {"kind": "named", "value": [{"resolved": []}]}}).bodies == ()


class _Recorder:
    def __init__(self, reply: dict, closed: bool = True):
        self.reply, self.closed, self.calls = reply, closed, []

    def execute(self, command, params):
        self.calls.append((command, params))
        return self.reply

    def body_readings(self, names):
        return [{"name": name, "closed": self.closed} for name in names]


def _context(engine, built: dict[str, str]) -> Context:
    design = Design(source="", parameters=[], sketches={}, features=[], bodies=[])
    return Context(engine, design, {}, {}, {}, dict(built), {})


def _patch_feature(**over) -> Feature:
    patch = Patch("loops", (((1.0, 2.0, 3.0), (4.0, 5.0, 3.0)),), (ONE,), 0, False, "plane")
    return Feature(
        ordinal=1,
        name="SurfacePatch1",
        tag="SurfacePatch",
        definition_kind="patch",
        suppressed=False,
        outputs=(TWO,),
        patch=dataclasses.replace(patch, **over),
    )


def _stitch_feature(**over) -> Feature:
    return Feature(
        ordinal=2,
        name="SurfaceStitch1",
        tag="SurfaceStitch",
        definition_kind="knit",
        suppressed=False,
        outputs=(THREE,),
        stitch=dataclasses.replace(Stitch((ONE, TWO), 0.1, "d5", True), **over),
    )


def test_a_flat_patch_is_one_command_on_the_edges():
    engine = _Recorder({"created_bodies": ["Body2"]})
    ctx = _context(engine, {ONE: "Body1"})
    assert map_patch(_patch_feature(), ctx) == []
    params = {"body": "Body1", "edges": [[1.0, 2.0, 3.0], [4.0, 5.0, 3.0]], "name": "SurfacePatch1"}
    assert engine.calls == [("surface.patch", params)]
    assert ctx.body_names[TWO] == "Body2"


@pytest.mark.parametrize(
    ("over", "said"),
    [
        ({"bounds": "profile"}, "bounded by a 'profile'"),
        ({"inner_loops": 1}, "1 inner boundary"),
        ({"passing": True}, "passes through other geometry"),
        ({"edge_points": ((),)}, "does not resolve every edge"),
        ({"edge_points": ()}, "does not resolve every edge"),
        ({"surface": "nurbs"}, "the file's patch is a nurbs, not a plane"),
        ({"surface": None}, "does not give"),
        ({"edge_bodies": (ONE, TWO)}, "lie on 2 bodies"),
        ({"edge_bodies": (TWO,)}, "was not rebuilt"),
    ],
)
def test_a_patch_that_is_not_settled_is_refused_before_the_engine(over, said):
    engine = _Recorder({})
    with pytest.raises(Unsupported, match=said):
        map_patch(_patch_feature(**over), _context(engine, {ONE: "Body1"}))
    assert engine.calls == []


def test_a_stitch_follows_its_tolerance_parameter_and_ends_the_bodies_it_sews():
    engine = _Recorder({"changed_bodies": ["Body1"], "removed_bodies": ["Body2"]})
    ctx = _context(engine, {ONE: "Body1", TWO: "Body2"})
    ctx.param_names["d5"], ctx.param_values["d5"] = "fusion_d5", (0.1, "mm")
    assert map_stitch(_stitch_feature(), ctx) == []
    ((command, params),) = engine.calls
    assert command == "surface.stitch"
    assert params == {
        "bodies": ["Body1", "Body2"],
        "tolerance": "fusion_d5",
        "allow_open": False,
        "name": "SurfaceStitch1",
    }
    assert ctx.body_names == {THREE: "Body1"}


def test_a_stitch_without_a_parameter_keeps_the_number():
    engine = _Recorder({"changed_bodies": ["Body1"]})
    map_stitch(_stitch_feature(tolerance_param=None), _context(engine, {ONE: "Body1", TWO: "Body2"}))
    assert engine.calls[0][1]["tolerance"] == "0.1 mm"


@pytest.mark.parametrize(
    ("over", "built", "said"),
    [
        ({"bodies": ()}, (ONE, TWO), "resolves 0 of the bodies"),
        ({"tolerance": None}, (ONE, TWO), "tolerance"),
        ({"solid": None}, (ONE, TWO), "the one body it leaves"),
        ({}, (ONE,), "1 of the 2 bodies this stitch sews together were not rebuilt"),
    ],
)
def test_a_stitch_that_is_not_settled_is_refused_before_the_engine(over, built, said):
    engine = _Recorder({})
    with pytest.raises(Unsupported, match=said):
        map_stitch(_stitch_feature(**over), _context(engine, {b: b for b in built}))
    assert engine.calls == []


def test_a_stitch_that_does_not_close_as_the_file_s_does_is_refused():
    engine = _Recorder({"changed_bodies": ["Body1"]}, closed=False)
    with pytest.raises(Unsupported, match="left an open body where the file has a solid"):
        map_stitch(_stitch_feature(), _context(engine, {ONE: "Body1", TWO: "Body2"}))


def test_two_patches_and_a_stitch_close_a_tube_into_a_solid(tools, tmp_path):
    """On the engine: an open cylinder of radius 10 and height 20, its two rims patched and sewn."""
    with Engine(tools.solidcraft_cli, [tmp_path]) as engine:
        engine.new_design("tube")
        engine.execute("sketch.create", {"plane": "XY", "name": "Rim"})
        engine.execute("sketch.circle.center", {"center": [0, 0], "radius": 10})
        engine.execute("sketch.finish", {})
        tube = engine.execute("surface.extrude", {"sketch": "Rim", "distance": 20})["created_bodies"][0]
        ctx = _context(engine, {ONE: tube})
        caps = ("f3d:brep:entity#4", "f3d:brep:entity#5")
        for z, cap in zip((0.0, 20.0), caps):
            rim = _patch_feature(edge_points=(((-10.0, 0.0, z), (0.0, 10.0, z)),))
            map_patch(dataclasses.replace(rim, outputs=(cap,)), ctx)
        map_stitch(_stitch_feature(bodies=(ONE, *caps), tolerance_param=None), ctx)
        (solid,) = engine.body_readings([ctx.body_names[THREE]])
        assert engine.body_names() == [solid["name"]]
    assert solid["closed"] is True and solid["faces"] == 3
    assert solid["volume_mm3"] == pytest.approx(6283.185307, rel=1e-6)
