"""An opaque revolve profile: the one set of regions whose body has the file's faces."""

from types import SimpleNamespace

from f3d2solidcraft.mappers import revolve

FILE = (("cone", 1), ("plane", 4), ("sphere", 0), ("torus", 0))


def _shapes(monkeypatch, by_subset, total):
    monkeypatch.setattr(revolve, "engine_profiles", lambda *_: [{}] * total)
    monkeypatch.setattr(
        revolve, "_turned_shape", lambda _ctx, _name, subset, *_: by_subset.get(tuple(subset))
    )
    rev = SimpleNamespace(output_kinds=FILE, output_cylinders=(6.0, 9.0))
    return revolve._shaped_regions(None, rev, "Sketch1", {}, "new", [])


def test_a_radius_or_a_face_kind_apart_counts_one_face():
    a = ({"plane": 4, "cone": 1}, (6.0, 9.0))
    assert revolve.shape_distance(a, ({"plane": 4, "cone": 1}, (6.0005, 9.0))) == 0
    assert revolve.shape_distance(a, ({"plane": 4, "cone": 0}, (6.0, 9.0))) == 1
    assert revolve.shape_distance(a, ({"plane": 4, "cone": 1}, (9.0,))) == 1


def test_the_one_set_with_the_file_s_faces_is_the_profile(monkeypatch):
    shapes = {
        (0,): ({"plane": 4}, (6.0, 9.0)),
        (1,): ({"plane": 2, "cone": 1}, ()),
        (0, 1): ({"plane": 4, "cone": 1}, (6.0, 9.0)),
    }
    picks, said = _shapes(monkeypatch, shapes, 2)
    assert picks == [0, 1] and "one set" in said[0]


def test_a_near_miss_or_two_fits_is_no_answer(monkeypatch):
    near = {(0,): ({"plane": 4, "cone": 2}, (6.0, 9.0)), (1,): ({"plane": 1}, ()), (0, 1): None}
    assert _shapes(monkeypatch, near, 2) is None
    twice = {
        (0,): ({"plane": 4, "cone": 1}, (6.0, 9.0)),
        (1,): None,
        (0, 1): ({"plane": 4, "cone": 1}, (6.0, 9.0)),
    }
    assert _shapes(monkeypatch, twice, 2) is None
