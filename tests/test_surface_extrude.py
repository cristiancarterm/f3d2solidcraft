"""A Fusion surface extrude: walls swept from the curves the file names, no caps."""

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.extrude import map_extrude
from f3d2solidcraft.model import Design, Extrude, Feature


class _Engine:
    def __init__(self):
        self.ran = []

    def execute(self, command, params):
        self.ran.append((command, params))
        return {"created_bodies": ["Body2"]}


def _run(engine, **more):
    fields = {
        "profile_kind": "sketch_curves",
        "sketch": "s1",
        "profiles": (),
        "op": "new_body",
        "extent_kind": "one_sided",
        "termination": "blind",
        "length_mm": 12.0,
        "reversed": False,
        "sheet": True,
        "curve_groups": (("e1", "e2"), ("e1",)),
        "origin_kind": "profile_plane",
    }
    feature = Feature(
        ordinal=4,
        name="Extrude5",
        tag="Extrude",
        definition_kind="extrude",
        suppressed=False,
        outputs=("b2",),
        extrude=Extrude(**{**fields, **more}),
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    ctx = Context(engine, design, {}, {"s1": "Sketch7"}, {"e1": ("c1",), "e2": ("c2", "c3")}, {}, {})
    return map_extrude(feature, ctx)


def test_each_group_of_curves_is_a_body_swept_from_the_engine_curves_of_its_entities():
    engine = _Engine()
    _run(engine)
    (command, params), (_, second) = engine.ran
    assert second["curves"] == ["c1"]
    assert command == "surface.extrude" and params["direction"] == "positive"
    assert (params["sketch"], params["curves"], params["distance"]) == (
        "Sketch7",
        ["c1", "c2", "c3"],
        "12.0 mm",
    )


def test_a_curve_that_was_not_drawn_is_refused():
    with pytest.raises(Unsupported, match="1 of its 3 curves"):
        _run(_Engine(), curve_groups=(("e1", "e2", "e9"),))


def test_a_reversed_surface_extrude_runs_the_other_way():
    engine = _Engine()
    _run(engine, reversed=True)
    assert engine.ran[0][1]["direction"] == "negative"
