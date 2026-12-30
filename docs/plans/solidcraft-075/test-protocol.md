# Test protocol: f3d2solidcraft on SolidCraft 0.75.0

Everything runs in the Docker bench (`docker/Dockerfile`, `docker/run.sh`): Linux aarch64,
Python 3.13, `solidcraft-cli` 0.75.0 (release tarball checked against `SHA256SUMS.txt`),
`cadmpeg` 0.7.18 (checked against its `.sha256`). The repo is mounted at `/repo`; nothing runs on
the host account.

## 1. Test suite

    docker/run.sh                     # python -m pytest -q -p no:cacheprovider --ignore=tests/app

Record passed / failed / skipped / errors before the change (baseline on 0.75) and after.
Tests that need the upstream author's private corpus (`~/.f3d2solidcraft/corpus`) skip; that count
is recorded too.

The integration tests need the upstream public test files, the ones CI fetches (`SAMPLE_URL` and
the designs whose sha256 `ci.yml` checks). Kept outside the repo in a folder laid out as CI lays
them out (`samples/test weird box.f3d`, `propios/<design>.f3d`), they are mounted read-only:

    F3D2SC_UPSTREAM_CORPUS=<that folder> docker/run.sh

`run.sh` mounts the folder at `/corpus` and sets `F3D2SC_SAMPLE`, `F3D2SC_SAMPLES` and
`F3D2SC_CORPUS` for the suite. Tests over the upstream author's files that are not public still
skip, and that count is recorded.

The GUI tests (`tests/app`, PySide6) are not installed in the bench and are recorded as not
collected.

## 2. Private designs (manual check, not part of the suite)

3 private designs of the owner, kept outside the repo. They are never referenced by the test
suite, fixtures, docs, reports or commits: no file name, no figure. Their reference measurements
and per-design results live beside them, outside the repo. `docker/run.sh` mounts them read-only:

    F3D2SC_FIXTURES=<their folder> F3D2SC_OUT=<scratch dir> \
      docker/run.sh python -m f3d2solidcraft convert /fixtures/<design>.f3d -o /out/<design>.sc \
        --report /out/<design>.report.json

Pass = exit code 0 and the report says verified: yes, for each of the 3. The repo report gives
only the aggregate (how many verified; features exact / inferred / fallback / failed summed).

## 3. Report

`docs/plans/solidcraft-075/report.md`: what changed, suite counts before and after, per-design
results, remaining gaps with their cause.

## 4. Parameters: does the converted design answer as the Fusion one does

Bodies that match say nothing of the parameters. This is checked in two halves, so that Fusion is
needed once per design.

    python3 scripts/fusion_parameters.py <design.f3d> --out <references>
    python3 scripts/parameter_check.py <design.solidcraft> --reference <references> --out <results>

The first runs in the owner's Fusion: for each parameter it imports the local file into a new document (one
that served before may answer from what is left of the last change), changes that parameter alone (5 %, one
more for a count, 0.5 mm or 1 degree from zero, the other way round where the first fails), records every
body, and closes without saving. It takes `/tmp/fusion.lock` for each script and does not start while a saved
document is open.

The second needs no Fusion. Per parameter: `same`; `same_with_other_faces` (volume, box and centre of mass
agree, the faces are split otherwise); `placed_otherwise_in_a_free_sketch` (the same matter elsewhere, from
a sketch Fusion does not hold either); `different`; `no_effect_in_solidcraft`; `rebuild_error`; `missing`;
`marked_in_fusion` (Fusion itself loses a reference, and the two then differ); `fails_in_both`,
`fails_in_fusion_only`, `no_effect_in_either`, `driven_in_fusion`. Tolerances: 0.1 % of the change of volume
plus 1e-6 of the volume (the noise measured between the two kernels is under 5e-7), 0.01 mm on the box and
the centre of mass, each a change from its own side's start. `volume_gap` keeps how far each one is.

A design is `proven` when at least one parameter was compared and none is different, placed otherwise,
without effect, in error or missing. A conversion never says so by itself: its report line starts with
`parametric: not proven against Fusion`.

References of private designs stay outside the repo.
