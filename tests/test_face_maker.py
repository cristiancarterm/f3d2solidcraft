"""A pattern of faces the engine refuses: the earlier feature that made exactly those faces."""

from f3d2solidcraft.reader import cadir11


def _state(*faces):
    return {"faces": {face: {} for face in faces}}


def test_the_feature_whose_only_new_surface_is_the_seed_s_is_its_maker(monkeypatch):
    # A face's key is its name here: f1 a wall, h the hole a cut makes, b a boss another feature adds.
    monkeypatch.setattr(cadir11, "_surface_key", lambda _state, face: face)
    history = [
        ("cut", _state("f1"), _state("f1", "h")),
        ("boss", _state("f1", "h"), _state("f1", "h", "b")),
    ]
    assert cadir11._face_maker({"faces": ["h"]}, _state("f1", "h", "b"), history) == "cut"


def test_a_feature_that_made_more_than_the_seed_or_an_unkeyed_face_gives_none(monkeypatch):
    monkeypatch.setattr(cadir11, "_surface_key", lambda _state, face: None if face == "u" else face)
    history = [("cut", _state("f1"), _state("f1", "h", "floor"))]
    assert cadir11._face_maker({"faces": ["h"]}, _state("f1", "h", "floor"), history) is None
    assert cadir11._face_maker({"faces": ["u"]}, _state("u"), history) is None
