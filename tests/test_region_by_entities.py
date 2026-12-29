"""A region the file names by its own boundary entities is not second-guessed by an overlap."""

from types import SimpleNamespace

from f3d2solidcraft.mappers.extrude import _named_by_entities
from f3d2solidcraft.model import BoundaryUse, RegionPick

# Three regions of one sketch: a hexagon and two slivers that share its edge l6.
PROFILES = [
    {"curves": ["l1", "l2", "l3", "l4", "l5", "l6"], "holes": []},
    {"curves": ["a1", "l7", "l8", "l6"], "holes": []},
    {"curves": ["a2", "l9", "l10", "l6"], "holes": []},
]
CTX = SimpleNamespace(curve_ids={f"e{i}": (f"l{i}",) for i in range(1, 11)})


def _pick(*entities, fragment=None) -> RegionPick:
    return RegionPick(sketch="s", outer=tuple(BoundaryUse(e, fragment_index=fragment) for e in entities))


def _extrude(*picks):
    return SimpleNamespace(region_picks=picks)


def test_the_region_whose_curves_are_the_named_entities_is_named_by_them():
    hexagon = _pick("e1", "e2", "e3", "e4", "e5", "e6")
    assert _named_by_entities(CTX, _extrude(hexagon), PROFILES, [0])


def test_more_regions_than_the_file_names_are_not():
    hexagon = _pick("e1", "e2", "e3", "e4", "e5", "e6")
    assert not _named_by_entities(CTX, _extrude(hexagon), PROFILES, [0, 1, 2])


def test_a_region_named_by_fragments_of_entities_or_not_at_all_is_not():
    assert not _named_by_entities(CTX, _extrude(), PROFILES, [0])
    fragments = _pick("e1", "e2", "e3", "e4", "e5", "e6", fragment=0)
    assert not _named_by_entities(CTX, _extrude(fragments), PROFILES, [0])
