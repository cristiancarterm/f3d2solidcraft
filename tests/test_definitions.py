"""What Fusion states of the features the file leaves opaque, laid over the file and built.

Synthetic records: a design of a few squares, and the sidecar `scripts/fusion_definitions.py` would
write for it.
"""

import dataclasses
import json
import math

import pytest

from f3d2solidcraft import definitions
from f3d2solidcraft.engine import Engine
from f3d2solidcraft.geometry import polygon_area, polygon_centroid
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.extrude import map_extrude, picking
from f3d2solidcraft.mappers.loft import map_loft
from f3d2solidcraft.mappers.params import add_parameters
from f3d2solidcraft.mappers.picks import _same_place
from f3d2solidcraft.mappers.revolve import map_revolve
from f3d2solidcraft.mappers.sketch import _draw_text, _text_box, build_sketch
from f3d2solidcraft.model import (
    BoundaryUse,
    Design,
    Extrude,
    Feature,
    Frame,
    FusionPick,
    Lift,
    Loft,
    LoftSection,
    Parameter,
    ProjectionSource,
    RegionPick,
    Sketch,
    SketchConstraint,
    SketchDimension,
    SketchEntity,
    StandsOn,
    Stop,
    Turn,
)

FRAME = Frame((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))


def _square(name, x, y, side) -> list[SketchEntity]:
    corners = [(x, y), (x + side, y), (x + side, y + side), (x, y + side)]
    return [
        SketchEntity(f"{name}{i}", "line", False, {"start": dict(zip("uv", a)), "end": dict(zip("uv", b))})
        for i, (a, b) in enumerate(zip(corners, corners[1:] + corners[:1]))
    ]


def _sketch(sid, *entities, z=0.0) -> Sketch:
    frame = dataclasses.replace(FRAME, origin=(0.0, 0.0, z))
    return Sketch(id=sid, frame=frame, entities=tuple(entities), profiles=(), constraints=())


def _feature(ordinal, name, kind, outputs=(), **more) -> Feature:
    return Feature(ordinal, name, kind.title(), kind, False, tuple(outputs), **more)


def _item(index, name, kind) -> dict:
    return {"index": index, "name": name, "type": kind}


def _region(index, x, y, side) -> dict:
    corners = [[x, y], [x + side, y], [x + side, y + side], [x, y + side]]
    curves = [{"points": [a, b]} for a, b in zip(corners, corners[1:] + corners[:1])]
    return {
        "kind": "region",
        "sketch": {"index": index},
        "area": side * side,
        "loops": [{"outer": True, "curves": curves}],
    }


def _plane(index, name, z=0.0, texts=()) -> dict:
    return {
        "index": index,
        "name": name,
        "origin": [0.0, 0.0, z],
        "x": [1.0, 0.0, 0.0],
        "y": [0.0, 1.0, 0.0],
        "texts": list(texts),
    }


def _distance(value, parameter=None) -> dict:
    amount = {"expression": f"{value} mm", "value": value, "parameter": parameter}
    return {"kind": "distance", "distance": amount}


def _extrude(**more) -> Extrude:
    fields = {
        "profile_kind": "sketch",
        "sketch": "a",
        "profiles": (),
        "op": "new_body",
        "reversed": False,
        "extent_kind": "one_sided",
        "length_mm": 5.0,
        "termination": "blind",
    }
    return Extrude(**{**fields, **more})


def _design(extrude=None, sketches=None, kind="extrude", outputs=("b",)) -> Design:
    sketches = sketches or [_sketch("a", *_square("a", 0, 0, 10), *_square("c", 20, 0, 6))]
    features = [_feature(i, f"Sketch{i + 1}", "sketch", sketch=s.id) for i, s in enumerate(sketches)]
    features.append(_feature(len(features), "Extrude1", kind, outputs, extrude=extrude))
    return Design("", [], {s.id: s for s in sketches}, features, [])


def _sidecar(record, sketches=1, **more) -> dict:
    names = [f"Esquisse{i + 1}" for i in range(sketches)]
    return {
        "format": definitions.FORMAT,
        "version": definitions.VERSION,
        "timeline": [
            *(_item(i, n, "Sketch") for i, n in enumerate(names)),
            _item(sketches, "Extrusion1", more.pop("type", "ExtrudeFeature")),
        ],
        "sketches": more.pop("planes", None) or [_plane(i, n) for i, n in enumerate(names)],
        "features": [
            {
                "index": sketches,
                "kind": "extrude",
                "operation": "new_body",
                "start": {"kind": "profile_plane"},
                "sides": [_distance(5.0)],
                "tapers": [],
                **record,
            }
        ],
    }


def _context(eng, design) -> Context:
    ctx = Context(eng, design, {}, {}, {}, {}, {})
    for f in design.features:
        if f.sketch:
            build_sketch(design.sketches[f.sketch], f.name, ctx)
    return ctx


def test_a_profile_the_file_leaves_opaque_is_the_region_fusion_names(tools, tmp_path):
    design = definitions.overlay(_design(_extrude()), _sidecar({"profiles": [_region(0, 20, 0, 6)]}))
    feature = design.features[-1]
    assert feature.from_fusion == ("the 1 profile(s)",)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        warnings = map_extrude(feature, _context(eng, design))
        (body,) = eng.measure()["bodies"]
    assert body["volume_mm3"] == pytest.approx(6 * 6 * 5)
    assert "Fusion's own" in " ".join(warnings)


def test_profiles_of_two_sketches_are_one_body(tools, tmp_path):
    """Fusion takes profiles of several sketches in one extrude; the engine takes one sketch each."""
    sketches = [_sketch("a", *_square("a", 0, 0, 10)), _sketch("d", *_square("d", 10, 0, 10))]
    record = {"profiles": [_region(0, 0, 0, 10), _region(1, 10, 0, 10)]}
    design = definitions.overlay(_design(_extrude(sketch=None), sketches), _sidecar(record, sketches=2))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        ctx = _context(eng, design)
        map_extrude(design.features[-1], ctx)
        (body,) = eng.measure()["bodies"]
        names = list(eng.timeline_names().values())
    assert body["volume_mm3"] == pytest.approx(20 * 10 * 5)
    assert ctx.body_names == {"b": body["name"]}
    assert names[-2:] == ["Extrude1", "Extrude1 (2)"]


def test_a_face_and_a_region_beside_it_are_one_new_body(tools, tmp_path):
    """The face of a body and a region of the sketch on it, 4 mm up from both, in one new body."""
    sketch = _sketch("a", *_square("a", 10, 0, 10), z=5.0)
    face = {"kind": "face", "point": [5.0, 5.0, 5.0], "body": "Corps1"}
    face["surface"] = {"kind": "plane", "origin": [0.0, 0.0, 5.0], "normal": [0.0, 0.0, 1.0]}
    record = {"profiles": [face, _region(0, 10, 0, 10)], "sides": [_distance(4.0)]}
    sidecar = _sidecar(record, planes=[_plane(0, "Esquisse1", z=5.0)])
    ours = _extrude(profile_kind="native", sketch=None, length_mm=4.0)
    design = definitions.overlay(_design(ours, [sketch]), sidecar)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        # Two bodies share the face: the file names one of them.
        for _ in range(2):
            eng.execute("solid.box", {"length": 10, "width": 10, "height": 5, "corner": [0, 0, 0]})
        named, _other = eng.body_names()
        ctx = _context(eng, design)
        ctx.body_names["base"] = named
        map_extrude(design.features[-1], ctx)
        made = next(b for b in eng.measure()["bodies"] if b["name"] == ctx.body_names["b"])
    assert made["volume_mm3"] == pytest.approx(20 * 10 * 4)
    assert (made["bbox"]["min"][2], made["bbox"]["max"][2]) == pytest.approx((5.0, 9.0))


def _tops(ways=(1.0, 1.0)) -> list[dict]:
    """The top faces of two posts, 5 mm up."""
    return [
        {
            "kind": "face",
            "point": [x, 5.0, 5.0],
            "surface": {"kind": "plane", "origin": [0.0, 0.0, 5.0], "normal": [0.0, 0.0, way]},
        }
        for x, way in zip((5.0, 35.0), ways)
    ]


@pytest.mark.parametrize(("length", "operation", "left"), [(-2.0, "cut", 3.0), (2.0, "join", 7.0)])
def test_faces_of_a_body_are_a_profile_without_any_sketch(tools, tmp_path, length, operation, left):
    """Two faces cut 2 mm down or raised 2 mm, by the parameter Fusion names."""
    record = {"profiles": _tops(), "sides": [_distance(length, "d1")], "operation": operation}
    ours = _extrude(profile_kind="native", sketch=None, op=operation, length_mm=None, termination="unread")
    ours = dataclasses.replace(ours, extent_kind="unknown", target_bodies=("b",))
    design = definitions.overlay(_design(ours), _sidecar(record))
    design.parameters.append(Parameter("d1", f"{length} mm", "AlongDistance", "mm", length))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("solid.box", {"length": 40, "width": 10, "height": 2, "corner": [0, 0, 0]})
        ctx = Context(eng, design, {}, {}, {}, {"b": eng.body_names()[0]}, {})
        for x in (0, 30):
            post = {"length": 10, "width": 10, "height": 3, "corner": [x, 0, 2]}
            eng.execute("solid.box", {**post, "operation": "join", "targets": eng.body_names()})
        add_parameters(ctx)
        map_extrude(design.features[-1], ctx)
        volumes = [eng.measure()["bodies"][0]["volume_mm3"]]
        eng.execute("parameters.change", {"changes": {"fusion_d1": f"{length / 2} mm"}})
        volumes.append(eng.measure()["bodies"][0]["volume_mm3"])
    assert volumes == pytest.approx([800 + 200 * (left - 2), 800 + 200 * (left - length / 2 - 2)])


def test_faces_that_look_two_ways_are_no_profile():
    record = {"profiles": _tops((1.0, -1.0)), "sides": [_distance(2.0)]}
    design = definitions.overlay(_design(_extrude(profile_kind="native", sketch=None)), _sidecar(record))
    assert design.features[-1].extrude.profile_kind == "native"
    assert "none of its profiles is in a sketch" in design.warnings[-1]


def test_a_face_extruded_up_to_a_plane_stops_there(tools, tmp_path):
    """A face as the profile has no sketch: the way it goes is out of its body."""
    ours = _extrude(
        profile_kind="historical_faces",
        sketch=None,
        op="join",
        length_mm=None,
        termination="to_face",
        to_face_plane=((0.0, 0.0, 9.0), (0.0, 0.0, 1.0)),
        face_points=((5.0, 5.0, 5.0),),
        face_normals=((0.0, 0.0, 1.0),),
        face_bodies=("b",),
        target_bodies=("b",),
    )
    design = _design(ours)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("solid.box", {"length": 10, "width": 10, "height": 5, "corner": [0, 0, 0]})
        ctx = Context(eng, design, {}, {}, {}, {"b": eng.body_names()[0]}, {})
        map_extrude(design.features[-1], ctx)
        (body,) = eng.measure()["bodies"]
    assert body["volume_mm3"] == pytest.approx(10 * 10 * 9)


def test_an_extrude_the_file_does_not_resolve_at_all_is_built_from_fusions_own(tools, tmp_path):
    """No operation, no profile, no extent in the file: up to a vertex one way, 2 mm the other."""
    vertex = {"type": "BRepVertex", "point": [0.0, 0.0, 7.0], "point_in_sketch": [0.0, 0.0, 7.0]}
    sides = [{"kind": "to_entity", "offset": {"value": 0.0}, "entity": vertex}, _distance(2.0)]
    record = {"profiles": [_region(0, 0, 0, 10)], "sides": sides, "solid": True}
    design = definitions.overlay(_design(kind="native"), _sidecar(record))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        map_extrude(design.features[-1], _context(eng, design))
        (body,) = eng.measure()["bodies"]
    assert (body["bbox"]["min"][2], body["bbox"]["max"][2]) == pytest.approx((-2.0, 7.0))


@pytest.mark.parametrize(("value", "reach"), [(4.0, (0.0, 4.0)), (-4.0, (-4.0, 0.0))])
def test_a_negative_distance_runs_against_the_normal(tools, tmp_path, value, reach):
    record = {"profiles": [_region(0, 0, 0, 10)], "sides": [_distance(value)], "solid": True}
    design = definitions.overlay(_design(kind="native"), _sidecar(record))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        map_extrude(design.features[-1], _context(eng, design))
        (body,) = eng.measure()["bodies"]
    assert (body["bbox"]["min"][2], body["bbox"]["max"][2]) == pytest.approx(reach)


def test_a_symmetric_length_is_half_on_each_side_and_so_is_what_stands_on_its_cap(tools, tmp_path):
    """Fusion's one parameter is the whole length: the body and the sketch on its cap follow half of it."""
    amount = {"expression": "10 mm", "value": 10.0, "parameter": "d1"}
    record = {
        "profiles": [_region(0, 0, 0, 10)],
        "sides": [{"kind": "symmetric", "distance": amount, "full_length": True}],
        "solid": True,
    }
    top = {**_level(5.0), "type": "BRepFace", "made_by": {"index": 1, "cap": "end"}}
    design, data = _standing(top)
    design.sketches["d"] = _sketch("d", *_square("d", 2, 2, 3), z=5.0)
    design.features[1] = dataclasses.replace(design.features[1], extrude=None, definition_kind="native")
    data["sketches"][1]["origin"] = [0.0, 0.0, 5.0]
    data["features"] = _sidecar(record)["features"]
    laid = definitions.overlay(design, data)
    assert laid.sketches["d"].lifted_by == (Lift("d1", 5.0, 0.5),)
    laid.parameters.append(Parameter("d1", "10 mm", "AlongDistance", "mm", 10.0))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        ctx = Context(eng, laid, {}, {}, {}, {}, {})
        add_parameters(ctx)
        build_sketch(laid.sketches["a"], "Sketch1", ctx)
        map_extrude(laid.features[1], ctx)
        build_sketch(laid.sketches["d"], "S", ctx)
        eng.execute("parameters.change", {"changes": {"fusion_d1": "16 mm"}})
        (body,) = eng.measure()["bodies"]
        height = eng.query("sketch.inspect", {"sketch": "S"})["world_plane"]["origin"][2]
    assert (body["bbox"]["min"][2], body["bbox"]["max"][2], height) == pytest.approx((-8.0, 8.0, 8.0))


def test_only_the_side_the_file_leaves_unread_is_filled():
    ours = _extrude(
        profile_kind="sketch_regions", extent_kind="two_sided", length_mm=0.0, second_termination="unread"
    )
    record = {"profiles": [], "sides": [_distance(0.0), {"kind": "through_all", "positive": False}]}
    feature = definitions.overlay(_design(ours), _sidecar(record)).features[-1]
    assert (feature.extrude.second_termination, feature.extrude.profile_kind) == (
        "through_all",
        "sketch_regions",
    )
    assert feature.from_fusion == ("where its second side stops (through all)",)


def test_what_the_file_resolves_is_never_replaced():
    ours = _extrude(profile_kind="sketch_regions", regions=((0, ()),))
    design = _design(ours)
    laid = definitions.overlay(design, _sidecar({"profiles": [_region(0, 20, 0, 6)]}))
    assert laid.features == design.features and laid.warnings == []


@pytest.mark.parametrize(
    ("record", "why"),
    [
        ({"operation": "cut"}, "as a new_body, Fusion as a cut"),
        ({"sides": [_distance(8.0)]}, "5.0 mm and Fusion 8.0 mm"),
        ({"tapers": [{"value": 3.0}]}, "tapers"),
        ({"profiles": [{**_region(0, 0, 0, 10), "sketch": {"index": 7}}]}, "the file has not"),
    ],
)
def test_a_sidecar_that_disagrees_with_the_file_is_left_aside_and_said(record, why):
    design = _design(_extrude())
    laid = definitions.overlay(design, _sidecar({"profiles": [_region(0, 0, 0, 10)], **record}))
    assert laid.features == design.features
    (said,) = laid.warnings
    assert "left as the file has it" in said and why in said


def test_a_sketch_on_another_plane_than_the_files_gives_nothing():
    design = _design(_extrude())
    planes = [_plane(0, "Esquisse1", z=3.0)]
    laid = definitions.overlay(design, _sidecar({"profiles": [_region(0, 0, 0, 10)]}, planes=planes))
    assert laid.features == design.features and "does not lie on the file's plane" in laid.warnings[0]


def test_a_region_no_engine_region_covers_is_refused(tools, tmp_path):
    design = definitions.overlay(_design(_extrude()), _sidecar({"profiles": [_region(0, 0, 0, 9)]}))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        with pytest.raises(Unsupported, match="covers 81"):
            map_extrude(design.features[-1], _context(eng, design))


def test_renamed_features_and_items_one_side_lacks_still_pair():
    """The file keeps a sketch's first name, Fusion shows the user's; one list holds an item more."""
    ours = [_feature(i, n, k) for i, (n, k) in enumerate([("Sketch1", "sketch"), ("Extrude1", "extrude")])]
    theirs = [
        _item(0, "outline", "Sketch"),
        _item(1, "Extrusion1", "ExtrudeFeature"),
        _item(2, "Extra note", "Snapshot"),
    ]
    assert definitions._pairs(ours, theirs) == {0: 0, 1: 1}
    swapped = [_item(0, "Sketch1", "ExtrudeFeature"), _item(1, "Extrude1", "ExtrudeFeature")]
    assert definitions._pairs(ours, swapped) == {1: 1}


def test_a_revolve_the_file_does_not_resolve_turns_about_fusions_line(tools, tmp_path):
    line = {"type": "SketchLine", "sketch": {"index": 0}, "line": [[0.0, 0.0, 0.0], [0.0, 9.0, 0.0]]}
    sketch = _sketch("a", *_square("a", 2, 0, 3), *_square("c", 8, 0, 1))
    record = {
        "kind": "revolve",
        "solid": True,
        "profiles": [_region(0, 2, 0, 3)],
        "axis": line,
        "extent": {"kind": "angle", "angle": {"value": 360.0}},
    }
    sidecar = _sidecar(record, type="RevolveFeature")
    design = definitions.overlay(_design(None, [sketch], kind="native"), sidecar)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        map_revolve(design.features[-1], _context(eng, design))
        (body,) = eng.measure()["bodies"]
    assert body["volume_mm3"] == pytest.approx(math.pi * (5**2 - 2**2) * 3, rel=1e-6)


def _text(content, **more) -> SketchEntity:
    geometry = {"text": content, "font": "Arial", "height": 10.0, "height_param": None, "angle": 0.0}
    return SketchEntity("t", "text", False, {**geometry, **more})


def _text_record(content, box) -> dict:
    layout = {"kind": "MultiLineTextDefinition", "horizontal": 0, "vertical": 0}
    return {"text": content, "font": "Arial", "style": 0, "layout": layout, "box": box}


def test_a_text_stays_live_where_and_as_tall_as_fusion_draws_it(tools, tmp_path):
    """Drawn as text, not as outlines: the extrude takes it by its link and follows its words."""
    sketch = _sketch("a", _text("H"), *_square("a", -5, -5, 40))
    # An Arial H is 0.7845 as wide as it is tall: Fusion's box says where and how tall.
    box = [3.0, 4.0, 3.0 + 12 * 0.78445, 16.0]
    record = {"profiles": [{"kind": "text", "sketch": {"index": 0}, "text": 0}]}
    planes = [_plane(0, "Esquisse1", texts=[_text_record("H", box)])]
    design = definitions.overlay(
        _design(_extrude(profile_kind="native", sketch=None), [sketch]), _sidecar(record, planes=planes)
    )
    assert design.features[0].from_fusion == ("the place of 1 text(s)",)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        ctx = _context(eng, design)
        map_extrude(design.features[-1], ctx)
        (body,) = eng.measure()["bodies"]
        drawn = eng.query("sketch.inspect", {"sketch": "Sketch1"})
        taken = eng.query("timeline.inspect", {"feature": "Extrude1"})["definition"]["profiles"]
    low, high = body["bbox"]["min"], body["bbox"]["max"]
    assert [low[0], low[1], high[0], high[1]] == pytest.approx(box, abs=0.02)
    (link,) = [k for k in drawn["links"] if k["kind"] == "text"]
    assert link["source"]["text"] == "H"
    assert taken == {"type": "text_regions", "links": [link["id"]]}


@pytest.mark.parametrize(
    ("words", "angle"), [("+  -", 0.0), ("SH", 0.0), ("SH", 30.0), ("- -", -20.0), ("-", 0.0)]
)
def test_a_text_is_as_tall_as_its_letters_not_as_the_box_fusion_gives_it(tools, words, angle):
    """Fusion's box turns with the text and reaches the baseline where it has a space: measured on five
    texts, level and turned."""
    turn = math.radians(angle)
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        ctx = _context(eng, _design())
        letters = {"text": words, "font": "Arial", "height": "7 mm"}
        level = _text_box(ctx, letters)
        (x0, y0), (x1, y1) = level[0], level[1]
        corners = [
            (x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn))
            for x in (x0, x1)
            for y in (min(y0, 0.0) if " " in words else y0, y1)
        ]
        us, vs = zip(*corners)
        box = (min(us) + 3, min(vs) + 4, max(us) + 3, max(vs) + 4)
        text = _text(words, height=9.8, angle=turn, layout=None, box=box)
        drawn, warnings = _draw_text(ctx, text)
        assert not warnings and drawn["at"] == pytest.approx([3, 4], abs=1e-6)
        assert eng.query("expr.evaluate", {"expression": drawn["height"]})["value"] == pytest.approx(7)


def _parametric(eng, tmp, ours, parameters, base=None):
    """An extrude of a 10 mm square at z = 20 with these parameters of its own, and how to read it."""
    sketch = _sketch("a", *_square("a", 0, 0, 10), z=20.0)
    design = _design(ours, [sketch])
    kept = [Parameter(n, x, role, unit, None) for n, role, x, unit, _ in parameters]
    owned = tuple(p.name for p in kept)
    feature = dataclasses.replace(design.features[-1], parameters=owned)
    design = dataclasses.replace(design, parameters=kept, features=[design.features[0], feature])
    ctx = Context(eng, design, {}, {}, {}, dict(base or {}), {})
    for name, _, expression, unit, value in parameters:
        eng.execute("parameters.add", {"name": name, "expression": expression, "unit": unit})
        ctx.param_names[name], ctx.param_values[name] = name, (value, unit)
    build_sketch(sketch, "Sketch1", ctx)
    map_extrude(feature, ctx)
    name = ctx.body_names["b"]
    return lambda: next(b["bbox"] for b in eng.measure()["bodies"] if b["name"] == name)


def test_a_taper_at_zero_is_the_parameter_fusion_keeps_for_it(tools, tmp_path):
    ours = _extrude(profile_kind="sketch", distance_param="deep")
    parameters = [("deep", "AlongDistance", "5 mm", "mm", 5.0), ("slope", "TaperAngle", "0 deg", "deg", 0.0)]
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        box = _parametric(eng, tmp_path, ours, parameters)
        assert box()["max"][0] == pytest.approx(10.0)
        eng.execute("parameters.change", {"name": "slope", "expression": "45 deg"})
        assert box()["max"][0] == pytest.approx(15.0)


def test_an_extrude_up_to_a_face_follows_the_face_and_its_offset(tools, tmp_path):
    """Written as the distance it is today, it stayed there when the face it stops at moved."""
    plane = ((0.0, 0.0, 5.0), (0.0, 0.0, 1.0))
    ours = _extrude(termination="to_face", length_mm=None, to_face_plane=plane, reversed=True)
    parameters = [("past", "Side1Offset", "0 mm", "mm", 0.0), ("slope", "TaperAngle", "0 deg", "deg", 0.0)]
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "h", "expression": "5 mm", "unit": "mm"})
        # Beside the profile, not under it: the face's plane is what it stops at.
        eng.execute("solid.box", {"length": 10, "width": 10, "height": "h", "corner": [30, 0, 0]})
        box = _parametric(eng, tmp_path, ours, parameters, {"base": eng.body_names()[0]})
        assert box()["min"][2] == pytest.approx(5.0)
        eng.execute("parameters.change", {"name": "h", "expression": "8 mm"})
        assert box()["min"][2] == pytest.approx(8.0)
        # The face looks back at the extrude: the offset, counted out of its body, stops short of it.
        eng.execute("parameters.change", {"name": "past", "expression": "1 mm"})
        assert box()["min"][2] == pytest.approx(9.0)


def test_two_sides_that_stop_the_other_way_round_follow_each_its_own(tools, tmp_path):
    """The first side stops under the sketch at a vertex, the second over it at a face that looks up."""
    ours = _extrude(
        extent_kind="two_sided",
        termination="to_face",
        length_mm=None,
        to_face_plane=((30.0, 0.0, 5.0), (0.0, 0.0, 1.0)),
        second_termination="to_face",
        second_to_face_plane=((55.0, 5.0, 26.0), (0.0, 0.0, 1.0)),
        stops=(Stop((30.0, 0.0, 5.0), 1), Stop((55.0, 5.0, 26.0), 1)),
    )
    parameters = [("one", "Side1Offset", "0 mm", "mm", 0.0), ("two", "Side2Offset", "0 mm", "mm", 0.0)]
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("solid.box", {"length": 10, "width": 10, "height": 5, "corner": [30, 0, 0]})
        eng.execute("solid.box", {"length": 10, "width": 10, "height": 26, "corner": [50, 0, 0]})
        box = _parametric(eng, tmp_path, ours, parameters, dict(zip("xy", eng.body_names())))

        def limits():
            return box()["min"][2], box()["max"][2]

        assert limits() == pytest.approx((5.0, 26.0))
        # From a vertex it counts along the sketch's normal, though this side runs against it.
        eng.execute("parameters.change", {"name": "one", "expression": "1 mm"})
        assert limits() == pytest.approx((6.0, 26.0))
        eng.execute("parameters.change", {"name": "two", "expression": "2 mm"})
        assert limits() == pytest.approx((6.0, 28.0))


def test_what_a_side_stops_at_is_kept_with_the_way_the_face_looks():
    plane = ((0.0, 0.0, 5.0), (0.0, 0.0, 1.0))
    ours = _extrude(profile_kind="sketch_regions", termination="to_face", length_mm=None, to_face_plane=plane)
    face = {"type": "BRepFace", "point_in_sketch": [1.0, 2.0, 5.0], "outward_in_sketch": [0.0, 0.0, -1.0]}
    corner = {"type": "BRepVertex", "point_in_sketch": [1.0, 2.0, 5.0]}
    leaning = {**face, "outward_in_sketch": [0.0, 0.6, 0.8]}
    for entity, stop in (
        (face, Stop((1.0, 2.0, 5.0), -1)),
        (corner, Stop((1.0, 2.0, 5.0), 1)),
        (leaning, None),
        ({"type": "BRepFace", "point_in_sketch": [1.0, 2.0, 5.0]}, None),
    ):
        design = _design(ours, [_sketch("a", *_square("a", 0, 0, 10))])
        record = {"operation": "new_body", "sides": [{"kind": "to_entity", "entity": entity}]}
        laid = definitions.overlay(design, _sidecar(record)).features[-1]
        assert laid.extrude.stops == (stop, None)
        assert laid.from_fusion == ()


def _standing(on, planes=()) -> tuple[Design, dict]:
    """A square extruded 5 mm by `d1`, and a sketch at z = 7 that stands on what `on` says."""
    sketches = [_sketch("a", *_square("a", 0, 0, 10)), _sketch("d", *_square("d", 2, 2, 3), z=7.0)]
    base = _feature(1, "Extrude1", "extrude", ("b",), extrude=_extrude(distance_param="d1"))
    features = [_feature(0, "Sketch1", "sketch", sketch="a"), base]
    features.append(_feature(2, "Sketch2", "sketch", sketch="d"))
    design = Design("", [], {s.id: s for s in sketches}, features, [])
    data = {
        "timeline": [
            _item(0, "Sketch1", "Sketch"),
            _item(1, "Extrude1", "ExtrudeFeature"),
            _item(2, "Sketch2", "Sketch"),
        ],
        "planes": list(planes),
        "sketches": [_plane(0, "Sketch1"), {**_plane(2, "Sketch2", z=7.0), "on": on}],
    }
    return design, data


def _level(z, **more) -> dict:
    surface = {"kind": "plane", "origin": [1.0, 1.0, z], "normal": [0.0, 0.0, 1.0]}
    return {"type": "ConstructionPlane", "in_root": False, "surface": surface, **more}


def _offset_plane(made_by) -> dict:
    top = {**_level(5.0), "type": "BRepFace", "made_by": made_by}
    offset = {"parameter": "d2", "value": 2.0, "expression": "2 mm"}
    return {"index": 9, "name": "Plane1", "kind": "x", "offset": offset, "base": top}


def test_a_sketch_stands_on_an_offset_plane_and_the_extrude_under_it():
    plane = _offset_plane({"index": 1, "cap": "end"})
    design, data = _standing(_level(7.0, index=9), [plane])
    laid = definitions.overlay(design, data)
    assert laid.sketches["d"].lifted_by == (Lift("d2", 2.0), Lift("d1", 5.0))
    assert laid.sketches["a"].lifted_by == ()


def test_a_sketch_on_a_region_of_another_follows_that_sketch():
    region = {"type": "Profile", "sketch": {"index": 0}}
    design, data = _standing({**_level(5.0), "type": "BRepFace", "made_by": {"index": 1, "cap": "end"}})
    data["sketches"][1]["origin"] = [0.0, 0.0, 5.0]
    design.sketches["d"] = _sketch("d", *_square("d", 2, 2, 3), z=5.0)
    assert definitions.overlay(design, data).sketches["d"].lifted_by == (Lift("d1", 5.0),)
    third = _sketch("e", *_square("e", 1, 1, 2), z=5.0)
    design.sketches["e"] = third
    design.features.append(_feature(3, "Sketch3", "sketch", sketch="e"))
    data["timeline"].append(_item(3, "Sketch3", "Sketch"))
    data["sketches"].append({**_plane(3, "Sketch3", z=5.0), "on": {**region, "sketch": {"index": 2}}})
    assert definitions.overlay(design, data).sketches["e"].lifted_by == (Lift("d1", 5.0),)


@pytest.mark.parametrize(
    ("plane", "lifted", "ground"),
    [
        # A face no extrude's cap is (a side face): the offset, then the face itself.
        (_offset_plane(None), (Lift("d2", 2.0),), StandsOn((1.0, 1.0, 5.0), (0.0, 0.0, 1.0))),
        # An offset that is not the distance between the two planes is not read as one.
        ({**_offset_plane(None), "offset": {"parameter": "d2", "value": 3.0}}, (), None),
        # A plane at an angle turns about an edge: where that edge is.
        (
            {"index": 9, "linear": {"type": "BRepEdge", "origin": [4.0, 4.0, 7.0]}},
            (),
            StandsOn((4.0, 4.0, 7.0), (0.0, 0.0, 1.0), whole=False),
        ),
        # The same with its angle: the parameter it turns by, and which way the edge runs.
        (
            {
                "index": 9,
                "linear": {"type": "BRepEdge", "origin": [4.0, 4.0, 7.0], "direction": [0.0, 2.0, 0.0]},
                "angle": {"parameter": "d2", "value": 0.0, "expression": "0 deg"},
            },
            (),
            StandsOn((4.0, 4.0, 7.0), (0.0, 0.0, 1.0), False, turn=Turn((0.0, 1.0, 0.0), "d2", 0.0)),
        ),
    ],
)
def test_a_plane_ends_on_the_body_it_stands_on(plane, lifted, ground):
    design, data = _standing(_level(7.0, index=9), [plane])
    sketch = definitions.overlay(design, data).sketches["d"]
    assert (sketch.lifted_by, sketch.stands_on) == (lifted, ground)


def test_an_offset_of_nothing_still_names_its_parameter_and_its_way():
    plane = _offset_plane({"index": 1, "cap": "end"})
    plane |= {"offset": {"parameter": "d2", "value": 0.0}, "surface": {"normal": [0.0, 0.0, -1.0]}}
    design, data = _standing(_level(5.0, index=9), [plane])
    design.sketches["d"] = _sketch("d", *_square("d", 2, 2, 3), z=5.0)
    data["sketches"][1]["origin"] = [0.0, 0.0, 5.0]
    assert definitions.overlay(design, data).sketches["d"].lifted_by == (Lift("-d2", 0.0), Lift("d1", 5.0))


@pytest.mark.parametrize("now", [0.0, 20.0])
@pytest.mark.parametrize("about", [(0.0, 1.0, 0.0), (0.0, -1.0, 0.0)])
def test_a_sketch_on_a_plane_at_an_angle_turns_with_it_and_moves_with_its_edge(tools, now, about):
    """Right-handed about the way the edge runs, whichever way the engine takes it."""

    def at(degrees, height):
        t = math.radians(degrees) * about[1]
        # 8 mm along the plane from the edge at x = 30, and 3 mm along the edge.
        return (30 - 8 * math.cos(t), 3.0, height + 8 * math.sin(t)), (math.cos(t), 0.0, -math.sin(t))

    origin, x = at(now, 10.0)
    frame = Frame(origin, (-x[2], 0.0, x[0]), x)
    ground = StandsOn((30.0, 0.0, 10.0), frame.normal, False, turn=Turn(about, "d1", now))
    sketch = dataclasses.replace(_sketch("d", *_square("d", 2, 2, 3)), frame=frame, stands_on=ground)
    design = _design(sketches=[sketch])
    design.parameters.append(Parameter("d1", f"{now} deg", "RotateAngle", "deg", now))
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "h", "expression": "10 mm"})
        eng.execute("solid.box", {"length": 30, "width": 20, "height": "h", "corner": [0, 0, 0]})
        # The file states the edge by its end, which a fillet made since has taken away.
        eng.execute("solid.fillet", {"edges": [[30, 0, 5]], "radius": 2})
        ctx = Context(eng, design, {}, {}, {}, {"b": eng.body_names()[0]}, {})
        add_parameters(ctx)
        build_sketch(sketch, "S", ctx)
        for name, value, place in (
            ("h", "12 mm", at(now, 12.0)),
            (ctx.param_names["d1"], "35 deg", at(35.0, 12.0)),
        ):
            eng.execute("parameters.change", {"name": name, "expression": value})
            there = eng.query("sketch.inspect", {"sketch": "S"})["world_plane"]
            assert there["origin"] == pytest.approx(place[0]) and there["x_dir"] == pytest.approx(place[1])


@pytest.mark.parametrize("whole", [True, False])
def test_a_sketch_on_a_side_face_moves_with_the_body(tools, tmp_path, whole):
    """The face or the edge has no parameter of its own: where it is is measured on the body."""
    frame = Frame((30.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    ground = StandsOn((30.0, 0.0, 10.0), (1.0, 0.0, 0.0), whole)
    sketch = dataclasses.replace(_sketch("d", *_square("d", 2, 2, 3)), frame=frame, stands_on=ground)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "w", "expression": "30 mm", "unit": "mm"})
        eng.execute("solid.box", {"length": "w", "width": 20, "height": 10, "corner": [0, 0, 0]})
        ctx = Context(eng, _design(sketches=[sketch]), {}, {}, {}, {"b": eng.body_names()[0]}, {})
        build_sketch(sketch, "S", ctx)
        build_sketch(dataclasses.replace(sketch, id="again"), "T", ctx)

        def places():
            return [
                eng.query("sketch.inspect", {"sketch": s})["world_plane"]["origin"][0] for s in ("S", "T")
            ]

        assert places() == pytest.approx([30.0, 30.0])
        eng.execute("parameters.change", {"name": "w", "expression": "25 mm"})
        assert places() == pytest.approx([25.0, 25.0])
    # Two sketches on one face are placed by one measure.
    assert len(ctx.levels) == 1


def test_a_sketch_moves_with_the_parameters_its_plane_follows(tools, tmp_path):
    sketch = _sketch("d", *_square("d", 2, 2, 3), z=7.0)
    sketch = dataclasses.replace(sketch, lifted_by=(Lift("d2", 2.0), Lift("d1", 5.0)))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        for name, value in (("d1", 5), ("d2", -2)):
            eng.execute("parameters.add", {"name": name, "expression": f"{value} mm", "unit": "mm"})
        names = {"d1": "d1", "d2": "d2"}
        ctx = Context(eng, _design(sketches=[sketch]), names, {}, {}, {}, {})
        # `d2` holds the opposite of the way the plane lies: it follows all the same.
        ctx.param_values.update({"d1": (5.0, "mm"), "d2": (-2.0, "mm")})
        warnings = build_sketch(sketch, "S", ctx)

        def height():
            return eng.query("sketch.inspect", {"sketch": "S"})["world_plane"]["origin"][2]

        before = height()
        eng.execute("parameters.change", {"name": "d1", "expression": "6 mm"})
        eng.execute("parameters.change", {"name": "d2", "expression": "-4 mm"})
        after = height()
    assert (before, after) == pytest.approx((7.0, 10.0))
    assert "its plane follows d2, d1" in warnings


def test_a_font_that_draws_another_outline_is_said(tools, tmp_path):
    sketch = _sketch("a", _text("H", box=(0.0, 0.0, 20.0, 10.0), layout="MultiLineTextDefinition"))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        warnings = build_sketch(sketch, "S", Context(eng, _design(sketches=[sketch]), {}, {}, {}, {}, {}))
    assert "another outline here than in Fusion" in " ".join(warnings)


def test_a_text_fusion_was_not_asked_about_leaves_its_sketch_partial(tools, tmp_path):
    sketch = _sketch("a", _text("H"), *_square("a", 0, 0, 10))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        ctx = Context(eng, _design(sketches=[sketch]), {}, {}, {}, {}, {})
        warnings = build_sketch(sketch, "S", ctx)
    assert ctx.partial_sketches == {"a"} and "gives this text no place" in " ".join(warnings)


def _nested_loft(section: LoftSection) -> tuple[Design, Feature]:
    top = _sketch("t", *_square("t", 0, 0, 10), z=20.0)
    nested = _sketch("n", *_square("o", 0, 0, 10), *_square("i", 2, 2, 6))
    above = LoftSection("sketch", "t", (RegionPick("t", tuple(BoundaryUse(f"t{i}") for i in range(4))),))
    loft = Loft((above, section), "none", 0, "new_body", False, True, False, False)
    feature = _feature(2, "Loft1", "loft", ("b",), loft=loft)
    sketches = [_feature(i, f"Sketch{i + 1}", "sketch", sketch=s) for i, s in enumerate(("t", "n"))]
    return Design("", [], {"t": top, "n": nested}, [*sketches, feature], []), feature


def test_a_loft_section_takes_the_regions_the_file_picks(tools, tmp_path):
    """The ring between two outlines and the region inside it are one outline, with no hole."""

    def ring(name):
        return tuple(BoundaryUse(f"{name}{i}") for i in range(4))

    picks = (RegionPick("n", ring("o"), (ring("i"),)), RegionPick("n", ring("i")))
    design, feature = _nested_loft(LoftSection("sketch", "n", picks))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        map_loft(feature, _context(eng, design))
        (body,) = eng.measure()["bodies"]
    assert body["volume_mm3"] == pytest.approx(10 * 10 * 20)


def test_a_loft_section_of_unknown_regions_is_refused_not_assumed(tools, tmp_path):
    design, feature = _nested_loft(LoftSection("sketch", "n"))
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        ctx = _context(eng, dataclasses.replace(design, features=design.features[:2]))
        design.sketches["n"] = dataclasses.replace(design.sketches["n"], profiles=((),))
        ctx.design = design
        with pytest.raises(Unsupported, match="holds 2 regions"):
            map_loft(feature, ctx)


def test_the_sidecar_of_a_design_is_found_by_its_name_in_a_folder(tmp_path):
    accented = tmp_path / "Pi\u00e8ce.definitions.json"
    accented.write_text(json.dumps(_sidecar({})), encoding="utf-8")
    # The disk may hold the letter as two code points and the design's own name as one.
    assert definitions.find(tmp_path, tmp_path / "Pie\u0300ce.f3d") == accented
    assert definitions.find(tmp_path, tmp_path / "other.f3d") is None
    assert definitions.load(accented)["format"] == definitions.FORMAT
    with pytest.raises(FileNotFoundError):
        definitions.find(tmp_path / "absent.json", tmp_path / "other.f3d")


@pytest.mark.parametrize("data", [{}, {"format": definitions.FORMAT, "version": 99}])
def test_a_file_that_is_no_sidecar_is_refused(tmp_path, data):
    path = tmp_path / "x.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=r"x\.json"):
        definitions.load(path)


def _measured(name, volume, high=(10.0, 10.0, 10.0), centre=(5.0, 5.0, 5.0)) -> dict:
    box = {"min": [0.0, 0.0, 0.0], "max": list(high)}
    return {"name": name, "volume_mm3": volume, "bbox": box, "center_of_mass": list(centre), "faces": 6}


@pytest.mark.parametrize(("fusion", "settled"), [(1000.0, True), (1005.0, False)])
def test_a_body_the_step_reads_off_is_settled_by_fusions_own_measure(fusion, settled):
    """The STEP reads 1005 mm3: only where Fusion itself says 1000 is the converted body the body."""
    from f3d2solidcraft.verify import compare, settle_by_fusion

    original, converted = [_measured("step", 1005.0)], [_measured("built", 1000.0)]
    v = compare(original, converted)
    assert not v.ok
    body = {
        "name": "Corps1",
        "volume": fusion,
        "centre": [5.0, 5.0, 5.0],
        "box": [[0.0] * 3, [10.0] * 3],
        "faces": 6,
    }
    said = settle_by_fusion(v, original, converted, [body])
    assert v.ok is settled and bool(said) is settled


def _line_shape(a, b) -> dict:
    return {"type": "SketchLine", "start": list(a), "end": list(b)}


def _point_shape(x, y) -> dict:
    return {"type": "SketchPoint", "at": [x, y]}


def _constrained(constraints, held=(), dimensions=(), fixed=()) -> tuple[Sketch, list[str]]:
    """A square with a point of its own on one side and an arc, given Fusion's constraints."""

    def point(name, x, y):
        return SketchEntity(name, "point", False, {"position": {"u": x, "v": y}})

    arc = {"center": {"u": 5.0, "v": 5.0}, "radius": 2.0, "start_angle": 0.0, "end_angle": math.pi}
    entities = [
        *_square("a", 0, 0, 10),
        point("p", 4.0, 0.0),
        point("q", 0.0, 0.0),
        point("q2", 0.0, 0.0),
        SketchEntity("arc", "arc", False, arc),
    ]
    typed = (SketchDimension("distance", "d3", {}),)
    sketch = dataclasses.replace(_sketch("a", *entities), constraints=tuple(held), typed_dimensions=typed)
    design = _design(_extrude(), [sketch])
    record = {
        **_plane(0, "Esquisse1"),
        "constraints": constraints,
        "dimensions": list(dimensions),
        "fixed": list(fixed),
    }
    laid = definitions.overlay(design, _sidecar({"profiles": []}, planes=[record]))
    return laid.sketches["a"], [w for w in laid.warnings if "constraint" in w]


SIDE = _line_shape((10.0, 0.0), (0.0, 0.0))  # `a0`, drawn the other way round


def test_a_constraint_only_fusion_has_joins_the_files_own():
    arc = {"type": "SketchArc", "centre": [5.0, 5.0], "radius": 2.0, "start": [3.0, 5.0], "end": [7.0, 5.0]}
    across = _line_shape((10.0, 0.0), (10.0, 10.0))
    sketch, said = _constrained(
        [
            {"type": "CoincidentConstraint", "point": _point_shape(4.0, 0.0), "entity": SIDE},
            {"type": "CoincidentConstraint", "point": _point_shape(4.0, 0.0), "entity": {"type": "origin"}},
            {"type": "TangentConstraint", "curveOne": arc, "curveTwo": SIDE},
            {
                "type": "SymmetryConstraint",
                "entityOne": SIDE,
                "entityTwo": across,
                "symmetryLine": _line_shape((0.0, 10.0), (0.0, 0.0)),
            },
            {"type": "HorizontalConstraint", "line": SIDE},
        ]
    )
    assert said == []
    assert [c.definition for c in sketch.constraints] == [
        {"kind": "coincident", "entities": ["p", "a0"]},
        {
            "kind": "coincident_loci",
            "loci": [{"kind": "entity", "entity": "p"}, {"kind": "frame", "frame": "origin"}],
        },
        {"kind": "tangent", "first": "arc", "second": "a0"},
        {
            "kind": "symmetric",
            "first": {"kind": "entity", "entity": "a0"},
            "second": {"kind": "entity", "entity": "a1"},
            "axis": "a3",
        },
        {"kind": "horizontal", "entity": "a0"},
    ]


def test_a_constraint_the_file_has_is_not_added_twice_whichever_entity_comes_first():
    held = [SketchConstraint("tangent", {"kind": "tangent", "first": "a0", "second": "a1"})]
    across = _line_shape((10.0, 0.0), (10.0, 10.0))
    sketch, _ = _constrained([{"type": "TangentConstraint", "curveOne": across, "curveTwo": SIDE}], held)
    assert list(sketch.constraints) == held


def test_a_constraint_on_an_entity_the_file_has_not_is_left_out_and_counted():
    sketch, said = _constrained(
        [
            {"type": "CoincidentConstraint", "point": _point_shape(3.0, 0.0), "entity": SIDE},
            {"type": "HorizontalConstraint", "line": _line_shape((1.0, 1.0), (2.0, 1.0))},
            # Not one of the kinds read: neither added nor counted as missed.
            {"type": "OffsetConstraint"},
        ]
    )
    assert sketch.constraints == ()
    assert len(said) == 1 and "2 constraint(s)" in said[0]


def test_points_at_one_place_are_one_point():
    """The engine joins what it draws at one place, so either of the file's two names it."""
    at = {"type": "CoincidentConstraint", "point": _point_shape(0.0, 0.0), "entity": SIDE}
    sketch, said = _constrained([at])
    assert said == [] and sketch.constraints[0].definition["entities"] == ["q", "a0"]


def test_a_dimension_fusion_only_measures_is_marked_driven():
    driven = {"type": "SketchLinearDimension", "driving": False, "parameter": "d3"}
    assert _constrained([], dimensions=[driven])[0].typed_dimensions[0].driven
    assert not _constrained([], dimensions=[{**driven, "driving": True}])[0].typed_dimensions[0].driven


def test_a_dimension_the_file_does_not_type_is_fusion_s_and_one_it_types_is_its_own():
    across = _line_shape((10.0, 0.0), (10.0, 10.0))
    arc = {"type": "SketchArc", "centre": [5.0, 5.0], "radius": 2.0, "start": [3.0, 5.0], "end": [7.0, 5.0]}
    between = {"type": "SketchLinearDimension", "entityOne": _point_shape(4.0, 0.0), "entityTwo": across}
    offset = {"type": "SketchOffsetDimension", "line": SIDE, "entityTwo": _line_shape((10, 10), (0, 10))}
    sketch, _ = _constrained(
        [],
        dimensions=[
            {**between, "parameter": "d3", "driving": True},
            {**between, "parameter": "d4", "driving": True, "orientation": 1},
            {**between, "parameter": "d5", "driving": False, "orientation": 0},
            {**offset, "parameter": "d6"},
            {"type": "SketchRadialDimension", "entity": arc, "parameter": "d7"},
            {"type": "SketchAngularDimension", "lineOne": SIDE, "lineTwo": across, "parameter": "d8"},
            {**between, "entityTwo": {"type": "origin"}, "parameter": "d9", "orientation": 0},
            {**between, "entityTwo": _line_shape((1, 1), (2, 2)), "parameter": "d10"},
        ],
    )

    def held(entity):
        return {"kind": "entity", "entity": entity}

    assert [(d.parameter, d.definition, d.driven) for d in sketch.typed_dimensions] == [
        ("d3", {}, False),
        ("d4", {"kind": "horizontal_distance", "first": held("p"), "second": held("a1")}, False),
        ("d5", {"kind": "distance", "entities": ["p", "a1"]}, True),
        ("d6", {"kind": "distance", "entities": ["a0", "a2"]}, False),
        ("d7", {"kind": "radius", "entity": "arc"}, False),
        ("d8", {"kind": "angle", "first": held("a0"), "second": held("a1")}, False),
        (
            "d9",
            {"kind": "distance_loci", "first": held("p"), "second": {"kind": "frame", "frame": "origin"}},
            False,
        ),
    ]


def test_what_fusion_holds_fixed_is_fixed():
    sketch, _ = _constrained([], fixed=[SIDE, _line_shape((1.0, 1.0), (2.0, 1.0))])
    assert [c.definition for c in sketch.constraints] == [{"kind": "fixed", "entity": "a0"}]


def test_a_sketch_on_a_round_face_moves_with_it(tools, tmp_path):
    """No straight edge lies in it: a point of its rim says how high it is."""
    ground = StandsOn((0.0, 0.0, 10.0), (0.0, 0.0, 1.0))
    sketch = dataclasses.replace(_sketch("d", *_square("d", 2, 2, 3), z=10.0), stands_on=ground)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "h", "expression": "10 mm", "unit": "mm"})
        eng.execute("solid.cylinder", {"radius": 8, "height": "h", "base": [0, 0, 0]})
        design = Design("", [], {"d": sketch}, [], [])
        ctx = Context(eng, design, {}, {}, {}, {"b": eng.body_names()[0]}, {})
        build_sketch(sketch, "Sketch1", ctx)
        eng.execute("parameters.change", {"name": "h", "expression": "12 mm"})
        plane = eng.query("sketch.inspect", {"sketch": "Sketch1"})["plane"]
    assert plane["origin"][2] == pytest.approx(12.0)


def test_two_limits_on_one_side_run_to_the_face_where_the_farther_is_one(tools, tmp_path):
    ours = _extrude(
        extent_kind="two_sided",
        length_mm=2.0,
        distance_param="near",
        second_termination="to_face",
        second_to_face_plane=((55.0, 5.0, 26.0), (0.0, 0.0, 1.0)),
    )
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "h", "expression": "26 mm", "unit": "mm"})
        eng.execute("solid.box", {"length": 10, "width": 10, "height": "h", "corner": [50, 0, 0]})
        parameters = [("near", "AlongDistance", "2 mm", "mm", 2.0)]
        box = _parametric(eng, tmp_path, ours, parameters, {"x": eng.body_names()[0]})
        assert (box()["min"][2], box()["max"][2]) == pytest.approx((22.0, 26.0))
        eng.execute("parameters.change", {"name": "h", "expression": "28 mm"})
        eng.execute("parameters.change", {"name": "near", "expression": "3 mm"})
        assert (box()["min"][2], box()["max"][2]) == pytest.approx((23.0, 28.0))


def test_a_sketch_moves_with_its_own_body_where_another_is_as_high(tools, tmp_path):
    ground = StandsOn((0.0, 0.0, 10.0), (0.0, 0.0, 1.0), body="b")
    sketch = dataclasses.replace(_sketch("d", *_square("d", 2, 2, 3), z=10.0), stands_on=ground)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "h", "expression": "10 mm", "unit": "mm"})
        eng.execute("solid.box", {"length": 9, "width": 9, "height": 10, "corner": [30, 0, 0]})
        eng.execute("solid.cylinder", {"radius": 8, "height": "h", "base": [0, 0, 0]})
        names = dict(zip(("other", "b"), eng.body_names()))
        ctx = Context(eng, Design("", [], {"d": sketch}, [], []), {}, {}, {}, names, {})
        build_sketch(sketch, "Sketch1", ctx)
        eng.execute("parameters.change", {"name": "h", "expression": "12 mm"})
        plane = eng.query("sketch.inspect", {"sketch": "Sketch1"})["plane"]
    assert plane["origin"][2] == pytest.approx(12.0)


def test_a_feature_takes_the_name_the_user_gave_it_and_keeps_a_translated_one():
    sketches = [_sketch("a", *_square("a", 0, 0, 10)), _sketch("d", *_square("d", 0, 0, 5))]
    features = [_feature(i, f"Sketch{i + 1}", "sketch", sketch=s.id) for i, s in enumerate(sketches)]
    features.insert(1, _feature(1, "Plane1", "datum_plane"))
    design = Design("", [], {s.id: s for s in sketches}, features, [])
    named = [("Esquisse1", "Sketch"), ("lid", "ConstructionPlane"), ("front panel", "Sketch")]
    data = {"timeline": [_item(i, *n) for i, n in enumerate(named)]}
    laid = definitions.overlay(design, data)
    assert [f.name for f in laid.features] == ["Sketch1", "lid", "front panel"]


def test_a_plane_turned_about_an_edge_follows_it_past_the_fillet_that_shortens_it(tools, tmp_path):
    """The edge's end is the fillet's too, and is another point once that one changes."""
    frame = Frame((30.0, 0.0, 10.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    ground = StandsOn((30.0, 18.0, 10.0), (1.0, 0.0, 0.0), whole=False)
    sketch = dataclasses.replace(_sketch("d", *_square("d", 2, 2, 3)), frame=frame, stands_on=ground)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "w", "expression": "30 mm", "unit": "mm"})
        eng.execute("parameters.add", {"name": "r", "expression": "2 mm", "unit": "mm"})
        eng.execute("solid.box", {"length": "w", "width": 20, "height": 10, "corner": [0, 0, 0]})
        (body,) = eng.body_names()
        eng.execute("solid.fillet", {"edges": [[30, 20, 5]], "body": body, "radius": "r"})
        ctx = Context(eng, Design("", [], {"d": sketch}, [], []), {}, {}, {}, {"b": body}, {})
        build_sketch(sketch, "S", ctx)
        eng.execute("parameters.change", {"name": "r", "expression": "3 mm"})
        eng.execute("parameters.change", {"name": "w", "expression": "25 mm"})
        plane = eng.query("sketch.inspect", {"sketch": "S"})["world_plane"]
    assert plane["origin"][0] == pytest.approx(25.0)


def test_two_features_of_one_name_in_fusion_are_told_apart():
    sketches = [_sketch(i, *_square(i, 0, 0, 10)) for i in "ade"]
    features = [_feature(i, f"Sketch{i + 1}", "sketch", sketch=s.id) for i, s in enumerate(sketches)]
    design = Design("", [], {s.id: s for s in sketches}, features, [])
    data = {"timeline": [_item(i, "outlet", "Sketch") for i in range(3)]}
    laid = definitions.overlay(design, data).features
    assert [f.name for f in laid] == ["outlet", "outlet (2)", "outlet (3)"]


def test_a_region_a_linked_curve_cuts_is_taken_as_it_is(tools, tmp_path):
    """Named by its number alone, the engine takes the drawn profile it is part of, whole."""
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("sketch.create", {"plane": "XY", "name": "under"})
        eng.execute("sketch.line", {"points": [[4, -5], [4, 15]]})
        eng.execute("sketch.finish", {})
        eng.execute("sketch.create", {"plane": "XY", "name": "S"})
        eng.execute("sketch.line", {"points": [[0, 0], [10, 0], [10, 10], [0, 10]], "closed": True})
        eng.execute("sketch.project", {"refs": [{"sketch": "under", "curve": "l1"}]})
        eng.execute("sketch.finish", {})
        regions = eng.query("sketch.inspect", {"sketch": "S"})["profiles"]
        index = min(range(len(regions)), key=lambda i: regions[i]["area_mm2"])
        params = {"sketch": "S", **picking([index]), "distance": "1 mm", "operation": "new"}
        eng.execute("solid.extrude", params)
        (body,) = eng.measure()["bodies"]
    assert len(regions) == 2
    assert body["volume_mm3"] == pytest.approx(40.0)


@pytest.mark.parametrize("size", [0.5, 40.0, 30000.0])
def test_a_level_is_measured_from_behind_whatever_the_body_s_size(tools, tmp_path, size):
    """A dimension has no sign: taken from a fixed place, a large body would cross it."""
    ground = StandsOn((0.0, 0.0, size), (0.0, 0.0, 1.0))
    sketch = dataclasses.replace(_sketch("d", *_square("d", 0, 0, size / 4), z=size), stands_on=ground)
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "h", "expression": f"{size} mm", "unit": "mm"})
        eng.execute("solid.box", {"length": size, "width": size, "height": "h", "corner": [0, 0, 0]})
        design = Design("", [], {"d": sketch}, [], [])
        ctx = Context(eng, design, {}, {}, {}, {"b": eng.body_names()[0]}, {})
        build_sketch(sketch, "S", ctx)
        for height in (size / 10, size * 3):
            eng.execute("parameters.change", {"name": "h", "expression": f"{height} mm"})
            at = eng.query("sketch.inspect", {"sketch": "S"})["world_plane"]["origin"][2]
            assert at == pytest.approx(height, rel=1e-6)


def test_a_region_as_large_in_another_place_is_not_the_one_picked():
    ring = ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0))
    pick = FusionPick("region", sketch="a", area=100.0, rings=(ring,))
    for off, same in ((0.0, True), (0.01, True), (0.05, False), (1.0, False)):
        assert _same_place(pick, {"centroid_sketch": [5.0 + off, 5.0]}) is same


def _bow(low, high, bulge, count) -> list[list[float]]:
    """A curve from one height to another that bulges to the right, in so many strokes."""
    at = [math.pi * i / count for i in range(count + 1)]
    return [[bulge * math.sin(t), low + (high - low) * (1 - math.cos(t)) / 2] for t in at]


def test_the_slack_of_a_curve_is_what_its_strokes_leave_beside_it():
    half = [[math.cos(math.pi * i / 12), math.sin(math.pi * i / 12)] for i in range(13)]
    beside = math.pi / 2 - 6 * math.sin(math.pi / 12)
    assert definitions._slack(half) == pytest.approx(beside, rel=0.02)
    assert definitions._slack([[0.0, 0.0], [5.0, 0.0]]) == definitions._slack([]) == 0.0


def test_a_region_drawn_coarsely_is_looked_for_as_coarsely():
    """A band bowed to one side: what its strokes miss cancels in its area, and not in its centre."""
    fine, coarse = (
        [_bow(0.0, 10.0, 4.0, n), [[x + 1.0, y] for x, y in _bow(0.0, 10.0, 4.0, n)][::-1]] for n in (2000, 4)
    )
    exact = polygon_centroid([tuple(p) for side in fine for p in side])
    ring = tuple(tuple(p) for side in coarse for p in side)
    slack = sum(definitions._slack(side) for side in coarse)
    pick = FusionPick("region", sketch="a", area=10.0, rings=(ring,), slack=slack)
    assert polygon_area(list(ring)) == pytest.approx(10.0)
    assert math.dist(polygon_centroid(list(ring)), exact) > 0.05
    assert _same_place(pick, {"centroid_sketch": list(exact)})
    assert not _same_place(pick, {"centroid_sketch": [exact[0] + 10.0, exact[1]]})


def test_a_corner_held_to_a_projected_point_is_told_from_it():
    """Both are at one place: the corner ends a side, the projected point is on no curve."""

    def point(name, derived):
        at = {"position": {"u": 10.0, "v": 10.0}}
        return SketchEntity(name, "point", False, at, derived=derived)

    entities = [*_square("a", 0, 0, 10), point("corner", False), point("vertex", True)]
    design = _design(_extrude(), [_sketch("a", *entities)])
    side = {"type": "SketchLine", "start": [10.0, 0.0], "end": [10.0, 10.0]}
    held = {
        "type": "CoincidentConstraint",
        "point": {"type": "SketchPoint", "at": [10.0, 10.0], "of": [side]},
        "entity": {"type": "SketchPoint", "at": [10.0, 10.0], "of": []},
    }
    source = {"type": "BRepVertex", "in_root": False, "point": [10.0, 10.0, 3.0]}
    data = _sidecar({"operation": "new_body"})
    data["sketches"][0] |= {"constraints": [held], "projected": [{**held["entity"], "source": source}]}
    laid = definitions.overlay(design, data).sketches["a"]
    assert [c.definition for c in laid.constraints] == [
        {"kind": "coincident", "entities": ["corner", "vertex"]}
    ]
    told = {e.id: e.source for e in laid.entities if e.source is not None}
    assert told == {"vertex": ProjectionSource("vertex", (10.0, 10.0, 3.0))}


def test_a_projected_circle_is_told_from_the_one_drawn_over_it():
    at = {"center": {"u": 5.0, "v": 5.0}, "radius": 2.0}
    circles = [SketchEntity(n, "circle", False, at, derived=n == "rim") for n in ("drawn", "rim")]
    design = _design(_extrude(), [_sketch("a", *_square("a", 0, 0, 10), *circles)])
    data = _sidecar({"operation": "new_body"})
    source = {"type": "BRepEdge", "in_root": False, "point": [3.0, 5.0, 0.0]}
    shape = {"type": "SketchCircle", "centre": [5.0, 5.0], "radius": 2.0}
    data["sketches"][0] |= {"projected": [{**shape, "source": source}]}
    laid = definitions.overlay(design, data).sketches["a"]
    told = {e.id: e.source for e in laid.entities if e.source is not None}
    assert told == {"rim": ProjectionSource("edge", (3.0, 5.0, 0.0))}


@pytest.mark.parametrize(("which", "kind"), [("Major", "major_axis"), ("Minor", "minor_axis")])
def test_a_dimension_of_an_arc_of_an_ellipse_names_the_arc(which, kind):
    arc = {
        "center": {"u": 1.0, "v": 2.0},
        "major": [1.0, 0.0],
        "radii": [4.0, 3.0],
        "range": [0.0, math.pi],
    }
    curve = SketchEntity("e", "ellipse", False, arc)
    shape = {"type": "SketchEllipticalArc", "centre": [1.0, 2.0], "start": [-3.0, 2.0], "end": [5.0, 2.0]}
    record = {"type": f"SketchEllipse{which}RadiusDimension", "ellipse": shape}
    sketch = _sketch("s", curve)
    assert definitions._dimension(sketch, record) == {"kind": kind, "entity": "e"}
    shape["end"] = [1.0, 5.0]
    assert definitions._dimension(sketch, record) is None
    # Without the arc, which Fusion can fail to give: the sketch's only one, and none of several.
    del record["ellipse"]
    assert definitions._dimension(sketch, record) == {"kind": kind, "entity": "e"}
    assert definitions._dimension(_sketch("s", curve, dataclasses.replace(curve, id="f")), record) is None
