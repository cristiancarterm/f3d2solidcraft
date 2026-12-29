"""A fillet or chamfer whose edge groups all share one size is one edge operation on all their edges."""

from f3d2solidcraft.reader.cadir import _edge_op


def _group(edges, radius=2.0) -> dict:
    return {
        "edges": {"kind": "historical", "value": {"state": "s", "edges": edges}},
        "radius": {"kind": "constant", "radius": radius},
    }


POINTS = {"s": {"e1": (0.0, 0.0, 0.0), "e2": (1.0, 0.0, 0.0), "e3": (2.0, 0.0, 0.0)}}


def test_groups_of_one_size_are_read_as_one():
    op = _edge_op({"definition": "fillet", "groups": [_group(["e1"]), _group(["e2", "e3"])]}, POINTS)
    assert (op.kind, op.value, op.edge_count) == ("fillet", 2.0, 3)
    assert op.edge_points == ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0))


def test_groups_of_different_sizes_are_still_not_read():
    assert _edge_op({"definition": "fillet", "groups": [_group(["e1"]), _group(["e2"], 1.0)]}, POINTS) is None
