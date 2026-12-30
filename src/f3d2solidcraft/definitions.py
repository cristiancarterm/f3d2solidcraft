"""Definitions Fusion itself states, laid over what the file leaves opaque.

`scripts/fusion_definitions.py` asks the running Fusion app for a design's extrudes, revolves, lofts,
sweeps, patterns and sketch texts and writes them as a sidecar JSON. `overlay` gives a `Design` those parts of
them cadmpeg left opaque or unread, and nothing else: what the file resolves always stands, and it is
what the sidecar is checked against first (the sketch, the operation, the sizes both state). Each part
taken is recorded on its feature (`Feature.from_fusion`), so the report says where it came from.
"""

from __future__ import annotations

import dataclasses
import itertools
import json
import math
import re
import unicodedata
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path

from f3d2solidcraft.geometry import _cross, ellipse_at, ellipse_range
from f3d2solidcraft.model import (
    Design,
    Extrude,
    Feature,
    Frame,
    FusionPick,
    Lift,
    LoftSection,
    ProjectionSource,
    Revolve,
    Sketch,
    SketchConstraint,
    SketchDimension,
    SketchEntity,
    StandsOn,
    Stop,
    Turn,
)

FORMAT = "f3d2solidcraft.fusion-definitions"
VERSION = 1
SUFFIX = ".definitions.json"

# How far apart two readings of one length may be, in mm: both state it to full precision.
AGREEMENT = 1e-4
# How far from 1 the product of two unit normals may be and their planes be parallel.
PARALLEL = 1e-9
# The profile kinds the reader gives a pick it could not resolve to regions.
OPAQUE_PROFILES = frozenset({"native", "sketch", "sketch_selection", "unknown"})
# Fusion's feature types by the definition kind they fill.
_KINDS = {
    "Sketch": "sketch",
    "ExtrudeFeature": "extrude",
    "RevolveFeature": "revolve",
    "LoftFeature": "loft",
    "SweepFeature": "sweep",
    "CircularPatternFeature": "pattern",
    "RectangularPatternFeature": "pattern",
    "PathPatternFeature": "pattern",
    "MirrorFeature": "pattern",
    "ConstructionPlane": "datum_plane",
    "FilletFeature": "fillet",
    "ChamferFeature": "chamfer",
    "ShellFeature": "shell",
    "CombineFeature": "combine",
    "SplitBodyFeature": "split_body",
    "DraftFeature": "draft",
}
_SURFACES = {"plane": "plane", "cylinder": "cylinder", "sphere": "sphere"}


class Mismatch(ValueError):
    """The sidecar and the file do not state the same feature, so nothing is taken from it."""


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def find(path: Path, f3d: Path) -> Path | None:
    """The sidecar of this design: the file named, or `<design>.definitions.json` in the folder."""
    if path.is_dir():
        wanted = _nfc(f3d.stem + SUFFIX)
        return next((p for p in sorted(path.iterdir()) if _nfc(p.name) == wanted), None)
    if not path.is_file():
        raise FileNotFoundError(f"no definitions file or folder at {path}")
    return path


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"{path} is not a definitions file written by scripts/fusion_definitions.py")
    if data.get("version") != VERSION:
        raise ValueError(f"{path} is version {data.get('version')}; this converter reads {VERSION}")
    return data


def _key(name: object) -> str:
    """A feature's name as both readers can give it: a default label keeps only its number, since
    Fusion translates the word (`Sketch10` in the file is `Esquisse10` in a French Fusion)."""
    text = _nfc(str(name or ""))
    default = re.fullmatch(r"[^\W\d_][^\d_]*?\s?(\d+)", text)
    return f"#{default[1]}" if default else text


def _slack(strokes: list) -> float:
    """The area between a curve and the strokes it is drawn with, whichever side it bulges to.

    A stroke `c` long of a curve that turns by `t` along it leaves `c * c * t / 12` beside it, for a small
    turn; the turn is read at the stroke's ends, from the strokes before and after.
    """
    chords = [(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(strokes)]
    turns = [
        abs(math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1])) for a, b in pairwise(chords)
    ]
    if not turns:
        return 0.0
    sides = zip([turns[0], *turns], [*turns, turns[-1]])
    return sum(math.hypot(*c) ** 2 * max(t) / 12 for c, t in zip(chords, sides))


def _numbered(name: str) -> Iterator[str]:
    yield name
    yield from (f"{name} ({n})" for n in itertools.count(2))


def _likeness(feature: Feature, item: dict) -> float | None:
    """How much a feature of the file and an item of Fusion's timeline look the same, None for not."""
    kind, named = _KINDS.get(item.get("type")), feature.definition_kind
    if kind != named and named in _KINDS.values():
        return None
    if kind is not None and named not in (kind, "native"):
        return None
    named_alike = _key(feature.name) == _key(item.get("name"))
    named_same = _nfc(feature.name) == _nfc(str(item.get("name")))
    return 1.0 + 2.0 * (kind == named) + 2.0 * named_alike + 1.0 * named_same


def _pairs(features: list[Feature], timeline: list[dict]) -> dict[int, int]:
    """The file's feature (its place in `features`) for each timeline index Fusion gives.

    The two lists are the same timeline in the same order, but for items only one of them counts. So
    they are aligned in order, by the pairs that look most alike: a type both give, and the name,
    which alone would not do, as the file keeps the name a feature was made with and Fusion shows the
    one the user gave it.
    """
    # best[i][j]: the likeness of the best alignment of the features from i with the items from j.
    best = [[0.0] * (len(timeline) + 1) for _ in range(len(features) + 1)]
    for i in range(len(features) - 1, -1, -1):
        for j in range(len(timeline) - 1, -1, -1):
            like = _likeness(features[i], timeline[j])
            paired = -1.0 if like is None else like + best[i + 1][j + 1]
            best[i][j] = max(paired, best[i + 1][j], best[i][j + 1])
    found, i, j = {}, 0, 0
    while i < len(features) and j < len(timeline):
        like = _likeness(features[i], timeline[j])
        if like is not None and best[i][j] == like + best[i + 1][j + 1]:
            found[timeline[j]["index"]] = i
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return found


def _same_plane(sketch: Sketch, record: dict) -> bool:
    """Whether Fusion's sketch has the file's origin and axes, so its coordinates are the file's."""
    frame = sketch.frame
    if frame is None or not all(record.get(k) for k in ("origin", "x", "y")):
        return False
    y = _cross(frame.normal, frame.u_axis)
    return (
        math.dist(frame.origin, record["origin"]) <= AGREEMENT
        and math.dist(frame.u_axis, record["x"]) <= AGREEMENT
        and math.dist(y, record["y"]) <= AGREEMENT
    )


class _Overlay:
    def __init__(self, design: Design, data: dict) -> None:
        self.design = design
        self.data = data
        self.sketches = dict(design.sketches)
        self.features = list(design.features)
        self.warnings: list[str] = []
        self.at = _pairs(self.features, data.get("timeline") or [])
        self.sketch_of: dict[int, str] = {}  # Fusion's timeline index -> the file's sketch id
        self.texts: dict[tuple[int, int], str] = {}  # (sketch index, text index) -> the file's entity id
        self.planes = {p["index"]: p for p in data.get("planes") or []}
        self.on: dict[str, dict] = {}  # the file's sketch id -> what Fusion says it stands on

    def name(self) -> None:
        """Give each feature the name the user sees in Fusion.

        The file can keep the one it was made with, or none, and cadmpeg then numbers it. A default name
        in another language is the same name. Two items can share a name in Fusion and not in SolidCraft:
        the later one gets a number.
        """
        taken = {f.name for f in self.features}
        for item in self.data.get("timeline") or []:
            place = self.at.get(item["index"])
            if place is None or not item.get("name") or item.get("type") not in _KINDS:
                continue
            if _key(item["name"]) != _key(self.features[place].name):
                name = next(n for n in _numbered(item["name"]) if n not in taken)
                taken.add(name)
                self.features[place] = dataclasses.replace(self.features[place], name=name)

    # --- sketches and their texts

    def sketch(self, record: dict) -> None:
        place = self.at.get(record["index"])
        sid = self.features[place].sketch if place is not None else None
        if sid not in self.sketches:
            return
        if not _same_plane(self.sketches[sid], record):
            self.warnings.append(
                f"definitions: sketch {record.get('name')} does not lie on the file's plane, so nothing "
                "that uses it is taken from Fusion"
            )
            return
        self.sketch_of[record["index"]] = sid
        self.on[sid] = record.get("on")
        sketch = self.sketches[sid]
        ours = [e for e in sketch.entities if e.kind == "text"]
        placed = {}
        for number, text in enumerate(record.get("texts") or []):
            same = [
                e
                for e in ours
                if e.id not in placed
                and _nfc(str(e.geometry.get("text"))) == _nfc(str(text.get("text")))
                and text.get("box")
            ]
            if not same:
                continue
            entity = same[0]
            self.texts[record["index"], number] = entity.id
            placed[entity.id] = dataclasses.replace(entity, geometry=_text(entity.geometry, text))
        if placed:
            entities = tuple(placed.get(e.id, e) for e in sketch.entities)
            self.sketches[sid] = dataclasses.replace(sketch, entities=entities)
            said = f"the place of {len(placed)} text(s)"
            self.features[place] = dataclasses.replace(self.features[place], from_fusion=(said,))

    # --- constraints and dimensions

    def constrain(self, record: dict) -> None:
        """Add to a sketch the constraints Fusion has and the file has not, and which dimensions it drives.

        cadmpeg types some of them only: the corners a fillet leaves on the lines it rounds are points on
        curves it does not give. An entity is the file's by its shape, one for one; a constraint on any
        other is left out and counted.
        """
        sid = self.sketch_of.get(record["index"])
        if sid is None:
            return
        sketch = self.sketches[sid]
        held = {_same_constraint(c.kind, c.definition) for c in sketch.constraints}
        added, missed = [], 0
        for theirs in record.get("constraints") or []:
            if theirs.get("type") not in _CONSTRAINTS:
                continue
            read = _constraint(sketch, theirs)
            if read is None:
                missed += 1
                continue
            key = _same_constraint(read["kind"], read)
            if key not in held:
                held.add(key)
                added.append(SketchConstraint(read["kind"], read))
        driven = {
            d["parameter"]
            for d in record.get("dimensions") or []
            if d.get("driving") is False and d.get("parameter")
        }
        dimensions = [
            dataclasses.replace(d, driven=True) if d.parameter in driven and not d.foreign else d
            for d in sketch.typed_dimensions
        ]
        typed = {d.parameter for d in dimensions if not d.foreign}
        for theirs in record.get("dimensions") or []:
            name = theirs.get("parameter")
            if name and name not in typed and (read := _dimension(sketch, theirs)) is not None:
                dimensions.append(SketchDimension(read["kind"], name, read, driven=name in driven))
        dimensions = tuple(dimensions)
        for shape in record.get("fixed") or []:
            entity = _found(sketch, shape)
            read = {"kind": "fixed", "entity": entity}
            if entity is not None and _same_constraint("fixed", read) not in held:
                held.add(_same_constraint("fixed", read))
                added.append(SketchConstraint("fixed", read))
        if missed:
            self.warnings.append(
                f"definitions: {missed} constraint(s) of sketch {record.get('name')} are on entities the file "
                "does not have one for one, and are left out"
            )
        if added or dimensions != sketch.typed_dimensions:
            self.sketches[sid] = dataclasses.replace(
                sketch, constraints=(*sketch.constraints, *added), typed_dimensions=dimensions
            )

    def project(self, record: dict) -> None:
        """Tell each projected entity of a sketch what it comes from."""
        sid = self.sketch_of.get(record["index"])
        if sid is None:
            return
        sketch, told = self.sketches[sid], {}
        # A curve can be drawn right over a projected one: only the projected ones are looked at.
        projected = dataclasses.replace(sketch, entities=tuple(e for e in sketch.entities if e.derived))
        for theirs in record.get("projected") or []:
            entity, source = _found(projected, theirs), self._source(theirs.get("source") or {})
            if entity not in (None, _ORIGIN) and source is not None:
                told[entity] = source
        if told:
            entities = tuple(
                dataclasses.replace(e, source=told[e.id]) if e.id in told else e for e in sketch.entities
            )
            self.sketches[sid] = dataclasses.replace(sketch, entities=entities)

    def _source(self, theirs: dict) -> ProjectionSource | None:
        kind, point = theirs.get("type"), theirs.get("point")
        if str(kind).startswith("Sketch"):
            sid = self.sketch_of.get((theirs.get("sketch") or {}).get("index"))
            entity = _found(self.sketches[sid], theirs.get("shape")) if sid is not None else None
            return (
                ProjectionSource("curve", sketch=sid, entity=entity)
                if entity not in (None, _ORIGIN)
                else None
            )
        if theirs.get("in_root") or not point:
            return None
        if kind == "BRepFace":
            surface = theirs.get("surface") or {}
            if surface.get("kind") != "plane":
                return None
            return ProjectionSource("face", tuple(point), tuple(surface["normal"]))
        named = {"BRepEdge": "edge", "BRepVertex": "vertex"}.get(kind)
        return ProjectionSource(named, tuple(point)) if named else None

    # --- what the sketches stand on

    def stand(self, record: dict) -> None:
        """Record what moves a sketch's plane: the offsets and the extrudes it stands on, then the body."""
        sid = self.sketch_of.get(record["index"])
        if sid is None or self.sketches[sid].frame is None:
            return
        frame = self.sketches[sid].frame
        lifts, on = self._lifts(frame.origin, frame.normal, record.get("on"), len(self.data["timeline"]))
        if lifts or on is not None:
            self.sketches[sid] = dataclasses.replace(self.sketches[sid], lifted_by=tuple(lifts), stands_on=on)

    def _lifts(self, point, normal, on: dict | None, steps: int) -> tuple[list[Lift], StandsOn | None]:
        """The parameters that carry a plane down what it stands on, and the body they end on.

        Each step is checked: the plane must lie from the next one by the very length the parameter
        has, one way or the other. The cap of an extrude is where its sketch and its distance put it;
        any other face, or the edge a plane at an angle turns about, is a place on a body to measure.
        """
        if not on or steps <= 0:
            return [], None
        if on.get("type") == "Profile":
            # A region of another sketch: that sketch's plane.
            sid = self.sketch_of.get((on.get("sketch") or {}).get("index"))
            if sid is None or self.sketches[sid].frame is None:
                return [], None
            under = (self.sketches[sid].frame.origin, self.sketches[sid].frame.normal)
            return self._down(point, normal, under, [], self.on.get(sid), steps)
        if on.get("type") == "ConstructionPlane":
            plane = self.planes.get(on.get("index")) or {}
            edge = plane.get("linear") or {}
            if edge.get("type") == "BRepEdge" and edge.get("origin") and not edge.get("in_root"):
                ground = StandsOn(tuple(edge["origin"]), tuple(normal), whole=False, turn=_turn(plane))
                return [], ground
            if not plane.get("base"):
                return [], None
            amount = plane.get("offset") or {}
            step = [(amount.get("parameter"), amount.get("value"), 1.0)]
            if abs(amount.get("value") or 0.0) <= AGREEMENT:
                # None today, but a parameter all the same: the plane's own normal says which way.
                step = []
            under = _place(plane["base"])
            lifts, ground = self._down(point, normal, under, step, plane["base"], steps)
            way = (plane.get("surface") or {}).get("normal")
            if not step and way and amount.get("parameter") and (lifts or ground is not None):
                name = amount["parameter"]
                lifts = [Lift(name if _dot(way, normal) > 0 else f"-{name}", 0.0), *lifts]
            return lifts, ground
        if on.get("type") != "BRepFace":
            return [], None
        cap = self._cap(on)
        if cap is not None:
            extrude, frame = cap
            share = 0.5 if extrude.whole_length else 1.0
            step = [
                (extrude.distance_param, extrude.length_mm, share),
                (extrude.second_distance_param, extrude.second_length_mm, share),
            ]
            under = (frame.origin, frame.normal)
            found = self._down(point, normal, under, step, self.on.get(extrude.sketch), steps)
            if found != ([], None):
                return found
        face = _place(on)
        if face is None or abs(abs(_dot(face[1], normal)) - 1.0) > PARALLEL:
            return [], None
        return [], StandsOn(face[0], tuple(normal), body=self._made(on))

    def _made(self, face: dict) -> str | None:
        """The one body of the feature that made a face, or None."""
        place = self.at.get((face.get("made_by") or {}).get("index"))
        outputs = self.features[place].outputs if place is not None else ()
        return outputs[0] if len(outputs) == 1 else None

    def _cap(self, face: dict) -> tuple[Extrude, Frame] | None:
        """The extrude whose cap a face is and its sketch's frame, where both are read."""
        place = self.at.get((face.get("made_by") or {}).get("index"))
        extrude = self.features[place].extrude if place is not None else None
        sketch = self.sketches.get(extrude.sketch) if extrude is not None else None
        if sketch is None or sketch.frame is None or extrude.origin_kind != "profile_plane":
            return None
        return extrude, sketch.frame

    def _down(self, point, normal, under, step, base: dict | None, steps: int):
        """One step down, by the parameter whose length it is, and what is below it."""
        if under is None or abs(abs(_dot(under[1], normal)) - 1.0) > PARALLEL:
            return [], None
        height = _dot([a - b for a, b in zip(point, under[0])], normal)
        below, on = self._lifts(under[0], normal, base, steps - 1)
        if abs(height) <= AGREEMENT:
            return below, on
        for name, value, share in step:
            if name and value is not None and abs(abs(value) - abs(height)) <= AGREEMENT:
                return [Lift(name, height, share), *below], on
        return [], None

    # --- profiles

    def picks(self, profiles: list[dict]) -> tuple[FusionPick, ...]:
        if not profiles:
            raise Mismatch("Fusion gives it no profile")
        return tuple(self._pick(p) for p in profiles)

    def _pick(self, profile: dict) -> FusionPick:
        kind = profile.get("kind")
        if kind == "face":
            surface = profile.get("surface") or {}
            if surface.get("kind") != "plane" or not profile.get("point"):
                raise Mismatch("one of its profiles is a face that is not planar")
            return FusionPick(
                "face", point=tuple(profile["point"]), normal=tuple(surface.get("normal") or (0.0, 0.0, 1.0))
            )
        index = (profile.get("sketch") or {}).get("index")
        sid = self.sketch_of.get(index)
        if sid is None:
            raise Mismatch(f"one of its profiles is in {profile.get('sketch')}, which the file has not")
        if kind == "text":
            entity = self.texts.get((index, profile.get("text")))
            if entity is None:
                raise Mismatch("one of its profiles is a sketch text the file has not")
            return FusionPick("text", sketch=sid, entity=entity)
        if kind != "region":
            raise Mismatch(f"one of its profiles is a {kind}")
        loops = sorted(profile.get("loops") or [], key=lambda loop: loop.get("outer") is not True)
        rings = tuple(_chain([c.get("points") for c in loop.get("curves") or []]) for loop in loops)
        if not rings or not profile.get("area"):
            raise Mismatch("one of its profiles has no boundary")
        slack = sum(_slack(c.get("points") or []) for loop in loops for c in loop.get("curves") or [])
        return FusionPick("region", sketch=sid, area=float(profile["area"]), rings=rings, slack=slack)

    # --- features

    def feature(self, record: dict) -> None:
        place = self.at.get(record["index"])
        if place is None:
            return
        fill = {
            "extrude": self._extrude,
            "revolve": self._revolve,
            "loft": self._loft,
            "sweep": self._sweep,
        }.get(record.get("kind"))
        feature = self.features[place]
        if fill is None or feature.suppressed:
            return
        try:
            filled, parts = fill(feature, record)
        except Mismatch as exc:
            self.warnings.append(f"definitions: {feature.name} is left as the file has it: {exc}")
            return
        if parts or filled != feature:
            self.features[place] = dataclasses.replace(filled, from_fusion=tuple(parts))

    def _frame(self, picks: tuple[FusionPick, ...]) -> tuple[str, Frame]:
        sid = next((p.sketch for p in picks if p.sketch is not None), None)
        if sid is None:
            raise Mismatch("none of its profiles is in a sketch")
        return sid, self.sketches[sid].frame

    def _extrude(self, feature: Feature, record: dict) -> tuple[Feature, list[str]]:
        ours = feature.extrude
        if ours is None and feature.definition_kind != "native":
            raise Mismatch(f"the file has it as {feature.definition_kind}")
        if ours is not None and ours.op != record.get("operation") and ours.op != "unknown":
            raise Mismatch(f"the file has it as a {ours.op}, Fusion as a {record.get('operation')}")
        parts = []
        if ours is None:
            if record.get("solid") is False:
                raise Mismatch("it makes a surface")
            ours = Extrude(
                "native",
                None,
                (),
                str(record.get("operation")),
                False,
                "unknown",
                None,
                origin_kind="unknown",
            )
            parts.append("the operation")
        elif ours.sheet:
            return feature, []
        if ours.profile_kind in OPAQUE_PROFILES:
            picks = self.picks(record.get("profiles") or [])
            # Faces alone have no sketch: they say themselves which way is out.
            sid, frame = (None, None) if _one_way(picks) else self._frame(picks)
            if ours.sketch is not None and ours.sketch not in {p.sketch for p in picks}:
                raise Mismatch("the file takes its profile from another sketch")
            ours = dataclasses.replace(ours, profile_kind="fusion", sketch=sid, fusion_picks=picks)
            parts.append(f"the {len(picks)} profile(s)")
        else:
            frame = self.sketches[ours.sketch].frame if ours.sketch in self.sketches else None
        sides = [s for s in record.get("sides") or [] if s]
        tapers = [t for t in record.get("tapers") or [] if t and abs(t.get("value") or 0.0) > AGREEMENT]
        if tapers:
            raise Mismatch("it tapers, which this converter does not build")
        ours, filled = _extent(ours, record.get("start") or {}, sides, frame)
        ours = dataclasses.replace(ours, stops=_stops(ours, sides, frame))
        parts += filled
        return dataclasses.replace(feature, extrude=ours, definition_kind="extrude"), parts

    def _revolve(self, feature: Feature, record: dict) -> tuple[Feature, list[str]]:
        ours = feature.revolve
        if ours is None and feature.definition_kind != "native":
            raise Mismatch(f"the file has it as {feature.definition_kind}")
        if ours is not None and ours.op not in (record.get("operation"), "unknown"):
            raise Mismatch(f"the file has it as a {ours.op}, Fusion as a {record.get('operation')}")
        whole = ours is None or ours.construction != "resolved"
        if not whole and ours.profile_kind not in OPAQUE_PROFILES:
            return feature, []
        picks = self.picks(record.get("profiles") or [])
        sid, _ = self._frame(picks)
        if not whole:
            if ours.sketch is not None and ours.sketch not in {p.sketch for p in picks}:
                raise Mismatch("the file takes its profile from another sketch")
            said = [f"the {len(picks)} profile(s)"]
            ours = dataclasses.replace(ours, profile_kind="fusion", sketch=sid, fusion_picks=picks)
            return dataclasses.replace(feature, revolve=ours), said
        extent, axis = record.get("extent") or {}, self._axis(record.get("axis") or {})
        angle = (extent.get("angle") or {}).get("value")
        if extent.get("kind") != "angle" or angle is None:
            raise Mismatch(f"it turns to {extent.get('kind')}")
        if extent.get("symmetric") and abs(abs(angle) - 360.0) > AGREEMENT:
            raise Mismatch("it turns on both sides of its sketch, which this converter does not build")
        built = Revolve(
            construction="resolved",
            profile_kind="fusion",
            sketch=sid,
            profiles=(),
            op=str(record.get("operation")),
            extent_kind="one_sided",
            angle_rad=math.radians(angle),
            axis_origin=axis[0],
            axis_direction=axis[1],
            solid=record.get("solid") is not False,
            fusion_picks=picks,
        )
        said = ["the operation", f"the {len(picks)} profile(s)", "the axis", "the angle"]
        return dataclasses.replace(feature, revolve=built, definition_kind="revolve"), said

    def _axis(self, axis: dict) -> tuple[tuple, tuple]:
        """The axis as a point and a direction, in the coordinates of the component of its sketch."""
        if axis.get("line"):
            sid = self.sketch_of.get((axis.get("sketch") or {}).get("index"))
            if sid is None:
                raise Mismatch("its axis is a line of a sketch the file has not")
            start, end = (_lift(self.sketches[sid].frame, p) for p in axis["line"])
            return start, tuple(b - a for a, b in zip(start, end))
        if axis.get("in_root") or not axis.get("origin") or not axis.get("direction"):
            raise Mismatch(f"its axis is a {axis.get('type')} Fusion gives no line for")
        return tuple(axis["origin"]), tuple(axis["direction"])

    def _sweep(self, feature: Feature, record: dict) -> tuple[Feature, list[str]]:
        ours = feature.sweep
        if ours is None or ours.profile_kind not in OPAQUE_PROFILES:
            return feature, []
        if ours.op != record.get("operation"):
            raise Mismatch(f"the file has it as a {ours.op}, Fusion as a {record.get('operation')}")
        picks = self.picks(record.get("profiles") or [])
        sid, _ = self._frame(picks)
        if ours.sketch not in (None, sid):
            raise Mismatch("the file takes its profile from another sketch")
        ours = dataclasses.replace(ours, profile_kind="fusion", sketch=sid, fusion_picks=picks)
        return dataclasses.replace(feature, sweep=ours), [f"the {len(picks)} profile(s)"]

    def _loft(self, feature: Feature, record: dict) -> tuple[Feature, list[str]]:
        ours, theirs = feature.loft, record.get("sections") or []
        if ours is None:
            return feature, []
        opaque = [i for i, s in enumerate(ours.sections) if not s.region_picks]
        if not opaque:
            return feature, []
        if len(theirs) != len(ours.sections) or ours.op != record.get("operation"):
            raise Mismatch("Fusion gives it other sections or another operation")
        sections, taken = list(ours.sections), 0
        for i in opaque:
            if any(p.get("kind") != "region" for p in theirs[i]):
                continue
            picks = self.picks(theirs[i])
            sid, _ = self._frame(picks)
            if sections[i].value not in ("", sid):
                raise Mismatch(f"the file takes its section {i + 1} from another sketch")
            sections[i] = LoftSection("sketch", sid, fusion_picks=picks)
            taken += 1
        if not taken:
            return feature, []
        loft = dataclasses.replace(ours, sections=tuple(sections))
        return dataclasses.replace(feature, loft=loft), [f"the profiles of {taken} section(s)"]


# Fusion's constraints by the members each is on. An offset and a pattern are kept to the file's own.
_CONSTRAINTS = {
    "CoincidentConstraint": ("coincident", "point", "entity"),
    "MidPointConstraint": ("midpoint", "point", "midPointCurve"),
    "SymmetryConstraint": ("symmetric", "entityOne", "entityTwo"),
    "TangentConstraint": ("tangent", "curveOne", "curveTwo"),
    "PerpendicularConstraint": ("perpendicular", "lineOne", "lineTwo"),
    "ParallelConstraint": ("parallel", "lineOne", "lineTwo"),
    "CollinearConstraint": ("collinear", "lineOne", "lineTwo"),
    "ConcentricConstraint": ("concentric", "entityOne", "entityTwo"),
    "EqualConstraint": ("equal", "curveOne", "curveTwo"),
    "HorizontalConstraint": ("horizontal", "line", None),
    "VerticalConstraint": ("vertical", "line", None),
}
# Fusion's dimensions between two entities, by the members that hold them.
_DIMENSIONS = {
    "SketchLinearDimension": ("entityOne", "entityTwo"),
    "SketchOffsetDimension": ("line", "entityTwo"),
    "SketchAngularDimension": ("lineOne", "lineTwo"),
}
# Its dimensions of an ellipse, which measure the whole axis though they are called radii.
_ELLIPSE_AXES = {
    "SketchEllipseMajorRadiusDimension": "major_axis",
    "SketchEllipseMinorRadiusDimension": "minor_axis",
}
_ORIGIN = "origin"


def _constraint(sketch: Sketch, theirs: dict) -> dict | None:
    """One of Fusion's constraints as the record the reader gives for the file's own, or None."""
    kind, one, two = _CONSTRAINTS[theirs["type"]]
    first = _found(sketch, theirs.get(one))
    second = _found(sketch, theirs.get(two)) if two is not None else None
    if first is None or (two is not None and (second is None or first == second)):
        return None
    if kind in ("horizontal", "vertical"):
        return {"kind": kind, "entity": first} if first != _ORIGIN else None
    if kind == "coincident":
        if _ORIGIN in (first, second):
            return {"kind": "coincident_loci", "loci": [_locus(first), _locus(second)]}
        return {"kind": kind, "entities": [first, second]}
    if kind == "symmetric":
        axis = _found(sketch, theirs.get("symmetryLine"))
        if axis in (None, _ORIGIN):
            return None
        return {"kind": kind, "first": _locus(first), "second": _locus(second), "axis": axis}
    if _ORIGIN in (first, second):
        return None
    if kind == "midpoint":
        return {"kind": kind, "point": first, "entity": second}
    return {"kind": kind, "first": first, "second": second}


def _dimension(sketch: Sketch, theirs: dict) -> dict | None:
    """One of Fusion's dimensions as the record the reader gives for the file's own, or None."""
    kind = theirs.get("type")
    if kind in ("SketchDiameterDimension", "SketchRadialDimension"):
        entity = _found(sketch, theirs.get("entity"))
        size = "diameter" if kind == "SketchDiameterDimension" else "radius"
        return {"kind": size, "entity": entity} if entity not in (None, _ORIGIN) else None
    if kind in _ELLIPSE_AXES:
        entity = _found(sketch, theirs["ellipse"]) if theirs.get("ellipse") else _only_ellipse(sketch)
        return {"kind": _ELLIPSE_AXES[kind], "entity": entity} if entity not in (None, _ORIGIN) else None
    if kind not in _DIMENSIONS:
        return None
    first, second = (_found(sketch, theirs.get(k)) for k in _DIMENSIONS[kind])
    if first is None or second is None or first == second:
        return None
    if kind == "SketchAngularDimension":
        return {"kind": "angle", "first": _locus(first), "second": _locus(second)}
    along = {1: "horizontal", 2: "vertical"}.get(theirs.get("orientation"))
    if kind == "SketchLinearDimension" and along is not None:
        return {"kind": f"{along}_distance", "first": _locus(first), "second": _locus(second)}
    if _ORIGIN in (first, second):
        return {"kind": "distance_loci", "first": _locus(first), "second": _locus(second)}
    return {"kind": "distance", "entities": [first, second]}


def _only_ellipse(sketch: Sketch) -> str | None:
    """The one ellipse of a sketch: Fusion can fail to say which a dimension is on, on a file it converted."""
    ellipses = [e.id for e in sketch.entities if e.kind == "ellipse"]
    return ellipses[0] if len(ellipses) == 1 else None


def _locus(entity: str) -> dict:
    return {"kind": "frame", "frame": _ORIGIN} if entity == _ORIGIN else {"kind": "entity", "entity": entity}


def _same_constraint(kind: str, definition: dict) -> tuple:
    """What makes two records one constraint: the entities it is on, whichever comes first."""

    def named(value) -> str:
        if isinstance(value, dict):
            return str(value.get("entity") or value.get("frame") or value.get("kind"))
        return str(value)

    axis = definition.get("axis")
    on = [definition[k] for k in ("first", "second", "point", "entity") if definition.get(k) is not None]
    on += [*(definition.get("entities") or ()), *(definition.get("loci") or ())]
    return kind, axis, frozenset(named(v) for v in on)


def _found(sketch: Sketch, shape: dict | None) -> str | None:
    """The file's entity of this shape, `origin` for the sketch's own, or None for none or several."""
    if shape is None:
        return None
    if shape.get("type") == _ORIGIN:
        return _ORIGIN
    alike = [e for e in sketch.entities if _alike(e, shape)]
    if shape["type"] == "SketchPoint" and len(alike) > 1:
        # Points at one place are one point once drawn, but for a projected one: it is on no curve, and
        # what a curve's end is held to.
        alone = not shape.get("of")
        alike = ([e for e in alike if e.derived is alone] or alike)[:1]
    return alike[0].id if len(alike) == 1 else None


def _alike(entity: SketchEntity, shape: dict) -> bool:
    g = entity.geometry

    def at(point, wanted) -> bool:
        return (
            bool(point)
            and wanted is not None
            and math.dist((float(point["u"]), float(point["v"])), wanted) <= AGREEMENT
        )

    kind = shape.get("type")
    if kind == "SketchPoint":
        return entity.kind == "point" and at(g.get("position"), shape.get("at"))
    ends = shape.get("start"), shape.get("end")
    if kind == "SketchLine":
        return entity.kind == "line" and any(
            at(g["start"], a) and at(g["end"], b) for a, b in (ends, ends[::-1])
        )
    if kind == "SketchEllipticalArc":
        if entity.kind != "ellipse" or not at(g["center"], shape.get("centre")) or ellipse_range(g)[2]:
            return False
        drawn = [{"u": u, "v": v} for u, v in (ellipse_at(g, t) for t in ellipse_range(g)[:2])]
        return any(at(drawn[0], a) and at(drawn[1], b) for a, b in (ends, ends[::-1]))
    if kind not in ("SketchCircle", "SketchArc") or entity.kind != kind.removeprefix("Sketch").lower():
        return False
    if not at(g["center"], shape.get("centre")):
        return False
    if abs(float(g["radius"]) - (shape.get("radius") or 0.0)) > AGREEMENT:
        return False
    if kind == "SketchCircle":
        return True
    turns = [float(g[k]) for k in ("start_angle", "end_angle")]
    drawn = [
        {
            "u": float(g["center"]["u"]) + float(g["radius"]) * math.cos(t),
            "v": float(g["center"]["v"]) + float(g["radius"]) * math.sin(t),
        }
        for t in turns
    ]
    return any(at(drawn[0], a) and at(drawn[1], b) for a, b in (ends, ends[::-1]))


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _turn(plane: dict) -> Turn | None:
    """The angle a plane at an angle has about its edge, where a parameter gives it."""
    angle, along = plane.get("angle") or {}, (plane.get("linear") or {}).get("direction")
    length = math.dist(along, (0.0, 0.0, 0.0)) if along else 0.0
    if not length or not angle.get("parameter") or angle.get("value") is None:
        return None
    return Turn(tuple(c / length for c in along), angle["parameter"], angle["value"])


def _place(entity: dict) -> tuple | None:
    """A point and the normal of a plane or a planar face, in its component's coordinates."""
    surface = entity.get("surface") or {}
    if surface.get("kind") != "plane" or entity.get("in_root") or not surface.get("origin"):
        return None
    return tuple(surface["origin"]), tuple(surface["normal"])


def _lift(frame: Frame, point) -> tuple[float, float, float]:
    """A point of the sketch's coordinates (its third the height over the plane) in its component's."""
    v = _cross(frame.normal, frame.u_axis)
    height = point[2] if len(point) > 2 else 0.0
    return tuple(
        o + point[0] * a + point[1] * b + height * n
        for o, a, b, n in zip(frame.origin, frame.u_axis, v, frame.normal)
    )


def _chain(curves: list) -> tuple[tuple[float, float], ...]:
    """A loop's curves as one closed polygon, each turned to start where the one before it ended."""
    pieces = [[tuple(p) for p in c] for c in curves if c]
    if len(pieces) != len(curves) or not pieces:
        raise Mismatch("a curve of one of its profiles has no points")
    polygon, rest = list(pieces[0]), pieces[1:]
    if rest and min(math.dist(polygon[0], p) for q in rest for p in (q[0], q[-1])) < min(
        math.dist(polygon[-1], p) for q in rest for p in (q[0], q[-1])
    ):
        polygon.reverse()
    while rest:
        end = polygon[-1]
        nearest = min(rest, key=lambda q: min(math.dist(end, q[0]), math.dist(end, q[-1])))
        rest.remove(nearest)
        polygon += nearest if math.dist(end, nearest[0]) <= math.dist(end, nearest[-1]) else nearest[::-1]
    return tuple(polygon)


def _text(ours: dict, theirs: dict) -> dict:
    """The file's text with the place and the outline Fusion gives it."""
    layout = theirs.get("layout") or {}
    style = theirs.get("style") or 0
    return {
        **ours,
        "font": ours.get("font") or theirs.get("font"),
        "height": ours.get("height") or theirs.get("height"),
        "bold": bool(style & 1),
        "italic": bool(style & 2),
        "box": tuple(theirs["box"]),
        "layout": layout.get("kind"),
        "align": {0: "left", 1: "center", 2: "right"}.get(layout.get("horizontal")),
        "vertical_align": {0: "top", 1: "middle", 2: "bottom"}.get(layout.get("vertical")),
        "flipped": any(theirs.get("flipped") or ()),
    }


def _extent(ours: Extrude, start: dict, sides: list[dict], frame: Frame | None) -> tuple[Extrude, list[str]]:
    """The extrude with the start and the sides the file leaves unread, as Fusion states them.

    Fusion's first side runs along the profile's normal and its second against it, a negative amount
    turning its side round; a symmetric extent is both sides by one amount.
    """
    parts: list[str] = []
    if ours.origin_kind == "unknown":
        if start.get("kind") != "profile_plane":
            raise Mismatch(f"it starts at {start.get('kind')}, which is not read from Fusion")
        ours = dataclasses.replace(ours, origin_kind="profile_plane")
    if not sides:
        raise Mismatch("Fusion gives it no extent")
    if ours.extent_kind == "unknown":
        if sides[0].get("kind") == "symmetric":
            amount = sides[0].get("distance")
            if sides[0].get("full_length") and amount and amount.get("value") is not None:
                amount = {**amount, "value": amount["value"] / 2}
                ours = dataclasses.replace(ours, whole_length=True)
            sides = [{"kind": "distance", "distance": amount}] * 2
        ours = dataclasses.replace(ours, extent_kind="two_sided" if len(sides) == 2 else "one_sided")
        if len(sides) == 1 and _turned(sides[0]):
            # One side against the normal is the same side of a reversed extrude.
            ours = dataclasses.replace(ours, reversed=True)
            sides = [_straight(sides[0])]
    first = _unread(ours.termination, ours.to_face_plane or ours.to_face_surface or ours.to_face_points)
    second = ours.extent_kind == "two_sided" and _unread(ours.second_termination, ours.second_to_face_plane)
    if (first or second) and len(sides) != (2 if ours.extent_kind == "two_sided" else 1):
        raise Mismatch(f"Fusion gives it {len(sides)} side(s) and the file {ours.extent_kind}")
    if first:
        side = _side(sides[0], frame)
        ours = dataclasses.replace(
            ours,
            termination=side["termination"],
            length_mm=side["length"],
            distance_param=side["parameter"],
            to_face_plane=side["plane"],
            to_face_surface=side["surface"],
            to_face_body=ours.target_bodies[0] if len(ours.target_bodies) == 1 else None,
            # A chain of faces is what the profile stops at; a face alone is carried on past its edges.
            to_face_extended=sides[0].get("chained") is not True,
            backward_sides=(side["backward"], ours.backward_sides[1]),
        )
        parts.append(f"where its first side stops ({side['said']})")
    elif ours.termination == "blind":
        _agree(ours.length_mm, sides[0])
    if second:
        side = _side(sides[1], frame)
        if side["surface"] is not None:
            raise Mismatch("its second side stops at a curved face, which is not built")
        ours = dataclasses.replace(
            ours,
            second_termination=side["termination"],
            second_length_mm=side["length"],
            second_distance_param=side["parameter"],
            second_to_face_plane=side["plane"],
            backward_sides=(ours.backward_sides[0], side["backward"]),
        )
        parts.append(f"where its second side stops ({side['said']})")
    return ours, parts


def _stops(ours: Extrude, sides: list[dict], frame: Frame | None) -> tuple[Stop | None, Stop | None]:
    """The face or the vertex each side stops at, for the extrude to follow it."""

    def stop(termination: str, side: dict) -> Stop | None:
        entity = side.get("entity") or {}
        kind, at, out = (entity.get(k) for k in ("type", "point_in_sketch", "outward_in_sketch"))
        if frame is None or termination != "to_face" or at is None:
            return None
        if kind == "BRepVertex":
            return Stop(_lift(frame, at), 1)
        if kind == "BRepFace" and out is not None and abs(abs(out[2]) - 1.0) <= AGREEMENT:
            return Stop(_lift(frame, at), 1 if out[2] > 0 else -1)
        return None

    if len(sides) != (2 if ours.extent_kind == "two_sided" else 1):
        return None, None
    second = stop(ours.second_termination, sides[1]) if len(sides) == 2 else None
    return stop(ours.termination, sides[0]), second


def _one_way(picks: tuple[FusionPick, ...]) -> bool:
    """Whether the picks are faces of a body and nothing else, all looking one way."""
    if any(p.kind != "face" for p in picks):
        return False
    return all(_dot(p.normal, picks[0].normal) > 0.0 for p in picks)


def _unread(termination: str, target: object) -> bool:
    if termination in ("to_face", "to_point"):
        return not target
    return termination not in ("blind", "through_all")


def _turned(side: dict) -> bool:
    if side.get("kind") == "distance":
        return ((side.get("distance") or {}).get("value") or 0.0) < 0
    return side.get("kind") == "through_all" and side.get("positive") is False


def _straight(side: dict) -> dict:
    """A side that runs against the normal, told from a direction already turned round."""
    amount = side.get("distance")
    turned = {**amount, "value": abs(amount["value"])} if amount else amount
    return {**side, "positive": True, "distance": turned}


def _agree(length: float | None, side: dict) -> None:
    """Refuse a sidecar whose first side is another length than the file's."""
    value = (side.get("distance") or {}).get("value")
    if side.get("kind") not in ("distance", "symmetric"):
        raise Mismatch(f"the file runs its first side {length} mm and Fusion to {side.get('kind')}")
    halves = (abs(value or 0.0), abs(value or 0.0) / 2)
    if length is not None and min(abs(abs(length) - h) for h in halves) > AGREEMENT:
        raise Mismatch(f"the file runs its first side {length} mm and Fusion {value} mm")


def _side(side: dict, frame: Frame | None) -> dict:
    out = dict.fromkeys(("length", "parameter", "plane", "surface")) | {"backward": False}
    kind = side.get("kind")
    if kind == "distance":
        amount = side.get("distance") or {}
        if amount.get("value") is None:
            raise Mismatch("Fusion gives one of its sides no distance")
        return {
            **out,
            "termination": "blind",
            "length": abs(amount["value"]),
            "parameter": amount.get("parameter"),
            "backward": amount["value"] < 0,
            "said": f"{amount.get('expression')}",
        }
    if kind == "through_all":
        return {**out, "termination": "through_all", "said": "through all"}
    if kind != "to_entity":
        raise Mismatch(f"one of its sides stops at {kind}")
    if abs((side.get("offset") or {}).get("value") or 0.0) > AGREEMENT:
        raise Mismatch("one of its sides stops at an offset from an object, which is not built")
    entity = side.get("entity") or {}
    if frame is None:
        raise Mismatch("the file resolves no plane for its sketch")
    surface = entity.get("surface") or {}
    said = f"at a {entity.get('type')}"
    if entity.get("point_in_sketch") and surface.get("kind") in (None, "plane"):
        # The height over the sketch says where the plane is, whatever component holds the target.
        normal = tuple(surface.get("normal") or frame.normal)
        plane = (_lift(frame, entity["point_in_sketch"]), normal)
        return {**out, "termination": "to_face", "plane": plane, "said": said}
    named = _SURFACES.get(surface.get("kind"))
    if named is None or entity.get("in_root"):
        raise Mismatch(f"one of its sides stops {said} ({surface.get('kind')}) this converter cannot find")
    held = {k: tuple(v) if isinstance(v, list) else v for k, v in surface.items()}
    if named == "sphere":
        held["center"] = held.pop("origin")
    return {**out, "termination": "to_face", "surface": held, "said": f"{said}, a {named}"}


def overlay(design: Design, data: dict) -> Design:
    """The design with every part cadmpeg left opaque that the sidecar states and the file bears out."""
    laid = _Overlay(design, data)
    for record in data.get("sketches") or []:
        laid.sketch(record)
    for record in data.get("features") or []:
        laid.feature(record)
    for record in data.get("sketches") or []:
        laid.constrain(record)
    # After the features: what a sketch stands on can be an extrude only Fusion states whole.
    for record in data.get("sketches") or []:
        laid.stand(record)
        laid.project(record)
    laid.name()
    return dataclasses.replace(
        design, sketches=laid.sketches, features=laid.features, warnings=design.warnings + laid.warnings
    )
