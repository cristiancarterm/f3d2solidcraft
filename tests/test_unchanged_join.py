"""A join or cut after which Fusion's own state shows no body changed: it is built as nothing."""

import pytest

from f3d2solidcraft.mappers import Context, NoGeometry
from f3d2solidcraft.mappers.extrude import map_extrude
from f3d2solidcraft.model import Design, Extrude, Feature

EXTRUDE = Extrude(
    profile_kind="sketch",
    sketch="s",
    profiles=(),
    op="join",
    reversed=False,
    extent_kind="one_sided",
    termination="blind",
    length_mm=5.0,
)


def test_a_join_that_changes_no_body_in_fusion_makes_no_geometry():
    feature = Feature(
        ordinal=6,
        name="Extrude6",
        tag="Extrude",
        definition_kind="extrude",
        suppressed=False,
        outputs=(),
        extrude=EXTRUDE,
        outputs_known=True,
    )
    ctx = Context(
        None, Design(source="", parameters=[], sketches={}, features=[feature], bodies=[]), {}, {}, {}, {}, {}
    )
    with pytest.raises(NoGeometry, match="changes no body"):
        map_extrude(feature, ctx)
