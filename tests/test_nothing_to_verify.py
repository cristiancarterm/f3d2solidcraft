"""Why a conversion is not verified: a design with no solid at all is not an original nobody could read."""

import pytest

from f3d2solidcraft.cli import _unverified
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.extrude import map_extrude
from f3d2solidcraft.model import Body, Design, Feature


def _design(bodies) -> Design:
    return Design(source="", parameters=[], sketches={}, features=[], bodies=bodies)


def test_a_design_with_no_body_says_there_is_nothing_to_compare():
    assert "holds no solid" in _unverified(_design([]))
    assert _unverified(_design([Body("b", True)])) == "the original could not be read"


def test_an_extrude_cadmpeg_left_opaque_is_refused_as_such():
    feature = Feature(
        ordinal=4, name="Extrude3", tag="Extrude", definition_kind="native", suppressed=False, outputs=()
    )
    ctx = Context(None, _design([]), {}, {}, {}, {}, {})
    with pytest.raises(Unsupported, match="cadmpeg typed no definition"):
        map_extrude(feature, ctx)
