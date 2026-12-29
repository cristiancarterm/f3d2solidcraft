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
| lot 3 head, plain | 325 | 0 | 157 |
| lot 3 head, upstream public files mounted | 473 | 0 | 9 (platform) |
| lot 4 head `0fcd645`, plain | 376 | 0 | 157 |
| lot 4 head `0fcd645`, upstream public files mounted | 524 | 0 | 9 (platform) |
| lot 4 head `6146ab0`, plain | 381 | 0 | 157 |
| lot 4 head `6146ab0`, upstream public files mounted | 529 | 0 | 9 (platform) |
| lot 4 head `a5f0385`, plain | 383 | 0 | 157 |
| lot 4 head `a5f0385`, upstream public files mounted | 531 | 0 | 9 (platform) |

## Owner's 36 designs (aggregate, coordinator's own rerun at `87606a5`)

| | run 1 | run 7 (lot 3) | run 9 (lot 4, `0fcd645`) | run 10 (lot 4, `6146ab0`) |
|---|---|---|---|---|
| features exact | 276 | 339 | 398 | 321 |
| features inferred | | 16 | 14 | 12 |
| features fallback | 255 | 192 | 135 | 214 |
| of which superseded | | | | 79 |
| features failed | | 3 | 3 | 3 |
| native bodies | 13 | 20 | 23 | 23 |
| imported bodies | | 29 | 26 | 26 |
| designs verified (of 30 with a solid) | 30 | 30 | 28 | 28 |
| rebuild check exercised / passing | | 12 / 12 | | |

Run 10 changes the accounting, not the geometry: a feature built `exact` or `inferred` whose every
output body is later removed for the imported original (because a later feature fell back) was
never checked, since the final comparison then sees the original. It is now a fallback whose detail
starts with "superseded". 79 features over 17 designs were counted exact or inferred that way in
runs 1 to 9. Found through a public design whose first revolve was wrong and reported exact (an
opaque profile pick read as the whole sketch of 3 regions, turning the bore solid). That revolve
now takes the one set of regions whose body has the file's analytic faces, else measures against
the original, else falls back.

Run 9: the two designs no longer verified are now fully native instead of imported, and both
differ from the original in SolidCraft, not in the reading: one has a fillet blend split across two
faces (volume equal to 1e-12, one face more); the other replays equal to the original, but its saved
file reopens with one chamfer in error ("the reference no longer exists as it was picked"), so that
body comes back without the chamfer. The user gets a design that opens and builds, with one feature
flagged in error in the timeline. `solid.chamfer` takes points or `{body, index}`; how the
reference is stored is the engine's, so (c), to report upstream.

Against the owner's own Fusion STEP exports (an independent reference): every design with a STEP solid
matches body count, volume, bbox and faces, except 3 whose difference comes from cadmpeg's STEP
(two touching bodies merged, or a different face split; volume and bbox equal).

## Remaining fallbacks, by class

- Correction (lot 4): the lot 3 report classed split body, draft, thread, sweep, surface patch and
  stitch and one shell's face group as (a). They were (b), ours: cadmpeg 0.7.18 types every one of
  them and the reader did not translate them (`scripts/native_kinds.py <folder>` prints, per design,
  each feature left opaque with the kind cadmpeg gave it). Lot 4 reads and builds split body
  (plane), draft, thread (catalogue size, TPI-suffixed size, custom pitch and angle), sweep (sketch
  or edge path), the shell's ellipse-bounded faces, extrude to a point and to a curved face, sketch
  ellipses and elliptical arcs, trimmed regions an inside curve splits, and fillets across bodies.
  Patch and stitch stay unbuilt: on the one design that has them they sit on a body only an (a)
  feature makes, so they could not be verified.
- (a) Data cadmpeg 0.7.18 does not give: an unresolved revolve, extrude and form (T-spline), mesh,
  B-rep base features with no recipe, extrude profile picks left `native` with no resolution, a
  to_face pick with neither witness nor resolution, a span side left `unread`.
- (c) SolidCraft 0.75.0 refuses, each checked against the file's own input state before classing:
  a fillet meeting a corner SMLib cannot blend (radius 2 mm on 3 mm faces), a 3 mm inward shell on a
  2.65 mm radius, a circular pattern of a single face, a fillet that builds only at r <= 0.1 mm where
  the file says 0.99 mm. Exact commands, parameters, messages and variants are in the private report,
  ready for an upstream issue.
- (c), lot 4: two threads (an internal class on a pipe thread the engine takes without class, a
  catalogue thread on a shaft Fusion resizes), a Schrader thread the catalogue lacks and whose custom
  form does not fit the file's hole, a draft SMLib refuses on the file's own input state, a shell
  the engine cannot prove a cavity for, a fillet on thread faces split differently from Fusion's.
- Alternative routes checked for the (c) threads and draft: `solid.thread` sets a modelled thread's
  face to the thread's size only by narrowing a hole or thinning a shaft (its own doc: "a 12 mm hole
  threaded M12 is narrowed"); Fusion also grows them, so a thread whose face Fusion grows has no
  equivalent command. The pipe-thread class on a hole, dropped, gives a minor radius 0.16 mm off
  Fusion's. The refused draft is one face and is refused alone as well.
- Alternative route for a refused circular pattern of faces (`a5f0385`): when the engine will not
  repeat the faces (a hole through a curved wall closes into no pocket or boss), the reader finds
  the earlier feature whose only new surfaces in the file's states are the seed faces', and the
  pattern repeats that feature instead, marked inferred. On the one design concerned the result has
  the file's own face census after the pattern; the body is still replaced later by a shell the
  engine refuses (c), so it is not verified end to end.
- cadmpeg main: the causes of the (a) roots are traced in the decoder (frame layouts, a prologue
  form, T-spline joins and a face in another component are open items there). The two thought
  feasible were checked on the files before any branch: the "second side unread" is an extrude
  whose start is an auxiliary selection the decoder keeps native (its DR-328), with no number or
  lane to take; the in-sketch profile is a planar selection whose rings the decoder's own planar
  resolver matches to no unique region (the in-plane resolver handles spatial sketches only). Both
  need format knowledge or a diagnostic build first; no decoder branch was written. The build of
  cadmpeg main runs out of the Docker VM's memory on this Mac; it and the bench on its output are
  handed to scripts the owner runs as the limited account.
- The region cap for inferring an opaque profile (29) is the converter's own, measured (spec
  sections 131, 152), now `convert --max-regions`; raised on the one design it stops, the search
  then fails on the engine's boolean of the original (c).
- A body that holds one of those roots is imported whole, so every later feature on it falls back too
  (cascade).

## Open points

- CI not run (nothing pushed): workflow pins moved to 0.75.0 / 0.7.18 untested; 0.75 no longer
  publishes the `solidcraft-cli-<v>-macos-universal.zip` asset `release.yml` downloads.
- `scripts/fetch_cadmpeg.py` has no aarch64 Linux pin although 0.7.18 publishes that build.
- cadmpeg 0.7.18 writes horizontal/vertical sketch dimensions as aligned distances (the CADIR 11 spec
  has both): an upstream decoder gap worth an issue.
- One sketch of a public design solves with dof 14: one offset dimension is not rebuilt yet.
- Pre-existing, found in lot 4, not changed: a revolve profile pick cadmpeg leaves `native` within a
  sketch is read as the whole sketch; on the public `mango para lima` the sketch holds several
  regions, so its first revolve builds without its bore and is reported exact. Needs a decision: the
  same rule serves extrudes elsewhere.
- Feature names are now Fusion's stored names (`Extrude1`), as IR 11 gives them.

## Housekeeping

- Private designs stay outside the repo; no name, figure or excerpt in any commit (scanned).
- Upstream public test files are fetched into a folder outside the repo, used read-only.
- Docker image kept: `f3d2solidcraft-bench:sc0.75.0` (1.36 GB). Conversion outputs in a scratch folder.
- Nothing pushed or merged.
