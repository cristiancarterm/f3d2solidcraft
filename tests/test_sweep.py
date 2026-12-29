"""Sweep: a sketch profile along a path of sketch curves or of a body's edges."""

import pytest
from test_cadir11 import (
    EXTRUDE_F,
    SQUARE,
    _face_geometry,
    _xyz,
    document,
    eid,
    extrude,
    feature,
    fid,
    literal,
    picked,
    region,
    sketch_feature,
    use,
)

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.sweep import _path, map_sweep
from f3d2solidcraft.model import Design, Feature, Sketch, SketchEntity, Sweep
from f3d2solidcraft.reader.cadir import parse_cadir

SWEEP_F = fid("Sweep", 1, 99)


def _sweep(path: dict, against: float = 0.0) -> dict:
    return {
        "section": {
            "kind": "profile",
            "at": {"kind": "input"},
            "picks": {"kind": "named", "value": [region([use(c) for c, _, _ in SQUARE])]},
        },
        "path": path,
        "guides": [],
        "controls": {"orientation": {"kind": "follow_path"}},
        "extent": {"along": literal(1.0), "against": literal(against)},
        "limits": {},
        "output": {
            "body": {"kind": "solid"},
            "boolean": {
                "kind": "apply",
                "op": {"kind": "cut"},
                "targets": picked("body", "f3d:brep:entity#1"),
            },
        },
    }


def _read(path: dict):
    doc = document(
        [
            sketch_feature(),
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(SWEEP_F, "Sweep1", "sweep", _sweep(path)),
        ],
        geometry=_face_geometry(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    return parse_cadir(doc).features[2]


def test_a_sweep_along_sketch_curves_reads_its_regions_its_curves_and_its_boolean():
    path = {
        "at": {"kind": "input"},
        "picks": {
            "kind": "named",
            "value": [{"target": {"kind": "sketch_entity", "value": eid(c)}} for c in ("c1", "c2")],
        },
    }
    f = _read(path)
    s = f.sweep
    assert (f.definition_kind, s.profile_kind, s.path_kind) == ("sweep", "sketch_regions", "sketch_curves")
    assert s.path_entities == (eid("c1"), eid("c2")) and s.regions
    assert (s.along, s.against, s.orientation, s.guides, s.op, s.targets, s.solid) == (
        1.0,
        0.0,
        "follow_path",
        0,
        "cut",
        ("f3d:brep:entity#1",),
        True,
    )


def test_a_sweep_along_body_edges_reads_a_point_on_each_and_the_body_it_lies_on():
    edge = {
        "target": {"kind": "native", "value": {}},
        "witness": {"point": _xyz(5, 0, 3), "curves": []},
        "resolved": [{"kind": "edge", "value": "e0"}],
    }
    s = _read({"at": {"kind": "input"}, "picks": {"kind": "named", "value": [edge]}}).sweep
    assert (s.path_kind, s.path_points, s.path_bodies) == (
        "edges",
        ((5.0, 0.0, 3.0),),
        ("f3d:brep:entity#1",),
    )


def _ctx(**sweep_fields):
    fields = {
        "profile_kind": "sketch_regions",
        "sketch": "s1",
        "path_kind": "sketch_curves",
        "path_entities": ("p1", "p2"),
        "path_points": (),
        "path_bodies": (),
        "along": 1.0,
        "against": 0.0,
        "orientation": "follow_path",
        "other_controls": (),
        "guides": 0,
        "op": "cut",
        "targets": ("b1",),
        "solid": True,
    }
    fields.update(sweep_fields)
    sweep = Sweep(**fields)
    feature = Feature(
        ordinal=5,
        name="Sweep1",
        tag="Sweep",
        definition_kind="sweep",
        suppressed=False,
        outputs=("b1",),
        sweep=sweep,
    )
    path_sketch = Sketch(
        "s2", None, (SketchEntity("p1", "line", False, {}), SketchEntity("p2", "arc", False, {})), (), ()
    )
    design = Design(source="", parameters=[], sketches={"s2": path_sketch}, features=[feature], bodies=[])
    ctx = Context(
        None,
        design,
        {},
        {"s1": "Sketch1", "s2": "Sketch2"},
        {"p1": ("l1",), "p2": ("a1", "a2")},
        {"b1": "Body1"},
        {},
    )
    return sweep, feature, ctx


def test_a_path_of_sketch_curves_is_its_sketch_and_every_curve_each_entity_was_drawn_as():
    sweep, _, ctx = _ctx()
    assert _path(ctx, sweep) == {"path_sketch": "Sketch2", "path": ["l1", "a1", "a2"]}


def test_a_path_of_edges_is_its_body_and_a_point_on_each_edge():
    sweep, _, ctx = _ctx(path_kind="edges", path_points=((5.0, 0.0, 3.0),), path_bodies=("b1",))
    assert _path(ctx, sweep) == {"path_body": "Body1", "path_edges": [[5.0, 0.0, 3.0]]}


@pytest.mark.parametrize(
    "change, said",
    [
        ({"guides": 1}, "a plain sweep following its path"),
        ({"other_controls": ("twist",)}, "a plain sweep following its path"),
        ({"against": 0.5}, "runs 1.0 of its path along and 0.5 against"),
        ({"solid": False}, "surface"),
        ({"path_kind": "native"}, "sketch curves or body edges are read"),
    ],
)
def test_what_is_not_read_is_refused(change, said):
    _, feature, ctx = _ctx(**change)
    with pytest.raises(Unsupported, match=said):
        map_sweep(feature, ctx)
