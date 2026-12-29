# Report: f3d2solidcraft on SolidCraft 0.75.0 and cadmpeg 0.7.18

Branch `fix/solidcraft-075`, from upstream v0.4.2 (`1e7f09a`), 71 commits, head `87606a5`.
Bench: `docker/` (Linux aarch64, Python 3.13, solidcraft-cli 0.75.0 and cadmpeg 0.7.18, both checked
against their published SHA256). Protocol: `test-protocol.md` beside this file. Date: 2026-12-29.
The owner's designs are private: this report gives aggregates only; per-design results live beside
the designs, outside the repo.

## Result

- The converter runs on the current versions: SolidCraft 0.75.0 and cadmpeg 0.7.18 (CADIR 11).
- Test suite: 325 passed, 0 failed (157 skipped without the upstream public files); with them mounted
  (`F3D2SC_UPSTREAM_CORPUS`), 473 passed, 0 failed, 9 skipped (platform-only).
- The owner's 36 Fusion exports (35 rows: two files share a name): every design that holds a solid
  (30) converts with exit 0 and verifies; the other 5 hold no solid (sketch-only, empty, or Fusion
  Electronics packages that cadmpeg refuses).
- No feature falls back for a cause of ours: every remaining fallback is data cadmpeg 0.7.18 does not
  give, or an operation SolidCraft 0.75.0 refuses, each with its evidence in the private report.

## Cause of the original failure

Not removed tools. The 0.45 tools `execute`, `undo`, `new_design`, `save`, `open` still answer by name
on 0.75, unlisted. The break was the advice prose SolidCraft appends after each reply's JSON, which
changed wording and escaped the converter's regex; the reply then came back as a string
(`'str' object has no attribute 'get'`).

## What changed

| Area | Change |
|---|---|
| Engine layer (`engine.py`) | `mcp --headless --structured`; replies read from `structuredContent`, no prose parsing; commands through the listed `call_command` (`query`, `execute`), `edit.undo`, `file.new`, `file.save`, `doc.open`. Headless: a conversion never drives an open SolidCraft window. |
| Reader (`reader/cadir11.py`) | Translation of CADIR 11 (a redesign: history in `design`, B-rep in `geometry`, reshaped records) into the reader's internal record shape; IR 11 only. Keeps what IR 11 states beyond IR 10: named region picks with fragments and holes, edge sets with witnesses, resolved combine tools, pattern seeds, mirror planes, offset faces, extent parameters per side. |
| Mappers | Two-sided, symmetric and offset-start extrudes; region picks by boundary curves (fragments, holes, rings split by other curves); two-distance chamfers; fillet/chamfer from face picks and from groups of one size; revolve regions and free axes; combine from named tools; mirror and circular pattern seeded by features; offset faces; shells by interior points (closed wall when no face is removed, NURBS edges); surface extrudes, deleted faces, multi-body outputs; placed primitives; mesh base feature kept as a frozen base feature, as Fusion does; opaque joints condemn no body. |
| Checks | Wording for designs with no solid and opaque extrudes; mesh bodies out of the verification; the fillet edge-subset fallback no longer blames the body when the engine refuses each point alone. |
| Pins and docs | SolidCraft floor 0.75.0, cadmpeg 0.7.18 (bench, `tools.py`, `scripts/fetch_cadmpeg.py`, CI, README, guia, CHANGELOG). Dead `--allow-errors` retry removed. |
| Bench | `docker/Dockerfile`, `docker/run.sh` (`F3D2SC_FIXTURES`, `F3D2SC_OUT`, `F3D2SC_UPSTREAM_CORPUS`, `F3D2SC_IMAGE`). |

## Test suite counts

| | passed | failed | skipped |
|---|---|---|---|
| v0.4.2 on 0.75, before any change | 138 | 39 | 157 |
| head, plain | 325 | 0 | 157 |
| head, upstream public files mounted | 473 | 0 | 9 (platform) |

## Owner's 36 designs (aggregate, coordinator's own rerun at `87606a5`)

| | run 1 | final (run 7) |
|---|---|---|
| features exact | 276 | 339 |
| features inferred | | 16 |
| features fallback | 255 | 192 |
| features failed | | 3 |
| native bodies | 13 | 20 |
| imported bodies | | 29 |
| designs verified (of 30 with a solid) | 30 | 30 |
| rebuild check exercised / passing | | 12 / 12 |

Against the owner's own Fusion STEP exports (an independent reference): every design with a STEP solid
matches body count, volume, bbox and faces, except 3 whose difference comes from cadmpeg's STEP
(two touching bodies merged, or a different face split; volume and bbox equal).

## Remaining fallbacks, by class

- (a) Data cadmpeg 0.7.18 does not give: opaque definitions (split body, draft, thread, sweep, surface
  patch and stitch, one revolve, mesh), B-rep base features with no recipe, extrude profile picks left
  `native` with no resolution, a span side left `unread`, opaque shell face groups.
- (c) SolidCraft 0.75.0 refuses, each checked against the file's own input state before classing:
  a fillet meeting a corner SMLib cannot blend (radius 2 mm on 3 mm faces), a 3 mm inward shell on a
  2.65 mm radius, a circular pattern of a single face, a fillet that builds only at r <= 0.1 mm where
  the file says 0.99 mm. Exact commands, parameters, messages and variants are in the private report,
  ready for an upstream issue.
- A body that holds one of those roots is imported whole, so every later feature on it falls back too
  (cascade).

## Open points

- CI not run (nothing pushed): workflow pins moved to 0.75.0 / 0.7.18 untested; 0.75 no longer
  publishes the `solidcraft-cli-<v>-macos-universal.zip` asset `release.yml` downloads.
- `scripts/fetch_cadmpeg.py` has no aarch64 Linux pin although 0.7.18 publishes that build.
- cadmpeg 0.7.18 writes horizontal/vertical sketch dimensions as aligned distances (the CADIR 11 spec
  has both): an upstream decoder gap worth an issue.
- One sketch of a public design solves with dof 14: one offset dimension is not rebuilt yet.
- Feature names are now Fusion's stored names (`Extrude1`), as IR 11 gives them.

## Housekeeping

- Private designs stay outside the repo; no name, figure or excerpt in any commit (scanned).
- Upstream public test files are fetched into a folder outside the repo, used read-only.
- Docker image kept: `f3d2solidcraft-bench:sc0.75.0` (1.36 GB). Conversion outputs in a scratch folder.
- Nothing pushed or merged.
