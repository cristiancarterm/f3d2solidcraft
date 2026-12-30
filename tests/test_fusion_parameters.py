"""The host side of the reference recorded in Fusion; what runs in Fusion needs Fusion."""

import importlib.util
import json
import runpy
import sys
import types
import zipfile
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "fusion_parameters.py"
_spec = importlib.util.spec_from_file_location("fusion_parameters", _PATH)
fusion_parameters = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fusion_parameters)


@pytest.mark.parametrize(
    ("value", "unit", "is_count", "wanted"),
    [
        (20.0, "mm", False, 21.0),
        (-3.0, "mm", False, -3.15),
        (0.0, "mm", False, 0.5),
        (0.0, "deg", False, 1.0),
        (360.0, "deg", False, 342.0),
        (6.0, "", True, 7.0),
    ],
)
def test_the_step_suits_what_the_parameter_measures(value, unit, is_count, wanted):
    assert fusion_parameters.step_of(value, unit, is_count) == pytest.approx(wanted)


def test_a_step_that_fails_is_tried_the_other_way():
    assert fusion_parameters.steps_of(20.0, "mm", False) == pytest.approx([21.0, 19.0])
    assert fusion_parameters.steps_of(4.0, "", True) == [5.0, 3.0]
    assert fusion_parameters.steps_of(2.0, "", True) == [3.0]
    assert fusion_parameters.steps_of(0.0, "mm", False) == [0.5]


def test_the_source_sent_to_fusion_carries_the_request_and_does_not_run_the_host_side(tmp_path):
    sent = tmp_path / "sent.py"
    sent.write_text(fusion_parameters.source_for({"path": "/x.f3d"}), encoding="utf-8")
    scope = runpy.run_path(str(sent), run_name="__main__")
    assert scope["REQUEST"] == {"path": "/x.f3d"}


def test_a_package_gives_its_one_design(tmp_path):
    package = tmp_path / "drawing.f3z"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("a.f2d", b"drawing")
        archive.writestr("b.f3d", b"design")
    assert fusion_parameters.design_member(package, tmp_path).read_bytes() == b"design"


class _Listed(list):
    count = property(len)
    item = list.__getitem__


class _Fusion:
    """The little of Fusion's API the recorder uses, for a design that keeps a trace of each change."""

    def __init__(self):
        self.opened, self.closed = [], 0
        self.version, self.activeDocument, self.documents = "0", None, _Listed()
        self.importManager = self

    def createFusionArchiveImportOptions(self, path):
        return path

    def importToNewDocument(self, _options):
        sizes = [types.SimpleNamespace(name=n, unit="mm", value=1.0, expression="10 mm") for n in "ab"]
        parameters = _Listed(sizes)
        parameters.itemByName = lambda name: next(p for p in sizes if p.name == name)
        design = types.SimpleNamespace(
            designType=1, allParameters=parameters, allComponents=_Listed(), timeline=_Listed()
        )
        design.computeAll = lambda: None
        self.opened.append(design)

        def close(saved):
            assert saved is False
            self.closed += 1

        products = types.SimpleNamespace(itemByProductType=lambda _kind: design)
        return types.SimpleNamespace(products=products, close=close)


def test_each_change_is_read_in_an_import_of_its_own(tmp_path, monkeypatch, capsys):
    fusion = _Fusion()
    core = types.SimpleNamespace(Application=types.SimpleNamespace(get=lambda: fusion))
    kinds = types.SimpleNamespace(ParametricDesignType=1)
    cast = types.SimpleNamespace(cast=lambda design: design)
    module = types.SimpleNamespace(core=core, fusion=types.SimpleNamespace(Design=cast, DesignTypes=kinds))
    for name, value in (("adsk", module), ("adsk.core", core), ("adsk.fusion", module.fusion)):
        monkeypatch.setitem(sys.modules, name, value)
    request = {"path": "/x.f3d", "out": str(tmp_path / "x.json"), "seconds": 60}
    monkeypatch.setattr(fusion_parameters, "REQUEST", request)
    fusion_parameters.run(None)
    assert json.loads(capsys.readouterr().out) == {"done": 2, "of": 2}
    assert len(fusion.opened) == fusion.closed == 3
    shown = [[p.expression for p in design.allParameters] for design in fusion.opened]
    assert shown == [["10 mm", "10 mm"], ["10.5 mm", "10 mm"], ["10 mm", "10.5 mm"]]
