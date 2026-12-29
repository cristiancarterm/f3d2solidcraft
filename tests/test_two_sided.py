"""Two-sided extrudes: both sides stated, each following its own parameter (CADIR 11 `between`)."""

import pytest

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.extrude import _extent, map_extrude
from f3d2solidcraft.model import Design, Extrude, Feature, Frame, Parameter, Sketch


def _two_sided(**more) -> Feature:
    extrude = Extrude(
        profile_kind="sketch",
        sketch="s",
        profiles=(),
        op="new_body",
        reversed=False,
        extent_kind="two_sided",
        termination="blind",
        length_mm=5.0,
        distance_param="d1",
        second_termination="blind",
        second_length_mm=3.0,
        second_distance_param="d2",
    )
    extrude = Extrude(**{**extrude.__dict__, **more})
    return Feature(
        ordinal=1,
        name="Extrude1",
        tag="Extrude",
        definition_kind="extrude",
        suppressed=False,
        outputs=(),
        extrude=extrude,
    )


def _ctx(feature: Feature) -> Context:
    parameters = [Parameter("d1", "5 mm", "AlongDistance", "mm", 5.0), Parameter("d2", "3 mm", "", "mm", 3.0)]
    design = Design(source="", parameters=parameters, sketches={}, features=[feature], bodies=[])
    return Context(None, design, {"d1": "fusion_d1", "d2": "fusion_d2"}, {}, {}, {}, {})


def test_each_side_follows_its_own_parameter():
    feature = _two_sided()
    assert _extent(_ctx(feature), feature) == ({"distance": "fusion_d1", "distance2": "fusion_d2"}, [])


def test_a_side_through_everything_is_stated_as_such():
    feature = _two_sided(second_termination="through_all", second_length_mm=None, second_distance_param=None)
    assert _extent(_ctx(feature), feature) == ({"distance": "fusion_d1", "through_all2": True}, [])
    feature = _two_sided(termination="through_all", length_mm=None, distance_param=None)
    assert _extent(_ctx(feature), feature) == ({"through_all": True, "distance2": "fusion_d2"}, [])


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ({"backward_sides": (False, True)}, "only one of its sides runs backward"),
        ({"second_termination": "to_face"}, "no geometry for the face it stops at"),
        ({"second_length_mm": None}, "no length"),
    ],
)
def test_a_two_sided_extrude_it_cannot_state_is_refused(more, said):
    feature = _two_sided(**more)
    with pytest.raises(Unsupported, match=said):
        map_extrude(feature, _ctx(feature))


def test_the_engine_puts_distance_along_the_direction_and_distance2_the_other_way(tools):
    """The engine measurement `_extent` rests on, kept as a tripwire."""
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        spans = {}
        for direction in ("positive", "negative"):
            eng.execute("sketch.create", {"plane": "XY"})
            eng.execute("sketch.rectangle.two_point", {"p0": [0, 0], "p1": [10, 10]})
            eng.execute("sketch.finish", {})
            out = eng.execute(
                "solid.extrude",
                {
                    "profiles": "all",
                    "distance": "5 mm",
                    "distance2": "3 mm",
                    "direction": direction,
                    "operation": "new",
                },
            )
            name = out["created_bodies"][0]
            box = next(b for b in eng.measure()["bodies"] if b["name"] == name)["bbox"]
            spans[direction] = (box["min"][2], box["max"][2])
    assert spans["positive"] == pytest.approx((-3.0, 5.0), abs=1e-9)
    assert spans["negative"] == pytest.approx((-5.0, 3.0), abs=1e-9)


def _on_a_sketch(feature: Feature) -> Context:
    ctx = _ctx(feature)
    frame = Frame(origin=(0.0, 0.0, 1.0), normal=(0.0, 0.0, 1.0), u_axis=(1.0, 0.0, 0.0))
    ctx.design.sketches["s"] = Sketch(id="s", frame=frame, entities=(), profiles=(), constraints=())
    return ctx


@pytest.mark.parametrize("reversed_", [False, True])
def test_a_side_to_a_face_runs_to_its_plane_on_its_own_side(reversed_):
    """The second side runs against the direction: a plane 4 mm on that side of the sketch."""
    below = -1.0 if not reversed_ else 1.0
    plane = ((3.0, 2.0, 1.0 + 4.0 * below), (0.0, 0.0, -1.0))
    feature = _two_sided(
        reversed=reversed_,
        second_termination="to_face",
        second_length_mm=None,
        second_distance_param=None,
        second_to_face_plane=plane,
    )
    extent, warnings = _extent(_on_a_sketch(feature), feature)
    assert extent == {"distance": "fusion_d1", "distance2": "4 mm"}
    assert "4 mm against the direction" in warnings[0]


def test_a_face_on_the_other_side_or_at_an_angle_is_refused():
    wrong_side = ((0.0, 0.0, 5.0), (0.0, 0.0, 1.0))
    tilted = ((0.0, 0.0, -5.0), (0.0, 1.0, 1.0))
    for plane, said in ((wrong_side, "not the side"), (tilted, "not parallel")):
        feature = _two_sided(second_termination="to_face", second_length_mm=None, second_to_face_plane=plane)
        with pytest.raises(Unsupported, match=said):
            _extent(_on_a_sketch(feature), feature)


def test_one_side_to_a_face_runs_along_the_direction():
    feature = _two_sided(
        extent_kind="one_sided",
        termination="to_face",
        length_mm=None,
        distance_param=None,
        second_termination="none",
        second_length_mm=None,
        second_distance_param=None,
        to_face_plane=((0.0, 0.0, 7.5), (0.0, 0.0, 1.0)),
    )
    assert _extent(_on_a_sketch(feature), feature)[0] == {"distance": "6.5 mm"}


def test_two_sides_that_both_run_backward_are_the_same_extrude_with_the_sides_swapped():
    """Both amounts negative: the first limit lies against the direction and the second along it."""
    feature = _two_sided(backward_sides=(True, True))
    assert _extent(_ctx(feature), feature) == ({"distance": "fusion_d2", "distance2": "fusion_d1"}, [])
