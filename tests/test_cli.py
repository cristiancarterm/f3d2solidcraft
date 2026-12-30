import json
import os
from pathlib import Path

import pytest

from f3d2solidcraft.cli import main
from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import MAPPERS

REFERENCE_NAME = "f3d2solidcraft reference"


def test_version_prints_the_package_version_and_exits_0(capsys):
    from f3d2solidcraft import __version__

    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"f3d2solidcraft {__version__}\n"


def test_the_installed_command_answers_version():
    # The console script the package installs, as a user runs it, not `main()` in this process.
    import subprocess

    from f3d2solidcraft import __version__

    done = subprocess.run([_command(), "--version"], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"f3d2solidcraft {__version__}"


def test_convert_writes_design_and_report(sample_f3d, tools, tmp_path):
    out = tmp_path / "box.solidcraft"
    rep = tmp_path / "box.report.json"
    code = main(["convert", str(sample_f3d), "-o", str(out), "--report", str(rep)])
    assert code == 0
    assert out.is_file() and out.stat().st_size > 0
    report = json.loads(rep.read_text())
    assert report["verification"]["ok"] is True
    assert report["counts"]["exact"] >= 2
    assert len(report["features"]) == 26
    # CADIR 11 (cadmpeg 0.7): the finished sample has one body, imported. The two IR 10 counted as
    # the replay's own were consumed by a later join, so nothing native is left to rebuild.
    # Before, under cadmpeg 0.6.8: two of its three bodies were the replay's own.
    # 0.6.7 typed the first extrude `sketch_profiles` with an index no region matched, so it fell
    # back and took the bodies with it; 0.6.8 types it `sketch_regions` with a trimmed region, which
    # the mapper measures and rebuilds — so the rebuild check is exercised now and runs on the
    # parameter `fusion_d11` without error (spec section 95).
    # Lot 3: the one finished body is the replay's own lot 3 (surface extrude, Delete Face, joins onto every target the file names), and the
    # exercise moves it by `fusion_d5` among others.
    assert report["bodies"] == {"native": 1, "imported": 0}
    assert "fusion_d5" in report["verification"]["exercise"]["moved"]
    assert report["verification"]["rebuild_error"] is None
    # What the run spent of the oracle travels with the counts, and a run that crossed the clock
    # ceiling would say so here instead of in nobody's notes (§131). Under CADIR 11 this sample asks
    # it 4 times (it asked nothing under IR 10), so the seconds are a measure and only bounded here.
    oracle = report["oracle"]
    assert {k: oracle[k] for k in ("asked", "budget", "clock_ceiling", "clock_exceeded")} == {
        "asked": 4,
        "budget": 60,
        "clock_ceiling": 400.0,
        "clock_exceeded": False,
    }
    assert 0.0 < oracle["seconds"] < oracle["clock_ceiling"]


#: A design named with accents, an ñ, an en dash and a letter outside Windows' ANSI code page (cp1252),
#: in a folder named the same way: what a user's own files look like, on every system.
ACCENTED_DESIGN = "caja ñandú – pieza Ω.f3d"
ACCENTED_FOLDER = "salida ñandú – Ω"


def _command() -> str:
    import shutil
    import sys

    script = shutil.which("f3d2solidcraft", path=str(Path(sys.executable).parent))
    assert script is not None, f"no f3d2solidcraft command beside {sys.executable}"
    return script


def test_a_design_named_with_accents_converts_through_the_command(sample_f3d, tools, tmp_path):
    """The installed command in a process of its own, its output read through a pipe as a script would.

    The command writes UTF-8 on every system: on Windows a pipe would otherwise get the ANSI code page,
    in which `Ω` does not exist.
    """
    import subprocess

    f3d = tmp_path / ACCENTED_DESIGN
    f3d.write_bytes(sample_f3d.read_bytes())
    folder = tmp_path / ACCENTED_FOLDER
    folder.mkdir()
    out, rep = folder / "caja ñandú – pieza.solidcraft", folder / "caja ñandú – pieza.report.json"
    done = subprocess.run(
        [_command(), "convert", str(f3d), "-o", str(out), "--report", str(rep)],
        capture_output=True,
        check=False,
    )
    stdout, stderr = done.stdout.decode("utf-8"), done.stderr.decode("utf-8", "replace")
    assert done.returncode == 0, stderr
    assert out.is_file() and out.stat().st_size > 0
    report = json.loads(rep.read_text(encoding="utf-8"))
    assert report["verification"]["ok"] is True, report["verification"]
    assert Path(report["source"]).name == ACCENTED_DESIGN
    assert stdout.splitlines()[0].endswith(ACCENTED_DESIGN), stdout
    assert "verified: yes" in stdout
    assert not list(folder.glob("*.partial"))
    inspected = subprocess.run([_command(), "inspect", str(f3d)], capture_output=True, check=False)
    assert inspected.returncode == 0, inspected.stderr.decode("utf-8", "replace")
    assert inspected.stdout.decode("utf-8").startswith(f"{f3d}: 32 parameters, 8 sketches")


def test_the_command_writes_utf_8_even_where_the_system_would_not(sample_f3d, tools, tmp_path):
    # Windows hands a pipe its ANSI code page; `PYTHONIOENCODING=cp1252` makes that so on any system,
    # and cp1252 has no `Ω`: before the command chose UTF-8 itself, printing the name stopped it.
    import os
    import subprocess

    f3d = tmp_path / ACCENTED_DESIGN
    f3d.write_bytes(sample_f3d.read_bytes())
    done = subprocess.run(
        [_command(), "inspect", str(f3d)],
        capture_output=True,
        check=False,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert done.stdout.decode("utf-8").startswith(f"{f3d}: 32 parameters"), done.stdout


def test_convert_takes_paths_spelt_in_8_3_short_names(sample_f3d, tools, tmp_path, short_name):
    """The user's own paths can carry 8.3 short names too, not just the temp dir, and SolidCraft
    refuses any path spelt that way: the input and the output's folder here are both given short.
    """
    folder = tmp_path / "a folder with a long name"
    folder.mkdir()
    short = short_name(folder)
    f3d = short_name(sample_f3d)
    code = main(
        ["convert", str(f3d), "-o", str(short / "box.solidcraft"), "--report", str(short / "box.json")]
    )
    assert code == 0
    assert (folder / "box.solidcraft").is_file()
    assert json.loads((folder / "box.json").read_text(encoding="utf-8"))["verification"]["ok"] is True


def test_convert_saves_to_a_network_unc_path(sample_f3d, tools, tmp_path, unc):
    r"""A design saved to a network folder, spelt `\\server\share\...` as a NAS share is: a user's
    report against 0.4.1. The output and the report both go there; the input stays local.
    """
    folder = tmp_path / "on the share"
    folder.mkdir()
    shared = unc(folder)
    code = main(
        [
            "convert",
            str(sample_f3d),
            "-o",
            str(shared / "box.solidcraft"),
            "--report",
            str(shared / "box.json"),
        ]
    )
    assert code == 0
    assert (folder / "box.solidcraft").is_file()
    assert json.loads((folder / "box.json").read_text(encoding="utf-8"))["verification"]["ok"] is True
    assert not list(folder.glob("*.partial"))


def test_convert_summary_says_where_bodies_come_from(sample_f3d, tools, tmp_path, capsys):
    assert main(["convert", str(sample_f3d), "-o", str(tmp_path / "box.solidcraft")]) == 0
    text = capsys.readouterr().out
    assert "  bodies: 1 native, 0 imported" in text  # its one body is the replay's own (lot 3)
    assert "  parametric: not proven against Fusion: 28 of 31 parameters move the design" in text
    assert "  verified: yes" in text


def test_convert_refuses_to_overwrite(sample_f3d, tools, tmp_path):
    out = tmp_path / "box.solidcraft"
    out.write_text("keep me")
    assert main(["convert", str(sample_f3d), "-o", str(out)]) == 1
    assert out.read_text() == "keep me"


def test_inspect_lists_the_timeline(sample_f3d, tools, capsys):
    assert main(["inspect", str(sample_f3d)]) == 0
    text = capsys.readouterr().out
    assert "Extrude" in text and "SurfaceDeleteFace" in text


def test_convert_with_force_replaces_output(sample_f3d, tools, tmp_path):
    out = tmp_path / "box.solidcraft"
    rep = tmp_path / "box.report.json"
    out.write_text("old")
    rep.write_text("old")
    code = main(["convert", str(sample_f3d), "-o", str(out), "--report", str(rep), "--force"])
    assert code == 0
    assert out.stat().st_size > 100 and out.read_bytes() != b"old"
    assert json.loads(rep.read_text())["verification"]["ok"] is True
    assert sorted(p.name for p in tmp_path.iterdir()) == ["box.report.json", "box.solidcraft"]


def test_convert_refuses_to_overwrite_report(sample_f3d, tools, tmp_path):
    out = tmp_path / "box.solidcraft"
    rep = tmp_path / "box.report.json"
    rep.write_text("keep me")
    assert main(["convert", str(sample_f3d), "-o", str(out), "--report", str(rep)]) == 1
    assert rep.read_text() == "keep me"
    assert not out.exists()


CORPUS = Path(os.environ.get("F3D2SC_CORPUS", "~/.f3d2solidcraft/corpus/propios")).expanduser()


def _corpus_file(name: str) -> Path:
    path = CORPUS / name
    if not path.exists():
        pytest.skip(f"private corpus file not found: {path}")
    return path


PACKAGES = Path(os.environ.get("F3D2SC_PACKAGES", "~/.f3d2solidcraft/corpus/propios-f3z")).expanduser()


def test_the_saved_design_keeps_nothing_of_the_reference(sample_f3d, tools, tmp_path):
    """The oracle imports the original into the same session, so the output must not carry it."""
    out = tmp_path / "box.solidcraft"
    assert main(["convert", str(sample_f3d), "-o", str(out)]) == 0
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.open(out)
        opened = eng.call("inspect_design", {"measure": False, "sketches": False})
    assert opened["bodies"], "nothing was read back; this proves nothing about the reference"
    names = [t.get("name") for t in opened["timeline"]]
    assert REFERENCE_NAME not in names, f"the reference import survived in the timeline: {names}"
    # A body the delete missed would point at a feature that is no longer in the timeline.
    timeline_ids = {t["id"] for t in opened["timeline"]}
    orphans = [b["name"] for b in opened["bodies"] if b["feature"] not in timeline_ids]
    assert orphans == [], f"bodies left behind by a deleted feature: {orphans}"


def test_a_mapper_is_handed_the_oracle_during_a_real_convert(sample_f3d, tools, tmp_path):
    """Context.oracle really reaches a mapper mid-conversion, not just in a unit test."""
    seen: list[bool] = []

    rep = tmp_path / "box.report.json"
    # The extrude mapper is wrapped, not replaced, so the conversion is unchanged. (It used to be an
    # unmapped SurfaceDeleteFace, which CADIR 11 now shows builds on a fallback body: never reached.)
    extrude = MAPPERS["Extrude"]

    def peek_and_build(feature, ctx):
        seen.append(ctx.oracle is not None)
        return extrude(feature, ctx)

    MAPPERS["Extrude"] = peek_and_build
    try:
        out = tmp_path / "box.solidcraft"
        assert main(["convert", str(sample_f3d), "-o", str(out), "--report", str(rep)]) == 0
    finally:
        MAPPERS["Extrude"] = extrude
    report = json.loads(rep.read_text())
    assert seen, "the mapper never ran, so nothing was checked"
    assert all(seen), "a mapper ran without the reference solid to ask"
    assert [w for w in report["warnings"] if w.startswith("no reference solid")] == []
    assert report["verification"]["ok"] is True


def test_regressions_ignore_a_baseline_that_failed():
    from f3d2solidcraft.cli import _regressions

    was = {"ok": False, "error": "boom", "seconds": 0.1, "peak_mb": 40.0}
    now = {
        "ok": True,
        "exact": 4,
        "inferred": 2,
        "fallback": 1,
        "failed": 0,
        "native": 1,
        "imported": 0,
        "missing": 0,
        "extra": 0,
        "seconds": 9.0,
        "peak_mb": 700.0,
    }
    assert _regressions("x.f3d", was, now) == []


def test_regressions_flag_fewer_rebuilt_features():
    from f3d2solidcraft.cli import _regressions

    was = {
        "ok": True,
        "exact": 8,
        "inferred": 2,
        "fallback": 1,
        "failed": 0,
        "native": 1,
        "imported": 1,
        "missing": 0,
        "extra": 0,
        "seconds": 3.0,
        "peak_mb": 600.0,
    }
    now = {**was, "exact": 6, "inferred": 2, "native": 0}
    assert _regressions("x.f3d", was, now) == [
        "x.f3d: rebuilt features 10 -> 8",
        "x.f3d: native bodies 1 -> 0",
    ]


def test_regressions_still_hold_a_failed_baseline_that_has_counts():
    """Only a count-less error row is exempt: a row that converted but failed to verify is not."""
    from f3d2solidcraft.cli import _regressions

    was = {
        "ok": False,
        "exact": 8,
        "inferred": 0,
        "fallback": 1,
        "failed": 0,
        "native": 3,
        "imported": 1,
        "missing": 1,
        "extra": 0,
        "seconds": 3.0,
        "peak_mb": 600.0,
    }
    now = {**was, "native": 0}
    assert _regressions("x.f3d", was, now) == ["x.f3d: native bodies 3 -> 0"]


def test_regressions_flag_exact_sliding_into_inferred():
    """The total of rebuilt features holds, but the file is now guessed where it used to be read."""
    from f3d2solidcraft.cli import _regressions

    was = {
        "ok": True,
        "exact": 8,
        "inferred": 0,
        "fallback": 1,
        "failed": 0,
        "native": 1,
        "imported": 1,
        "missing": 0,
        "extra": 0,
        "seconds": 3.0,
        "peak_mb": 600.0,
    }
    now = {**was, "exact": 5, "inferred": 3}
    assert _regressions("x.f3d", was, now) == ["x.f3d: exact 8 -> 5 with inferred 0 -> 3"]


def test_caja_converts_to_the_same_thing_with_no_feature_left_to_the_survey(tools, tmp_path):
    """What became of the survey's real case once lot 3 rebuilt what stood before it.

    `standing_for` surveys every reference body before refusing ("contains 0 of the 3 reference
    bodies" is a sentence only a completed survey can say). That was asserted here on the `Fillet`
    at ordinal 50, and before it on `Extrude 1` at ordinal 36 (spec sections 95, 97, 107). Since lot
    3 that fillet no longer reaches the survey: it builds on the body `Latch Socket Cut` (ordinal 37)
    sends to the fallback, whose second tool cadmpeg 0.7.18 leaves unresolved. The survey's
    completeness is pinned on synthetic bodies in `test_oracle` (`contains 0 of the 3`, `contains 3
    of the 3`); what is pinned here is that the file still converts to the same thing.
    """
    f3d = _corpus_file("Caja parametrica v2.f3d")
    rep = tmp_path / "caja.report.json"
    code = main(["convert", str(f3d), "-o", str(tmp_path / "caja.solidcraft"), "--report", str(rep)])
    assert code == 0
    report = json.loads(rep.read_text())
    detail = next(f["detail"] for f in report["features"] if f["ordinal"] == 50)
    assert detail == "builds on a body that is already a fallback import"
    assert report["verification"]["ok"] is True
    # Lot 3: 35 exact, 1 inferred, 13 fallback; 41 / 1 / 3 since the opaque joints and positions
    # condemn no body (4 failed: those four, which make none), every root under data cadmpeg 0.7.18
    # leaves out.
    # `Latch Extrude` (36) is built inferred, but a later feature falls back and the import replaces
    # its body, so what it built is never verified: counted with the fallbacks since lot 4.
    # The one skipped is a ground cadmpeg gives no name, which had no row before.
    assert report["counts"] == {"exact": 41, "inferred": 0, "fallback": 4, "failed": 4, "skipped": 1}
