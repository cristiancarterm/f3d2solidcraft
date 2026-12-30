"""Sketch ellipses: a whole one drawn as an ellipse, an arc of one as exact conics."""

import math

import pytest

from f3d2solidcraft.geometry import ellipse_at, entity_points, segment_points
from f3d2solidcraft.mappers.sketch import _draw
from f3d2solidcraft.model import SketchEntity

# A 4 x 2 ellipse about (1, 1), its major axis along +v.
GEOMETRY = {"kind": "ellipse", "center": {"u": 1.0, "v": 1.0}, "major": [0.0, 1.0], "radii": [4.0, 2.0]}


def _entity(**more):
    return SketchEntity("e1", "ellipse", False, {**GEOMETRY, **more})


def test_the_parameter_runs_from_the_major_axis_a_quarter_turn_counterclockwise_to_the_minor():
    assert ellipse_at(GEOMETRY, 0.0) == pytest.approx((1.0, 5.0))
    assert ellipse_at(GEOMETRY, math.pi / 2) == pytest.approx((-1.0, 1.0))


def test_a_whole_ellipse_is_a_closed_ring_and_an_arc_runs_between_its_range():
    ring = entity_points(_entity(range=None), segments=8)
    assert len(ring) == 8 and ring[0] == pytest.approx((1.0, 5.0))
    arc = entity_points(_entity(range=[0.0, math.pi / 2]), segments=4)
    assert arc[0] == pytest.approx((1.0, 5.0)) and arc[-1] == pytest.approx((-1.0, 1.0))
    piece = segment_points(_entity(range=None), math.pi / 2, math.pi, segments=2)
    assert piece[-1] == pytest.approx((1.0, -3.0))


def test_a_whole_ellipse_is_drawn_as_one_without_its_axes():
    ((step,),) = [_draw(_entity(range=None))]
    assert step == {
        "command": "sketch.ellipse",
        "params": {
            "center": [1.0, 1.0],
            "major": [1.0, 5.0],
            "minor_radius": 2.0,
            "axes": False,
            "construction": False,
        },
    }


def test_an_arc_of_ellipse_is_drawn_as_conics_of_a_quarter_turn_at_most_meeting_end_to_end():
    steps = _draw(_entity(range=[0.0, 3 * math.pi / 4]))
    assert [s["command"] for s in steps] == ["sketch.conic", "sketch.conic"]
    first, second = (s["params"] for s in steps)
    assert first["start"] == pytest.approx([1.0, 5.0]) and second["end"] == pytest.approx(
        list(ellipse_at(GEOMETRY, 3 * math.pi / 4))
    )
    assert first["end"] == pytest.approx(second["start"])
    # Each piece spans 3 pi / 8: its weight is cos(3 pi / 16), and rho is w / (1 + w).
    w = math.cos(3 * math.pi / 16)
    assert first["rho"] == pytest.approx(w / (1 + w))
    # The apex is where the end tangents meet: on the ray through the piece's middle, 1 / w out.
    middle = ellipse_at(GEOMETRY, 3 * math.pi / 16)
    assert first["apex"] == pytest.approx([1.0 + (middle[0] - 1.0) / w, 1.0 + (middle[1] - 1.0) / w])
