"""CADIR 11, the IR cadmpeg 0.7 writes, read into the reader's records. Synthetic records only."""

import math

import pytest

from f3d2solidcraft.reader.cadir import parse_cadir
from f3d2solidcraft.reader.cadir11 import feature_label, translate

STREAM = "f3d%3AA/Design1/BulkStream.dat"
SKETCH = f"f3d:model:sketch#{STREAM}@10"
ROOT = "f3d:model:product-definition#root"


def fid(label: str, index: int, item: int) -> str:
    escaped = label.replace(" ", "%20")
    return f"f3d:model:feature#52:{STREAM}{len(escaped.encode())}:{escaped}{index}:{item}"


def eid(local: str) -> str:
    return f"f3d:model:sketch-entity#83:{SKETCH.replace('@', '%40')}{local}"


def pid(n: int) -> str:
    return f"f3d:model:parameter#52:{STREAM}{n}"


def literal(value):
    return {"kind": "literal", "value": value}


def param(n: int):
    return {"kind": "parameter", "value": pid(n)}


def parameter(n: int, name: str, value: float, owner: str | None = None, length: int = 1) -> dict:
    record = {
        "id": pid(n),
        "scope": ROOT,
        "name": name,
        "kind": {"kind": "quantity", "value": {"length": length, "mass": 0, "angle": 0, "time": 0}},
        "definition": {"kind": "expression", "value": {"kind": "neutral", "value": {"text": f"{value}[mm]"}}},
        "value": {"kind": "number", "value": value},
    }
    if owner:
        record["owner"] = {"kind": "feature", "value": owner}
    return record


def feature(ident: str, name: str, kind: str, value=None) -> dict:
    operation = {"kind": kind} if value is None else {"kind": kind, "value": value}
    return {
        "id": ident,
        "name": name,
        "suppressed": literal(False),
        "definition": {"operation": operation},
    }


def line(local: str, start, end) -> dict:
    return {
        "id": eid(local),
        "sketch": SKETCH,
        "definition": {
            "kind": "free",
            "value": {
                "kind": "line",
                "value": {"start": dict(zip("uv", start)), "end": dict(zip("uv", end))},
            },
        },
        "roles": [],
        "construction": False,
    }


SKETCH_F = fid("Sketch", 1, 20)
EXTRUDE_F = fid("Extrude", 1, 30)
SQUARE = [("c1:0", (0, 0), (10, 0)), ("c2:0", (10, 0), (10, 10)), ("c3:0", (10, 10), (0, 10))]
SQUARE += [("c4:0", (0, 10), (0, 0))]


def use(local: str, **more) -> dict:
    return {"entity": eid(local), **more}


def region(outer, holes=()) -> dict:
    return {
        "target": {
            "kind": "sketch_region",
            "value": {"sketch": SKETCH, "region": {"outer": outer, "holes": list(holes)}},
        }
    }


def extrude(picks, span=None, boolean=None, reversed_=False) -> dict:
    return {
        "profile": {"at": {"kind": "input"}, "picks": {"kind": "named", "value": picks}},
        "direction": {"kind": "profile_normal", "reversed": literal(reversed_)},
        "origin": {"kind": "profile_plane"},
        "span": span
        or {"kind": "between", "start": {"kind": "at_origin"}, "end": {"kind": "amount", "value": param(7)}},
        "output": {"body": {"kind": "solid"}, "boolean": boolean or {"kind": "new_body"}},
        "native_options": {},
        "source_settings": {},
    }


def document(features=(), extra_entities=(), constraints=(), parameters=(), evaluations=(), geometry=None):
    entities = [line(local, a, b) for local, a, b in SQUARE] + list(extra_entities)
    members = [{"kind": "feature", "value": f["id"]} for f in features]
    return {
        "ir_version": "11",
        "geometry": geometry or {"bodies": [], "regions": [], "shells": [], "faces": []},
        "model": {"product_definitions": [{"id": ROOT, "bodies": [], "occurrences": []}], "occurrences": []},
        "design": {
            "scopes": [{"definition": ROOT, "roots": ["tl"], "current": []}],
            "containers": [
                {"kind": "ordered", "value": {"id": "tl", "kind": "timeline", "members": members}}
            ],
            "features": list(features),
            "sketches": [
                {
                    "id": SKETCH,
                    "owner": SKETCH_F,
                    "plane": {
                        "kind": "placed",
                        "resolved": {
                            "origin": {"x": 0.0, "y": 0.0, "z": 5.0},
                            "x_axis": {"x": 1.0, "y": 0.0, "z": 0.0},
                            "y_axis": {"x": 0.0, "y": 1.0, "z": 0.0},
                            "z_axis": {"x": 0.0, "y": 0.0, "z": 1.0},
                        },
                    },
                    "loops": [],
                }
            ],
            "sketch_entities": entities,
            "sketch_constraints": list(constraints),
            "parameters": [parameter(7, "d7", 12.5, EXTRUDE_F), *parameters],
            "evaluations": list(evaluations),
        },
    }


def sketch_feature() -> dict:
    return feature(SKETCH_F, "Sketch1", "sketch", SKETCH)


def test_a_dump_in_another_ir_is_refused():
    with pytest.raises(ValueError, match="IR 10"):
        parse_cadir({"ir_version": "10", "model": {}})


def test_the_label_and_the_index_come_from_the_feature_id():
    assert feature_label(fid("Offset Plane", 1, 99)) == ("Offset Plane", "1")
    # The length in the id counts bytes, so a label with an accent still splits where it should.
    assert feature_label(fid("Déport", 3, 99)) == ("Déport", "3")
    assert feature_label("f3d:model:feature#52:nothing-to-read") is None


def test_features_keep_the_timeline_order_the_name_and_the_label():
    parts = parse_cadir(document([sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude([]))]))
    assert [(f.ordinal, f.name, f.tag, f.item) for f in parts.features] == [
        (0, "Sketch1", "Sketch", 20),
        (1, "Extrude1", "Extrude", 30),
    ]
    assert parts.features[0].sketch == SKETCH and parts.features[0].definition_kind == "sketch"


def test_sketch_frame_and_entities_read_as_before():
    arc = {
        "id": eid("c9:0"),
        "sketch": SKETCH,
        "definition": {
            "kind": "defined",
            "value": {
                "form": {"kind": "derived", "value": {}},
                "solved": {
                    "kind": "arc",
                    "value": {"center": {"u": 1, "v": 2}, "radius": 3, "start": 0, "end": 1},
                },
            },
        },
        "roles": [],
        "construction": True,
    }
    point = {
        "id": eid("p5"),
        "sketch": SKETCH,
        "definition": {"kind": "free", "value": {"kind": "point", "value": {"u": 4, "v": 5}}},
    }
    sketch = parse_cadir(document([sketch_feature()], [arc, point])).sketches[SKETCH]
    assert sketch.frame.origin == (0.0, 0.0, 5.0) and sketch.frame.normal == (0.0, 0.0, 1.0)
    assert sketch.frame.u_axis == (1.0, 0.0, 0.0)
    by_id = {e.id: e for e in sketch.entities}
    assert by_id[eid("c1:0")].geometry == {
        "kind": "line",
        "start": {"u": 0, "v": 0},
        "end": {"u": 10, "v": 0},
    }
    assert by_id[eid("c9:0")].geometry == {
        "kind": "arc",
        "center": {"u": 1, "v": 2},
        "radius": 3,
        "start_angle": 0,
        "end_angle": 1,
    }
    assert by_id[eid("c9:0")].construction is True
    assert by_id[eid("p5")].geometry == {"kind": "point", "position": {"u": 4, "v": 5}}


def test_a_sketch_is_hidden_when_its_native_placement_says_so():
    # CADIR 11 has no visibility of its own on a sketch: the Fusion codec keeps it on the sketch's
    # placement record, which `native_ref` names. No placement record: shown, as before.
    doc = document([sketch_feature()])
    assert parse_cadir(doc).sketches[SKETCH].visible is True
    doc["design"]["sketches"][0]["native_ref"] = "placement#1"
    placement = {"id": "placement#1", "visibility": {"visible": False}}
    doc["native"] = {"f3d": {"design_sketch_placements": [placement]}}
    assert parse_cadir(doc).sketches[SKETCH].visible is False
    placement["visibility"]["visible"] = True
    assert parse_cadir(doc).sketches[SKETCH].visible is True


def test_a_loft_reads_each_section_as_the_sketch_region_it_picks():
    square = [use(local) for local, _, _ in SQUARE]
    section = {
        "form": {
            "kind": "profile",
            "at": {"kind": "input"},
            "picks": {"kind": "named", "value": [region(square)]},
        },
        "condition": {"kind": "free", "value": {}},
    }
    loft = {
        "sections": [section, section],
        "cross": [],
        "guides": [],
        "shape": {"closed": literal(False), "merge_tangent_faces": literal(True)},
        "output": {"body": {"kind": "solid"}, "boolean": {"kind": "new_body"}},
    }
    parts = parse_cadir(document([sketch_feature(), feature(fid("Loft", 1, 40), "Loft1", "loft", loft)]))
    read = parts.features[1].loft
    assert [(s.kind, s.value) for s in read.sections] == [("sketch", SKETCH), ("sketch", SKETCH)]
    assert [u.entity for u in read.sections[0].region_picks[0].outer] == [eid(x) for x, _, _ in SQUARE]
    # the picked ring is a loop of the sketch, as an extrude's is
    assert [[e.entity for e in loop] for loop in parts.sketches[SKETCH].profiles] == [
        [eid(x) for x, _, _ in SQUARE]
    ]
    assert (read.guidance_kind, read.guides, read.op) == ("none", 0, "new_body")
    assert (read.closed, read.solid, read.ruled, read.linearize) == (False, True, False, False)
    loft["guides"] = [{"at": {"kind": "input"}}]
    loft["shape"]["closed"] = literal(True)
    loft["output"]["body"] = {"kind": "sheet"}
    read = parse_cadir(document([sketch_feature(), feature(fid("Loft", 1, 40), "Loft1", "loft", loft)]))
    read = read.features[1].loft
    assert (read.guidance_kind, read.guides, read.closed, read.solid) == ("guides", 1, True, False)


def entity(local):
    return {"kind": "entity", "value": eid(local)}


def constraint(n: int, relation: dict) -> dict:
    return {"id": f"f3d:model:sketch-constraint#9:{n}", "sketch": SKETCH, "relation": relation}


def test_constraints_and_dimensions_translate_to_the_records_the_mappers_read():
    constraints = [
        constraint(1, {"kind": "perpendicular", "value": {"a": entity("c1:0"), "b": entity("c2:0")}}),
        constraint(2, {"kind": "horizontal", "value": {"a": entity("c1:0")}}),
        constraint(
            3, {"kind": "coincident", "value": {"a": entity("p5"), "b": {"kind": "frame", "value": "origin"}}}
        ),
        constraint(
            4,
            {
                "kind": "distance",
                "value": {
                    "a": entity("c1:0"),
                    "b": entity("c3:0"),
                    "along": {"kind": "vertical"},
                    "value": param(8),
                },
            },
        ),
        constraint(
            5,
            {
                "kind": "distance",
                "value": {
                    "a": entity("c1:0"),
                    "b": entity("c3:0"),
                    "along": {"kind": "aligned"},
                    "value": {"kind": "negated", "value": pid(8)},
                },
            },
        ),
        constraint(
            6, {"kind": "radial", "value": {"of": eid("c9:0"), "measure": "diameter", "value": param(8)}}
        ),
    ]
    sketch = parse_cadir(
        document([sketch_feature()], constraints=constraints, parameters=[parameter(8, "d8", 10.0, SKETCH_F)])
    ).sketches[SKETCH]
    assert [(c.kind, c.definition) for c in sketch.constraints] == [
        ("perpendicular", {"kind": "perpendicular", "first": eid("c1:0"), "second": eid("c2:0")}),
        ("horizontal", {"kind": "horizontal", "entity": eid("c1:0")}),
        (
            "coincident_loci",
            {
                "kind": "coincident_loci",
                "loci": [{"kind": "entity", "entity": eid("p5")}, {"kind": "frame", "frame": "origin"}],
            },
        ),
    ]
    dims = [(d.kind, d.parameter, d.negated) for d in sketch.typed_dimensions]
    assert dims == [("vertical_distance", "d8", False), ("distance", "d8", True), ("diameter", "d8", False)]
    assert sketch.typed_dimensions[0].definition["first"] == {"kind": "entity", "entity": eid("c1:0")}
    assert sketch.typed_dimensions[1].definition["entities"] == [eid("c1:0"), eid("c3:0")]
    assert sketch.typed_dimensions[2].definition["entity"] == eid("c9:0")
    assert not any(d.driven for d in sketch.typed_dimensions)


def test_a_dimension_fusion_only_measures_with_is_told_from_one_that_drives():
    along = {"a": entity("c1:0"), "b": entity("c3:0"), "along": {"kind": "vertical"}}
    constraints = [constraint(n, {"kind": "distance", "value": {**along, "value": param(n)}}) for n in (8, 9)]
    measured = {**parameter(9, "d9", 10.0, SKETCH_F), "definition": {"kind": "driven"}}
    listed = [parameter(8, "d8", 10.0, SKETCH_F), measured]
    doc = document([sketch_feature()], constraints=constraints, parameters=listed)
    dims = parse_cadir(doc).sketches[SKETCH].typed_dimensions
    assert [(d.parameter, d.driven) for d in dims] == [("d8", False), ("d9", True)]


def test_parameters_keep_owner_value_and_kind():
    parts = parse_cadir(
        document([sketch_feature()], parameters=[parameter(8, "d8", 0.5, SKETCH_F, length=0)])
    )
    p = parts.parameters[pid(8)]
    assert (p.name, p.owner, p.value, p.kind) == ("d8", SKETCH_F, 0.5, "real")
    assert parts.parameters[pid(7)].kind == "length"
    assert parts.owned == {SKETCH: ("d8",)}


def test_whole_entity_regions_become_loops_of_the_sketch():
    square = [use(local, reversed=False) for local, _, _ in SQUARE]
    parts = parse_cadir(
        document([sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude([region(square)]))])
    )
    ex = parts.features[1].extrude
    assert (ex.profile_kind, ex.sketch, ex.regions, ex.region_count) == (
        "sketch_regions",
        SKETCH,
        ((0, ()),),
        1,
    )
    assert [[e.entity for e in loop] for loop in parts.sketches[SKETCH].profiles] == [
        [eid(x) for x, _, _ in SQUARE]
    ]
    assert ex.length_mm == 12.5 and ex.termination == "blind" and ex.extent_kind == "one_sided"
    assert ex.op == "new_body" and ex.reversed is False
    assert [u.entity for u in ex.region_picks[0].outer] == [eid(x) for x, _, _ in SQUARE]


def test_a_region_cut_by_other_curves_becomes_a_trimmed_boundary_with_parameter_ranges():
    outer = [
        use("c1:0", fragment={"index": 1, "count": 2, "ends": [{"u": 2.5, "v": 0}, {"u": 10, "v": 0}]}),
        use("c2:0"),
        use("c3:0", reversed=True),
    ]
    picks = [region(outer)]
    parts = parse_cadir(
        document([sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude(picks))])
    )
    ex = parts.features[1].extrude
    assert (ex.profile_kind, ex.regions, ex.trimmed_regions, ex.region_count) == ("sketch_regions", (), 1, 1)
    segments = ex.trimmed_boundaries[0]
    assert [(s.entity, s.start, s.end, s.reversed) for s in segments] == [
        (eid("c1:0"), 0.25, 1.0, False),
        (eid("c2:0"), 0.0, 1.0, False),
        (eid("c3:0"), 0.0, 1.0, True),
    ]
    first = ex.region_picks[0].outer[0]
    assert (first.fragment_index, first.fragment_count, first.ends) == (1, 2, ((2.5, 0.0), (10.0, 0.0)))


def test_a_circle_fragment_reads_as_an_angle_range_that_runs_counterclockwise():
    circle = {
        "id": eid("c8:0"),
        "sketch": SKETCH,
        "definition": {
            "kind": "free",
            "value": {"kind": "circle", "value": {"center": {"u": 0, "v": 0}, "radius": 2}},
        },
    }
    outer = [
        use("c8:0", fragment={"index": 0, "count": 2, "ends": [{"u": 0, "v": -2}, {"u": 0, "v": 2}]}),
        use("c4:0"),
    ]
    doc = document(
        [sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude([region(outer)]))], [circle]
    )
    first = parse_cadir(doc).features[1].extrude.trimmed_boundaries[0][0]
    start, end = first.start, first.end
    assert start == pytest.approx(-math.pi / 2) and end == pytest.approx(math.pi / 2)


def test_a_fragmented_region_with_holes_is_a_trimmed_boundary_with_its_holes():
    outer = [use("c1:0", fragment={"index": 0, "count": 2, "ends": [{"u": 0, "v": 0}, {"u": 5, "v": 0}]})]
    picks = [region(outer, holes=[[use("c2:0")]])]
    ex = (
        parse_cadir(document([sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude(picks))]))
        .features[1]
        .extrude
    )
    # The outer ring is a trimmed boundary, as without holes; each hole ring is one too.
    assert (ex.profile_kind, ex.regions, ex.trimmed_regions) == ("sketch_regions", (), 1)
    assert [(s.entity, s.start, s.end) for s in ex.trimmed_boundaries[0]] == [(eid("c1:0"), 0.0, 0.5)]
    ((hole,),) = ex.trimmed_holes
    assert [(s.entity, s.start, s.end) for s in hole] == [(eid("c2:0"), 0.0, 1.0)]
    assert [u.entity for u in ex.region_picks[0].holes[0]] == [eid("c2:0")]


def test_a_native_profile_pick_leaves_the_extrude_unmapped():
    picks = [{"target": {"kind": "native", "value": {}}}]
    ex = (
        parse_cadir(document([sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude(picks))]))
        .features[1]
        .extrude
    )
    assert ex.profile_kind == "native" and ex.sketch is None


def _extrude_of(picks):
    doc = document([sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude(picks))])
    return parse_cadir(doc).features[1].extrude


def test_a_pick_the_codec_only_places_within_a_sketch_is_the_whole_sketch_as_ir_10_read_it():
    # cadmpeg 0.6 wrote these picks as the profile kind `sketch`, the whole sketch; 0.7 says only
    # which sketch the pick lies in. Two sketches, or a pick placed nowhere, stay native.
    within = {"target": {"kind": "native", "value": {"within": {"kind": "sketch", "value": SKETCH}}}}
    ex = _extrude_of([within])
    assert (ex.profile_kind, ex.sketch, ex.profiles) == ("sketch", SKETCH, ())
    other = {"target": {"kind": "native", "value": {"within": {"kind": "sketch", "value": "other"}}}}
    assert _extrude_of([within, other]).profile_kind == "native"


def test_a_profile_of_faces_is_read_as_historical_faces():
    face = {
        "target": {"kind": "native", "value": {}},
        "resolved": [{"kind": "face", "value": "f3d:brep:entity#9"}],
    }
    assert _extrude_of([face]).profile_kind == "historical_faces"
    # a face pick beside a sketch region is neither
    square = [use(local) for local, _, _ in SQUARE]
    assert _extrude_of([face, region(square)]).profile_kind == "native"


def test_extrude_operation_direction_and_span_kinds():
    cut = {"kind": "apply", "op": {"kind": "cut"}}
    two = {
        "kind": "between",
        "start": {"kind": "amount", "value": param(7)},
        "end": {"kind": "amount", "value": param(7)},
    }
    through = {"kind": "between", "start": {"kind": "at_origin"}, "end": {"kind": "through_all"}}
    a = extrude([], span=two, boolean=cut, reversed_=True)
    b = extrude([], span=through)
    parts = parse_cadir(
        document(
            [
                feature(EXTRUDE_F, "Extrude1", "extrude", a),
                feature(fid("Extrude", 2, 31), "Extrude2", "extrude", b),
            ]
        )
    )
    first, second = (f.extrude for f in parts.features)
    assert (first.op, first.reversed, first.extent_kind) == ("cut", True, "two_sided")
    assert (second.extent_kind, second.termination, second.length_mm) == ("one_sided", "through_all", None)


def test_a_two_sided_extrude_reads_both_sides_and_the_parameter_each_names():
    # `between {start, end}`: `end` runs along the direction and `start` the other way, each an
    # amount the file binds to a parameter of its own.
    span = {
        "kind": "between",
        "start": {"kind": "amount", "value": param(8)},
        "end": {"kind": "amount", "value": param(7)},
    }
    doc = document(
        [feature(EXTRUDE_F, "Extrude1", "extrude", extrude([], span=span))],
        parameters=[parameter(8, "d8", 3.0, EXTRUDE_F)],
    )
    ex = parse_cadir(doc).features[0].extrude
    assert (ex.extent_kind, ex.termination, ex.length_mm, ex.distance_param) == (
        "two_sided",
        "blind",
        12.5,
        "d7",
    )
    assert (ex.second_termination, ex.second_length_mm, ex.second_distance_param) == ("blind", 3.0, "d8")
    assert ex.backward_sides == (False, False)
    span["start"] = {"kind": "through_all"}
    span["end"] = {"kind": "amount", "value": {"kind": "negated", "value": pid(7)}}
    ex = parse_cadir(doc).features[0].extrude
    assert (ex.second_termination, ex.second_length_mm, ex.second_distance_param) == (
        "through_all",
        None,
        None,
    )
    # a side the file binds to the negation of its parameter runs the other way: the reader says so
    assert (ex.length_mm, ex.distance_param, ex.backward_sides) == (12.5, "d7", (True, False))


def test_an_extrude_that_starts_off_its_sketch_plane_reads_the_offset_and_its_parameter():
    body = extrude([])
    body["origin"] = {"kind": "offset", "value": {"kind": "negated", "value": pid(8)}}
    doc = document(
        [feature(EXTRUDE_F, "Extrude1", "extrude", body)],
        parameters=[parameter(8, "d8", -4.5, EXTRUDE_F)],
    )
    ex = parse_cadir(doc).features[0].extrude
    assert (ex.origin_kind, ex.start_offset_mm, ex.start_offset_param, ex.start_offset_negated) == (
        "offset",
        4.5,
        "d8",
        True,
    )
    body["origin"] = {"kind": "profile_plane"}
    ex = parse_cadir(doc).features[0].extrude
    assert (ex.origin_kind, ex.start_offset_mm, ex.start_offset_param) == ("profile_plane", 0.0, None)


def edge_seed(n: int, point):
    return {
        "target": {"kind": "native", "value": {}},
        "witness": {"point": dict(zip("xyz", point)), "curves": []},
        "resolved": [{"kind": "edge", "value": f"f3d:brep:entity#{n}"}],
    }


@pytest.mark.parametrize(("size", "chord"), [("radius", False), ("chord", True)])
def test_fillet_edges_come_with_the_points_the_file_gives_for_them(size, chord):
    picks = {
        "kind": "rule",
        "value": {
            "terms": [
                {"rule": {"kind": "explicit"}, "seeds": [edge_seed(4, (1, 2, 3)), edge_seed(5, (4, 5, 6))]}
            ]
        },
    }
    fillet = {
        "sets": [
            {
                "kind": "edges",
                "edges": {"at": {"kind": "input"}, "picks": picks},
                "section": {"size": {"kind": size, "value": param(7)}},
            }
        ]
    }
    op = (
        parse_cadir(document([feature(fid("Fillet", 1, 40), "Fillet1", "fillet", fillet)]))
        .features[0]
        .edge_op
    )
    assert (op.kind, op.value, op.edge_count, op.edge_points) == (
        "fillet",
        12.5,
        2,
        ((1.0, 2.0, 3.0), (4.0, 5.0, 6.0)),
    )
    assert op.chord is chord


def test_an_edge_the_file_could_not_resolve_keeps_the_count_and_drops_the_points():
    unresolved = {"target": {"kind": "native", "value": {}}, "resolution": {"kind": "unresolved"}}
    picks = {
        "kind": "rule",
        "value": {"terms": [{"rule": {"kind": "explicit"}, "seeds": [edge_seed(4, (1, 2, 3)), unresolved]}]},
    }
    chamfer = {"sets": [{"edges": {"picks": picks}, "size": {"kind": "distance", "value": param(7)}}]}
    op = (
        parse_cadir(document([feature(fid("Chamfer", 1, 41), "Chamfer1", "chamfer", chamfer)]))
        .features[0]
        .edge_op
    )
    assert (op.kind, op.value, op.edge_count, op.edge_points) == ("chamfer", 12.5, 2, ())


def test_edges_picked_by_a_rule_over_faces_carry_no_count():
    seeds = [
        {
            "target": {"kind": "native", "value": {}},
            "resolved": [{"kind": "face", "value": "f3d:brep:entity#9"}],
        }
    ]
    picks = {
        "kind": "rule",
        "value": {"terms": [{"rule": {"kind": "of", "value": {"kind": "edge"}}, "seeds": seeds}]},
    }
    fillet = {
        "sets": [
            {
                "kind": "edges",
                "edges": {"picks": picks},
                "section": {"size": {"kind": "radius", "value": literal(2.0)}},
            }
        ]
    }
    op = (
        parse_cadir(document([feature(fid("Fillet", 1, 40), "Fillet1", "fillet", fillet)]))
        .features[0]
        .edge_op
    )
    assert (op.value, op.edge_count, op.edge_points) == (2.0, None, ())


def test_a_two_distance_chamfer_reads_both_distances_their_parameters_and_its_flip():
    size = {"kind": "distances", "value": {"first": literal(5.0), "second": param(8)}}
    chamfer = {
        "sets": [{"edges": {"picks": {"kind": "named", "value": []}}, "size": size, "flip": literal(True)}]
    }
    doc = document(
        [feature(fid("Chamfer", 1, 41), "Chamfer1", "chamfer", chamfer)],
        parameters=[parameter(8, "d8", 10.0)],
    )
    op = parse_cadir(doc).features[0].edge_op
    # not a distance and an angle, which IR 10's `two_distances` was
    assert (op.value, op.angle_rad, op.distance2, op.flip) == (5.0, None, 10.0, True)
    assert (op.value_param, op.distance2_param) == (None, "d8")


def test_a_datum_plane_reads_its_resolved_frame():
    plane = {
        "element": {
            "kind": "plane",
            "value": {
                "inputs": [],
                "resolved": {
                    "origin": {"x": 0, "y": 22, "z": 0},
                    "normal": {"x": 0, "y": 1, "z": 0},
                    "x_axis": {"x": 0, "y": 0, "z": 1},
                },
            },
        }
    }
    f = parse_cadir(document([feature(fid("Plane", 1, 50), "Plane1", "datum", plane)])).features[0]
    assert f.definition_kind == "datum_plane"
    assert (f.frame.origin, f.frame.normal, f.frame.u_axis) == (
        (0.0, 22.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )


def body(n: int) -> dict:
    return {"id": f"f3d:brep:entity#{n}", "kind": "solid", "visible": True}


def test_outputs_are_the_bodies_a_feature_changes_between_the_states_around_it():
    """Two extrudes: the first makes body 1, the second makes body 2 and leaves body 1 alone.

    The file stores the state after the first as a delta from the current state (after the second),
    which is the chain the kernel keeps: it removes body 2 and its face.
    """
    geometry = {
        "bodies": [body(1), body(2)],
        "regions": [{"id": "r1", "body": "f3d:brep:entity#1"}, {"id": "r2", "body": "f3d:brep:entity#2"}],
        "shells": [{"id": "s1", "region": "r1"}, {"id": "s2", "region": "r2"}],
        "faces": [{"id": "f1", "shell": "s1", "surface": "x"}, {"id": "f2", "shell": "s2", "surface": "y"}],
    }
    second = fid("Extrude", 2, 31)
    evaluation = {
        "id": "ev1",
        "of": {"kind": "state", "value": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}},
        "content": {
            "base": {
                "kind": "current",
                "value": {"kind": "after", "value": {"kind": "feature", "value": second}},
            },
            "delta": {
                "records": {},
                "removed": [
                    {"kind": "body", "value": "f3d:brep:entity#2"},
                    {"kind": "region", "value": "r2"},
                    {"kind": "shell", "value": "s2"},
                    {"kind": "face", "value": "f2"},
                ],
            },
        },
    }
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(second, "Extrude2", "extrude", extrude([])),
        ],
        evaluations=[evaluation],
        geometry=geometry,
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": second}}}
    ]
    first, then = parse_cadir(doc).features
    assert first.outputs == ("f3d:brep:entity#1",)
    assert then.outputs == ("f3d:brep:entity#2",)


def test_bodies_paints_and_components():
    geometry = {
        "bodies": [body(1)],
        "regions": [{"id": "r1", "body": "f3d:brep:entity#1"}],
        "shells": [{"id": "s1", "region": "r1"}],
        "faces": [{"id": "f1", "shell": "s1"}],
    }
    doc = document([sketch_feature()], geometry=geometry)
    doc["model"]["product_definitions"][0]["bodies"] = ["f3d:brep:entity#1"]
    doc["model"]["appearances"] = [{"id": "a1", "base_color": {"r": 0.5, "g": 0.25, "b": 0.125, "a": 1.0}}]
    doc["model"]["appearance_bindings"] = [
        {
            "id": "b1",
            "target": {"entity": {"kind": "body", "value": "f3d:brep:entity#1"}},
            "appearance": "a1",
        },
        {"id": "b2", "target": {"entity": {"kind": "face", "value": "f1"}}, "appearance": "a1"},
    ]
    parts = parse_cadir(doc)
    assert [(b.id, b.visible) for b in parts.bodies] == [("f3d:brep:entity#1", True)]
    assert [(p.body, p.face, p.rgba) for p in parts.paints] == [
        ("f3d:brep:entity#1", None, (0.5, 0.25, 0.125, 1.0)),
        ("f3d:brep:entity#1", "f1", (0.5, 0.25, 0.125, 1.0)),
    ]
    # Kept in its root component, the design declares no component tree, as IR 10 read it.
    assert parts.components == {} and parts.occurrences == []


def test_components_and_their_occurrences_read_as_a_tree():
    part = "f3d:model:product-definition#part"
    doc = document([sketch_feature()])
    doc["model"]["product_definitions"][0]["occurrences"] = ["o1"]
    doc["model"]["product_definitions"].append(
        {"id": part, "source_name": "Bracket", "bodies": ["b9"], "occurrences": ["o2"]}
    )
    doc["model"]["occurrences"] = [
        {"id": "o1", "prototype": part, "transform": [[1, 0, 0, 5], [0, 1, 0, 0], [0, 0, 1, 0]]},
        {"id": "o2", "prototype": "f3d:model:product-definition#nut"},
    ]
    parts = parse_cadir(doc)
    root, bracket = parts.components[ROOT], parts.components[part]
    assert (root.name, root.sketches) == (None, (SKETCH,))
    assert (bracket.name, bracket.bodies) == ("Bracket", ("b9",))
    by_id = {o.id: o for o in parts.occurrences}
    # CADIR 11 gives the root definition no occurrence; IR 10 did, first, and the mappers walk a
    # component's path up to it. So the root gets one, and what the root lists is placed in it.
    root_occurrence = parts.occurrences[0]
    assert (root_occurrence.component, root_occurrence.parent) == (ROOT, None)
    assert (by_id["o1"].component, by_id["o1"].parent, by_id["o1"].transform[0]) == (
        part,
        root_occurrence.id,
        (1.0, 0.0, 0.0, 5.0),
    )
    assert by_id["o2"].parent == "o1"
    assert [o.id for o in parts.occurrences] == [root_occurrence.id, "o1", "o2"]


def test_translate_names_the_internal_shape_it_returns():
    shape = translate(document([sketch_feature()]))
    assert set(shape) == {"model", "native"}
    assert shape["model"]["features"][0]["source_tag"] == "Sketch"


def picked(kind: str, *ids: str) -> dict:
    return {
        "at": {"kind": "input"},
        "picks": {
            "kind": "named",
            "value": [
                {"target": {"kind": "native", "value": {}}, "resolved": [{"kind": kind, "value": i}]}
                for i in ids
            ],
        },
    }


def test_a_revolve_reads_its_axis_its_turn_and_its_operation():
    revolve = {
        "profile": {
            "at": {"kind": "input"},
            "picks": {"kind": "named", "value": [region([use(c) for c, _, _ in SQUARE])]},
        },
        "axis": {
            "inputs": [],
            "resolved": {"origin": {"x": 0, "y": 0, "z": 0}, "direction": {"x": 0, "y": 1, "z": 0}},
        },
        "span": {"kind": "between", "start": {"kind": "at_origin"}, "end": {"kind": "through_all"}},
        "output": {"body": {"kind": "solid"}, "boolean": {"kind": "apply", "op": {"kind": "join"}}},
    }
    rev = (
        parse_cadir(
            document([sketch_feature(), feature(fid("Revolve", 1, 60), "Revolve1", "revolve", revolve)])
        )
        .features[1]
        .revolve
    )
    assert (rev.construction, rev.profile_kind, rev.sketch, rev.op) == (
        "resolved",
        "sketch_regions",
        SKETCH,
        "join",
    )
    # The spec's own reading: a through-all span of a revolve is a full turn (section 6.3).
    assert (rev.extent_kind, rev.angle_rad, rev.solid) == ("one_sided", 2 * math.pi, True)
    assert (rev.axis_origin, rev.axis_direction) == ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    # its region, read the way an extrude's is: the ring registered as a loop of the sketch
    assert (rev.regions, rev.trimmed_regions, rev.region_count) == (((0, ()),), 0, 1)


def test_a_combine_counts_its_target_and_tools_and_the_bodies_of_its_state():
    combine = {
        "target": picked("body", "f3d:brep:entity#1"),
        "tools": picked("body", "f3d:brep:entity#2"),
        "op": {"kind": "cut"},
        "tools_after": "kept",
    }
    c = (
        parse_cadir(document([feature(fid("Combine", 1, 70), "Combine1", "combine", combine)]))
        .features[0]
        .combine
    )
    assert (c.op, c.target_kind, c.target_bodies, c.target_count, c.tool_count) == (
        "cut",
        "resolved_set",
        ("f3d:brep:entity#1",),
        1,
        1,
    )
    assert c.state_bodies is None  # no stored state before it in this document
    # CADIR 11 resolves the tools too, where IR 10 left them an opaque native set
    assert c.tool_bodies == ("f3d:brep:entity#2",)
    assert c.keep_tools is True


def test_a_shell_reads_its_thickness_and_side_and_names_no_face_points():
    shell = {
        "removed": picked("face", "f3d:brep:entity#9"),
        "thickness": {"kind": "offsets", "inside": literal(2.0)},
    }
    s = parse_cadir(document([feature(fid("Shell", 1, 80), "Shell1", "shell", shell)])).features[0].shell
    assert (s.thickness_mm, s.outward, s.bounding_points) == (2.0, False, ())


def _xyz(x, y, z):
    return {"x": x, "y": y, "z": z}


def _face_geometry():
    """Face f9, a 10 mm square at z = 3 of four line edges, and face f8, bounded by one circle."""
    corners = [(0, 0), (10, 0), (10, 10), (0, 10)]
    steps = [(1, 0), (0, 1), (-1, 0), (0, -1)]
    lines = [
        {
            "id": f"c{i}",
            "geometry": {
                "kind": "solved",
                "value": {"kind": "line", "origin": _xyz(*corners[i], 3), "direction": _xyz(*steps[i], 0)},
            },
        }
        for i in range(4)
    ]
    circle = {
        "id": "c9",
        "geometry": {
            "kind": "solved",
            "value": {
                "kind": "circle",
                "center": _xyz(0, 0, 7),
                "axis": _xyz(0, 0, 1),
                "ref_direction": _xyz(1, 0, 0),
                "radius": 2.0,
            },
        },
    }
    edges = [{"id": f"e{i}", "carrier": {"curve": f"c{i}", "param_range": [0.0, 10.0]}} for i in range(4)]
    edges.append({"id": "e9", "carrier": {"curve": "c9", "param_range": [0.0, 6.283185307179586]}})
    return {
        "bodies": [body(1)],
        "regions": [{"id": "r1", "body": "f3d:brep:entity#1"}],
        "shells": [{"id": "s1", "region": "r1"}],
        "faces": [
            {"id": "f9", "shell": "s1", "surface": "p", "loops": {"kind": "unspecified", "loops": ["l9"]}},
            {"id": "f8", "shell": "s1", "surface": "q", "loops": {"kind": "unspecified", "loops": ["l8"]}},
        ],
        "loops": [
            {"id": "l9", "face": "f9", "boundary": {"kind": "ring", "coedges": [f"k{i}" for i in range(4)]}},
            {"id": "l8", "face": "f8", "boundary": {"kind": "ring", "coedges": ["k9"]}},
        ],
        "coedges": [{"id": f"k{i}", "owner_loop": "l9", "edge": f"e{i}"} for i in range(4)]
        + [{"id": "k9", "owner_loop": "l8", "edge": "e9"}],
        "edges": edges,
        "curves": [*lines, circle],
        "surfaces": [
            {
                "id": "p",
                "geometry": {
                    "kind": "solved",
                    "value": {
                        "kind": "plane",
                        "origin": _xyz(0, 0, 3),
                        "normal": _xyz(0, 0, 1),
                        "u_axis": _xyz(1, 0, 0),
                    },
                },
            }
        ],
    }


def _shell_on(face: str):
    shell = {"removed": picked("face", face), "thickness": {"kind": "offsets", "inside": literal(2.0)}}
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("Shell", 1, 80), "Shell1", "shell", shell),
        ],
        geometry=_face_geometry(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    return parse_cadir(doc).features[1].shell


def test_a_shell_finds_its_removed_face_bounded_in_the_state_it_takes():
    # One point inside each edge that bounds the face in the shell's input state: a line's at the
    # middle of its range, a circle's at the angle halfway round it.
    assert sorted(_shell_on("f9").bounding_points) == sorted(
        [(5.0, 0.0, 3.0), (10.0, 5.0, 3.0), (5.0, 10.0, 3.0), (0.0, 5.0, 3.0)]
    )
    (point,) = _shell_on("f8").bounding_points
    assert point == pytest.approx((-2.0, 0.0, 7.0))
    # a face the input state does not hold gives no points
    assert _shell_on("f7").bounding_points == ()


def test_a_rule_selection_names_the_faces_it_resolved_to_after_propagation():
    # The seeds of a tangent-connected rule are not the set: the rule's own `resolved` list is.
    seed = {"target": {"kind": "native", "value": {}}, "resolved": [{"kind": "face", "value": "f7"}]}
    rule = {
        "terms": [{"rule": {"kind": "explicit"}, "seeds": [seed], "propagation": {"kind": "connected"}}],
        "excluded": [],
        "resolved": [
            {"target": {"kind": "native", "value": {}}, "resolved": [{"kind": "face", "value": "f9"}]}
        ],
    }
    shell = {
        "removed": {"at": {"kind": "input"}, "picks": {"kind": "rule", "value": rule}},
        "thickness": {"kind": "offsets", "inside": literal(2.0)},
    }
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("Shell", 1, 80), "Shell1", "shell", shell),
        ],
        geometry=_face_geometry(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    assert len(parse_cadir(doc).features[1].shell.bounding_points) == 4


def test_a_mirror_reads_its_seed_bodies_and_its_resolved_plane():
    # The seed bodies sit under the seed's own `bodies` selection (CADIR 11 spec section 6.3).
    mirror = {
        "seeds": {"kind": "bodies", "bodies": picked("body", "f3d:brep:entity#4"), "join": False},
        "layout": {
            "kind": "mirror",
            "value": {
                "plane": {
                    "inputs": [],
                    "resolved": {"origin": _xyz(0, 0, 0), "normal": _xyz(1, 0, 0), "x_axis": _xyz(0, 1, 0)},
                }
            },
        },
        "instances": {"kind": "implicit", "value": []},
    }
    pattern = parse_cadir(document([feature(fid("Mirror", 1, 60), "Mirror1", "pattern", mirror)]))
    pattern = pattern.features[0].pattern
    assert (pattern.form, pattern.pattern_kind) == ("mirror", "resolved")
    assert (pattern.seed_kind, pattern.seed_bodies) == ("bodies", ("f3d:brep:entity#4",))
    assert (pattern.mirror_origin, pattern.mirror_normal, pattern.join) == (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        False,
    )


def test_offset_faces_and_delete_bodies():
    offset = {
        "sets": [{"faces": picked("face", "f3d:brep:entity#9"), "distance": literal(1.5)}],
        "result": {"kind": "move"},
    }
    delete = {"bodies": picked("body", "f3d:brep:entity#1"), "retain": {"kind": "delete_selected"}}
    a, b = parse_cadir(
        document(
            [
                feature(fid("OffsetFaces", 1, 90), "OffsetFaces1", "offset", offset),
                feature(fid("Delete", 1, 91), "Delete1", "delete_bodies", delete),
            ]
        )
    ).features
    assert (a.definition_kind, a.face_motion.kind, a.face_motion.distance_mm) == ("move_face", "offset", 1.5)
    # CADIR 11 resolves the faces it moves, which IR 10 left an opaque group
    assert (a.face_motion.faces_kind, a.face_motion.faces) == ("named", ("f3d:brep:entity#9",))
    assert (b.definition_kind, b.body_op.operand_kind, b.body_op.operand_bodies, b.body_op.mode) == (
        "delete_body",
        "resolved",
        1,
        "delete_selected",
    )


def test_a_fillet_on_the_edges_of_a_face_names_every_edge_that_bounds_it_in_its_input_state():
    seed = {"target": {"kind": "native", "value": {}}, "resolved": [{"kind": "face", "value": "f9"}]}
    rule = {"terms": [{"rule": {"kind": "of", "value": {"kind": "edge"}}, "seeds": [seed]}], "excluded": []}
    fillet = {
        "sets": [
            {
                "edges": {"at": {"kind": "input"}, "picks": {"kind": "rule", "value": rule}},
                "section": {"size": {"kind": "radius", "value": literal(1.0)}},
            }
        ]
    }
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("Fillet", 1, 90), "Fillet1", "fillet", fillet),
        ],
        geometry=_face_geometry(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    op = parse_cadir(doc).features[1].edge_op
    assert op.edge_count == 4
    assert sorted(op.edge_points) == sorted(
        [(5.0, 0.0, 3.0), (10.0, 5.0, 3.0), (5.0, 10.0, 3.0), (0.0, 5.0, 3.0)]
    )
    # an edge excluded from the rule leaves the set to the measured path
    rule["excluded"] = [seed]
    assert parse_cadir(doc).features[1].edge_op.edge_points == ()


TETRA = (
    [_xyz(0, 0, 0), _xyz(6, 0, 0), _xyz(0, 6, 0), _xyz(0, 0, 6)],
    [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
)


def _mesh_document(of: str = ROOT) -> dict:
    vertices, triangles = TETRA
    stored = {"bodies": [], "tessellations": ["mesh#1"], "origin": {"kind": "base"}}
    doc = document([feature(fid("BaseFeature", 1, 70), "Mesh1", "stored", stored)])
    doc["model"]["tessellations"] = [
        {
            "id": "mesh#1",
            "of": {"kind": "definition", "definition": of},
            "mesh": {
                "kind": "corner_shaded_list",
                "vertices": vertices,
                "triangles": [{"corners": t, "normals": []} for t in triangles],
            },
        }
    ]
    return doc


def test_a_mesh_base_feature_carries_the_triangles_of_its_tessellation():
    f = parse_cadir(_mesh_document()).features[0]
    assert f.definition_kind == "mesh_base_feature"
    ((vertices, triangles),) = [(m.vertices, m.triangles) for m in f.meshes]
    assert vertices[1] == (6.0, 0.0, 0.0) and triangles[3] == (1, 2, 3)
    # a plain list gives each triangle as its three corners, with no record around them
    plain = _mesh_document()
    plain["model"]["tessellations"][0]["mesh"] = {
        "kind": "list",
        "vertices": TETRA[0],
        "triangles": TETRA[1],
    }
    assert parse_cadir(plain).features[0].meshes == f.meshes
    # a mesh held by another component's definition would need its placement: not read
    assert parse_cadir(_mesh_document(of="f3d:model:product-definition#other")).features[0].meshes == ()


def _on_faces(picks):
    geometry = _face_geometry()
    # f9 is the square at z = 3; its plane's normal points down and the face is reversed: outward is up
    geometry["surfaces"] = [
        {
            "id": "p",
            "geometry": {
                "kind": "solved",
                "value": {
                    "kind": "plane",
                    "origin": _xyz(0, 0, 3),
                    "normal": _xyz(0, 0, -1),
                    "u_axis": _xyz(1, 0, 0),
                },
            },
        }
    ]
    geometry["faces"][0]["sense"] = "reversed"
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("Extrude", 2, 31), "Extrude2", "extrude", extrude(picks)),
        ],
        geometry=geometry,
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    return parse_cadir(doc).features[1].extrude


def test_a_face_profile_carries_a_point_inside_the_face_and_its_outward_normal():
    ex = _on_faces(
        [{"target": {"kind": "native", "value": {}}, "resolved": [{"kind": "face", "value": "f9"}]}]
    )
    assert ex.profile_kind == "historical_faces"
    ((point,),) = [ex.face_points]
    assert point[2] == pytest.approx(3.0) and 0 < point[0] < 10 and 0 < point[1] < 10
    assert ex.face_normals == ((0.0, 0.0, 1.0),)


def test_a_face_named_only_by_its_plane_is_the_one_face_of_the_state_in_that_plane():
    witness = {"curves": [], "surface": {"kind": "plane", "origin": _xyz(4, 4, 3), "normal": _xyz(0, 0, 1)}}
    ex = _on_faces([{"target": {"kind": "native", "value": {}}, "witness": witness}])
    assert ex.profile_kind == "historical_faces" and len(ex.face_points) == 1
    witness["surface"]["origin"] = _xyz(4, 4, 5)
    assert (
        _on_faces([{"target": {"kind": "native", "value": {}}, "witness": witness}]).profile_kind == "native"
    )


def test_offset_faces_carry_the_surface_of_each_face_in_its_input_state_and_the_parameter():
    geometry = _face_geometry()
    geometry["surfaces"] = [
        {
            "id": "q",
            "geometry": {
                "kind": "solved",
                "value": {"kind": "sphere", "center": _xyz(0, 0, 7), "axis": _xyz(0, 0, 1), "radius": 2.0},
            },
        }
    ]
    offset = {
        "sets": [{"faces": picked("face", "f8"), "distance": {"kind": "parameter", "value": pid(8)}}],
        "result": {"kind": "move"},
    }
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("OffsetFaces", 1, 90), "OffsetFaces1", "offset", offset),
        ],
        geometry=geometry,
        parameters=[parameter(8, "d8", -0.3, EXTRUDE_F)],
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    motion = parse_cadir(doc).features[1].face_motion
    assert (motion.distance_mm, motion.distance_param) == (-0.3, "d8")
    assert motion.face_surfaces == ({"kind": "sphere", "center": (0.0, 0.0, 7.0), "radius": 2.0},)
    assert motion.face_bodies == ("f3d:brep:entity#1",)


def test_a_surface_extrude_reads_the_curves_it_sweeps_from_its_entity_picks_and_its_regions():
    # A sheet extrude picks curves (`sketch_entity`), and may pick a region too. Fusion makes a body
    # of the curves it picks and one of each region (read on a public design: one extrude, two
    # sheet bodies with the same four walls, each later cut by its own Delete Face).
    entity_picks = [{"target": {"kind": "sketch_entity", "value": eid(local)}} for local in ("c1:0", "c2:0")]
    ring = [use(local) for local, _a, _b in SQUARE]
    body = extrude([*entity_picks, region(ring)])
    body["output"] = {"body": {"kind": "sheet"}, "boolean": {"kind": "new_body"}}
    doc = document([sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", body)])
    ex = parse_cadir(doc).features[1].extrude
    assert ex.sheet is True and ex.profile_kind == "sketch_curves" and ex.sketch == SKETCH
    assert ex.curve_groups == ((eid("c1:0"), eid("c2:0")), tuple(eid(local) for local, _a, _b in SQUARE))
    # a solid extrude of the same picks is not one
    body["output"] = {"body": {"kind": "solid"}, "boolean": {"kind": "new_body"}}
    assert parse_cadir(doc).features[1].extrude.sheet is False


def test_delete_faces_carry_each_face_surface_with_a_point_inside_a_plane_and_whether_to_heal():
    geometry = _face_geometry()
    geometry["surfaces"] = [
        {
            "id": "p",
            "geometry": {
                "kind": "solved",
                "value": {
                    "kind": "plane",
                    "origin": _xyz(0, 0, 3),
                    "normal": _xyz(0, 0, 1),
                    "u_axis": _xyz(1, 0, 0),
                },
            },
        }
    ]
    delete = {"faces": picked("face", "f9"), "heal": {"kind": "open"}}
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("SurfaceDeleteFace", 1, 95), "SurfaceDeleteFace1", "delete_faces", delete),
        ],
        geometry=geometry,
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    deleted = parse_cadir(doc).features[1]
    assert deleted.definition_kind == "delete_faces"
    motion = deleted.face_motion
    assert (motion.kind, motion.heal, motion.faces) == ("delete", False, ("f9",))
    ((surface,),) = [motion.face_surfaces]
    assert (surface["kind"], surface["normal"]) == ("plane", (0.0, 0.0, 1.0))
    inside = surface["inside"]
    assert inside[2] == pytest.approx(3.0) and 0 < inside[0] < 10 and 0 < inside[1] < 10


def test_a_join_reads_every_body_it_targets():
    # A join may target several bodies, which it merges into one: the file resolves each.
    targets = {
        "at": {"kind": "input"},
        "picks": {
            "kind": "named",
            "value": [
                {
                    "target": {"kind": "native", "value": {}},
                    "resolved": [{"kind": "body", "value": f"f3d:brep:entity#{n}"}],
                }
                for n in (1, 2)
            ],
        },
    }
    join = {"kind": "apply", "op": {"kind": "join"}, "targets": targets}
    ex = (
        parse_cadir(document([feature(EXTRUDE_F, "Extrude1", "extrude", extrude([], boolean=join))]))
        .features[0]
        .extrude
    )
    assert ex.target_bodies == ("f3d:brep:entity#1", "f3d:brep:entity#2")


def test_a_circular_pattern_of_faces_reads_its_axis_count_angle_and_the_surface_of_each_face():
    geometry = _face_geometry()
    geometry["surfaces"] = [
        {
            "id": "p",
            "geometry": {
                "kind": "solved",
                "value": {
                    "kind": "plane",
                    "origin": _xyz(0, 0, 3),
                    "normal": _xyz(0, 0, 1),
                    "u_axis": _xyz(1, 0, 0),
                },
            },
        }
    ]
    layout = {
        "kind": "circular",
        "value": {
            "axis": {"inputs": [], "resolved": {"origin": _xyz(0, 1.5, 0), "direction": _xyz(0, 1, 0)}},
            "angular": {
                "spacing": {"kind": "span", "value": {"count": param(8), "span": param(9)}},
                "sides": {"kind": "one"},
            },
        },
    }
    seeds = {"kind": "faces", **picked("face", "f9")}
    pattern = {"seeds": seeds, "layout": layout, "instances": {"kind": "implicit", "value": []}}
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("CircularPattern", 1, 70), "CircularPattern1", "pattern", pattern),
        ],
        geometry=geometry,
        parameters=[
            parameter(8, "d8", 4, EXTRUDE_F, length=0),
            parameter(9, "d9", 6.283185307179586, EXTRUDE_F, length=0),
        ],
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    p = parse_cadir(doc).features[1].pattern
    assert (p.form, p.seed_kind, p.seed_faces) == ("circular", "faces", ("f9",))
    assert (p.axis_origin, p.axis_direction) == ((0.0, 1.5, 0.0), (0.0, 1.0, 0.0))
    assert (p.count, p.count_param, p.angle_param) == (4, "d8", "d9")
    assert p.angle_rad == pytest.approx(2 * math.pi)
    assert p.sides == "one"
    ((surface,),) = [p.seed_face_surfaces]
    assert surface["kind"] == "plane" and "inside" in surface
    assert p.seed_face_bodies == ("f3d:brep:entity#1",)


def test_a_nurbs_edge_has_a_point_inside_it():
    from f3d2solidcraft.reader.cadir11 import _edge_interior

    nurbs = {
        "kind": "nurbs",
        "degree": 1,
        "knots": [0.0, 0.0, 2.0, 2.0],
        "poles": {"kind": "polynomial", "points": [_xyz(0, 0, 0), _xyz(4, 0, 2)]},
        "periodic": False,
    }
    state = {
        "edges": {"e": {"carrier": {"curve": "c", "param_range": [0.0, 2.0]}}},
        "curves": {"c": {"geometry": {"kind": "solved", "value": nurbs}}},
    }
    assert _edge_interior(state, "e") == pytest.approx({"x": 2.0, "y": 0.0, "z": 1.0})
    # A closed curve cadmpeg flags `periodic` but writes clamped, its knots one per pole plus the
    # degree plus one (read on a public design's shell), evaluates the same way; one whose knots do
    # not fit its poles gives no point.
    nurbs["periodic"] = True
    assert _edge_interior(state, "e") == pytest.approx({"x": 2.0, "y": 0.0, "z": 1.0})
    nurbs["knots"] = [0.0, 1.0, 2.0]
    assert _edge_interior(state, "e") is None


def test_a_projected_curve_is_read_as_derived_with_its_solved_geometry():
    """Fusion keeps a projected curve on its source, not on the solver: the reader says it is derived."""
    projected = {
        "id": eid("c9:0"),
        "sketch": SKETCH,
        "definition": {
            "kind": "defined",
            "value": {
                "form": {"kind": "derived", "value": {"mode": {"kind": "project"}}},
                "solved": {"kind": "line", "value": {"start": {"u": 0, "v": 0}, "end": {"u": 5, "v": 0}}},
            },
        },
        "roles": [],
        "construction": False,
    }
    sketch = parse_cadir(document([sketch_feature()], extra_entities=[projected])).sketches[SKETCH]
    by_id = {e.id: e for e in sketch.entities}
    assert by_id[eid("c9:0")].derived and by_id[eid("c9:0")].kind == "line"
    assert not by_id[eid("c1:0")].derived


def test_a_symmetric_extent_per_side_is_two_sides_on_one_parameter():
    span = {"kind": "symmetric", "value": {"amount": param(7), "measure": "per_side"}}
    doc = document([feature(EXTRUDE_F, "Extrude1", "extrude", extrude([], span=span))])
    ex = parse_cadir(doc).features[0].extrude
    assert (ex.extent_kind, ex.termination, ex.length_mm, ex.distance_param) == (
        "two_sided",
        "blind",
        12.5,
        "d7",
    )
    assert (ex.second_termination, ex.second_length_mm, ex.second_distance_param) == ("blind", 12.5, "d7")
    assert not ex.whole_length
    span["value"]["measure"] = "total"
    ex = parse_cadir(doc).features[0].extrude
    assert (ex.extent_kind, ex.length_mm, ex.second_length_mm, ex.whole_length) == (
        "two_sided",
        6.25,
        6.25,
        True,
    )
    assert ex.distance_param == ex.second_distance_param == "d7"


def test_a_side_to_a_face_reads_the_plane_its_pick_is_witnessed_on():
    plane = {"kind": "plane", "origin": {"x": 0, "y": 6, "z": 0}, "normal": {"x": 0, "y": 1, "z": 0}}
    pick = {"target": {"kind": "native", "value": {}}, "witness": {"curves": [], "surface": plane}}
    face = {"kind": "to_geometry", "value": {"target": {"picks": {"kind": "named", "value": [pick]}}}}
    span = {"kind": "between", "start": {"kind": "amount", "value": param(7)}, "end": face}
    doc = document([feature(EXTRUDE_F, "Extrude1", "extrude", extrude([], span=span))])
    ex = parse_cadir(doc).features[0].extrude
    assert (ex.termination, ex.to_face_plane, ex.second_to_face_plane) == (
        "to_face",
        ((0, 6, 0), (0, 1, 0)),
        None,
    )
    span["start"], span["end"] = face, {"kind": "amount", "value": param(7)}
    assert parse_cadir(doc).features[0].extrude.second_to_face_plane == ((0, 6, 0), (0, 1, 0))


def test_a_primitive_cylinder_reads_its_size_parameters_and_its_resolved_placement():
    axes = {
        "x_axis": {"x": 1, "y": 0, "z": 0},
        "y_axis": {"x": 0, "y": 0, "z": -1},
        "z_axis": {"x": 0, "y": 1, "z": 0},
    }
    value = {
        "shape": {
            "kind": "cylinder",
            "value": {"radius": {"kind": "diameter", "value": param(7)}, "height": param(8)},
        },
        "placement": {"inputs": [], "after": [], "resolved": {"origin": {"x": 1, "y": 2, "z": 3}, **axes}},
        "output": {"body": {"kind": "solid"}, "boolean": {"kind": "new_body"}},
    }
    prim = fid("CylinderPrimitive", 1, 30)
    doc = document(
        [feature(prim, "Cylinder1", "primitive", value)], parameters=[parameter(8, "d8", 30.0, prim)]
    )
    f = parse_cadir(doc).features[0]
    assert f.definition_kind == "primitive"
    assert f.primitive == {
        "kind": "cylinder",
        "radius": 6.25,
        "height": 30.0,
        "base": [1.0, 2.0, 3.0],
        "axis": [0.0, 1.0, 0.0],
        "radius_parameter": "d7",
        "diameter": True,
        "height_parameter": "d8",
        "op": "new_body",
    }


def test_a_shell_that_removes_no_face_is_closed_and_one_whose_faces_are_opaque_is_not():
    thickness = {"kind": "offsets", "inside": literal(2.0)}
    none = {
        "removed": {"at": {"kind": "input"}, "picks": {"kind": "named", "value": []}},
        "thickness": thickness,
    }
    s = parse_cadir(document([feature(fid("Shell", 1, 80), "Shell1", "shell", none)])).features[0].shell
    assert s.closed is True
    pick = {"target": {"kind": "native", "value": {}}}
    opaque = {
        "removed": {"at": {"kind": "input"}, "picks": {"kind": "named", "value": [pick]}},
        "thickness": thickness,
    }
    s = parse_cadir(document([feature(fid("Shell", 1, 80), "Shell1", "shell", opaque)])).features[0].shell
    assert (s.closed, s.bounding_points) == (False, ())


def test_a_wire_body_a_feature_changes_is_not_one_of_its_outputs():
    """Fusion keeps edges in wire bodies of their own; an extrude changes one beside its solid, and
    pairing outputs with built bodies in order gave the solid's name to the wire."""
    wire = {"id": "f3d:brep:saved-edge-body#2", "kind": "wire"}
    geometry = {
        "bodies": [wire, body(1)],
        "regions": [{"id": "r0", "body": wire["id"]}, {"id": "r1", "body": "f3d:brep:entity#1"}],
        "shells": [{"id": "s0", "region": "r0"}, {"id": "s1", "region": "r1"}],
        "faces": [{"id": "f1", "shell": "s1", "surface": "x"}],
    }
    doc = document([feature(EXTRUDE_F, "Extrude1", "extrude", extrude([]))], geometry=geometry)
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    assert parse_cadir(doc).features[0].outputs == ("f3d:brep:entity#1",)


def test_a_feature_whose_state_the_file_gives_says_its_outputs_are_known():
    geometry = {
        "bodies": [body(1)],
        "regions": [{"id": "r1", "body": "f3d:brep:entity#1"}],
        "shells": [],
        "faces": [],
    }
    doc = document([feature(EXTRUDE_F, "Extrude1", "extrude", extrude([]))], geometry=geometry)
    assert parse_cadir(doc).features[0].outputs_known is False
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    assert parse_cadir(doc).features[0].outputs_known is True


def test_a_shell_gives_a_point_inside_each_planar_face_it_removes():
    """The plane of the face's edges names a face only when it is the one face there; a point inside
    the face names it whatever plane it lies in and however many faces share that plane."""
    (point,) = _shell_on("f9").face_points
    assert point[2] == pytest.approx(3.0) and 0.0 < point[0] < 10.0 and 0.0 < point[1] < 10.0
    assert _shell_on("f7").face_points == ()


def test_a_pattern_seeded_by_features_names_the_features_it_copies():
    def result(ident):
        return {"target": {"kind": "feature_result", "value": ident}}

    mirror = {
        "seeds": {
            "kind": "features",
            "features": {"at": {"kind": "input"}, "picks": {"kind": "named", "value": [result(EXTRUDE_F)]}},
        },
        "layout": {
            "kind": "mirror",
            "value": {
                "plane": {
                    "inputs": [],
                    "resolved": {"origin": _xyz(0, 0, 0), "normal": _xyz(1, 0, 0), "x_axis": _xyz(0, 1, 0)},
                }
            },
        },
        "instances": {"kind": "implicit", "value": []},
    }
    features = parse_cadir(
        document(
            [
                feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
                feature(fid("Mirror", 1, 60), "Mirror1", "pattern", mirror),
            ]
        )
    ).features
    assert features[1].pattern.seed_kind == "features"
    assert features[1].pattern.seed_features == (features[0].item,) == (30,)


def test_a_face_with_a_round_hole_gets_a_point_outside_the_true_hole():
    """Read on a private design: an annulus between r 10 and r 20.5, whose point was drawn inside
    the hole's polygon of 8 chords but within the circle itself, so the engine took the hole's wall."""
    from f3d2solidcraft.reader.cadir11 import _face_profile

    def circle(radius):
        return {
            "geometry": {
                "kind": "solved",
                "value": {
                    "kind": "circle",
                    "center": _xyz(0, 0, 0),
                    "axis": _xyz(0, 0, 1),
                    "ref_direction": _xyz(1, 0, 0),
                    "radius": radius,
                },
            }
        }

    plane = {"kind": "plane", "origin": _xyz(0, 0, 0), "normal": _xyz(0, 0, 1), "u_axis": _xyz(1, 0, 0)}
    state = {
        "faces": {"f": {"surface": "s", "shell": "h", "loops": {"loops": ["l1", "l2"]}}},
        "surfaces": {"s": {"geometry": {"kind": "solved", "value": plane}}},
        "loops": {"l1": {"boundary": {"coedges": ["k1"]}}, "l2": {"boundary": {"coedges": ["k2"]}}},
        "coedges": {"k1": {"edge": "e1"}, "k2": {"edge": "e2"}},
        "edges": {
            "e1": {"carrier": {"curve": "c1", "param_range": [-math.pi, math.pi]}},
            "e2": {"carrier": {"curve": "c2", "param_range": [-math.pi, math.pi]}},
        },
        "curves": {"c1": circle(20.5), "c2": circle(10.0)},
        "shells": {"h": {"region": "r"}},
        "regions": {"r": {"body": "b"}},
    }
    point = _face_profile(state, "f")["point"]
    assert 10.0 < math.hypot(point[0], point[1]) < 20.5


def test_an_edge_split_in_the_input_state_is_every_piece_of_it():
    """Read on a private design: a chamfer seed cadmpeg resolves to two candidate edges (the edge
    split by a notch cut later in the sketch), and the state after the chamfer has a face for each
    piece: 9 new faces for 8 seeds."""
    seen = {
        "target": {"kind": "native", "value": {}},
        "witness": {"point": {"x": 5.0, "y": 0.0, "z": 3.0}, "curves": []},
        "resolved": [{"kind": "edge", "value": "e0"}],
    }
    split = {
        "target": {"kind": "native", "value": {}},
        "resolution": {
            "kind": "unresolved",
            "reason": "multiple_candidates",
            "candidates": [{"kind": "edge", "value": "e1"}, {"kind": "edge", "value": "e2"}],
        },
    }
    picks = {"kind": "rule", "value": {"terms": [{"rule": {"kind": "explicit"}, "seeds": [seen, split]}]}}
    chamfer = {
        "sets": [
            {
                "edges": {"at": {"kind": "input"}, "picks": picks},
                "size": {"kind": "distance", "value": literal(1.0)},
            }
        ]
    }
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("Chamfer", 1, 90), "Chamfer1", "chamfer", chamfer),
        ],
        geometry=_face_geometry(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    op = parse_cadir(doc).features[1].edge_op
    assert op.edge_count == 3
    assert sorted(op.edge_points) == sorted([(5.0, 0.0, 3.0), (10.0, 5.0, 3.0), (5.0, 10.0, 3.0)])


def test_a_kind_cadmpeg_typed_and_the_reader_does_not_translate_keeps_cadmpeg_s_kind():
    # So the report says "no mapper for Sweep (cadmpeg decoded it as sweep)": a mapper to write, not
    # the decoder's opaque record, which stays `native`.
    typed, opaque = parse_cadir(
        document(
            [
                feature(fid("Sweep", 1, 70), "Sweep1", "sweep", {"path": {}}),
                feature(fid("Revolve", 1, 71), "Revolve1", "unresolved", {"family": "revolve"}),
            ]
        )
    ).features
    assert (typed.definition_kind, opaque.definition_kind) == ("sweep", "native")


def _elliptic_face_geometry():
    """Face f9 at z = 3: a 4 x 2 half-ellipse arc (x >= 0) closed by the segment of the y axis."""
    geometry = _face_geometry()
    geometry["curves"].append(
        {
            "id": "c7",
            "geometry": {
                "kind": "solved",
                "value": {
                    "kind": "ellipse",
                    "center": _xyz(0, 0, 3),
                    "axis": _xyz(0, 0, 1),
                    "major_direction": _xyz(1, 0, 0),
                    "major_radius": 4.0,
                    "minor_radius": 2.0,
                },
            },
        }
    )
    geometry["curves"].append(
        {
            "id": "c6",
            "geometry": {
                "kind": "solved",
                "value": {"kind": "line", "origin": _xyz(0, 2, 3), "direction": _xyz(0, -1, 0)},
            },
        }
    )
    geometry["edges"] += [
        {"id": "e7", "carrier": {"curve": "c7", "param_range": [-math.pi / 2, math.pi / 2]}},
        {"id": "e6", "carrier": {"curve": "c6", "param_range": [0.0, 4.0]}},
    ]
    geometry["coedges"] += [{"id": "k7", "edge": "e7"}, {"id": "k6", "edge": "e6"}]
    geometry["loops"][0]["boundary"]["coedges"] = ["k7", "k6"]
    return geometry


def test_a_shell_gives_a_point_inside_a_planar_face_bounded_by_an_ellipse():
    shell = {"removed": picked("face", "f9"), "thickness": {"kind": "offsets", "inside": literal(2.0)}}
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("Shell", 1, 80), "Shell1", "shell", shell),
        ],
        geometry=_elliptic_face_geometry(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    s = parse_cadir(doc).features[1].shell
    # The edge points: the ellipse at the middle of its range is its major vertex (4, 0, 3).
    ellipse, line = sorted(s.bounding_points, reverse=True)
    assert ellipse == pytest.approx((4.0, 0.0, 3.0)) and line == pytest.approx((0.0, 0.0, 3.0))
    ((x, y, z),) = s.face_points
    assert z == 3.0 and x > 0 and (x / 4) ** 2 + (y / 2) ** 2 < 1


def test_an_extrude_to_a_point_stops_at_the_plane_through_it_parallel_to_its_sketch():
    # The sketch's plane is z = 5 with normal +z: the point at z = 12 is where a face parallel to it
    # would be, so the side reads as a `to_face` at that plane.
    point = {"kind": "to_point", "value": {"inputs": [], "resolved": _xyz(3, 4, 12)}}
    span = {"kind": "between", "start": {"kind": "at_origin"}, "end": point}
    picks = [region([use(c) for c, _, _ in SQUARE])]
    doc = document([sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude(picks, span=span))])
    ex = parse_cadir(doc).features[1].extrude
    assert (ex.termination, ex.to_face_plane) == ("to_face", ((3.0, 4.0, 12.0), (0.0, 0.0, 1.0)))


def test_an_extrude_to_a_curved_face_reads_its_surface_and_body_in_the_input_state():
    # f8 lies on a cylinder of r 2 about z: no plane to stop at, so the side carries the cylinder
    # and the body for the mapper to find the face on the rebuilt body.
    geometry = _face_geometry()
    geometry["surfaces"].append(
        {
            "id": "q",
            "geometry": {
                "kind": "solved",
                "value": {"kind": "cylinder", "origin": _xyz(0, 0, 0), "axis": _xyz(0, 0, 1), "radius": 2.0},
            },
        }
    )
    face = {"target": {"kind": "native", "value": {}}, "resolved": [{"kind": "face", "value": "f8"}]}
    end = {
        "kind": "to_geometry",
        "value": {
            "target": {"at": {"kind": "input"}, "picks": {"kind": "named", "value": [face]}},
            "extend": literal(True),
        },
    }
    span = {"kind": "between", "start": {"kind": "at_origin"}, "end": end}
    picks = [region([use(c) for c, _, _ in SQUARE])]
    second = fid("Extrude", 2, 81)
    doc = document(
        [
            sketch_feature(),
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(second, "Extrude2", "extrude", extrude(picks, span=span)),
        ],
        geometry=geometry,
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    ex = parse_cadir(doc).features[2].extrude
    assert (ex.termination, ex.to_face_plane, ex.to_face_body) == ("to_face", None, "f3d:brep:entity#1")
    assert ex.to_face_extended
    assert ex.to_face_surface == {
        "kind": "cylinder",
        "origin": (0.0, 0.0, 0.0),
        "axis": (0.0, 0.0, 1.0),
        "radius": 2.0,
        "span": (7.0, 7.0),
    }


def test_fillet_edges_name_the_body_each_lies_on_in_the_input_state():
    # In `_face_geometry` the edges e0..e3 bound face f9, which lies on body 1.
    seeds = [
        {
            "target": {"kind": "native", "value": {}},
            "witness": {"point": _xyz(5, 0, 3)},
            "resolved": [{"kind": "edge", "value": "e0"}],
        },
        {
            "target": {"kind": "native", "value": {}},
            "witness": {"point": _xyz(10, 5, 3)},
            "resolved": [{"kind": "edge", "value": "e1"}],
        },
    ]
    picks = {"kind": "rule", "value": {"terms": [{"rule": {"kind": "explicit"}, "seeds": seeds}]}}
    fillet = {
        "sets": [
            {
                "kind": "edges",
                "edges": {"at": {"kind": "input"}, "picks": picks},
                "section": {"size": {"kind": "radius", "value": param(7)}},
            }
        ]
    }
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(fid("Fillet", 1, 40), "Fillet1", "fillet", fillet),
        ],
        geometry=_face_geometry(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    op = parse_cadir(doc).features[1].edge_op
    assert op.edge_bodies == ("f3d:brep:entity#1", "f3d:brep:entity#1")


@pytest.mark.parametrize("height_in", ["text", "options"])
def test_a_sketch_text_is_read_with_its_words_font_and_height(height_in):
    """CADIR 11 states a text's words and style and no place; its height is in either of two spots."""
    text = {"content": "A1", "font": "Arial", "angle": literal(0.5)}
    height = {"f3d:text_height": {"kind": "length", "value": param(8)}} if height_in == "options" else {}
    if height_in == "text":
        text["height"] = param(8)
    record = {
        "id": eid("t9"),
        "sketch": SKETCH,
        "definition": {"kind": "defined", "value": {"form": {"kind": "text", "value": {"text": text}}}},
        "native_options": height,
    }
    doc = document([sketch_feature()], [record], parameters=[parameter(8, "d8", 6.75)])
    (entity,) = [e for e in parse_cadir(doc).sketches[SKETCH].entities if e.kind == "text"]
    assert entity.geometry == {
        "kind": "text",
        "text": "A1",
        "font": "Arial",
        "height": 6.75,
        "height_param": "d8",
        "angle": 0.5,
    }


def _boxed_state(top) -> dict:
    """A 10 mm square prism on the sketch's plane z = 5, its two walls across x drawn up to `top`."""
    from f3d2solidcraft.reader.cadir11 import _ARENAS

    state = {arena: {} for arena in _ARENAS.values()}
    state["shells"]["s"], state["regions"]["r"] = {"region": "r"}, {"body": "b"}
    for x, up in ((0.0, 1.0), (10.0, -1.0)):
        corners = [(x, 0.0, 5.0), (x, 10.0, 5.0), (x, 10.0, top[1]), (x, 0.0, top[0])]
        coedges = []
        for i, (a, b) in enumerate(zip(corners, corners[1:] + corners[:1], strict=True)):
            name = f"{x}{i}"
            line = {"origin": _xyz(*a), "direction": _xyz(*(q - p for p, q in zip(a, b, strict=True)))}
            state["curves"][name] = {"geometry": {"kind": "solved", "value": {"kind": "line", **line}}}
            state["edges"][name] = {"carrier": {"curve": name, "param_range": [0.0, 1.0]}}
            state["coedges"][name] = {"edge": name}
            coedges.append(name)
        plane = {"kind": "plane", "origin": _xyz(x, 0, 0), "normal": _xyz(up, 0, 0), "u_axis": _xyz(0, 1, 0)}
        state["surfaces"][f"p{x}"] = {"geometry": {"kind": "solved", "value": plane}}
        state["loops"][f"l{x}"] = {"boundary": {"kind": "ring", "coedges": coedges}}
        state["faces"][f"f{x}"] = {"shell": "s", "surface": f"p{x}", "loops": {"loops": [f"l{x}"]}}
    return state


def test_an_extrude_whose_target_is_not_read_ends_where_the_files_walls_do():
    from f3d2solidcraft.reader.cadir11 import _ARENAS, _end_by_state

    empty = {arena: {} for arena in _ARENAS.values()}
    planes = {SKETCH: ((0.0, 0.0, 5.0), (0.0, 0.0, 1.0))}

    def ended(top, side):
        definition = {
            "extent": {"kind": "one_sided", "side": {"termination": side}},
            "profile": {"kind": "sketch", "value": SKETCH},
        }
        _end_by_state(definition, empty, _boxed_state(top), planes)
        return definition["extent"]["side"]["termination"]

    cylinder = {"kind": "to_face", "surface": {"kind": "cylinder"}}
    flat = {"origin": pytest.approx([0.0, 0.0, 1.0]), "normal": [0.0, 0.0, 1.0]}
    assert ended((1.0, 1.0), {"kind": "to_face"}) == {"kind": "to_face", "plane": flat}
    # A face of another shape than the end the file has is not the one it stopped at.
    assert ended((1.0, 1.0), cylinder)["plane"] == flat
    # Walls that end at a slant have no one end, and a side the file reads is left alone.
    assert ended((1.0, 2.0), cylinder) == cylinder
    assert ended((1.0, 1.0), {"kind": "blind", "length": 9.0}) == {"kind": "blind", "length": 9.0}


def _pattern_of(layout: dict) -> dict:
    relation = {"kind": "pattern", "value": {"seeds": [eid("c1:0")], "layout": layout, "instances": []}}
    listed = [parameter(8, "d8", 3.0, SKETCH_F, 0), parameter(9, "d9", math.tau, SKETCH_F)]
    doc = document([sketch_feature()], constraints=[constraint(1, relation)], parameters=listed)
    (pattern,) = parse_cadir(doc).sketches[SKETCH].constraints
    return pattern.definition["pattern"]


def test_a_circular_sketch_pattern_keeps_its_centre_its_count_and_its_turn():
    spacing = {"kind": "span", "value": {"count": param(8), "span": param(9)}}
    center = {"kind": "frame", "value": "origin"}
    pattern = _pattern_of({"kind": "circular", "value": {"center": center, "spacing": spacing}})
    assert pattern["center"] == {"kind": "frame", "frame": "origin"}
    (turn,) = pattern["directions"]
    assert (turn["spacing"], turn["count"], turn["count_parameter"]) == ("span", 3, "d8")
    assert turn["amount"] == pytest.approx(360.0) and turn["amount_parameter"] == "d9"


def test_a_rectangular_sketch_pattern_keeps_each_way_it_runs():
    across = {"kind": "span", "value": {"count": literal(2), "span": literal(12.0)}}
    ways = [
        {"direction": {"kind": "angle", "value": literal(math.pi / 2)}, "spacing": across},
        {"direction": {"kind": "entity", "value": eid("c2:0")}, "spacing": across},
    ]
    pattern = _pattern_of({"kind": "linear", "value": {"directions": ways}})
    assert "center" not in pattern
    first, second = pattern["directions"]
    assert (first["count"], first["amount"], first["count_parameter"]) == (2, 12.0, None)
    assert first["angle"] == pytest.approx(90.0) and first["line"] is None
    assert second["angle"] is None and second["line"] == eid("c2:0")


def _handled(at, way, relation="midpoint") -> bool:
    """Whether a line of a sketch with a parabola through (0, 0), (5, 5) and (10, 0) is construction."""
    spline = {
        "id": eid("s:0"),
        "sketch": SKETCH,
        "construction": False,
        "definition": {
            "kind": "free",
            "value": {
                "kind": "nurbs",
                "value": {
                    "degree": 2,
                    "knots": [0.0, 0.0, 0.0, 1.0, 1.0, 1.0],
                    "poles": {
                        "kind": "rational",
                        "points": [
                            {"point": {"u": u, "v": v}, "weight": 1.0} for u, v in ((0, 0), (5, 10), (10, 0))
                        ],
                    },
                },
            },
        },
    }
    point = {**spline, "id": eid("p1")}
    point["definition"] = {"kind": "free", "value": {"kind": "point", "value": {"u": at[0], "v": at[1]}}}
    handle = line("h:0", *(tuple(c + side * w for c, w in zip(at, way)) for side in (-1, 1)))
    held = {"a": {"kind": "entity", "value": eid("p1")}, "b": {"kind": "entity", "value": eid("h:0")}}
    if relation == "midpoint":
        held = {"point": eid("p1"), "of": {"kind": "entity", "value": eid("h:0")}}
    constraint = {"id": "c1", "sketch": SKETCH, "relation": {"kind": relation, "value": held}}
    doc = document(extra_entities=[spline, point, handle], constraints=[constraint])
    (sketch,) = parse_cadir(doc).sketches.values()
    return {e.id: e.construction for e in sketch.entities}[eid("h:0")]


def test_the_tangent_handle_of_a_spline_is_no_edge_of_a_region():
    """Fusion draws it solid and no region ends on it: the spline's top and its end."""
    assert _handled((5.0, 5.0), (2.0, 0.0))
    assert _handled((0.0, 0.0), (-1.0, -2.0))


def test_a_line_that_only_meets_a_spline_is_an_edge_like_any_other():
    assert not _handled((5.0, 5.0), (2.0, 0.1))  # across it
    assert not _handled((5.0, 5.1), (2.0, 0.0))  # beside it
    assert not _handled((5.0, 5.0), (2.0, 0.0), "coincident")  # not held by its middle


@pytest.mark.parametrize(
    ("heights", "stated", "runs"),
    [
        ((0.0, -5.0), "profile_normal", "reversed_profile_normal"),
        ((0.0, 5.0), "reversed_profile_normal", "profile_normal"),
        ((0.0, 5.0), "profile_normal", "profile_normal"),
        ((-5.0, 5.0), "profile_normal", "profile_normal"),  # on both sides: what is stated stands
        ((0.0,), "profile_normal", "profile_normal"),
    ],
)
def test_a_cut_through_everything_runs_to_the_side_the_state_shows(heights, stated, runs):
    from f3d2solidcraft.reader.cadir11 import _side_by_state

    def state(at):
        return {
            "vertices": {f"v{i}": {"point": f"p{i}"} for i in range(len(at))},
            "points": {f"p{i}": {"position": {"x": 1.0, "y": 2.0, "z": 3.0 + z}} for i, z in enumerate(at)},
        }

    definition = {
        "op": "cut",
        "profile": {"value": {"sketch": "s"}},
        "extent": {"kind": "one_sided", "side": {"termination": {"kind": "through_all"}}},
        "start": {"kind": "profile_plane"},
        "direction": {"kind": stated},
    }
    _side_by_state(definition, state(()), state(heights), {"s": ((0.0, 0.0, 3.0), (0.0, 0.0, 1.0))})
    assert definition["direction"]["kind"] == runs
