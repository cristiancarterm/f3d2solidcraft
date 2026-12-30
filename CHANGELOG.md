# Changelog

## Unreleased

- Works with SolidCraft 0.75.0, which is now the minimum: every conversion on 0.70 failed at its first
  step (`'str' object has no attribute 'get'`) because the engine's replies carried new advice text after
  their JSON. The converter now starts the engine with `mcp --headless --structured` and reads each reply as
  data, never as text, and runs commands through the tools 0.75 lists (`call_command`, `edit.undo`,
  `file.new`, `file.save`, `doc.open`) instead of the unlisted `execute`, `undo`, `new_design`, `save` and
  `open`. Headless also means a conversion never drives a SolidCraft window that is open.
- Requires cadmpeg 0.7.18 or newer, and reads its dump in CADIR 11, which moved features, sketches and
  parameters to a `design` section and the B-rep to `geometry`. A translation layer turns it into the records
  the converter already reads; a dump in IR 10 (cadmpeg 0.6) is refused with a message. CADIR 11 states some
  facts IR 10 did not, and the reader keeps them: an extrude's profile regions with the curves that bound
  them, the edges of a fillet or a chamfer with a point on each, user parameters. Feature names are the ones
  Fusion stores (`Extrude1`).
- `convert --definitions` completes the features the file leaves unread (an extrude's profile, the face it
  stops at, a revolve, a sketch text's place) from what Fusion itself states of them, written beside the
  design by `scripts/fusion_definitions.py`. It never replaces what the file states, and the report names
  each part taken.
- A circular pattern spread on both sides of its seed is built that way, where it came out on one side and
  was reported exact. Every pattern and mirror is now checked against where the file has its copies.
- A loft section takes the regions the file picks in its sketch, not the whole sketch.
- A loft of a circle to an outline is paired the first way that gives the body the file measures, and is
  refused when none does.
- With `--definitions`, a sketch follows the plane or the body it stands on, an extrude stops at the face or
  the vertex itself, features have the names given in Fusion, and constraints and dimensions the file leaves
  unread are Fusion's.
- A text in a font SolidCraft cannot open by name is drawn from a file of the same font, when an application
  keeps one and it gives Fusion's outline. SolidCraft is then allowed to read that file's folder.
- With `--definitions`, a plane turned about an edge follows its angle, a face with a long outline is projected
  as one link, and an arc of an ellipse that ends on its axes answers to their dimensions.
- A mirror or pattern whose copy is one body with its seed in the file is joined to it. The copy was a body of
  its own that nothing later could reach, and a combine then took the seed alone and was reported exact. Every
  feature is now held to the bodies the file has after it: a piece left over or left out is never exact.
- A mesh that is not closed is inserted and checked by its triangles, their area and its box, and the report
  says it has no volume to measure. It was refused for want of one.
- The copies of a pattern may stand as far from the file's as their seed already does (a sketch solved to
  Fusion's own dimensions, a hair from where Fusion left it), and no further.
- A fillet sized by its chord is built as one, and follows its parameter.
- A pipe thread in a hole, whose standard gives one tolerance with no letter, is cut in it whatever class the
  file writes.
- A copy of a sketch's pattern that is a construction curve in the file is one here, whatever its seed is.
- A symmetric extrude measured over its whole length is built, each side half of its parameter, and a sketch on
  its cap follows that half too.
- With `--definitions`, an extrude of faces of a body, with no sketch at all, is built from the faces Fusion names.
- A curve drawn right over another, a circle projected onto one the sketch has, is one boundary of a region
  whichever of the two names it.
- A feature that leaves a body as it was, where the file changes its faces, is never exact: a cut that ran out of
  the body took nothing and was reported so. A cut through everything now runs to the side the file's state
  shows it took.
- A sketch that projects a face with a circle the outline cuts no longer stops on a `KeyError`.
- The tangent handle of a spline is a construction line: drawn as an edge it cut the region the file names.

## 0.4.2

- Windows: saving to a network folder (`\\server\share\...`) works.
- Sketch dimensions: a Fusion dimension now arrives on the entities it measures, on the sketch that owns it,
  including point-to-point horizontal and vertical distances, distances between parallel lines and dimensions
  added after later features. It drives the sketch with its parameter only when the drawn sketch already
  measures that parameter's value, so applying it does not move the sketch. Where the file does not say which
  entities a dimension is on, it is placed by its value: on a single line or circle of that size it drives, as in
  0.4.1, and the report warns when more than one fits; on a pair of points or lines, or on one of several
  entities of the same size, it arrives as a reference without its parameter, counted as `ambiguous` in the
  report. The others do not arrive yet, and the report says why for each one (for example offsets, or a value
  nothing in the sketch measures).

## 0.4.1

- Parameters: features and sketch dimensions now show the names you gave your parameters instead of Fusion's
  internal ones. Fusion stores each dimension as its own model parameter (`d7`, `d34`), and the converter used to
  create every one of them as `fusion_d7`, `fusion_d34`, so the timeline read `fusion_d7` where your design says
  `CaseExteriorWidth`. Now a model parameter that is just one of your parameters is replaced by that name, and
  one that is a formula of your parameters is replaced by the formula itself (`HingeDiameter / 2`). A model
  parameter that only repeats another model parameter (`d2 = d1`) is replaced by that one. Those model parameters
  are no longer created; the ones that are plain numbers, or formulas over those, still are, and keep their
  `fusion_dN` names. The geometry is the same as in 0.4.0. Measured on `Caja parametrica v2`, the model parameters
  created drop from 90 to 42; on `corpus-03`, from 63 to 53. Where a body comes in as an imported body rather
  than rebuilt, changing a parameter updates the timeline but does not move that body yet.

## 0.4.0

- Parameters: every feature now takes its parameters from its own record in the file, even when the two readers
  of the file count the timeline differently. Before, such a design got no parameter on any feature; now its
  extrude distances and sketch dimensions are linked to their parameters in the SolidCraft timeline too. Where
  those features' bodies still come in as imported bodies, changing the parameter updates the timeline but does
  not move that geometry yet. The report counts the features that could not be paired (`unpaired_features`)
  instead of a general "timeline mismatch" warning.
- Fillet radii, chamfer distances and revolve angles follow the parameter that drives them in Fusion, when the
  file names exactly one and its value matches.
- Components: the saved design shows Fusion's component tree. A part the converter could not rebuild arrives with
  Fusion's name and every placement, without an empty copy beside it, and the empty components the conversion
  used to leave are removed. The container of the imported geometry is now called "Imported from Fusion". Known
  limit: when the import arrives with the assembly flattened (seen in some `.f3z` packages), its bodies stay at
  the level of "Imported from Fusion" and nested parts may carry generated names.
- Colours: the bodies rebuilt as native SolidCraft features take the colour Fusion binds to them. Imported bodies
  already kept theirs. Per-face colours are not applied yet: a rebuilt body gets its body colour only, and the
  report warns when Fusion colours single faces of it.
- A rebuilt body that comes out identical to the original is kept as a native body instead of being replaced by
  the imported one.
- Known limits: some empty components with repeated names can remain under "Imported from Fusion". They are the
  import's own definitions whose bodies moved into the design's component; SolidCraft refuses to delete them
  because it recorded that body transfer. They hold no geometry and change nothing but the tree.

## 0.3.2

- Windows app: loading a file failed with "Could not read the file: exit code 0", whatever the file. The
  installed app runs its own converter in a second process, and the launcher Briefcase builds sent that process's
  output to a log file instead of back to the window whenever it was started without a console, which is always
  the case from the window. The window now reads the converter's output and errors from one pipe, which survives
  that launcher, and the converter writes back to it.
- Release: before packaging, each installer's built app is run as the window runs it (from a parent with no
  console on Windows): `--check`, inspecting the public sample and a full conversion with progress, which must
  end verified. A build whose app prints nothing fails the release.

## 0.3.1

- Desktop app: the "Save as" line and its "Change…" button only appear once a file is loaded.
- Desktop app on Windows: cancelling, closing the window or a converter that crashes now ends every process the
  conversion started, SolidCraft included. Before, an engine could be left running after a crash.
- File and folder names with accents, ñ or other non-ASCII letters convert from the command line and the desktop
  app on Windows, macOS and Linux. The command now writes its output as UTF-8 on every system.
- `f3d2solidcraft --version` prints the version.
- The report says "not supported yet" for sketch constraints and dimensions it cannot rebuild, instead of an
  internal milestone name.
- Release: the installers are attached to a draft release, published only once all three are built; the cadmpeg
  download for the installers times out instead of hanging, and refuses a Linux machine that is not x86_64.

## 0.3.0 — first public release

- A desktop program for Windows, macOS and Linux (`f3d2solidcraft[gui]`, or the installers attached to each
  release): a three-step wizard that converts one file at a time, verifies it and opens the result in SolidCraft.
  It ships its own cadmpeg; only SolidCraft 0.43.0 or newer has to be installed.
- `convert --progress` prints one JSON event per feature and a final `done` event; `inspect --json` prints what a
  file holds as JSON.
- A part placed more than once keeps every placement. If the saved design ever holds fewer placements than were
  measured, the verification fails (`placements_lost`, exit code 2) instead of passing.

- Converts Fusion `.f3d` designs and `.f3z` packages into SolidCraft designs: parameters, sketches and a feature
  timeline, with whatever cannot be rebuilt brought in as imported bodies.
- Every conversion is verified against the original (bodies, volume, bounding box, centre of mass, face count) and
  reported feature by feature as `exact`, `inferred`, `fallback`, `failed` or `skipped`.
- Choices the Fusion file does not record (an extrude's profiles, a fillet's edges) are measured against the
  original solid and reported as `inferred`.
- `inspect` to see what a file holds; `convert` to convert it; `mcp` to serve both over MCP.
- Requires SolidCraft 0.43.0 or newer and cadmpeg 0.6.11 or newer. Python 3.13 and 3.14.
