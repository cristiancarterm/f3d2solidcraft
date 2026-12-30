"""Whose parameter is whose, and what the design is given where only cadmpeg lists one."""

import io
import json
import zipfile

import pytest
from test_cadir11 import EXTRUDE_F, document, extrude, feature, param, parameter, sketch_feature

from f3d2solidcraft.model import Parameter
from f3d2solidcraft.reader import _with_listed
from f3d2solidcraft.reader.cadir import parse_cadir
from f3d2solidcraft.reader.fusion import _design_member


def _listed(n: int, name: str, value: float, text: str, role: str, refs=(), length: int = 1) -> dict:
    record = parameter(n, name, value, EXTRUDE_F, length)
    neutral = {"text": text, "refs": [{"target": {"kind": "parameter", "value": r}} for r in refs]}
    record["definition"] = {"kind": "expression", "value": {"kind": "neutral", "value": neutral}}
    record["unit"] = [{"symbol": "mm", "power": 1}] if length else []
    record["source_settings"] = {
        "f3d:role": {"kind": "text", "value": {"kind": "literal", "value": role}},
    }
    return record


def _parts():
    wall = parameter(1, "wall", 2.0)
    return parse_cadir(
        document(
            [sketch_feature(), feature(EXTRUDE_F, "Extrude1", "extrude", extrude([]))],
            parameters=[
                wall,
                _listed(2, "d2", 6.8, "$0 + 4.8[mm]", "AlongDistance", refs=[param(1)["value"]]),
                _listed(3, "d3", 2.0, "2", "countU", length=0),
                _listed(4, "d4", 1.0, "$0 * 1[mm]", "Offset", refs=["gone"]),
            ],
        )
    )


def test_a_feature_owns_the_parameters_cadmpeg_gives_it():
    sketch, drawn = _parts().features
    assert drawn.parameters == ("d7", "d2", "d3", "d4") and sketch.parameters == ()


def test_what_only_cadmpeg_lists_is_spelt_as_fusion_spells_it():
    read = [Parameter("wall", "2 mm", "User", "mm", 2.0)]
    out = _with_listed(read, _parts())
    assert out == [
        *read,
        Parameter("d7", "12.5 mm", "", "", 12.5),
        Parameter("d2", "wall + 4.8 mm", "AlongDistance", "mm", 6.8),
        Parameter("d3", "2", "countU", "", None),
    ]  # d4 names a parameter the file does not list


def _package(root: str, members: list[str], references: dict[str, list[str]] | None) -> zipfile.ZipFile:
    package = zipfile.ZipFile(io.BytesIO(), "w")
    package.writestr("Manifest.json", json.dumps({"root": root}))
    for name in members:
        package.writestr(name, b"")
    if references is not None:
        ids = {name: i for i, name in enumerate(members)}
        objects = [
            {
                "id": ids[name],
                "relativePath": name,
                "references": [{"type": "DERIVED", "ids": [ids[r] for r in references.get(name, [])]}],
            }
            for name in members
        ]
        graph = {"designDescription": {"designGraphs": [{"designObjects": objects}]}}
        package.writestr("DesignDescription.json", json.dumps(graph))
    return package


@pytest.mark.parametrize(
    ("root", "members", "references", "design"),
    [
        ("a.f3d", ["a.f3d", "b.f3d"], None, "a.f3d"),
        ("d.f2d", ["d.f2d", "a.f3d", "b.f3d"], {"d.f2d": ["b.f3d"], "b.f3d": ["a.f3d"]}, "b.f3d"),
        ("d.f2d", ["d.f2d", "a.f3d"], None, "a.f3d"),
    ],
)
def test_a_package_opens_on_its_design_even_when_a_drawing_is_its_root(root, members, references, design):
    assert _design_member(_package(root, members, references)) == design


def test_a_drawing_that_does_not_say_which_design_it_shows_is_refused():
    with pytest.raises(ValueError, match="which of its 2 designs"):
        _design_member(_package("d.f2d", ["d.f2d", "a.f3d", "b.f3d"], None))
