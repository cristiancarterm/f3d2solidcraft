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

## Lot 5: base features, surface patch and stitch (`56d6cf5`, `99e4fd7`)

Host bench under the limited account: SolidCraft 0.77.0, cadmpeg main (reports 0.7.18), 2026-12-29.
A design counts here only when it is parametric end to end: no fallback and no failed feature.

| | before lot 5 (`a5f0385`) | lot 5 (`99e4fd7`) |
|---|---|---|
| designs with solids, parametric end to end (of 30) | 10 | 11 |
| features exact / inferred | 324 / 12 | 329 / 12 |
| features fallback (of which superseded) / failed | 211 (83) / 3 | 207 (83) / 2 |
| bodies native / imported | 24 / 25 | 25 / 24 |
| designs verified (of 35 rows) | 28 | 28 |

- One design gained, none lost: no other design's counts, bodies or verification changed. The bench
  flags only that design's own run time and memory, since it now builds what it used to import. Two of
  the 11 are not verified, as before (the engine differences of run 9 above).
- Base feature: frozen in Fusion too, so its B-rep is imported at its place and the later features
  build on it. cadmpeg gives the state right after the feature; the reader cuts each lump of its
  bodies out of that state as a CADIR document, cadmpeg writes it as STEP and measures it, and the
  import must match that measure (area and volume to 1e-5, faces, box to 0.01 mm). Several lumps of
  one body come in as several bodies, each under the id it takes when a later feature lets it go.
- Refused, and still a fallback: a base feature with a face whose surface cadmpeg cannot read (one
  design, 0.7.18 and main alike). The final verification cannot see such a face missing, because the
  STEP it compares with comes from the same decoder.
- A leading mesh feature that looked opaque was ours: triangles written as plain corner lists were
  not read. It blocked no later feature. Another design has a mesh and a base feature for which the
  file lists nothing at all; both stay failed and block no later feature either.
- Surface patch (`surface.patch`) is built where the file's own patch is a plane, stitch
  (`surface.stitch`) at the file's tolerance, checked closed or open as in the file. The one design
  that has them does not reach them: the edge the patch closes is on a body made by a form (T-spline)
  feature, which cadmpeg leaves unresolved. They are checked on the engine with a synthetic tube, not
  on a real design.
- That form feature has no name in the dump, so it has no row in the conversion report, only a
  warning. Two designs have such a record; neither is among the 11.
- Suite at `99e4fd7`: 434 passed, 153 skipped; with the upstream public files 582 passed, 5 skipped;
  ruff clean. Run on macOS under the limited account, not in the Docker bench.

## Lot 5, second part (`4dfc0dc` to this commit)

A design now counts as parametric end to end when it has no fallback, no failed feature, is verified,
and its saved file reopens without errors. "Verified" changed with it: the saved file is opened again
and compared (`check_reopened`), and a body with another number of faces than the original counts
only when the distance measured between the two surfaces is at most 0.01 mm (`measure_shapes`).

| Bench at `afd888d`, SolidCraft 0.77.0, cadmpeg main, 2026-12-29 | without sidecars | with Fusion's definition sidecars |
|---|---|---|
| designs with solids, end to end (of 30) | 11 | 14 |
| features exact / inferred | 334 / 14 | 381 / 11 |
| features fallback / failed / skipped | 202 / 1 / 6 | 158 / 1 / 6 |
| bodies native / imported | 25 / 24 | 31 / 18 |
| rows verified (of 35) | 30 | 28 |

This does not say that every parameter drives what it drives in Fusion: `scripts/parameter_check.py`
measures that, and only 4 designs passed it when this was written.

- Form: rebuilt from its T-spline cage in SolidCraft's Form editor, and still editable there. Near a
  pole the two programs smooth a cage differently (0.85 mm on the one design that has a form), so
  control points are added and moved there; the body then lies within 0.0051 mm of the file's, 0.01 mm
  asked. Refused past that. The patch and stitch behind it are now exact on that design, which stops
  at an offset face SolidCraft 0.77.0 refuses, fixed upstream after that release (#41671).
- A chamfer lost in a saved file was ours to handle: SolidCraft names faces after a coincident body, and
  the reference body the converter deletes at the end was one. Features that fail then are made again.
- Every timeline item cadmpeg gives no name has a row in the report.
- A base feature that holds only sketches is skipped; one whose content was not read still fails.
- Features own their parameters (cadmpeg's owner), a package whose root is a drawing is read from its
  design, and a split or draft follows its datum plane.
- Suite at `afd888d`: 538 passed, 153 skipped; with the public files 684 passed, 2 failed, 5 skipped.
  The two failures were expected values that did not count the new parameter links, since updated.
  At this commit only the plain suite was run: 619 passed, 153 skipped.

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

## Lot 6: definitions read from Fusion (SolidCraft 0.77.0, cadmpeg main)

**What it does**

- `scripts/fusion_definitions.py` asks the running Fusion app for what cadmpeg leaves opaque: extrudes,
  revolves, lofts, sweeps, sketch texts, planes and what each sketch stands on, constraints and dimensions,
  each body's own measure, each item's own name. `--file` imports the `.f3d` into a new document and closes
  it unsaved, so the sidecar is of the very design converted. Run on 19 designs.
- `convert --definitions FILE|FOLDER` (and `bench --definitions`) lays the sidecar over the file. It
  fills only what cadmpeg left unread, after checking the sketch's plane, the operation and the sizes
  both state; a mismatch leaves the feature as it was and is said. Without the option nothing changes.
- A sketch text stays live text, and the extrude takes it by its link. A font SolidCraft cannot open by
  name is drawn from a file of the same family when its outline is Fusion's; the report names the file. The
  engine is then allowed to read that file's folder, which it was not before.
- Patterns: one spread on both sides of its seed was built one-sided and counted exact. Every pattern
  and mirror is now checked against the surfaces the file gains with it.
- Lofts: a section takes the regions the file picks. How a circle is paired with an outline is not in the
  file, so the ways are tried in order, from SolidCraft's own pairing to the finest its command takes. The
  first that builds stands until a later feature on it is refused or the finished body is not the one the
  file measures; with none left the loft is refused (`choices.py`). An earlier version held arcs every 20
  degrees, a value that had passed on one loft; by the rule that loft needs the corners alone.

**What follows a parameter now**

- A sketch moves with the parameters its plane follows down to a fixed plane, or with the body it stands on,
  read by a driven dimension on an edge of its face.
- An extrude stops at the face itself. Fusion counts the offset out of the face's body, so it stops short of
  a face that looks back at the extrude: 6 of 6 clear cases, on 4 private designs. Lot 7 measured it on synthetic
  parts in Fusion (32 extrudes): that holds, and from a vertex the offset counts along the sketch's normal.
- Tapers and offsets at zero keep their parameter.

**What cannot follow, and why**

- A taper with the second side To Object is refused by SolidCraft ("not supported yet"): the face is
  followed, the taper is not.
- Two limits on one side with a taper: Fusion slopes from the sketch plane and also cuts beside the nearer
  limit, which one extrude cannot say. The tapers are not followed.
- A change that splits a picked region: Fusion picks its regions again by its own rule. On a symmetric
  design its result was no longer symmetric, so it is not a target to match.
- When two regions of a sketch have the same boundary curves, SolidCraft stores bare indices and a rebuild
  can take the other region without a warning. None of the 17 converted designs checked has one.
- A sweep along a body's edges takes a fixed list, with no chain of tangent edges: a change that adds an edge
  on the way breaks it.
- Fusion's older sketch texts, which have no layout record, are spaced otherwise than SolidCraft spaces them:
  on both designs that have one the outline differs (0.1 mm and 0.9 mm on a side), and the report says so.

**Constants reviewed (each is a tolerance with a reason, or checked against the file)**

| Constant | What it rests on |
|---|---|
| loft connectors, 64 at most | the command refuses 65 |
| area of a region, 1e-3 | what the verification allows a body's volume |
| centre of a region | worked out from the strokes Fusion draws the region with |
| outline of a font, 0.01 mm | what the verification allows a finished body's surface |
| level measured from 100 body sizes behind | a dimension has no sign; tested from 0.5 mm to 30 m |
| 1e-4 mm between Fusion's figures and the file's, 1e-5 mm for a vertex | numerical, both state full precision |

## Lot 7: the parameters, proven against Fusion

Bodies that match say nothing of the parameters, so each parameter of 18 converted private designs was changed
alone, in Fusion and in the converted design, and every body compared (`test-protocol.md`, section 4).
Measured on 2026-12-30, on the Mac, SolidCraft 0.77.0, cadmpeg main, source of `41f38f2`.

**Result**

- 382 of the 554 parameters that change something give Fusion's result.
- 4 designs are proven: every effective parameter is right (4, 4, 5 and 25 of them).
- 13 are not proven. Six have at least 78 % right, the worst has 19 %.
- 1 has no parameter that changes a body in Fusion, so nothing can be proven of it.
- No parameter counted right in the first full measure of the lot was lost on the way.

**What was fixed**

- The file's own sketch constraints are applied, and those Fusion states when the file lacks them. None is kept
  that would move the sketch.
- A projected curve or point is linked to the source Fusion states (face, edge, vertex, curve of another
  sketch), an arc seen edge on included. A corner held to a projected point keeps that link.
- An offset drives every curve of its chain. Sketch patterns and polygons stay what they are.
- Each side of an extrude follows what it stops at, with Fusion's offset; planes, shells and tapers keep their
  parameter, at zero too; a plane and the sketches on it share one parameter.
- What a sketch or a feature picked on the reference body is linked again, in timeline order, when it goes.

**What is left (172 parameters), and whose it is**

| Cause | Parameters | Whose |
|---|---|---|
| one design whose last chamfer SolidCraft refuses: 10 features before it stay imported, so fixed | 48 | SolidCraft for the chamfer; its own causes not told apart |
| sketch dimension, the result differs: 28 are in sketches Fusion leaves free, where the two solvers move different ends | 30 | SolidCraft for the 28 (neutral case kept), 2 not explained |
| sketch dimension, error or no effect | 8 | not explained one by one |
| a pick lost, mostly swept corner faces named by a running number | 21 | SolidCraft (neutral case kept) |
| tangency weight of a fillet | 18 | SolidCraft has no such setting |
| a changed taper makes a later feature lose its edge | 18 | SolidCraft naming (neutral case kept) |
| fillet refused at the new size | 10 | SolidCraft |
| a taper that gives another shape or none (To Object, two limits on one side) | 5 | SolidCraft cannot express it |
| region Fusion picks again by its own rule | 3 | ambiguous in Fusion |
| other: plane, extrude and shell distances, one turned plane | 11 | not explained one by one |

**What changed in the reports**

- `verification.ok` now speaks of the shape alone. It used to fail also when one nudged parameter broke the
  rebuild. That is now a line of its own, which says `not proven against Fusion` until the check is run. A
  parameter that breaks therefore no longer turns `ok` to false.
- The exercise of the parameters has 30 s; what it did not try is said.

**Expected values changed in existing tests since `afd888d`**

| Test | Change | Why |
|---|---|---|
| parameter pairing | 15 to 25 extrude links, 23 to 35 and 26 to 28 sketch links | more follows: offsets, tapers at zero, distances to the origin |
| parameter pairing | list of plain names dropped | it now checks that no restated name shows, which is the point of the test |
| definitions | stop past a face, 7 to 9 mm | the offset counts out of the face's body, measured in Fusion on 32 neutral extrudes |
| sketch dimensions | count of the driving dimensions | an offset drives a whole chain; the report's list and the sketches must still agree exactly |
| split body | fixed point to keep a name dropped | it broke when the body outgrew the point; a test on the engine covers it |
| cli, verify | one nudged parameter replaced by the exercise | see above |
| loft, midpoint, engine, face profile | signature, wording or an added case | no expected result changed |

**Gates, at `41f38f2`**

Ruff clean. Plain suite 653 passed, 153 skipped. Public corpus suite 801 passed, 5 skipped. No failure.

**Bench of the owner's exports (35 files), with Fusion's definitions, against the baseline `sc077-cadmpeg-main` (no definitions)**

- 28 verified before, 28 now: two designs gained it, **two lost it**.
- Lost, one: 15 features were imported and are now native (none imported any more), and all its bodies match but
  for a 0.14 mm sliver on one, a SolidCraft fillet defect.
- Lost, two: a cut text is now live, in the font found. The volume is 0.05 % off, but Fusion's outline of the text
  is up to 0.04 mm off the font file's, and the centre of mass 0.013 mm off for 0.01 mm allowed. The tolerance
  was not loosened to pass it.
- Imported features go from 211 to 156, fewer in 8 designs, and no design has fewer native ones. One counts one
  import more because a mesh the file holds is now listed; before, it was left out without a word.
- Slower: 13 designs take longer, up to 156 s, and 6 use more memory, up to 3.9 GB. Up to 30 s of that is the
  exercise of the parameters, the rest is features built instead of imported.

## Lot 8: the 21 parameters lot 7 did not explain

Measured on 2026-12-30, on the Mac, SolidCraft 0.77.0, cadmpeg main, source of `b576575`. Same 18 private designs.

**Result**

- 390 of the 557 parameters that change something give Fusion's result (lot 7: 382 of 554).
- None that was right was lost. One leaves the count: it used to add a face for nothing, it now changes nothing on
  either side, as in Fusion.
- 4 designs proven, as before.

**The 21, by cause**

| Cause | Parameters | Whose | Now |
|---|---|---|---|
| the Fusion reference kept the state of the change tried before it | 3 | ours (recorder) | right |
| half ellipse drawn as conics that nothing held: its two dimensions, and two others whose fillets then failed | 4 | ours | 3 right; 1 differs because Fusion's own arc leaves its constrained point by 0.0026 mm |
| box of a text misread: with a space in it, it reaches down to the baseline, and it turns with the text | 2 | ours | right |
| face of a long outline linked edge by edge | 3 | ours, then SolidCraft | the link holds; each stops on a later feature (below) |
| plane turned about an edge stood still | 1 | ours, then SolidCraft | it turns; a chamfer on a swept corner is lost after it |
| pick on a swept corner face, named by a running number | 1 | SolidCraft, neutral case kept | error |
| sketch Fusion leaves free | 1 | SolidCraft, neutral case kept | placed otherwise |
| pieces that no longer touch stay in one body after a join | 1 | SolidCraft, neutral case kept | one body for two |
| loft connector takes a number, not an expression | 1 | SolidCraft, neutral case kept | error |
| fillet "not a closed solid" on an edge the change does not touch | 1 | SolidCraft, **not proven**: 14 neutral variants build | error |
| how Fusion pairs the sections of a loft is not in the file | 2 | ambiguous in Fusion | 0.1 % off |
| Fusion's volume reading: its own STEP of the change weighs what ours does | 1 | neither | differs, tolerance kept |

What the three faces of a long outline stop on: a chamfer on a swept corner (neutral case kept), a projected face
split in two by a pocket (neutral case kept), and regions that go when the pieces bounding them come apart (seen on
the design only, not proven). The small difference left in the sweep of the turned plane is not explained: a neutral
sweep of a turned square gives the calculated volume.

**What was fixed**

- The recorder reads each change from an import of its own. 17 parameters of 5 designs read otherwise than before.
  Three that Fusion was said to mark as faulty are healthy, so they now count, and they are wrong here: two in a sketch
  Fusion leaves partly free, one a tapered base whose later sketches report conflicting constraints. Not explained
  then: lot 9 does, and corrects this line.
- One link to a whole face is kept when the engine cuts its outline into other curves, and when the outline is long
  (past some number of curves the engine names them in the link alone, not in `created`).
- An arc of an ellipse that ends on its axes keeps them: centre, axis ends and tangent corners are held, so its
  dimensions drive it and it stays an exact ellipse.
- A plane at an angle about an edge follows its parameter, turned the way Fusion turns it (24 cases measured in a
  neutral document).
- A text's height is worked out from what its box really is.

**Corrects lot 7**: its rows "not explained" (2, 8 and 11 parameters) are the table above.

**To know**: `ee5423a` does not parse (a piece staged in the wrong place); `267ca2d`, right after, repairs it.
A bisect must skip it.

**Expected values changed in existing tests**: none, only tests added, one or more per fixed cause.

**Gates, at `b576575`**

Ruff clean. Plain suite 676 passed, 153 skipped. Public corpus suite 824 passed, 5 skipped. No failure. 23 tests
more than lot 7 in each.

**Bench of the owner's exports (35 files), against lot 7's**

28 verified before, 28 now, the same ones. Every count (native, imported, exact, failed, missing or extra bodies) is
the same for each of the 35. Slowest 156 s as before; peak memory 2.4 GB for 3.9.

## Lot 9: the 3 parameters the new references brought up

Measured on 2026-12-30, on the Mac, SolidCraft 0.77.0, cadmpeg main, source of `8277dc4`. Each change was traced
feature by feature on both sides.

| Parameter | Root cause | Whose | Now |
|---|---|---|---|
| sketch dimension that widens a revolve | a loft's section circle is tangent to a circle projected from the revolve, and lies right on it. The projected one was left fixed, so the loft did not follow | ours, **fixed** | the loft moves by 1331.9 mm3 for 1331.0 in Fusion (0 before). The total still differs, by one later join of Fusion's (below) |
| distance between two circles of the same sketch | none on our side: sketch, revolve and loft agree. Put back to its value, Fusion does not return to its own body: 205740.3 mm3 for 205744.1 stored, 205745.7 after a plain recompute | Fusion | differs: -99.9 here; in Fusion -105.3 in one run, -103.6 in another, -98.8 counted from where it comes back to |
| taper of a base slab | slab and wall have coplanar sides, so one face. The taper cuts it in two, and a sketch projecting it keeps the first feature's piece only, without a warning. Two extrudes of that face then take a strip | SolidCraft, neutral case kept | differs |

**The join.** It adds a ring 0.2 mm high of 1041.265 mm2, so 208.253 mm3, which is what we get each time. For that ring,
which none of these parameters changes, Fusion adds 211.7 as stored, 208.6 after one change and 328.0 after the other, and
the centre of a symmetric body then moves 0.02 mm to a side. Up to that join both sides agree
to 0.04 % of the first change and 0.26 % of the second (0.3 mm3, in the shell).
Why Fusion does so is not established: its STEP export of the body is not a closed solid, so it cannot be weighed.

**The taper.** On the neutral document Fusion keeps both pieces, SolidCraft one. In the design, Fusion's extrudes take about
the tall piece alone. That choice of Fusion's was not reproduced on a neutral shape. So a projection that kept both pieces
would come closer here, and not be proven equal. The conflicts two sketches report are the same split, on an edge; Fusion
flags those two sketches as well, and the features that use them agree on both sides.

**What was fixed**

- A projected curve is looked for among the projected ones only. With a circle drawn right over it, two candidates were
  found, and the source Fusion states was dropped.
- A circle whose source Fusion states may differ from the rebuilt edge in radius by `STATED_TOLERANCE` (1e-3 mm, not
  changed), what a rebuilt edge may already lie from the point Fusion gives. It was held to `SOURCE_TOLERANCE` (1e-7 mm, not
  changed either), measured for ends the engine joins lines to: a circle has none. Here it was 2e-7 mm off. The centre
  keeps 1e-7, and so does every curve with no stated source.

**Corrects lot 8**: the first two are not due to a sketch Fusion leaves free. That sketch agrees on both sides to 0.004 mm,
but for two free construction points.

**Expected values changed in existing tests**: none, two tests added.

**Result on the 18 designs**

390 of 557 right, as in lot 8, and none lost: the same parameters are right in both. No verdict changed. Two volumes came
closer, both in the design of the loft: +1119 for +1233 (it was +1045), and -2036 for -2041 (it was -1916).

**Gates, at `8277dc4`**

- ruff: clean
- plain suite: 679 passed, 153 skipped
- with the corpus: 827 passed, 5 skipped

**Bench of the owner's exports (35 files), against lot 8's**

28 of 35 verified, every count of every design equal, slowest 158.9 s, peak 2.35 GB. The command exits with 1 for one flag:
one design's peak memory went from 634 to 1080 MB. Run four times more on the same code, it peaked at 636, 837, 661 and
682 MB: it varies by itself, and what the design gives is unchanged.

## Lot 11: the causes of ours lot 10 found

Measured on 2026-12-30, on the Mac, SolidCraft 0.77.0, cadmpeg main 1d34287671. One cause, one commit, each with a
synthetic test. No tolerance was changed.

| Cause | Now |
|---|---|
| A mirror's copy stood apart from its body, and a combine took the seed alone, reported exact | the copy is joined to its body. After any feature, each body is held to the shells the file gives it, and a leftover body is joined or the feature refused |
| A mesh that is not closed has no volume, and was refused for that | checked by its triangle count, area and box; the report says it has no volume to measure |
| A pattern refused after its sketch was solved | the engine meets the sketch's dimensions, which Fusion left about 1e-5 mm off, so the seed itself stands that far from the file's. That offset is measured on the seed and allowed on the copies, no more |
| A fillet sized by its chord | built as one (`type: chord`), follows the chord's parameter. Among other sizes it is refused, never read as a radius |
| A copy of a sketch pattern that is a construction curve, its seed not | the flag is set on that copy, the pattern stays |
| A symmetric extrude measured over its whole length | each side is half of its parameter, as a formula |
| A profile made of faces of a body only | built from the faces Fusion's definitions name |
| A spline's tangent handle, a solid line in the file | told by its place (its midpoint on the spline, along it) and drawn as construction |
| `KeyError` on a projected face | the reply names a circle the sketch holds as two arcs: the curves are read off the sketch |
| A circle drawn right over another | one boundary, whichever of the two names the region |

**More shells than the file's.** Refused too, but for one measured case. Two pieces that meet along an edge are one shell in
Fusion, which keeps the edge once, and two in SolidCraft's kernel, which keeps it for each. The engine gives both
counts of the edges, so each edge counted twice may make two of its shells one of the file's. Three private designs hold
such bodies, all right.

**Found on the way, ours, fixed**

- A cut through everything ran out of its body, took nothing and was reported exact with a warning. The file states that
  direction, and its state after the cut shows the other. The cut is turned only where every vertex it left is on
  the other side. And any feature that leaves a body as it was, where the file gives it other faces, is refused.
- After a sketch was rolled back, the level measured for it was still remembered, and the next sketch on that face
  named a parameter that was gone.
- A base feature with several lumps failed the new count of shells. Its lumps keep the check of their own they had.

**What the designs gain**

Little yet: in two of the three designs concerned a feature SolidCraft refuses comes before what was fixed, and the body
is imported from there. With the file's own body put in place of each refused feature, everything behind it builds but
other refusals of SolidCraft's, a mesh cadmpeg leaves unread, and two features that could not be judged, because the body
put in place cannot be measured.
One gap is not explained: the fillet sized by its chord leaves 0.22 mm3 more than the file's, 0.07 % of what it removes.

**Bench of the owner's exports (35 files, all with their definitions), against lot 9's**

28 of 35 verified, the same ones, and no design loses a feature. Exact 384 to 387, inferred 10 to 8, imported 156 as
before, failed 1 to 0. Slowest 154.9 s, peak 2.1 GB. The command exits with 1 for time and memory flags on three
designs, two of which build more than before.

**Parameters**

- The 18 designs of lot 9: 390 of 557 right, every verdict the same.
- 11 designs whose reference is new, a baseline apart: 13 of 449. Their final body is imported, so no parameter moves it.

**Gates, at `c65b33c`**

- ruff: clean
- plain suite: 724 passed, 153 skipped
- with the corpus: 872 passed, 5 skipped
