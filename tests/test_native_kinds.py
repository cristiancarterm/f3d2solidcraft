"""`scripts/native_kinds.py`, which lists the features the reader leaves opaque. Synthetic CADIR only."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "native_kinds.py"
ROOT = "f3d:model:product-definition#root"
STREAM = "f3d%3AA/Design1/BulkStream.dat"


@pytest.fixture(scope="module")
def survey():
    spec = importlib.util.spec_from_file_location("native_kinds", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fid(label: str, index: int, item: int) -> str:
    return f"f3d:model:feature#52:{STREAM}{len(label)}:{label}{index}:{item}"


def feature(ident: str, name: str, kind: str, value=None) -> dict:
    operation = {"kind": kind} if value is None else {"kind": kind, "value": value}
    return {
        "id": ident,
        "name": name,
        "suppressed": {"kind": "literal", "value": False},
        "definition": {"operation": operation},
    }


def document(features) -> dict:
    return {
        "ir_version": "11",
        "geometry": {"bodies": [], "regions": [], "shells": [], "faces": []},
        "model": {"product_definitions": [{"id": ROOT, "bodies": [], "occurrences": []}], "occurrences": []},
        "design": {
            "scopes": [{"definition": ROOT, "roots": ["tl"], "current": []}],
            "containers": [
                {
                    "kind": "ordered",
                    "value": {
                        "id": "tl",
                        "kind": "timeline",
                        "members": [{"kind": "feature", "value": f["id"]} for f in features],
                    },
                }
            ],
            "features": features,
            "sketches": [],
            "sketch_entities": [],
            "sketch_constraints": [],
            "parameters": [],
        },
    }


def test_each_opaque_feature_is_listed_with_the_kind_cadmpeg_typed_and_its_payload_keys(survey):
    rows = survey.opaque_features(
        document(
            [
                feature(fid("Weird", 1, 10), "Weird1", "unresolved"),
                feature(fid("Datum", 1, 11), "Datum1", "datum", {"resolved": {}}),
                feature(
                    fid("Shell", 1, 12),
                    "Shell1",
                    "shell",
                    {"thickness": {}, "removed": {"picks": {"kind": "native"}}},
                ),
                feature(fid("Twist", 1, 13), "Twist1", "twist", {"b": 1, "a": 2}),
            ]
        )
    )
    assert [(r["ordinal"], r["name"], r["tag"], r["cadmpeg_kind"], r["payload_keys"]) for r in rows] == [
        (0, "Weird1", "Weird", "unresolved", []),
        (2, "Shell1", "Shell", "shell", ["removed", "thickness"]),
        (3, "Twist1", "Twist", "twist", ["a", "b"]),
    ]
    # Which side each gap is on: cadmpeg's opaque record, an operand, a kind the reader skips.
    assert [r["reader"] for r in rows] == ["native", "shell: removed faces native", "untranslated"]


def test_a_file_cadmpeg_cannot_read_is_an_error_entry_not_a_stop(survey, tmp_path):
    folder = tmp_path / "designs"
    folder.mkdir()
    (folder / "broken.f3d").write_bytes(b"not a zip")
    (folder / "notes.txt").write_text("ignored")
    out = survey.survey(folder, tmp_path / "no-cadmpeg", tmp_path / "dumps")
    assert list(out) == ["broken.f3d"]
    assert "error" in out["broken.f3d"]
