"""Neutral model of a Fusion design. Knows nothing about SolidCraft."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class Frame:
    origin: Vec3
    normal: Vec3
    u_axis: Vec3


@dataclass(frozen=True)
class Parameter:
    name: str
    expression: str
    role: str
    unit: str
    value_mm: float | None  # lengths only, from ezf3d's internal centimetres


@dataclass(frozen=True)
class ProjectionSource:
    """What Fusion says a projected curve or point comes from (`definitions`).

    An edge or a vertex by a point on it, a planar face by a point on it and its normal, in component
    coordinates; a curve of another sketch by that sketch's and that curve's ids in the file.
    """

    kind: str  # edge | vertex | face | curve
    point: Vec3 | None = None
    normal: Vec3 | None = None
    sketch: str = ""
    entity: str = ""


@dataclass(frozen=True)
class SketchEntity:
    id: str
    kind: str  # point | line | circle | arc | other cadmpeg kinds
    construction: bool
    geometry: dict  # cadmpeg geometry, millimetres, sketch coordinates u/v
    # Fusion computes it from other geometry (a projected edge): it follows that source, not the
    # sketch's solver, and the geometry is where it was solved when the file was saved.
    derived: bool = False
    # What a derived one comes from, where Fusion was asked; None where only the file speaks.
    source: ProjectionSource | None = None


@dataclass(frozen=True)
class ProfileEdge:
    entity: str
    reversed: bool


@dataclass(frozen=True)
class TrimmedSegment:
    """One piece of a trimmed region's boundary: an entity and the part of it the boundary uses.

    `start` and `end` are the entity's own parameter, which is not the same quantity for every
    kind. Measured on the corpus's one trimmed region (spec section 112): a line's parameter runs
    0 to 1 along start -> end, and a circle's is the angle in radians from the +u axis. The two
    were not assumed — the segment the file gives for the line is `[0.009148867715291616, 1.0]` and
    0.009148867715 is exactly the chord the circle cuts off that 100 mm edge, and the circle's
    `[1.5524975701750943, 1.5890950834146989]` is pi/2 give or take the half-angle of that same
    chord. Any other kind is refused rather than guessed, because nothing in the corpus says what
    its parameter means.
    """

    entity: str
    start: float
    end: float
    reversed: bool = False


@dataclass(frozen=True)
class SketchConstraint:
    kind: str
    definition: dict


@dataclass(frozen=True)
class SketchDimension:
    """A dimension Fusion recorded in a sketch, as cadmpeg types it: what it measures and its parameter.

    `kind` is cadmpeg's (`horizontal_distance`, `vertical_distance`, `distance_loci`, `distance`,
    `diameter`, `radius`, `angle`, `offset`, `repeated_length`, `repeated_diameter`, `native`) and
    `definition` is the record whole, entities included, so the mapper reads them where they are.
    `parameter` is the parameter's **name** (`d12`, `asdf`), the key every other part of the
    converter uses; empty when the record names a parameter the file's list does not hold.

    Measured over the corpus's 13 `.f3d`: 183 records for 157 distinct parameters. A parameter can
    have more than one record — Fusion keeps an annotation and a pair for the same distance, and an
    angle has a typed record beside an untyped `native` one — so the records are grouped by parameter
    and applied once.
    """

    kind: str
    parameter: str
    definition: dict
    negated: bool = False  # the record says the parameter is applied with its sign turned
    # The parameter is a referenced document's (`f3d:xref/…`), not the root's. ezf3d reads the root's
    # table only, and names repeat between documents: `corpus-08.f3z` has 16 names
    # in both, and its member's `d1` is a 17.8 mm diameter where the root's `d1` is 55 mm. So such a
    # dimension is never looked up by name.
    foreign: bool = False
    # Fusion measures with it and it does not drive: the sketch holds that size some other way.
    driven: bool = False


@dataclass(frozen=True)
class ModelParameter:
    """One entry of cadmpeg's `model.parameters`: a parameter, and the feature that owns it.

    `owner` is what places a sketch dimension on its sketch. ezf3d's positional rule gives a
    parameter to the nearest feature record before it, and a dimension added after later features
    lands on whichever record that is: measured, 43 of the corpus's 157 sketch dimensions sat on an
    Extrude, a Mirror or another sketch, and `owner` named the right sketch feature for all 43.
    """

    id: str
    name: str
    owner: str | None
    expression: str
    kind: str  # length | angle | … as cadmpeg types the value; empty when it does not say
    value: float | None  # cadmpeg's own number: millimetres for a length, radians for an angle
    refs: tuple[str, ...] = ()  # the parameters `expression` names as $0, $1, ..., by id
    role: str = ""  # what it is to its owner, in Fusion's word: AlongDistance, Radius, countU, ...
    unit: str = ""  # the unit the user reads it in; empty for a plain number


@dataclass(frozen=True)
class Turn:
    """How Fusion turns a plane about an edge: which way the edge runs, the parameter and its degrees."""

    about: Vec3
    parameter: str
    degrees: float


@dataclass(frozen=True)
class StandsOn:
    """Where a plane stands on a body: a point of it, and the plane's normal, in component coordinates.

    `whole` for a planar face, any vertex of which tells where it is; otherwise an edge a plane at an
    angle turns about, told by the end the point is.
    """

    point: Vec3
    normal: Vec3
    whole: bool = True
    # The file's id of the body, where the feature that made the face says it: another can have a face in
    # the same plane.
    body: str | None = None
    turn: Turn | None = None


class Lift(NamedTuple):
    """One parameter a sketch's plane is lifted by. One that is zero now has its sign on its name, `-d4`
    for one that runs against the normal."""

    parameter: str
    height: float
    # What it lifts by over what the parameter is: a half on the cap of an extrude whose parameter is
    # its whole length, both sides together.
    share: float = 1.0


@dataclass(frozen=True)
class Sketch:
    id: str
    frame: Frame | None
    entities: tuple[SketchEntity, ...]
    profiles: tuple[tuple[ProfileEdge, ...], ...]
    constraints: tuple[SketchConstraint, ...]
    # The parameters this sketch owns, as ezf3d reads them (role, unit, value): by cadmpeg's owner
    # where the file lists the parameter, by ezf3d's positional rule where only ezf3d sees it.
    dimensions: tuple[Parameter, ...] = ()
    # The dimensions cadmpeg types, with what each one measures (`SketchDimension`).
    typed_dimensions: tuple[SketchDimension, ...] = ()
    # What the sketch's plane follows, as Fusion states it (`definitions`): the parameters whose sum, each
    # with the signed length it lifts by now, is how far along its normal the plane lies from a fixed one.
    # Empty for a plane that follows nothing, or nothing that is read.
    lifted_by: tuple[Lift, ...] = ()
    # The place on a body the last of those is counted from, where the plane does not end on a fixed one.
    stands_on: StandsOn | None = None
    # Fusion hides a sketch once it has been used, which is nearly always: measured, 86 of the
    # corpus's 88 sketches are hidden. `True` when the file says nothing.
    visible: bool = True


@dataclass(frozen=True)
class FusionPick:
    """One member of a profile as Fusion states it: a region of a sketch, a sketch text or a face.

    A region is its area and its boundary drawn as polygons in the sketch's coordinates, the outer
    ring first and then its holes; a text is the sketch entity it is; a face is a point on it and its
    outward normal, in the coordinates of the component that holds it.
    """

    kind: str  # region | text | face
    sketch: str | None = None
    area: float = 0.0
    rings: tuple[tuple[tuple[float, float], ...], ...] = ()
    slack: float = 0.0  # the area between the curves and the strokes the rings draw them with, in mm2
    entity: str | None = None
    point: Vec3 | None = None
    normal: Vec3 | None = None


@dataclass(frozen=True)
class Stop:
    """What one side of an extrude stops at, as Fusion states it (`definitions`).

    `outward` is the way Fusion counts the offset from it along the sketch's normal, 1 or -1: out of the
    body from a face, and along the normal itself from a vertex, whichever way the side runs. Measured on
    synthetic parts in Fusion, 2026-12-30: 24 extrudes up to faces and vertices over and under a sketch,
    and 8 up to vertices from sketches that look up and down.
    """

    point: Vec3
    outward: int


@dataclass(frozen=True)
class Extrude:
    profile_kind: str  # sketch_profiles | sketch_regions | sketch_selection | historical_faces | ...
    sketch: str | None
    profiles: tuple[int, ...]
    op: str  # new_body | join | cut | intersect
    reversed: bool
    extent_kind: str  # one_sided | ...
    length_mm: float | None
    # Where the extrude stops, which is a field of the extent's side and not the extent itself.
    # Measured over the corpus: 81 `blind` (a length, which `length_mm` holds), 7 `through_all` and
    # 4 `to_face`. Read apart from the extent because refusing by the extent blamed the wrong thing
    # — a `through_all` cut was refused as "extrude extent one_sided", which is the one part of it
    # that was fine, and 24 features fell behind that message in `corpus-08`.
    termination: str = "unknown"
    # A `to_face` extrude stops at a face the file names through the kernel history. The face itself
    # has no geometry in the file, but the edges of that history state that bound it do
    # (`feature_input_topologies.edge_geometry`): these are their interior points, which is enough
    # to recover the face's plane. Empty when the face is not historical or has no bounding edge
    # with geometry (spec section 150).
    to_face_points: tuple[Vec3, ...] = ()
    # CADIR 11 names that face by a pick witnessed on its surface: the plane (point, normal) each
    # side stops at, when it is one.
    to_face_plane: tuple[Vec3, Vec3] | None = None
    second_to_face_plane: tuple[Vec3, Vec3] | None = None
    # What the first and the second side stop at, where Fusion states it.
    stops: tuple[Stop | None, Stop | None] = (None, None)
    # A curved face the first side stops at (CADIR 11): its surface (`kind` and the fields that
    # identify it, as `FaceMotion.face_surfaces`) and the body it lies on in the input state.
    to_face_surface: dict | None = None
    to_face_body: str | None = None
    # Whether a profile wider than that face ends on its surface carried on past its edges.
    to_face_extended: bool = False
    distance_param: str | None = None  # Fusion parameter name driving the distance
    # A two-sided extent's second side, the one against the direction: where it stops, how far, and
    # the parameter that drives it. `none` for a one-sided extent.
    second_termination: str = "none"
    second_length_mm: float | None = None
    second_distance_param: str | None = None
    # Whether each side's amount is negative (first, second), its binding and its parameter's value
    # taken together: such a side runs against its own way. Both sides so is the same extrude with
    # the sides swapped; one alone puts both limits on one side of the sketch plane.
    backward_sides: tuple[bool, bool] = (False, False)
    # A symmetric extent whose parameter is the whole length: each side is half of it. The two lengths
    # above are the halves.
    whole_length: bool = False
    # Where it starts: `profile_plane`, or `offset` by `start_offset_mm` the way the extrude runs,
    # driven by `start_offset_param` (its negation when `start_offset_negated`).
    origin_kind: str = "profile_plane"
    start_offset_mm: float = 0.0
    start_offset_param: str | None = None
    start_offset_negated: bool = False
    regions: tuple[tuple[int, tuple[int, ...]], ...] = ()  # sketch_regions: (outer loop, hole loops)
    # sketch_selection: how many members the opaque selection group holds. **Not** how many
    # profiles or regions Fusion picked: measured on the corpus, `Extrude 1` of `corpus-05`
    # holds 1 member where the inference needs 7 regions, and a 2-loop sketch came back with 4
    # members. Parsed and reported, never used to choose candidates (the oracle does that); three
    # reader tests pin the parsing, so the field stays as the record of what the file really says.
    selection_count: int = 0
    # How many regions the file describes as `trimmed` — a boundary of entity segments with
    # parameter ranges, not loop indexes (cadmpeg 0.6.8's IR 10). No loop index names such a
    # region: the corpus's one case bounds its region with parts of two loops. It is translated
    # all the same, by the entities and parameter ranges it does name (spec section 112), and the
    # count stays because it is what a refusal reports when the boundary cannot be read.
    trimmed_regions: int = 0
    # One entry per trimmed region, in the file's order, and empty where its boundary could not be
    # read — so `len(trimmed_boundaries) == trimmed_regions` always holds and an empty entry says
    # "the file describes a region here that this reader could not parse".
    trimmed_boundaries: tuple[tuple[TrimmedSegment, ...], ...] = ()
    # Per trimmed region, the boundaries of its holes, each as segments (CADIR 11 picks a region with
    # its holes; IR 10 gave none). Parallel to `trimmed_boundaries`.
    trimmed_holes: tuple[tuple[tuple[TrimmedSegment, ...], ...], ...] = ()
    # How many regions the file declares in all, of any kind. `regions` is all-or-nothing — one
    # region of a kind it cannot read leaves it empty — so without this count a list holding one
    # loop region and one trimmed region would translate the trimmed one and drop the loop one
    # silently, and the feature would be reported `exact` short a profile. The corpus holds no such
    # list; this is the guard that keeps one from passing (spec section 112).
    region_count: int = 0
    # The regions the file picks for the profile, each as it states it: its outer ring and its hole
    # rings of entity uses, whole or fragment (CADIR 11 `sketch_region` picks, its spec section
    # 6.1). Kept whatever `profile_kind` the reader could translate them to, so a mapper that builds
    # the profile from the file's own boundaries has them all; empty where the file picks no region.
    region_picks: tuple[RegionPick, ...] = ()
    # A `historical_faces` profile: per face a point inside it, its outward normal and the body it is
    # on, all in that body's component coordinates. Empty when the faces could not be drawn.
    face_points: tuple[Vec3, ...] = ()
    face_normals: tuple[Vec3, ...] = ()
    face_bodies: tuple[str, ...] = ()
    # Each of those faces' loops as polygons, the outer one first.
    face_rings: tuple[tuple[tuple[Vec3, ...], ...], ...] = ()
    # A surface extrude (Fusion's `sheet` output): walls only, one body per group of sketch entities
    # its picks name: the curves it picks, then each region's rings.
    sheet: bool = False
    curve_groups: tuple[tuple[str, ...], ...] = ()
    # The bodies a join, cut or intersect targets, as the file resolves them: a join of several
    # merges them all into one. Empty where the file names none (IR 10).
    target_bodies: tuple[str, ...] = ()
    # What Fusion itself states of a profile the file leaves opaque (`definitions.overlay`).
    fusion_picks: tuple[FusionPick, ...] = ()


@dataclass(frozen=True)
class BoundaryUse:
    """One entity use of a picked region's ring: the whole entity, or one fragment of it.

    A fragment is the `index`-th of the `count` pieces the other non-construction curves of the sketch
    cut the entity into, running along its parameter, and `ends` are its start and end points in sketch
    millimetres where the file states them. `reversed` is None where the file allows either sense.
    """

    entity: str
    reversed: bool | None = None
    fragment_index: int | None = None
    fragment_count: int | None = None
    ends: tuple[tuple[float, float], tuple[float, float]] | None = None


@dataclass(frozen=True)
class RegionPick:
    """One region of a sketch an extrude picks: an outer ring and its holes, as the file lists them."""

    sketch: str
    outer: tuple[BoundaryUse, ...]
    holes: tuple[tuple[BoundaryUse, ...], ...] = ()


@dataclass(frozen=True)
class FaceMotion:
    """An `OffsetFaces`: the motion is stated and the faces are not.

    The corpus's twelve, measured whole (spec section 118): **every one** is an `offset` with a real
    distance, and **every one** names its faces as an opaque operand group — eleven `native`, one
    `historical`. No `face_geometry` appears anywhere in any file of the corpus.

    `state_faces` is what makes the refusal precise rather than vague: the input state the file
    records for the feature lists **all** the faces of the bodies in scope, with no geometry — 15 for
    the smallest, 206 for the largest, 871 in all. So the file does say how many faces the feature
    could have moved and never which ones, and that is also what rules out searching for them the
    way `edges.py` searches edge subsets: a fillet's input topology names its own edges, while this
    one names a whole body's faces.
    """

    kind: str  # offset — the only motion the corpus holds
    distance_mm: float | None
    faces_kind: str  # native | historical: how the file names the faces it moved
    state_faces: int  # faces the input state lists (the bodies' own, not the ones that moved)
    state_bodies: int
    # The faces moved, where the file resolves them all (CADIR 11 does; IR 10 gave an opaque group).
    faces: tuple[str, ...] = ()
    # The parameter the distance follows, and per face the surface it lies on in the input state
    # (`kind` and the fields that identify it) and its body, in that body's component coordinates.
    distance_param: str | None = None
    face_surfaces: tuple[dict, ...] = ()
    face_bodies: tuple[str, ...] = ()
    # A Delete Face (`kind` "delete"): whether the gap is closed, or left open as a surface body.
    heal: bool = True


@dataclass(frozen=True)
class BodyOp:
    """A feature whose operands are whole bodies: a delete, a split, or a paste of bodies.

    Three families cadmpeg types and this converter cannot build, kept in one record because they
    fail the same way: the *operation* is stated and the *bodies* are not. Re-measured on cadmpeg
    0.6.11 over the corpus's **four** (spec sections 117 and 136):

    | feature | operando | lo que trae | lo que falta |
    | --- | --- | --- | --- |
    | `RemoveBody 1` / `2` (corpus-03 51, 53) | `native` | `mode: delete_selected` | qué cuerpos |
    | `Split 1` (corpus-03 55) | `historical` | tool `faces`, también `historical` | el cuerpo y la cara |
    | `Split 1` (corpus-07 4) | `historical` | **tool `plane`: un WorkPlane que sí construimos** | el cuerpo |

    The fifth was `CopyPasteBodies 3` (corpus-03 56), `resolved` with one `native` id and nothing else.
    cadmpeg 0.6.11 decodes that feature as a base feature, so `insert_bodies` no longer occurs in the
    corpus at all; the mapper's guard for it stays, tested against an operand built in the test.

    The corpus-07 split is the one worth a second look: `solid.split_body` takes a plane by name and the
    file names a `WorkPlane` feature this converter builds `exact`. What it has no name for is the
    body — and at that ordinal there is no body at all, because the `Base Feature` before it carries
    B-rep and no recipe (measured: `body_names` empty, nothing standing, both ids condemned).

    `operand_bodies` counts the ids the file really lists, which is **not** the same as ids anything
    maps: a `historical` entry lists one and it names a state of the kernel (spec section 116's
    lesson, a third time).
    """

    kind: str  # delete_body | split_body | insert_bodies
    operand_kind: str  # native | historical | resolved — how the file names the bodies
    operand_bodies: int  # how many ids it lists under that kind
    mode: str = ""  # a delete's mode, e.g. delete_selected
    tool_kind: str = ""  # a split's tool: plane | faces | …
    # A split's target bodies, where the file resolves them (CADIR 11).
    targets: tuple[str, ...] = ()
    # The plane a split cuts along, as a point on it and its normal, when its tool is a plane.
    tool_frame: tuple[Vec3, Vec3] | None = None
    tool_datum: int | None = None  # the timeline item of the datum plane it is, when it is one
    # The bodies a split leaves, each with a point of it off the plane (None where none was read):
    # which of the pieces the engine makes each of the file's body ids names.
    pieces: tuple[tuple[str, Vec3 | None], ...] = ()


@dataclass(frozen=True)
class Pattern:
    """A Fusion pattern — rectangular, circular, along a path, or a mirror — as the file states it.

    The corpus holds one, `Caja parametrica v2`'s `Mirror 4` (ordinal 33), and it is the clearest
    case of a *half* recipe: the seed is `resolved` and names a body id, and the pattern itself is
    `{"kind": "unresolved", "form": "mirror"}` — the file says it is a mirror and does not say about
    what plane. A plane is not guessable, so `form` is reported and never acted on.

    `seed_bodies` are the ids the file resolves, which is not the same as bodies the replay can
    reach: measured on that very feature (spec section 116), the one id it names is produced
    **thirteen ordinals later** by the `Combine 3` of ordinal 46, and by ordinal 33 it is already
    condemned. An operand the file calls `resolved` can still be out of reach.
    """

    form: str  # mirror | rectangular | circular | path — what the file calls the pattern
    pattern_kind: str  # resolved | unresolved: whether the file states the pattern's own geometry
    seed_kind: str  # bodies | features | faces — what the seeds are
    seed_bodies: tuple[str, ...]  # the body ids the file resolves for the seed, if any
    # A mirror's plane as CADIR 11 resolves it, in the feature's component coordinates, and whether
    # the mirrored bodies join their seeds.
    mirror_origin: Vec3 | None = None
    mirror_normal: Vec3 | None = None
    join: bool = False
    # A face seed (`seed_kind` faces): the faces, each one's surface in the input state and its body,
    # read as an offset's are (`FaceMotion`).
    seed_faces: tuple[str, ...] = ()
    seed_face_surfaces: tuple[dict, ...] = ()
    seed_face_bodies: tuple[str, ...] = ()
    # A circular layout as CADIR 11 resolves it: the axis, how many instances over what angle, and
    # the parameters those two name.
    axis_origin: Vec3 | None = None
    axis_direction: Vec3 | None = None
    count: float | None = None
    count_param: str | None = None
    angle_rad: float | None = None
    angle_param: str | None = None
    # The timeline items of the features a `features` seed repeats.
    seed_features: tuple[int, ...] = ()
    # A face seed: the timeline item of the earlier feature whose only new surfaces are the seed
    # faces' (CADIR 11 states), the feature to repeat where the engine will not repeat the faces.
    seed_face_maker: int | None = None
    # On which sides of the seed the copies stand (CADIR 11 `sides`: one | symmetric | against |
    # reverse), None where the file is not read on it.
    sides: str | None = None
    # The plane, cylinder and sphere surfaces the file's state after the pattern has and its state
    # before does not, and the body each is on: where the copies stand, to check the rebuilt ones by.
    # None where the file gives no state after it.
    new_surfaces: tuple[dict, ...] | None = None
    new_surface_bodies: tuple[str, ...] = ()
    # The same surfaces of the file's state before the pattern, with their bodies: how far the rebuilt
    # seed already stands from the file's is how far its copies may.
    held_surfaces: tuple[dict, ...] = ()
    held_surface_bodies: tuple[str, ...] = ()


@dataclass(frozen=True)
class LoftSection:
    """One section of a loft, as the file names it.

    `kind` is `sketch` for the corpus's one loft, and the value is the sketch's id. A sketch is a
    *profile* section when the file gives it loops and an *apex* when it gives it none and only
    points — which is how `solid.loft` splits them too, into `{sketch, profiles?}` and
    `{sketch, point}` (spec section 113).
    """

    kind: str
    value: str
    # The regions the section picks in that sketch, as `Extrude.region_picks` keeps them.
    region_picks: tuple[RegionPick, ...] = ()
    # What Fusion itself states of a profile the file leaves opaque (`definitions.overlay`).
    fusion_picks: tuple[FusionPick, ...] = ()


@dataclass(frozen=True)
class Loft:
    """A Fusion loft: a body through two or more sections, with optional guides.

    The corpus holds exactly one — `soporte controles`'s `Solevación 2` — and the file resolves it
    **whole**: two sketch sections, no guides, `new_body`, open, solid, not ruled, not linearized.
    Nothing here is opaque, which is what sets this family apart from every wall of section 108.

    What stops it is the engine, and it says so itself: `solid.loft` answers *"not supported yet:
    lofting curved sections to a point"*. Measured on the engine (spec section 113): a section of
    straight edges lofts to a point, two curved sections loft to each other, and a curved section
    to a point is the one combination it refuses — and this loft's profile section is a degree 5
    nurbs. So the mapper hands the recipe over and reports whatever the engine answers, rather than
    predicting a limit of its own.
    """

    sections: tuple[LoftSection, ...]
    guidance_kind: str  # guides | rail | centerline — what the file calls its guidance
    guides: int  # how many guide curves it names under that guidance; 0 for the corpus's one
    op: str  # new_body | join | cut | intersect
    closed: bool
    solid: bool
    ruled: bool
    linearize: bool


@dataclass(frozen=True)
class Combine:
    """A Fusion Combine: a boolean between the design's own bodies.

    The file resolves the target and leaves the tools opaque — a `native_set` of design-records that
    nothing else in the model resolves. So which bodies the tools are is not readable, and that is
    the whole difficulty of the family.

    What **is** readable is how many there are, and against the bodies of the kernel state the
    feature took as input that count can close. Measured on the corpus's four Combines (spec
    section 109):

    | | target | tools | bodies of the state | |
    | --- | --- | --- | --- | --- |
    | `Combine 5` Caja ord 25 | 1 | 2 | 3 | adds up |
    | `Combine 2` Caja ord 27 | 1 | 2 | 3 | adds up |
    | `Combine 3` Caja ord 46 | 1 | 2 | 5 | 2 left over |
    | `Combine 3` corpus-03 ord 59 | 1 | 1 | 8 | 6 left over |

    Where it adds up there is nothing to choose: the state holds 3 bodies, the file says one of them
    is the target and that there are two tools, and there is one way to take 2 of 2. Where it does
    not, which of the others are the tools is not in the file, and the two that do add up are no
    licence to guess at the two that do not — that is the false zero this converter exists not to
    produce.

    `state_bodies` is None when no `feature_input_topologies` entry names this feature as its input,
    so the arithmetic has nothing to close against.
    """

    op: str  # join | cut | intersect
    # How the file names the target, and the body ids where it resolves them. A `resolved_set` gives
    # `f3d:brep/…` ids, the same shape as a feature's outputs; a `historical` target names
    # history-state ids instead, which no part of this converter maps to a body.
    target_kind: str
    target_bodies: tuple[str, ...]
    # How many bodies the file says the target is, which it states even where it names none of
    # them: a `historical` target has a count and no id this converter maps. Kept apart from
    # `target_bodies` so a refusal can blame the kind and not read as "no target" (spec 104's
    # lesson: refusing by the wrong field sends the reader to the wrong place).
    target_count: int
    tool_count: int
    state_bodies: int | None = None
    # The tool bodies where the file resolves them all (CADIR 11 does; IR 10 gave an opaque set).
    tool_bodies: tuple[str, ...] = ()
    # Whether the tools stay after the combine (CADIR 11 `tools_after: kept`) or are consumed.
    keep_tools: bool = False
    # Tools the file lists and does not resolve to a body (a CADIR 11 pick left native).
    tools_unresolved: int = 0


@dataclass(frozen=True)
class Revolve:
    """A Fusion revolve: a profile turned about an axis.

    Measured over the corpus, cadmpeg 0.6.8 resolves 2 of its 5 revolves — both in
    `mango para lima` — and the two it resolves are the simplest shape the family has: the whole
    sketch as the profile, a full turn, a new body, and an axis along a world axis through the
    origin. The other three come back `{"definition": "unresolved", "family": "revolve"}`, so
    there is nothing in the file to read for them and this holds nothing for them either.
    """

    # What the file says of the construction itself: "resolved", or whatever else it holds. Every
    # other field of a construction that is not resolved is empty, and read without this the
    # refusal picked the first empty field it met and blamed that — a revolve with no recipe was
    # refused for "making a surface", which the file never said.
    construction: str
    profile_kind: str  # sketch | sketch_profiles | sketch_regions | ...
    sketch: str | None
    profiles: tuple[int, ...]
    op: str  # new_body | join | cut | intersect
    extent_kind: str  # one_sided | ...
    angle_rad: float | None  # the turn, as the file gives it; None when it says anything else
    # The axis as the file resolves it, in the design's millimetres. `solid.revolve` takes an axis
    # by name (`X`/`Y`/`Z` of the world, or a line of the sketch) and not as an origin and a
    # direction, so the mapper can only answer for an axis those names reach; it is kept whole here
    # so the refusal can say what the axis actually was.
    axis_origin: Vec3 | None
    axis_direction: Vec3 | None
    # Fusion revolves surfaces too. `False` means a surface revolve, which `solid.revolve` is not.
    solid: bool = True
    # A `sketch_regions` profile, read as an extrude's is (see `Extrude` for each field).
    regions: tuple[tuple[int, tuple[int, ...]], ...] = ()
    trimmed_regions: int = 0
    trimmed_boundaries: tuple[tuple[TrimmedSegment, ...], ...] = ()
    trimmed_holes: tuple[tuple[tuple[TrimmedSegment, ...], ...], ...] = ()
    region_count: int = 0
    # The one body this revolve leaves, as the file's state after it has it (CADIR 11): how many
    # faces of each analytic kind (plane, cone, torus, sphere) and the radius of each cylinder,
    # `None` when the state gives no single output body. Freeform faces are not counted: kernels
    # split them differently. What tells which regions an opaque profile turned.
    output_kinds: tuple[tuple[str, int], ...] | None = None
    output_cylinders: tuple[float, ...] = ()
    # What Fusion itself states of a profile the file leaves opaque (`definitions.overlay`).
    fusion_picks: tuple[FusionPick, ...] = ()


@dataclass(frozen=True)
class BaseFlange:
    """A Fusion sheet-metal base flange: a sketch given a thickness, and the sheet's first body.

    Measured on `corpus-12.f3z`, the corpus's only file with sheet metal: all 3 of its
    base flanges resolve, all 3 the same shape — the whole sketch as the profile, 2.5 mm thick,
    `side: "forward"`. The file says nothing of the bend radius or the K-factor here, and for a
    base flange nothing it builds depends on them: the body is a flat plate, measured at exactly
    length x width x thickness. They matter to the flanges that bend off it, and those are a
    different feature (section 103).

    Its 19 `EdgeFlange` siblings are not here because none of them is reachable: measured on cadmpeg
    0.6.11, 7 carry no definition at all and the 12 it types all stand behind an EdgeFlange of the
    first kind, a Mirror, an R-Pattern or a Move that this converter cannot rebuild either. (Under
    0.6.8 the same file read 14, as 5 and 9 — spec section 136.)
    """

    profile_kind: str  # sketch | ...
    sketch: str | None
    thickness: float | None  # millimetres, as the file states it
    # Which way the material goes from the sketch's plane. Measured: `forward` is along the plane's
    # normal, which is what `sheet.flange` builds with no `flip` — the file's own body centre for
    # each of the 3 sits at z = thickness/2 above a sketch at z = 0. No other value appears in the
    # corpus, so the mapper refuses anything else by name rather than guessing its opposite.
    side: str


@dataclass(frozen=True)
class EdgeOp:
    """A Fillet or Chamfer: what to apply, how big, and how many edges Fusion used."""

    kind: str  # fillet | chamfer
    value: float  # radius or chord (fillet) or distance (chamfer), millimetres
    # two_distances chamfer: the second value is an ANGLE in radians, never a distance
    angle_rad: float | None = None
    edge_count: int | None = None  # historical groups say how many edges; native ones do not
    # A point inside each edge the file names, where the file gives one for every edge of the group.
    # Since IR 10 `feature_input_topologies` carries an `edge_geometry` for a kernel history state —
    # interior point, tangent, start and end — and only for the edges that feature really used: in
    # `corpus-01`, `Fillet 1` names 8 edges and the state has 101, and the 8 are there.
    # `solid.fillet` takes exactly a point on each edge, so where this is filled there is nothing to
    # search for (spec section 107). Empty when the file resolves no edge, or only some of them.
    edge_points: tuple[Vec3, ...] = ()
    # The body each of those edges lies on in the input state (CADIR 11), where the file says for
    # every one: a set across several bodies is one command per body.
    edge_bodies: tuple[str, ...] = ()
    # A two-distance chamfer (CADIR 11 `distances`): the second distance, whether the faces swap,
    # and the parameter driving each distance where the file names one.
    distance2: float | None = None
    flip: bool = False
    value_param: str | None = None
    distance2_param: str | None = None
    # A fillet of several radii at once: each edge's own, and the parameter that drives it, in the
    # order of `edge_points`. Empty for one radius, which is `value`.
    edge_radii: tuple[tuple[float, str | None], ...] = ()
    # A fillet whose `value` is its chord, the width across the round, and not its radius.
    chord: bool = False


@dataclass(frozen=True)
class Shell:
    """A Shell: hollow the body out, removing the faces the file names.

    Measured on the corpus's two, both in `Caja parametrica v2` (spec sections 141 and 142). What the
    file gives is complete: `thickness` as a number, `outward` as a flag, and the removed face named
    through the kernel history — not as the opaque `design-construction-operand-group` that makes
    `OffsetFaces` and `delete_face` unreachable.

    `bounding_points` is what makes the face findable: `feature_input_topologies` carries an
    `edge_geometry` for the edges of that state, and the ones that name this face are its boundary.
    All 24 points of the corpus's two shells lie in one plane (z = 22.0), so the face is planar and
    the body has exactly one face in that plane — which is how the mapper picks it without the file
    naming a point on the face itself. Empty when the file does not give geometry for every bounding
    edge, because a partial boundary names a different plane.
    """

    thickness_mm: float
    outward: bool
    bounding_points: tuple[tuple[float, float, float], ...] = ()
    # The file names an empty set of removed faces: Fusion hollows the body into a closed wall.
    closed: bool = False
    # A point inside each removed face (CADIR 11), when every one of them is planar.
    face_points: tuple[tuple[float, float, float], ...] = ()


@dataclass(frozen=True)
class DraftSet:
    """Faces a Draft tilts by one angle: each face's surface and body in the input state, as an
    offset's (`FaceMotion.face_surfaces`), empty unless the state holds every face."""

    faces: tuple[str, ...]
    face_surfaces: tuple[dict, ...]
    face_bodies: tuple[str, ...]
    angle_form: str  # one: a single angle; any other form (two sides) is not read
    angle_rad: float | None
    angle_param: str | None = None


@dataclass(frozen=True)
class Draft:
    """A Draft by a neutral plane: its sets, the pull direction and the plane, as the file resolves them."""

    sets: tuple[DraftSet, ...]
    pull: Vec3 | None
    neutral: tuple[Vec3, Vec3] | None  # a point on the neutral plane and its normal
    neutral_datum: int | None = None  # the timeline item of the datum plane it is, when it is one


@dataclass(frozen=True)
class Thread:
    """A Thread on one cylindrical face: the face's surface and body in the input state, and the
    thread as the file states it (the standard's size and class as written, how far it runs)."""

    face_surfaces: tuple[dict, ...]
    face_bodies: tuple[str, ...]
    size: str | None
    thread_class: str | None
    hand: str | None
    extent: str  # full | blind | to_element | standard | native
    length_mm: float | None
    modeled: bool | None
    starts_at_pick: bool  # the file names the end it starts at, which is not read
    # The thread's form in numbers: what a size the engine's catalogue does not name is cut from.
    major_diameter_mm: float | None = None
    pitch_mm: float | None = None
    flank_angle_rad: float | None = None


@dataclass(frozen=True)
class Sweep:
    """A Sweep: a sketch profile moved along a path of sketch curves or of a body's edges."""

    profile_kind: str  # sketch_regions | ...
    sketch: str | None
    path_kind: str  # sketch_curves | edges | native
    path_entities: tuple[str, ...]  # sketch_curves: the entity ids, as the file picks them
    path_points: tuple[Vec3, ...]  # edges: a point on each edge
    path_bodies: tuple[str, ...]  # edges: the body each edge lies on in the input state
    along: float | None  # how far along the path it runs, as a fraction of it (1: the whole path)
    against: float | None  # and the other way from the profile
    orientation: str  # follow_path | ...
    other_controls: tuple[str, ...]  # twist, scale and the like, which are not read
    guides: int
    op: str
    targets: tuple[str, ...]
    solid: bool
    # A `sketch_regions` profile, read as an extrude's is (see `Extrude` for each field).
    regions: tuple[tuple[int, tuple[int, ...]], ...] = ()
    trimmed_regions: int = 0
    trimmed_boundaries: tuple[tuple[TrimmedSegment, ...], ...] = ()
    trimmed_holes: tuple[tuple[tuple[TrimmedSegment, ...], ...], ...] = ()
    region_count: int = 0
    # What Fusion itself states of a profile the file leaves opaque (`definitions.overlay`).
    fusion_picks: tuple[FusionPick, ...] = ()


@dataclass(frozen=True)
class Form:
    """A Form: the control cage of its T-spline, as the file holds it."""

    points: tuple[Vec3, ...]
    faces: tuple[tuple[int, ...], ...]  # the points around each face, in order
    unread: str  # what the cage holds beyond even spans, equal weights and four-sided faces, or ""


@dataclass(frozen=True)
class Patch:
    """A Surface Patch: a face over a closed loop, and what the file's own face is."""

    bounds: str  # loops (body edges or curves, segment by segment) | profile (sketch regions)
    # Points along each edge of the outer loop, none at an end of it; empty for one that is not read.
    edge_points: tuple[tuple[Vec3, ...], ...]
    edge_bodies: tuple[str | None, ...]  # the body each of them lies on in the input state
    inner_loops: int
    passing: bool  # goes through curves or points inside the loop
    surface: str | None  # the kind of the one face the file has for it (`plane`, ...)


@dataclass(frozen=True)
class Stitch:
    """A Surface Stitch: bodies sewn along the edges they share."""

    bodies: tuple[str, ...]  # in the file's order; empty where one is not resolved
    tolerance: float | None  # mm
    tolerance_param: str | None
    solid: bool | None  # whether the one body it leaves is a solid; None when it leaves another number


@dataclass(frozen=True)
class Mesh:
    """A triangle mesh in the root's coordinates, millimetres: what a Fusion mesh base feature holds."""

    vertices: tuple[Vec3, ...]
    triangles: tuple[tuple[int, int, int], ...]


@dataclass(frozen=True)
class FrozenPiece:
    """One lump of a body a Fusion base feature holds, as it stands right after that feature.

    A base feature is frozen in Fusion too: finished B-rep and no recipe. The B-rep is the file's own
    state after the feature, never the design's final bodies. `reader.freeze` writes `document` as
    STEP and reads what the file's B-rep measures, which the import is checked against.
    """

    of: str  # the base feature's body
    # The body the lump goes by from the first feature that takes it apart from the rest; `of` for one
    # that stays. A body of several lumps is one body in Fusion and as many in SolidCraft.
    body: str
    faces: int
    document: dict = field(default_factory=dict, repr=False, compare=False)  # its B-rep alone, CADIR 11
    step: Path | None = None
    unread_faces: int = 0  # faces whose surface cadmpeg could not read: the STEP lacks them
    area: float | None = None  # mm2
    volume: float | None = None  # mm3; None for an open body
    box: tuple[Vec3, Vec3] | None = None
    refused: str = ""  # why there is no STEP or no measure of it


@dataclass(frozen=True)
class Feature:
    ordinal: int
    name: str
    tag: str  # cadmpeg source_tag: Sketch, Extrude, SurfaceDeleteFace, ...
    # Which definition cadmpeg decoded for it: "sketch", "extrude", "fillet", "move_face", ... or
    # "native" when it typed nothing and handed the feature back opaque. Reported, never used to
    # choose a mapper (the tag does that), so it says which side an unmapped feature's gap is on.
    definition_kind: str
    suppressed: bool
    outputs: tuple[str, ...]
    sketch: str | None = None
    # The file gives the state after this feature, so `outputs` is a reading and empty means it
    # changed no body; without that state an empty `outputs` says nothing.
    outputs_known: bool = False
    # How many shells the file's state after this feature holds each of `outputs` in (a lump has one,
    # and one more per closed cavity), in the same order; empty where the file gives no such state.
    output_shells: tuple[int | None, ...] = ()
    # Whether each of `outputs` has other faces in that state than in the one before the feature: a cut
    # that takes nothing leaves the very same ones. Empty where the file gives no such state.
    outputs_changed: tuple[bool, ...] = ()
    # True when `sketch` was not read from the file but worked out by `cadir`, because cadmpeg left
    # this feature untyped and so named no sketch for it. The mapper reports `inferred` for it.
    sketch_derived: bool = False
    frame: Frame | None = None  # datum plane: the plane the file already resolved
    # datum axis: a point on it and its direction, as the file resolves them (spec section 152)
    datum_axis: tuple[Vec3, Vec3] | None = None
    # The component the file says this feature belongs to (`product_definition`), when it says.
    component: str | None = None
    extrude: Extrude | None = None
    edge_op: EdgeOp | None = None
    revolve: Revolve | None = None
    base_flange: BaseFlange | None = None
    combine: Combine | None = None
    loft: Loft | None = None
    pattern: Pattern | None = None
    body_op: BodyOp | None = None
    face_motion: FaceMotion | None = None
    # The shape of a Fusion primitive, as cadmpeg types it: `{"kind": "cylinder", "radius": …,
    # "height": …, "angle": …}`. The size and nothing else — the definition says nowhere where the
    # solid stands, which is why `map_primitive` measures that off the original (spec section 85).
    shell: Shell | None = None
    draft: Draft | None = None
    thread: Thread | None = None
    sweep: Sweep | None = None
    form: Form | None = None
    patch: Patch | None = None
    stitch: Stitch | None = None
    primitive: dict | None = None
    meshes: tuple[Mesh, ...] = ()  # a mesh base feature: the meshes it holds
    # a base feature Fusion records with no body at all: how many sketches it holds instead
    sketches_held: int | None = None
    frozen: tuple[FrozenPiece, ...] = ()  # a base feature: the B-rep it holds, lump by lump
    parameters: tuple[str, ...] = ()
    # The parts of this feature the file leaves unread and Fusion's own definition filled.
    from_fusion: tuple[str, ...] = ()
    # The object id of the timeline item that places this feature, read off the end of its cadmpeg
    # id (`…:Extrude3:1234`). It is what pairs the feature with the record ezf3d reads its parameters
    # from: that record is the object right before the item. None for a feature of a merged `.f3z`
    # member, whose id is an `f3d:xref/…` and whose item lives in another member's stream.
    item: int | None = None


@dataclass(frozen=True)
class Body:
    id: str
    visible: bool
    # The name the designer gave the body in Fusion, where the file carries one. Measured over the
    # corpus's 90 bodies, two do — both in `corpus-03`, and both say something the designer meant:
    # `corpus-03 (dont print)` and `corpus-03 (dont print)`. They used to be dropped here
    # and the converted file showed the import's own `cadmpeg_model` instead (spec section 84).
    name: str | None = None


@dataclass(frozen=True)
class Paint:
    """A colour Fusion binds to a body, or to one face of it (spec 0.4, item 3).

    `rgba` is the appearance's `base_color`, each channel 0..1. A face's own colour carries the face
    id: `appearance.assign` picks a face by a point, and the file gives none for a face, so a face
    colour is read and reported but not applied (see `paint.paint_native`).
    """

    body: str  # the Fusion body id
    rgba: tuple[float, float, float, float]
    face: str | None = None  # the Fusion face id, for a face's own colour


@dataclass(frozen=True)
class Component:
    """A Fusion component: the design's own parts, each owning bodies and sketches.

    The root of the design is a component too, and the file leaves its `name` empty. Measured on
    the three corpus files that have components, every body and every sketch belongs to exactly
    one of them, so the lists partition the design.
    """

    id: str
    name: str | None  # Fusion's component name; None for the root holder, which the file leaves unnamed
    bodies: tuple[str, ...]
    sketches: tuple[str, ...]


IDENTITY: tuple[tuple[float, ...], ...] = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))

# How far a resolved placement may sit from the identity and still be the identity: a nanometre, far
# under any tolerance a kernel or a machine works to and far over the float dust a resolved
# transform carries (`Occurrence.identity` holds the measurement).
PLACEMENT_DUST = 1e-9


@dataclass(frozen=True)
class Occurrence:
    """Where a component sits: its placement in the parent, as the file resolved it."""

    id: str
    component: str | None  # local prototype: the component id. None when the prototype is a document
    document: str | None  # external prototype (.f3z): the member path cadmpeg resolved
    parent: str | None  # parent occurrence id; None is the root of the design
    ordinal: int
    transform: tuple[tuple[float, ...], ...]  # 3x4 rows, millimetres
    scale: Vec3

    @property
    def identity(self) -> bool:
        """Placed where its component was built, at its own size: nothing to move.

        It is the only placement the converter can prove; anything else is reported and left alone
        rather than approximated.

        Compared **within a tolerance**, because an exact comparison counted float dust as a
        placement. Measured on `mango para lima` under cadmpeg 0.6.8: `Collet`'s resolved transform
        is the identity to 2.6e-16 mm of translation and about 1e-32 in the rotation terms, and an
        exact `==` read that as a component moved — by 0.26 femtometres. A nanometre is far under
        any tolerance a kernel or a machine works to and far over the dust, so it separates the two
        without admitting a placement that matters. `Caja parametrica v2`'s `Top` (180° about z and
        65.6 mm), `corpus-07`'s pipe fitting (-90 mm) and `corpus-08`'s `corpus-08` (a quarter
        turn and three offsets) stay what they are (spec section 95).
        """
        flat = [(a, b) for row, wanted in zip(self.transform, IDENTITY) for a, b in zip(row, wanted)]
        return all(abs(a - b) <= PLACEMENT_DUST for a, b in flat) and all(
            abs(s - 1.0) <= PLACEMENT_DUST for s in self.scale
        )


@dataclass
class Design:
    source: str
    parameters: list[Parameter]
    sketches: dict[str, Sketch]
    features: list[Feature]
    bodies: list[Body]
    warnings: list[str] = field(default_factory=list)
    components: dict[str, Component] = field(default_factory=dict)
    occurrences: list[Occurrence] = field(default_factory=list)
    # The features no parameter record could be paired with, by name: they carry no parameters.
    unpaired: list[str] = field(default_factory=list)
    # The colours the file binds to bodies and faces.
    paints: list[Paint] = field(default_factory=list)
    # Fusion's own measure of each body of the finished design, where its sidecar gives them.
    measured_by_fusion: list[dict] = field(default_factory=list)
