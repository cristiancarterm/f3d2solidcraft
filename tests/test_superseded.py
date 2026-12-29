"""A feature whose body the fallback import replaces was never verified: it is not exact."""

from types import SimpleNamespace

from f3d2solidcraft.fallback import SUPERSEDED, _supersede
from f3d2solidcraft.replay import FeatureReport, ReplayResult


def _run():
    features = [
        SimpleNamespace(ordinal=1, outputs=()),
        SimpleNamespace(ordinal=2, outputs=("b1",)),
        SimpleNamespace(ordinal=3, outputs=("b1",)),
        SimpleNamespace(ordinal=4, outputs=("b1", "b2")),
        SimpleNamespace(ordinal=5, outputs=("b2",)),
    ]
    ctx = SimpleNamespace(design=SimpleNamespace(features=features))
    rows = [
        FeatureReport(1, "Sketch1", "Sketch", "exact"),
        FeatureReport(2, "Revolve1", "Revolve", "exact"),
        FeatureReport(3, "Thread1", "Thread", "fallback", "refused"),
        FeatureReport(4, "Combine1", "Combine", "inferred"),
        FeatureReport(5, "Extrude1", "Extrude", "exact"),
    ]
    result = ReplayResult(features=rows, fallback_bodies={"b1"}, parameter_warnings=[])
    _supersede(ctx, result, {"b1"})
    return {r.ordinal: (r.status, r.detail) for r in result.features}


def test_a_feature_whose_only_body_is_replaced_falls_back_as_superseded():
    rows = _run()
    assert rows[2][0] == "fallback" and rows[2][1].startswith(SUPERSEDED)


def test_sketches_bodies_kept_native_and_the_refusal_itself_are_untouched():
    rows = _run()
    assert rows[1] == ("exact", "")
    assert rows[3] == ("fallback", "refused")
    assert rows[4][0] == "inferred" and rows[5][0] == "exact"
