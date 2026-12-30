"""Pieces of a new body that touch only at an edge or a point: one body, unless Fusion made several."""

import dataclasses

from f3d2solidcraft.mappers import JOIN_TOUCHING
from f3d2solidcraft.mappers.extrude import touching_for
from f3d2solidcraft.model import Extrude, Feature

EXTRUDE = Extrude(
    profile_kind="sketch",
    sketch="s",
    profiles=(),
    op="new_body",
    reversed=False,
    extent_kind="one_sided",
    length_mm=5.0,
)
FEATURE = Feature(
    ordinal=1,
    name="Extrude1",
    tag="Extrude",
    definition_kind="extrude",
    suppressed=False,
    outputs=("a",),
    extrude=EXTRUDE,
)


def test_a_new_body_fusion_made_as_several_stays_several():
    assert touching_for(dataclasses.replace(FEATURE, outputs=("a", "b", "c", "d"))) == "separate"


def test_one_output_or_a_join_keeps_the_pieces_in_one_body():
    assert touching_for(FEATURE) == JOIN_TOUCHING
    joined = dataclasses.replace(FEATURE, outputs=("a", "b"), extrude=dataclasses.replace(EXTRUDE, op="join"))
    assert touching_for(joined) == JOIN_TOUCHING
