"""Extrudes that start off their sketch plane (CADIR 11 `origin: offset`)."""

import dataclasses

import pytest

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.extrude import _extent, map_extrude
from f3d2solidcraft.model import Design, Extrude, Feature, Parameter


def _offset(**more) -> Feature:
    extrude = Extrude(
        profile_kind="sketch",
        sketch="s",
        profiles=(),
        op="new_body",
        reversed=False,
        extent_kind="one_sided",
        termination="blind",
        length_mm=5.0,
        origin_kind="offset",
        start_offset_mm=4.6,
        start_offset_param="d2",
    )
    return Feature(
        ordinal=1,
        name="Extrude1",
        tag="Extrude",
        definition_kind="extrude",
        suppressed=False,
        outputs=(),
        extrude=dataclasses.replace(extrude, **more),
    )


def _ctx(feature: Feature) -> Context:
    parameters = [Parameter("d2", "4.6 mm", "", "mm", 4.6)]
    design = Design(source="", parameters=parameters, sketches={}, features=[feature], bodies=[])
    return Context(None, design, {"d2": "fusion_d2"}, {}, {}, {}, {})


def test_the_offset_follows_its_parameter_along_the_sketch_normal():
    feature = _offset()
    assert _extent(_ctx(feature), feature)[0] == {"distance": "5.0 mm", "start_offset": "fusion_d2"}


def test_a_reversed_extrude_starts_on_the_other_side_of_its_plane():
    # Fusion's offset runs the way the extrude does; SolidCraft's runs along the sketch normal. Read
    # on a public design: offset 4.6 mm, reversed, 5 mm deep, its new points at -4.6 and -9.6 mm.
    feature = _offset(reversed=True)
    assert _extent(_ctx(feature), feature)[0]["start_offset"] == "-fusion_d2"
    feature = _offset(reversed=True, start_offset_negated=True)
    assert _extent(_ctx(feature), feature)[0]["start_offset"] == "fusion_d2"


def test_a_plain_offset_is_stated_as_a_length():
    feature = _offset(start_offset_param=None)
    assert _extent(_ctx(feature), feature)[0]["start_offset"] == "4.6 mm"


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ({"origin_kind": "from_object"}, "extrude start from_object"),
        (
            {"extent_kind": "two_sided", "second_termination": "blind", "second_length_mm": 1.0},
            "offset start and two sides",
        ),
    ],
)
def test_a_start_it_cannot_state_is_refused(more, said):
    feature = _offset(**more)
    with pytest.raises(Unsupported, match=said):
        map_extrude(feature, _ctx(feature))


def test_the_engine_offsets_the_start_along_the_sketch_normal_whatever_the_direction(tools):
    """The engine measurement `_extent` rests on, kept as a tripwire."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        spans = {}
        for direction in ("positive", "negative"):
            eng.execute("sketch.create", {"plane": "XY"})
            eng.execute("sketch.rectangle.two_point", {"p0": [0, 0], "p1": [10, 10]})
            eng.execute("sketch.finish", {})
            params = {
                "profiles": "all",
                "distance": "5 mm",
                "start_offset": "2 mm",
                "direction": direction,
                "operation": "new",
            }
            name = eng.execute("solid.extrude", params)["created_bodies"][0]
            box = next(b for b in eng.measure()["bodies"] if b["name"] == name)["bbox"]
            spans[direction] = (box["min"][2], box["max"][2])
    assert spans["positive"] == pytest.approx((2.0, 7.0), abs=1e-9)
    assert spans["negative"] == pytest.approx((-3.0, 2.0), abs=1e-9)
