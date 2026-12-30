"""A join that adds no material at all is no evidence about its profile."""

from types import SimpleNamespace

from f3d2solidcraft.mappers.extrude import _join_misplaced


def _ctx(after: tuple[float, float]):
    oracle = SimpleNamespace(volume_of=lambda reference: 20000.0, shortfall=lambda target, reference: after)
    return SimpleNamespace(oracle=oracle)


def test_a_join_that_adds_nothing_is_not_condemned():
    """Read on a private design: the join's region already lay inside the body, 0.000 covered and
    0.000 gained, and that was read as material put where the finished body has none."""
    assert _join_misplaced(_ctx((2000.0, 50.0)), "Body1", ("ref", (2000.0, 50.0))) is None


def test_a_join_that_adds_only_what_the_original_lacks_still_is():
    why = _join_misplaced(_ctx((2000.0, 350.0)), "Body1", ("ref", (2000.0, 50.0)))
    assert why is not None and "none of it" in why
