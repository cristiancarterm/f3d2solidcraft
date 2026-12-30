from types import SimpleNamespace

import pytest

from f3d2solidcraft.engine import CommandRefused
from f3d2solidcraft.mappers import fonts

FUSION = (40.0, 10.0)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    for name in ("Carved.ttf", "Carved Std.otf", "carved.txt"):
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setenv("F3D2SC_FONTS", str(tmp_path))
    monkeypatch.setattr(fonts, "_FOLDERS", ())
    return tmp_path


def _measure(outlines):
    def measure(font):
        if font not in outlines:
            raise CommandRefused("sketch.text", f"unknown font `{font}`")
        wide, tall = outlines[font]
        return [0.0, 0.0], [wide, tall]

    return measure


def test_a_family_solidcraft_has_is_drawn_by_its_name(folder):
    outlines = {"Carved": (20.0, 5.0), str(folder / "Carved.ttf"): (20.0, 5.0)}
    font, box, said = fonts.drawn("Carved", _measure(outlines), FUSION)
    assert (font, box, said) == ("Carved", ([0.0, 0.0], [20.0, 5.0]), [])


def test_a_file_of_the_same_name_and_outline_stands_in_and_is_named(folder):
    file = str(folder / "Carved.ttf")
    font, _, said = fonts.drawn("Carved", _measure({file: (20.0, 5.0)}), FUSION)
    assert font == file
    assert len(said) == 1 and "Carved" in said[0] and file in said[0]


def test_a_file_with_another_outline_is_not_the_font(folder):
    with pytest.raises(CommandRefused, match="unknown font `Carved`"):
        fonts.drawn("Carved", _measure({str(folder / "Carved.ttf"): (20.0, 6.0)}), FUSION)


def test_only_the_family_s_own_name_is_looked_for(folder):
    assert fonts.readable("CARVED") == [folder / "Carved.ttf"]
    assert fonts.readable("Carved Std") == [folder / "Carved Std.otf"]
    assert fonts.readable("Carve") == []


def test_an_outline_scales_as_one():
    assert fonts.scaled(([1.0, 1.0], [21.0, 6.0]), FUSION) == (2.0, 0.0)


def test_the_engine_is_allowed_the_folders_of_the_fonts_a_design_uses_only(folder):
    def design(*families):
        texts = [SimpleNamespace(kind="text", geometry={"font": f}) for f in families]
        line = SimpleNamespace(kind="line", geometry={})
        return SimpleNamespace(sketches={"s": SimpleNamespace(entities=[*texts, line])})

    assert fonts.folders_for(design("Carved", None)) == [folder]
    assert fonts.folders_for(design("Arial")) == []
    assert fonts.folders_for(design()) == []
