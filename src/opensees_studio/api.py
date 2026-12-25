"""The public Python API: build, edit, solve and check a project from a script.

The rest of the package is the application's own code and moves between releases;
what this module exports is what a script, a notebook or another program may rely
on. ``docs/api.md`` is generated from it, and the AI assistant server
(:mod:`opensees_studio.assistant`) is written on top of it::

    from opensees_studio import api

    model = api.new_model("Frame", units="SI_M_KN")
    model.create_building(
        {"spans_x": [6, 6], "spans_y": [5], "storey_heights": [3.5, 3]},
        {"code": "asce7_lrfd", "floor_dead": 4.0, "floor_live": 2.4},
    )
    run = model.analyze()
    print(run.table("DEAD", "reaction").rows)
    print(run.steel_check().summary())
    model.save("frame.osmodel")

A :class:`Model` wraps a :class:`~opensees_studio.core.project.Project` (``model.project``),
whose fields are the documented file format; use it directly for anything this module
has no shortcut for. No Qt: it works in the headless install. Solving needs an engine
(``pip install -e ".[opensees]"``, or the one chosen in Options → Solver) and
always happens in a child process.
"""

from __future__ import annotations

import tempfile
import threading
import typing
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, TypeAdapter, ValidationError

from opensees_studio.core.building import BuildingLoads, BuildingSpec, plan_building
from opensees_studio.core.model_check import ModelCheckReport, check_model
from opensees_studio.core.project import Project, ProjectMeta
from opensees_studio.core.units import UnitSystem
from opensees_studio.core.warehouse import WarehouseLoads, WarehouseSpec, plan_warehouse
from opensees_studio.services.result_tables import ResultTable

if typing.TYPE_CHECKING:
    from opensees_studio.services.concrete_design import ConcreteReport
    from opensees_studio.services.material_quantities import MaterialQuantities
    from opensees_studio.services.reaction_totals import ReactionTotals
    from opensees_studio.services.steel_design import DesignReport

__all__ = [
    "EXPORT_FORMATS",
    "AnalysisError",
    "AnalysisRun",
    "ApiError",
    "Model",
    "collections",
    "new_model",
    "open_model",
    "schema",
    "steel_shapes",
]

#: How many edits :meth:`Model.undo` can take back.
UNDO_DEPTH = 20

#: What :meth:`Model.export` and :meth:`AnalysisRun.export` write, by file extension.
EXPORT_FORMATS: dict[str, str] = {
    ".html": "calculation report",
    ".xlsx": "results workbook",
    ".ods": "results workbook",
    ".py": "OpenSeesPy script of the model",
    ".s2k": "SAP2000 text file",
    ".ifc": "IFC model",
}


class ApiError(ValueError):
    """A request the model cannot take; the message says why, and nothing changed."""


class AnalysisError(RuntimeError):
    """The analysis did not finish; the message says why."""


# ───────────────────────────── what a project holds ─────────────────────────────
def _item_models(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type):
        return [annotation] if issubclass(annotation, BaseModel) else []
    return [m for part in typing.get_args(annotation) for m in _item_models(part)]


def _find_collections() -> dict[str, dict[str, type[BaseModel]]]:
    found: dict[str, dict[str, type[BaseModel]]] = {}
    for name, info in Project.model_fields.items():
        if typing.get_origin(info.annotation) is not list:
            continue
        models = _item_models(info.annotation)
        if not models or not all("id" in m.model_fields for m in models):
            continue
        by_type: dict[str, type[BaseModel]] = {}
        for model in models:
            tag = model.model_fields.get("type")
            key = str(tag.default) if tag is not None and tag.default else model.__name__
            by_type[key] = model
        found[name] = by_type
    return found


_COLLECTIONS = _find_collections()


def collections() -> dict[str, list[str]]:
    """The lists of a project whose items have an id, and the ``type`` values of each.

    ``{"nodes": ["Node"], "elements": ["ElasticBeamColumn", "Truss", …], …}``. A list
    with more than one type needs ``"type"`` in every new item.
    """
    return {name: list(types) for name, types in _COLLECTIONS.items()}


def _collection(name: str) -> dict[str, type[BaseModel]]:
    if name not in _COLLECTIONS:
        raise ApiError(f"Unknown collection {name!r}. There are: {', '.join(_COLLECTIONS)}.")
    return _COLLECTIONS[name]


def schema(collection: str, type_name: str | None = None) -> dict[str, Any]:
    """JSON Schema of the items of ``collection``: their fields, units and defaults.

    ``type_name`` is one of the types :func:`collections` lists; it may be left out
    when the collection has only one.
    """
    types = _collection(collection)
    if type_name is None:
        if len(types) > 1:
            raise ApiError(f"{collection!r} has several types, name one: {', '.join(types)}.")
        type_name = next(iter(types))
    if type_name not in types:
        raise ApiError(f"{collection!r} has no type {type_name!r}, only: {', '.join(types)}.")
    return types[type_name].model_json_schema()


def _units(units: str | UnitSystem) -> UnitSystem:
    if isinstance(units, UnitSystem):
        return units
    for system in UnitSystem:
        if units in (system.name, system.value):
            return system
    raise ApiError(f"Unknown units {units!r}. Use one of {', '.join(u.name for u in UnitSystem)}.")


def steel_shapes(search: str = "", limit: int = 50) -> list[str]:
    """Names of the AISC v16 shapes that contain ``search`` (``"W14"``, ``"HSS6X6"``)."""
    from opensees_studio.core.aisc import load_shapes

    wanted = search.strip().upper()
    return [name for name in load_shapes() if wanted in name.upper()][:limit]


# ───────────────────────────────── the model ─────────────────────────────────
def new_model(
    name: str = "Untitled",
    *,
    units: str | UnitSystem = "SI_M_KN",
    dimensions: int = 3,
) -> Model:
    """An empty frame model with the application's default materials.

    ``units`` is the name of a :class:`~opensees_studio.core.units.UnitSystem`; every
    number of the model is in it, and they are coherent (``SI_M_KN``: m, kN, kPa, t).
    ``dimensions`` is 3 (six DOFs per node) or 2: the X-Z plane, nodes at y = 0. Z is
    the elevation in both.
    """
    from opensees_studio.core.default_materials import default_materials

    if dimensions not in (2, 3):
        raise ApiError("A model has 2 or 3 dimensions.")
    system = _units(units)
    project = Project(
        meta=ProjectMeta(name=name, units=system),
        ndm=dimensions,
        ndf=6 if dimensions == 3 else 3,
        materials=[*default_materials(1, system)],
    )
    return Model(project)


def open_model(path: str | Path) -> Model:
    """Open an ``.osmodel`` file. What the loader had to say is in :attr:`Model.notes`."""
    from opensees_studio.services.persistence import load_project

    source = Path(path)
    notes: list[str] = []
    model = Model(load_project(source, on_notice=notes.append), source)
    model.notes = notes
    return model


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size


class Model:
    """A project being built or read, with the file it came from.

    Every method that changes it either succeeds whole or raises :class:`ApiError`
    and leaves the model as it was; :meth:`undo` takes the last change back.
    """

    def __init__(self, project: Project, path: str | Path | None = None) -> None:
        self.project: Project = project
        """The document itself: any field may be read, and changed inside :meth:`edit`."""
        self.path: Path | None = Path(path) if path is not None else None
        """The file it was opened from or last saved to."""
        self.notes: list[str] = []
        """What the loader reported (a missing record, a layout it migrated)."""
        self.modified: bool = path is None
        """True when the model has changes its file does not."""
        self._undo: list[Project] = []
        self._disk = _stamp(self.path) if self.path is not None else None

    # ── reading ──────────────────────────────────────────────────────
    def summary(self) -> dict[str, Any]:
        """Name, units, dimensions, extents, how many of each thing, cases and combinations."""
        project = self.project
        points = [n.coords for n in project.nodes]
        return {
            "name": project.meta.name,
            "path": str(self.path) if self.path is not None else None,
            "modified": self.modified,
            "units": f"{project.meta.units.name}: {project.meta.units.value}",
            "dimensions": project.ndm,
            "dofs_per_node": project.ndf,
            "extents": {
                axis: [min(p[k] for p in points), max(p[k] for p in points)]
                for k, axis in enumerate("xyz")
            }
            if points
            else {},
            "counts": {name: n for name in _COLLECTIONS if (n := len(getattr(project, name)))},
            "cases": [
                {"id": c.id, "name": c.name, "type": getattr(c, "type", type(c).__name__)}
                for c in project.analyses
            ],
            "combinations": [
                {"id": c.id, "name": c.name, "type": c.combination_type}
                for c in project.combinations
            ],
        }

    def items(self, collection: str, ids: Iterable[int] | None = None) -> list[dict[str, Any]]:
        """The items of a collection as plain dictionaries, all or those of ``ids``."""
        _collection(collection)
        wanted = set(ids) if ids is not None else None
        found = [
            item
            for item in getattr(self.project, collection)
            if wanted is None or item.id in wanted
        ]
        if wanted is not None and (missing := wanted - {item.id for item in found}):
            raise ApiError(f"No {collection} with id {', '.join(map(str, sorted(missing)))}.")
        return [item.model_dump(mode="json") for item in found]

    # ── changing ─────────────────────────────────────────────────────
    @contextmanager
    def edit(self) -> Iterator[Project]:
        """Change ``project`` freely inside a ``with``; it is checked at the end.

        A duplicate id or a reference to something that is not there raises
        :class:`ApiError` and puts the model back, as does any other error::

            with model.edit() as project:
                project.nodes[0].restraint = (True,) * 6
        """
        before = self.project.model_copy(deep=True)
        already = set(self._problems())
        try:
            yield self.project
            found = [p for p in self._problems() if p not in already]
            if found:
                raise ApiError("\n".join(found))
        except ApiError:
            self.project = before
            raise
        except (ValueError, KeyError) as exc:
            self.project = before
            raise ApiError(_message(exc)) from exc
        except BaseException:
            self.project = before
            raise
        self._undo = [*self._undo[1 - UNDO_DEPTH :], before]
        self.modified = True

    def _problems(self) -> list[str]:
        """Duplicate ids and dangling references, one per line."""
        out: list[str] = []
        for name in _COLLECTIONS:
            ids = [item.id for item in getattr(self.project, name)]
            if len(ids) != len(set(ids)):
                twice = sorted({i for i in ids if ids.count(i) > 1})
                out.append(f"Duplicate ids in {name}: {', '.join(map(str, twice))}.")
        try:
            self.project.validate_references()
        except ValueError as exc:
            out += [line for line in str(exc).splitlines() if line.strip()]
        return out

    def add(self, collection: str, items: Sequence[Mapping[str, Any] | BaseModel]) -> list[int]:
        """Append items to a collection and return their ids.

        An item is a dictionary with the fields of :func:`schema`, or the model
        object itself. One without ``id`` takes the next free one.
        """
        types = _collection(collection)
        ids: list[int] = []
        with self.edit() as project:
            target = getattr(project, collection)
            next_id = max((item.id for item in target), default=0) + 1
            fresh: list[BaseModel] = []
            for raw in items:
                values = dict(raw) if not isinstance(raw, BaseModel) else raw.model_dump()
                if values.get("id") is None:
                    values["id"] = next_id
                fresh.append(_build(types, values))
                ids.append(int(values["id"]))
                next_id = max(next_id, ids[-1] + 1)
            target.extend(fresh)
        return ids

    def update(self, collection: str, items: Sequence[Mapping[str, Any]]) -> list[int]:
        """Change existing items: each dictionary has the ``id`` and only the fields to set.

        A field is replaced whole: to add a load to a pattern, give the full list.
        """
        types = _collection(collection)
        ids: list[int] = []
        with self.edit() as project:
            target = getattr(project, collection)
            where = {item.id: k for k, item in enumerate(target)}
            for changes in items:
                item_id = changes.get("id")
                if item_id is None or item_id not in where:
                    raise ApiError(f"No {collection} with id {item_id}.")
                k = where[item_id]
                target[k] = _build(types, {**target[k].model_dump(), **changes})
                ids.append(int(item_id))
            if collection in ("materials", "sections"):
                from opensees_studio.core.section_materials import sync_material_links

                sync_material_links(project)
        return ids

    def remove(self, collection: str, ids: Iterable[int]) -> int:
        """Delete items; refused while something else still refers to them."""
        _collection(collection)
        gone = set(ids)
        with self.edit() as project:
            target = getattr(project, collection)
            if missing := gone - {item.id for item in target}:
                raise ApiError(f"No {collection} with id {', '.join(map(str, sorted(missing)))}.")
            target[:] = [item for item in target if item.id not in gone]
        return len(gone)

    def undo(self) -> bool:
        """Take the last change back; False when there is none left."""
        if not self._undo:
            return False
        self.project = self._undo.pop()
        self.modified = True
        return True

    # ── shortcuts ────────────────────────────────────────────────────
    def add_steel_section(self, shape: str, *, material: str = "A992") -> int:
        """A section with an AISC v16 shape (``"W14X48"``) of a project material, by name.

        In 3D the depth stands along local z: gravity bends a horizontal member
        about its strong axis without turning it.
        """
        from opensees_studio.core.aisc import get_shape, shape_to_elastic_section
        from opensees_studio.core.section_materials import elastic_constants, linked

        project, units = self.project, self.project.meta.units
        steel = self._material(material)
        constants = elastic_constants(steel, units)
        if constants is None:
            raise ApiError(f"Material {material!r} has no elastic modulus.")
        try:
            profile = get_shape(shape.strip().upper())
        except KeyError as exc:
            raise ApiError(str(exc.args[0])) from exc
        section = shape_to_elastic_section(
            profile,
            elastic_modulus=constants[0],
            shear_modulus=constants[1] or constants[0] / 2.6,
            section_id=project.next_section_id(),
            units=units,
            ndm=project.ndm,
            with_shear_areas=True,
        )
        return self.add("sections", [linked(section, steel, units)])[0]

    def add_rectangular_section(
        self, width: float, depth: float, *, material: str = "4000Psi", name: str = ""
    ) -> int:
        """A solid rectangle (gross, uncracked) of a project material, by name.

        ``depth`` is the vertical side of a horizontal beam, in 2D and in 3D.
        """
        from opensees_studio.core.building import rectangle_torsion_constant
        from opensees_studio.core.section_materials import elastic_constants, linked
        from opensees_studio.core.sections import ElasticSection, RectShape

        if width <= 0.0 or depth <= 0.0:
            raise ApiError("The width and the depth must be positive.")
        project, units = self.project, self.project.meta.units
        found = self._material(material)
        constants = elastic_constants(found, units)
        if constants is None:
            raise ApiError(f"Material {material!r} has no elastic modulus.")
        strong, weak = width * depth**3 / 12.0, depth * width**3 / 12.0
        flat = project.ndm == 2
        section = ElasticSection(
            id=project.next_section_id(),
            name=name or f"{material} {width:g}x{depth:g}",
            E=constants[0],
            G=constants[1] or constants[0] / 2.4,
            A=width * depth,
            Iz=strong if flat else weak,
            Iy=weak if flat else strong,
            J=rectangle_torsion_constant(width, depth),
            shape=RectShape(d=depth, b=width),
        )
        return self.add("sections", [linked(section, found, units)])[0]

    def _material(self, name: str) -> Any:
        for material in self.project.materials:
            if material.name == name:
                return material
        names = ", ".join(m.name for m in self.project.materials if m.name)
        raise ApiError(f"No material named {name!r}. The project has: {names or 'none'}.")

    def add_load_case(self, name: str, *, self_weight: float = 0.0) -> dict[str, int]:
        """A linear static case with its own load pattern, both called ``name``.

        ``self_weight`` multiplies the weight of the members (1 for the dead load).
        Returns ``{"pattern": id, "case": id}``. A name the codes know (``DEAD``,
        ``LIVE``, ``WIND X``, ``EQ X``…) is what :meth:`add_code_combinations` reads.
        """
        from opensees_studio.core.defaults import make_load_cases

        if any(c.name == name for c in self.project.analyses):
            raise ApiError(f"There is already a case named {name!r}.")
        with self.edit() as project:
            series, patterns, cases = make_load_cases(project, [name])
            patterns[0].self_weight = self_weight
            project.time_series.extend(series)
            project.load_patterns.extend(patterns)
            project.analyses.extend(cases)
        return {"pattern": patterns[0].id, "case": cases[0].id}

    def add_line_load(self, pattern: int, elements: Iterable[int], load: Sequence[float]) -> int:
        """A uniform load on frame members, ``(qx, qy, qz)`` per length in **global** axes.

        Gravity is a negative ``qz``. It is converted to each member's own axes,
        the ones the file stores. Returns how many members took it.
        """
        from opensees_studio.core.load_axes import global_to_local
        from opensees_studio.core.loads import UniformElementLoad

        if len(load) != 3:
            raise ApiError("A line load is (qx, qy, qz).")
        chosen = list(elements)
        with self.edit() as project:
            target = self._plain_pattern(pattern)
            for element_id in chosen:
                wx, wy, wz = global_to_local(project, element_id, load)
                target.element_loads.append(
                    UniformElementLoad(element_id=element_id, wx=wx, wy=wy, wz=wz)
                )
        return len(chosen)

    def add_joint_load(self, pattern: int, nodes: Iterable[int], forces: Sequence[float]) -> int:
        """``(Fx, Fy, Fz, Mx, My, Mz)`` in global axes on every node of ``nodes``."""
        from opensees_studio.core.loads import NodalLoad

        if len(forces) != 6:
            raise ApiError("A joint load is (Fx, Fy, Fz, Mx, My, Mz).")
        values = tuple(float(v) for v in forces)
        chosen = list(nodes)
        with self.edit():
            target = self._plain_pattern(pattern)
            target.nodal_loads.extend(NodalLoad(node_id=n, forces=values) for n in chosen)  # type: ignore[arg-type]
        return len(chosen)

    def _plain_pattern(self, pattern_id: int) -> Any:
        for pattern in self.project.load_patterns:
            if pattern.id == pattern_id:
                if getattr(pattern, "type", "") != "Plain":
                    raise ApiError(f"Load pattern {pattern_id} does not hold loads.")
                return pattern
        raise ApiError(f"No load pattern with id {pattern_id}.")

    def add_code_combinations(
        self, code: str, roles: Mapping[str, Iterable[int]] | None = None
    ) -> list[str]:
        """The load combinations of a design code over the static cases; returns their names.

        ``code``: ``asce7_lrfd``, ``asce7_asd``, ``en1990``, ``rnc07``, ``nscm`` or
        ``tbdy``. ``roles`` maps a load role (``D``, ``L``, ``Lr``, ``S``, ``R``, ``W``,
        ``E``) to case ids; left out, each case's name decides. A combination whose
        name exists is left as it is.
        """
        from opensees_studio.core.code_combinations import CODES, generate_for_code
        from opensees_studio.core.combinations import (
            LoadCombination,
            guess_load_role,
            is_one_signed_wind,
        )

        if code not in CODES:
            raise ApiError(f"Unknown code {code!r}. Use one of {', '.join(CODES)}.")
        names = {c.id: c.name or str(c.id) for c in self.project.analyses}
        chosen: dict[str, list[int]] = {}
        if roles is None:
            for case in self.project.analyses:
                role = guess_load_role(case.name) if case.type != "Modal" else None
                if role is not None:
                    chosen.setdefault(role, []).append(case.id)
        else:
            chosen = {role: list(ids) for role, ids in roles.items()}
            if unknown := {i for ids in chosen.values() for i in ids} - set(names):
                raise ApiError(f"No case with id {', '.join(map(str, sorted(unknown)))}.")
        if not chosen:
            raise ApiError("No case has a load role: name them DEAD, LIVE… or give the roles.")
        spectra = {c.id for c in self.project.analyses if c.type == "ResponseSpectrum"}
        winds = {i for i in chosen.get("W", ()) if is_one_signed_wind(names[i])}
        with self.edit() as project:
            generated = generate_for_code(
                code, chosen, case_names=names, peak_cases=sorted(spectra | winds)
            )
            used = {c.name for c in project.combinations}
            fresh = [g for g in generated if g.name not in used]
            first = project.next_combination_id()
            project.combinations.extend(
                LoadCombination(id=first + k, name=g.name, terms=list(g.terms))
                for k, g in enumerate(fresh)
            )
        return [g.name for g in fresh]

    def create_building(
        self,
        spec: BuildingSpec | Mapping[str, Any],
        loads: BuildingLoads | Mapping[str, Any] | None = None,
        *,
        sections: Mapping[str, int | None] | None = None,
    ) -> list[str]:
        """Add a regular multi-storey frame, as Define → Create Building does.

        ``spec`` has the fields of :class:`~opensees_studio.core.building.BuildingSpec`
        and ``loads`` those of :class:`~opensees_studio.core.building.BuildingLoads`
        (floor loads, the code, the earthquake), in the model's units. ``sections``
        gives the section id of ``column``, ``beam_x`` and ``beam_y``. Returns the notes.
        """
        chosen = _dataclass(BuildingSpec, spec)
        wanted = _dataclass(BuildingLoads, loads) if loads is not None else None
        with self.edit() as project:
            plan = plan_building(project, chosen, sections=sections, loads=wanted)
            plan.apply(project)
        return [plan.building.summary(), *plan.notes]

    def create_warehouse(
        self,
        spec: WarehouseSpec | Mapping[str, Any],
        loads: WarehouseLoads | Mapping[str, Any] | None = None,
        *,
        sections: Mapping[str, int | None] | None = None,
    ) -> list[str]:
        """Add a steel warehouse, as Define → Create Warehouse does.

        ``spec`` has the fields of :class:`~opensees_studio.core.warehouse.WarehouseSpec`
        and ``loads`` those of :class:`~opensees_studio.core.warehouse.WarehouseLoads`
        (roof loads, wind, earthquake, snow or ash, the code), in the model's units.
        Returns the notes of the plan.
        """
        chosen = _dataclass(WarehouseSpec, spec)
        wanted = _dataclass(WarehouseLoads, loads) if loads is not None else None
        with self.edit() as project:
            plan = plan_warehouse(project, chosen, sections=sections, loads=wanted)
            plan.apply(project)
        return [plan.warehouse.summary(), *plan.notes]

    # ── checking and solving ─────────────────────────────────────────
    def check(self) -> ModelCheckReport:
        """Analyze → Check Model: missing supports, loose parts, mechanisms, duplicates."""
        return check_model(self.project)

    def analyze(
        self,
        cases: Iterable[int | str] | None = None,
        *,
        store: bool = False,
        timeout: float | None = None,
        cancel: threading.Event | None = None,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
        allow_custom_commands: bool = False,
    ) -> AnalysisRun:
        """Solve cases (ids or names; all when left out) and return their results.

        As Run does, bars are first divided where others meet them, in this model
        (``AnalysisRun.notes`` says so). ``store`` also saves the model to its file and
        keeps the results beside it, so the application shows them when it opens the
        file. ``timeout`` is in seconds; setting ``cancel``
        from another thread stops the solver. ``on_progress`` gets each JSON line of the
        analysis CLI. A project with enabled custom Python blocks is refused unless
        ``allow_custom_commands`` says you trust their code.

        Raises:
            ApiError: no such case, or ``store`` on a model that has no file.
            AnalysisError: the solver is missing, or the analysis failed.
        """
        from opensees_studio.core.mesh import pre_run_auto_mesh
        from opensees_studio.core.mesh_apply import apply_mesh_plan
        from opensees_studio.services import batch
        from opensees_studio.services.persistence import save_project

        if store and self.path is None:
            raise ApiError("Save the model to a file before storing results beside it.")
        chosen = [self._case_id(c) for c in cases] if cases is not None else None
        notes: list[str] = []
        plan = pre_run_auto_mesh(self.project)
        if not plan.is_empty:
            with self.edit() as project:
                apply_mesh_plan(project, plan)
            notes.append(f"Bars divided before the run: {plan.summary()}")
        with tempfile.TemporaryDirectory(prefix="opensees-studio-") as scratch:
            if store:
                assert self.path is not None
                target = self.save()
            else:
                # A deep copy: saving elsewhere rewrites the paths of the records.
                target = save_project(
                    self.project.model_copy(deep=True),
                    Path(scratch) / "model.osmodel",
                    previous_path=self.path,
                )
            job = batch.plan_job(
                target,
                [str(c) for c in chosen] if chosen is not None else None,
                allow_custom_commands=allow_custom_commands,
            )
            if job.error:
                raise AnalysisError(job.error)
            return self._solve(job, notes, timeout, cancel, on_progress)

    def _solve(
        self,
        job: Any,
        notes: list[str],
        timeout: float | None,
        cancel: threading.Event | None,
        on_progress: Callable[[dict[str, Any]], None] | None,
    ) -> AnalysisRun:
        from opensees_studio.services import batch
        from opensees_studio.services.analysis_child import run_child
        from opensees_studio.services.engines import current_status, load_settings
        from opensees_studio.services.result_store import load_manifest, load_results

        settings = load_settings()
        status = current_status(settings)
        if not status.available:
            raise AnalysisError(status.message)
        job.workers = batch.workers_per_job(settings.workers, 1)
        batch.prepare_out_dir(job)
        outcome = run_child(
            batch.job_arguments(job), timeout=timeout, cancel=cancel, on_line=on_progress
        )
        (job.out_dir / batch.STDERR_LOG).write_text(outcome.stderr, encoding="utf-8")
        if not outcome.ok:
            raise AnalysisError(outcome.error)
        batch.mark_stored(job, engine=settings.engine)
        entries = load_manifest(job.out_dir)["cases"]
        results = {int(e["case_id"]): load_results(e, job.out_dir) for e in entries}
        warned = [m for m in outcome.log if m.startswith("Warning:")]
        return AnalysisRun(self.project.model_copy(deep=True), results, [*notes, *warned])

    def stored_run(self) -> AnalysisRun | None:
        """The results kept beside the file (``store=True`` or File → Run Batch), if any.

        None when there are none, or the model changed since they were computed.
        """
        from opensees_studio.services.batch import stored_results
        from opensees_studio.services.result_store import load_results

        found = stored_results(self.path, self.project)
        if found is None:
            return None
        results = {int(e["case_id"]): load_results(e, found.out_dir) for e in found.entries}
        notes = [f"Results stored on {found.finished_at}."]
        return AnalysisRun(self.project.model_copy(deep=True), results, notes)

    def _case_id(self, case: int | str) -> int:
        for found in self.project.analyses:
            if case in (found.id, found.name):
                return int(found.id)
        names = ", ".join(f"{c.name} ({c.id})" for c in self.project.analyses)
        raise ApiError(f"No analysis case {case!r}. The model has: {names or 'none'}.")

    def quantities(self) -> MaterialQuantities:
        """Lengths, volumes and masses by material and section (Display → Material Quantities)."""
        from opensees_studio.services.material_quantities import material_quantities

        return material_quantities(self.project)

    # ── files ────────────────────────────────────────────────────────
    def save(self, path: str | Path | None = None, *, overwrite: bool = False) -> Path:
        """Write the ``.osmodel`` file, to ``path`` or back to its own.

        Refused, unless ``overwrite``, when ``path`` is another existing file, or when
        its own file changed on disk since it was read (somebody saved it from the
        application meanwhile).
        """
        from opensees_studio.services.persistence import PROJECT_FILE_SUFFIX, save_project

        if path is None and self.path is None:
            raise ApiError("The model has no file yet: give a path.")
        target = Path(path) if path is not None else typing.cast(Path, self.path)
        if target.suffix != PROJECT_FILE_SUFFIX:
            target = target.with_suffix(PROJECT_FILE_SUFFIX)
        own = self.path is not None and target.resolve() == self.path.resolve()
        now = _stamp(target)
        if not overwrite and now is not None and not (own and now == self._disk):
            raise ApiError(
                f"{target} changed on disk since it was opened."
                if own
                else f"{target} already exists."
            )
        self.path = save_project(self.project, target, previous_path=self.path)
        self._disk = _stamp(self.path)
        self.modified = False
        return self.path

    def export(self, path: str | Path, *, overwrite: bool = False, language: str = "en") -> Path:
        """Write the model without results, in the format of the extension.

        :data:`EXPORT_FORMATS` lists them. ``language`` (``"en"``, ``"es"``) is the report's.
        """
        run = AnalysisRun(self.project, {}, [])
        return run.export(path, overwrite=overwrite, language=language)


def _message(exc: Exception) -> str:
    """What is wrong, without Pydantic's links and dumps: ``coords.2: Field required``."""
    if isinstance(exc, ValidationError):
        lines = []
        for error in exc.errors(include_url=False, include_input=False):
            where = ".".join(str(part) for part in error["loc"])
            what = error["msg"].removeprefix("Value error, ")
            lines.append(f"{where}: {what}" if where else what)
        return "\n".join(lines)
    return str(exc.args[0]) if isinstance(exc, KeyError) else str(exc)


def _build(types: dict[str, type[BaseModel]], values: Mapping[str, Any]) -> BaseModel:
    name = values.get("type")
    if len(types) == 1:
        model = next(iter(types.values()))
    elif name in types:
        model = types[str(name)]
    else:
        raise ApiError(f'"type" must be one of {", ".join(types)}; got {name!r}.')
    if extra := [key for key in values if key not in model.model_fields]:
        raise ApiError(
            f"{model.__name__} has no field {', '.join(map(repr, extra))}. "
            f"It has: {', '.join(model.model_fields)}."
        )
    return model.model_validate(dict(values))


def _dataclass[T](cls: type[T], values: T | Mapping[str, Any]) -> T:
    """``values`` as the frozen dataclass ``cls``, nested ones and enums included."""
    if not isinstance(values, Mapping):
        return values
    known = typing.cast(Any, cls).__dataclass_fields__
    if extra := [key for key in values if key not in known]:
        raise ApiError(
            f"{cls.__name__} has no field {', '.join(map(repr, extra))}. It has: {', '.join(known)}."
        )
    try:
        return TypeAdapter(cls).validate_python(dict(values))
    except ValueError as exc:
        raise ApiError(_message(exc)) from exc


# ───────────────────────────────── results ─────────────────────────────────
@dataclass
class AnalysisRun:
    """The results of one :meth:`Model.analyze`, with the model as it was solved."""

    project: Project
    """A copy: later changes to the :class:`Model` do not touch it."""
    results: dict[int, Any]
    """Case id → its results (:mod:`opensees_studio.services.results`)."""
    notes: list[str] = field(default_factory=list)
    """Bars divided before the run, and the solver's warnings."""
    _combined: tuple[dict[str, Any], list[str]] | None = field(default=None, repr=False)

    def _combinations(self) -> tuple[dict[str, Any], list[str]]:
        if self._combined is None:
            from opensees_studio.services.results_workbook import evaluate_combinations

            done, left_out = evaluate_combinations(self.project, self.results)
            self._combined = ({c.combination_name: c for c in done}, left_out)
        return self._combined

    def names(self) -> dict[str, list[str]]:
        """``{"cases": …, "combinations": …, "left_out": …}``: what :meth:`table` accepts.

        ``left_out`` are the combinations some case of which was not solved.
        """
        combinations, left_out = self._combinations()
        cases = [c.name or str(c.id) for c in self.project.analyses if c.id in self.results]
        return {"cases": cases, "combinations": list(combinations), "left_out": left_out}

    def result(self, name: int | str) -> Any:
        """The result object of a case (its id or name) or of a combination (its name)."""
        for case in self.project.analyses:
            if name in (case.id, case.name) and case.id in self.results:
                return self.results[case.id]
        combinations, _left = self._combinations()
        if name in combinations:
            return combinations[str(name)]
        known = self.names()
        raise ApiError(
            f"No results for {name!r}. There are: "
            f"{', '.join([*known['cases'], *known['combinations']]) or 'none'}."
        )

    def tables(self, name: int | str) -> dict[str, ResultTable]:
        """The result tables of a case or combination, by kind.

        ``disp``, ``reaction``, ``force`` (member end forces, local axes), ``storey``,
        ``cut``, ``wall``, ``modal``, ``modes``, ``torsion``, ``curve``: those it has.
        A combination gives the maximum and the minimum of each value.
        """
        from opensees_studio.services.reaction_totals import support_joints
        from opensees_studio.services.results_workbook import tables_of

        return tables_of(self.project, self.result(name), support_joints(self.project))

    def table(self, name: int | str, kind: str) -> ResultTable:
        """One of :meth:`tables`: its ``columns`` carry the units and ``rows`` the values."""
        found = self.tables(name)
        if kind not in found:
            raise ApiError(f"{name!r} has no table {kind!r}, only: {', '.join(found) or 'none'}.")
        return found[kind]

    def member_forces(self, name: int | str, element: int) -> dict[str, list[list[float]]]:
        """Internal forces along a member in a static case: component → ``[[x/L, value], …]``.

        ``N`` (tension positive), ``V2``, ``V3``, ``T``, ``M2``, ``M3``, in the model's
        units, with intermediate stations where the member is loaded.
        """
        from opensees_studio.services.element_forces import ForceComponent, element_force_curve
        from opensees_studio.services.results import StaticResults

        result = self.result(name)
        if not isinstance(result, StaticResults):
            raise ApiError(
                f"{name!r} is not a static case: use its 'force' table, which has the end forces."
            )
        out: dict[str, list[list[float]]] = {}
        for component in ForceComponent:
            curve = element_force_curve(self.project, result, element, component)
            if curve is not None:
                out[component.value] = [[float(s), float(v)] for s, v in zip(*curve, strict=True)]
        if not out:
            raise ApiError(f"Element {element} has no internal forces in {name!r}.")
        return out

    def node_history(self, name: int | str, node: int, kind: str = "disp") -> ResultTable:
        """Time history of a node in a transient case; ``kind``: ``disp``, ``vel``, ``accel``."""
        from opensees_studio.services.result_tables import HISTORY_KINDS, node_history_table
        from opensees_studio.services.results import TransientResults

        result = self.result(name)
        if not isinstance(result, TransientResults):
            raise ApiError(f"{name!r} is not a transient case.")
        if kind not in HISTORY_KINDS:
            raise ApiError(f"Unknown history {kind!r}: use {', '.join(HISTORY_KINDS)}.")
        if all(n.id != node for n in self.project.nodes):
            raise ApiError(f"No node with id {node}.")
        return node_history_table(result, node, kind, self.project)

    def reaction_totals(self) -> ReactionTotals:
        """ΣF and ΣM about the origin of every case and combination: the balance of the loads."""
        from opensees_studio.services.reaction_totals import reaction_totals
        from opensees_studio.services.results import ResponseSpectrumResults, StaticResults

        kept = {
            k: r
            for k, r in self.results.items()
            if isinstance(r, StaticResults | ResponseSpectrumResults)
        }
        return reaction_totals(self.project, kept)

    def steel_check(self) -> DesignReport:
        """Design → Steel Frame Check with the project's design settings.

        ``summary()``, ``failing`` and ``members`` (ratio, governing check, clause).
        """
        from opensees_studio.services.design_cache import steel_frame_report

        return steel_frame_report(self.project, self.results, self.project.design)

    def concrete_check(self) -> ConcreteReport:
        """Design → Concrete Frame Check with the project's design settings."""
        from opensees_studio.services.concrete_design import concrete_frame_check

        return concrete_frame_check(self.project, self.results, self.project.design)

    def export(self, path: str | Path, *, overwrite: bool = False, language: str = "en") -> Path:
        """Write a file in the format of its extension (:data:`EXPORT_FORMATS`).

        The report and the workbook carry the results; the other formats are the model.
        """
        target = Path(path)
        kind = target.suffix.lower()
        if kind not in EXPORT_FORMATS:
            raise ApiError(f"Unknown format {kind!r}. Use one of {', '.join(EXPORT_FORMATS)}.")
        if language not in ("en", "es"):
            raise ApiError("The report is in 'en' or 'es'.")
        if target.exists() and not overwrite:
            raise ApiError(f"{target} already exists.")
        target.parent.mkdir(parents=True, exist_ok=True)
        if kind == ".html":
            from opensees_studio.services.report import build_report
            from opensees_studio.services.report_layout import ReportOptions

            page = build_report(
                self.project, self.results, options=ReportOptions(language=language)
            )
            target.write_text(page, encoding="utf-8")
        elif kind in (".xlsx", ".ods"):
            from opensees_studio.services.results_workbook import workbook_sheets
            from opensees_studio.services.workbook import write_workbook

            combinations, left_out = self._combinations()
            sheets = workbook_sheets(
                self.project, self.results, list(combinations.values()), left_out=left_out
            )
            write_workbook(sheets, target)
        elif kind == ".py":
            from opensees_studio import __version__
            from opensees_studio.services.opensees_script import export_script

            text = export_script(self.project, version=__version__, filename=target.name)
            target.write_text(text, encoding="utf-8")
        elif kind == ".s2k":
            from opensees_studio.services.sap2000_text import export_s2k

            export_s2k(self.project, target)
        else:
            from opensees_studio.services.ifc_export import export_ifc

            try:
                export_ifc(self.project, target)
            except ImportError as exc:
                raise ApiError("Writing IFC needs ifcopenshell (the 'gui' extra).") from exc
        return target
