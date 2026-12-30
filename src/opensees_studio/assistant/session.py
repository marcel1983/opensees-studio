"""What an AI assistant may do with a project: one method of :class:`Session` per tool.

The method's docstring and the descriptions of its parameters are what the assistant
reads, so they say what an engineer would need to be told: units, axes, order of work.
Three limits hold for every tool, whatever the assistant asks:

* files are read and written only inside the folder the user chose;
* nothing is overwritten unless the call says so;
* a project's custom Python blocks never run, and cannot be written from here (nor can
  ground motion records, which name a file to read).

No MCP import here (:mod:`~opensees_studio.assistant.server` does that) and no Qt.
"""

from __future__ import annotations

import json
import math
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field

from opensees_studio import api
from opensees_studio.core.combinations import fingerprint_matches, model_fingerprint
from opensees_studio.core.units import UnitSystem
from opensees_studio.services.persistence import PROJECT_FILE_SUFFIX, RUN_SNAPSHOT_SUFFIX
from opensees_studio.services.result_tables import ResultTable

#: Collections an assistant reads but does not write.
READ_ONLY_COLLECTIONS = frozenset({"custom_commands", "ground_motions"})

#: Rows, items or files in one answer unless the call asks for fewer.
MAX_ROWS = 200

#: Seconds a call waits for the solver before it answers "running"; clients give up on a
#: call that takes much longer than this.
WAIT_SECONDS = 40.0

#: Significant digits of the numbers in an answer.
DIGITS = 6

#: Below this part of the largest number of its table, a value is round-off: 0.
NOISE = 1e-12

INSTRUCTIONS = """\
OpenSees Studio is a structural analysis and design program. These tools work on one
open project (.osmodel) at a time, inside the folder the user chose.

Order of work: new_project or open_project; build (create_building, create_warehouse, or
sections, nodes, elements and loads with add_section, add_items, add_load_case,
add_loads); add_code_combinations; check_model; run_analysis; get_results, check_design;
save_project. Tell the user what you assumed: loads, code, materials, supports.

Conventions:
- Every number is in the project's units (project_summary gives them), coherent: with
  SI_M_KN lengths are m, forces kN, stresses and pressures kPa, masses t.
- Z is up. A 2D model is in the X-Z plane, with y = 0 for every node.
- Node vectors have six slots, always: (X, Y, Z, RX, RY, RZ). A restraint is six booleans.
- add_loads takes global axes: gravity is negative Z. The loads stored in a pattern's
  element_loads are in each member's local axes.
- A mistake can be taken back with undo. Nothing reaches the disk before save_project.

If the user has the same file open in the application, tell them to open it again after
you save: the window does not reload by itself. Results and design checks are a
calculation aid; a qualified engineer has to review them, and you must say so when you
report that a structure complies.
"""

Collection = Annotated[
    str, Field(description="A list of the project: nodes, elements, sections, load_patterns…")
]
Ids = Annotated[list[int] | None, Field(description="Only these ids; all when left out.")]
Offset = Annotated[int, Field(ge=0, description="Rows to skip, for the next page.")]
Limit = Annotated[int, Field(ge=1, le=MAX_ROWS, description="Most rows in the answer.")]
FilePath = Annotated[str, Field(description="Path inside the project folder.")]
Fields = list[dict[str, Any]]


def _number(value: float) -> float | str:
    if not math.isfinite(value):
        return str(value)
    return float(f"{value:.{DIGITS}g}")


def _without_noise(rows: list[list[Any]]) -> list[list[Any]]:
    """``rows`` with 0 where a number is only the round-off of the others."""
    sizes = [abs(v) for row in rows for v in row if isinstance(v, float) and math.isfinite(v)]
    floor = max(sizes, default=0.0) * NOISE
    return [[0.0 if isinstance(v, float) and abs(v) < floor else v for v in row] for row in rows]


def _plain(value: Any) -> Any:
    """``value`` with its floats rounded, ready for JSON."""
    if isinstance(value, bool) or value is None or isinstance(value, int | str):
        return value
    if isinstance(value, float):
        return _number(value)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_plain(v) for v in value]
    return str(value)


class Session:
    """One assistant's conversation: the folder, the open project and its results."""

    def __init__(self, folder: str | Path, *, read_only: bool = False) -> None:
        self.folder = Path(folder).expanduser().resolve()
        self.read_only = read_only
        self._model: api.Model | None = None
        self._results: api.AnalysisRun | None = None
        self.lock = threading.RLock()
        """Held by the server during a call: one tool at a time touches the project."""
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._failure = ""

    # ── what the tools share ─────────────────────────────────────────
    def _path(self, path: str) -> Path:
        """``path`` inside the folder, links resolved; anything else is refused."""
        target = (self.folder / path).expanduser().resolve()
        if not target.is_relative_to(self.folder):
            raise api.ApiError(f"{path} is outside the project folder, {self.folder}.")
        return target

    def _shown(self, path: Path) -> str:
        return str(path.relative_to(self.folder)) if path.is_relative_to(self.folder) else str(path)

    def _open(self) -> api.Model:
        self._not_running()
        if self._model is None:
            raise api.ApiError("No project is open. Use open_project or new_project first.")
        return self._model

    def _not_running(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            raise api.ApiError("An analysis is running: wait with analysis_status, or cancel it.")

    def _can_replace(self, discard: bool) -> None:
        self._not_running()
        if self._model is not None and self._model.modified and not discard:
            raise api.ApiError(
                "The open project has changes that are not saved. Save it, or pass "
                "discard_changes=true if the user agrees to lose them."
            )

    def _writable(self, collection: str) -> None:
        if collection in READ_ONLY_COLLECTIONS:
            raise api.ApiError(f"{collection} can only be changed in the application.")

    def _writes_files(self) -> None:
        if self.read_only:
            raise api.ApiError("This connection is read-only: it writes no files.")

    def _run(self) -> api.AnalysisRun:
        """The results, for the model as it is now."""
        model = self._open()
        run = self._results
        if run is None:
            raise api.ApiError("There are no results. Use run_analysis first.")
        if not fingerprint_matches(model.project, model_fingerprint(run.project)):
            raise api.ApiError("The model changed after its analysis. Use run_analysis again.")
        if run.project != model.project:
            # Only what no result depends on changed: combinations, design settings.
            self._results = run = api.AnalysisRun(
                model.project.model_copy(deep=True), run.results, run.notes
            )
        return run

    def _table(
        self,
        table: ResultTable,
        ids: Sequence[int] | None,
        sort_by: str | None,
        offset: int,
        limit: int,
    ) -> dict[str, Any]:
        rows = table.rows
        if ids is not None:
            wanted = set(ids)
            rows = [r for r in rows if r and r[0] in wanted]
        if sort_by is not None:
            if sort_by not in table.columns:
                raise api.ApiError(f"No column {sort_by!r}, only: {', '.join(table.columns)}.")
            k = table.columns.index(sort_by)

            def size(row: list[Any]) -> float:
                value = row[k] if k < len(row) else None
                return -abs(value) if isinstance(value, int | float) else math.inf

            rows = sorted(rows, key=size)
        return {
            "title": table.title,
            "columns": table.columns,
            "rows": _plain(_without_noise(rows)[offset : offset + limit]),
            "total_rows": len(rows),
            "notes": table.notes,
        }

    # ── files ────────────────────────────────────────────────────────
    def list_projects(self) -> dict[str, Any]:
        """List the OpenSees Studio projects (.osmodel) in the user's folder."""
        found = sorted(
            p
            for p in self.folder.rglob(f"*{PROJECT_FILE_SUFFIX}")
            if not p.name.endswith(RUN_SNAPSHOT_SUFFIX) and p.resolve().is_relative_to(self.folder)
        )
        return {
            "folder": str(self.folder),
            "read_only": self.read_only,
            "projects": [self._shown(p) for p in found[:MAX_ROWS]],
            "total": len(found),
        }

    def open_project(
        self,
        path: FilePath,
        discard_changes: Annotated[
            bool, Field(description="Lose the unsaved changes of the project that is open.")
        ] = False,
    ) -> dict[str, Any]:
        """Open a project of the folder. Results stored beside it come along if still current."""
        self._can_replace(discard_changes)
        model = api.open_model(self._path(path))
        self._model, self._results = model, model.stored_run()
        out = self.project_summary()
        out["notes"] = [*model.notes, *(self._results.notes if self._results else [])]
        return out

    def new_project(
        self,
        name: Annotated[str, Field(description="The structure's name.")],
        units: Annotated[
            Literal[tuple(u.name for u in UnitSystem)],  # type: ignore[valid-type]
            Field(description="Unit system of every number of the project."),
        ] = "SI_M_KN",
        dimensions: Annotated[
            Literal[2, 3], Field(description="3, or 2 for a plane frame in X-Z.")
        ] = 3,
        discard_changes: Annotated[
            bool, Field(description="Lose the unsaved changes of the project that is open.")
        ] = False,
    ) -> dict[str, Any]:
        """Start an empty project with the default steels and concretes. It has no file yet."""
        self._can_replace(discard_changes)
        self._model = api.new_model(name, units=units, dimensions=dimensions)
        self._results = None
        out = self.project_summary()
        out["materials"] = [m.name for m in self._model.project.materials]
        return out

    def save_project(
        self,
        path: Annotated[
            str | None, Field(description="New .osmodel file in the folder; its own when left out.")
        ] = None,
        overwrite: Annotated[
            bool,
            Field(description="Replace a file that exists or changed meanwhile; ask the user."),
        ] = False,
    ) -> dict[str, Any]:
        """Save the project to its file, or to a new one."""
        model = self._open()
        self._writes_files()
        target = self._path(path) if path is not None else None
        return {"saved": self._shown(model.save(target, overwrite=overwrite))}

    def project_summary(self) -> dict[str, Any]:
        """What the open project has: units, extents, counts, cases, combinations, results."""
        model = self._open()
        out: dict[str, Any] = _plain(model.summary())
        if model.path is not None:
            out["path"] = self._shown(model.path)
        combinations = out["combinations"]
        out["combinations"], out["total_combinations"] = combinations[:MAX_ROWS], len(combinations)
        out["results_for"] = self._results.names()["cases"] if self._results else []
        return out

    # ── the model ────────────────────────────────────────────────────
    def describe_items(
        self,
        collection: Annotated[
            str | None, Field(description="A list of the project; left out, names them all.")
        ] = None,
        type: Annotated[str | None, Field(description="One of the types of that list.")] = None,
    ) -> dict[str, Any]:
        """The fields of the items add_items and update_items take, as a JSON Schema.

        Call it before writing a kind of item for the first time.
        """
        if collection is None:
            return {
                name: types
                for name, types in api.collections().items()
                if name not in READ_ONLY_COLLECTIONS
            }
        types = api.collections().get(collection, [])
        if type is None and len(types) > 1:
            return {"types": types}
        return api.schema(collection, type)

    def get_items(
        self, collection: Collection, ids: Ids = None, offset: Offset = 0, limit: Limit = 50
    ) -> dict[str, Any]:
        """Read nodes, elements, sections, load patterns or any other list of the project."""
        items = self._open().items(collection, ids)
        return {"items": _plain(items[offset : offset + limit]), "total": len(items)}

    def add_items(
        self,
        collection: Collection,
        items: Annotated[
            Fields, Field(description="Their fields; without id, the next free one is given.")
        ],
    ) -> dict[str, Any]:
        """Add nodes, elements, sections, cases… All of them, or none if one is wrong.

        A node: {"coords": [x, y, z], "restraint": [true, true, true, false, false, false]}.
        A frame member: {"type": "ElasticBeamColumn", "nodes": [1, 2], "section_id": 1}.
        """
        self._writable(collection)
        return {"ids": self._open().add(collection, items)}

    def update_items(
        self,
        collection: Collection,
        items: Annotated[
            Fields, Field(description="Each one with its id and only the fields to change.")
        ],
    ) -> dict[str, Any]:
        """Change existing items. A field is replaced whole, so give a list complete."""
        self._writable(collection)
        return {"ids": self._open().update(collection, items)}

    def remove_items(
        self, collection: Collection, ids: Annotated[list[int], Field(min_length=1)]
    ) -> dict[str, Any]:
        """Delete items; refused while something else refers to them."""
        self._writable(collection)
        return {"removed": self._open().remove(collection, ids)}

    def undo(self) -> dict[str, Any]:
        """Take back the last change to the project."""
        model = self._open()
        done = model.undo()
        return {"undone": done, "counts": model.summary()["counts"]}

    def find_steel_shapes(
        self, search: Annotated[str, Field(description="Part of the name: W14, HSS6X6, L4X4.")]
    ) -> list[str]:
        """Names of the AISC v16 shapes that contain a text."""
        return api.steel_shapes(search, limit=MAX_ROWS)

    def add_section(
        self,
        shape: Annotated[
            str | None, Field(description="AISC shape, W14X48. Or give width and depth.")
        ] = None,
        width: Annotated[float | None, Field(description="Of a solid rectangle.")] = None,
        depth: Annotated[
            float | None, Field(description="Of a solid rectangle, vertical in a beam.")
        ] = None,
        material: Annotated[
            str | None,
            Field(description="Name of a project material: A992 or 4000Psi by default."),
        ] = None,
    ) -> dict[str, Any]:
        """Add a frame section: an AISC steel shape, or a solid rectangle (concrete)."""
        model = self._open()
        if shape is not None:
            section = model.add_steel_section(shape, material=material or "A992")
        elif width is not None and depth is not None:
            section = model.add_rectangular_section(width, depth, material=material or "4000Psi")
        else:
            raise api.ApiError("Give an AISC shape, or the width and the depth of a rectangle.")
        return {"section_id": section, "name": model.project.section(section).name}

    def add_load_case(
        self,
        name: Annotated[
            str, Field(description="DEAD, LIVE, ROOF LIVE, SNOW, WIND X, EQ X… or another.")
        ],
        self_weight: Annotated[
            float, Field(description="Times the members' own weight: 1 for the dead load.")
        ] = 0.0,
    ) -> dict[str, int]:
        """Add a linear static case with its own, empty load pattern."""
        return self._open().add_load_case(name, self_weight=self_weight)

    def add_loads(
        self,
        pattern: Annotated[int, Field(description="Load pattern id (add_load_case gives it).")],
        elements: Annotated[
            list[int] | None, Field(description="Frame members that take line_load.")
        ] = None,
        line_load: Annotated[
            list[float] | None,
            Field(description="(qx, qy, qz) per length, global axes; gravity is -qz."),
        ] = None,
        nodes: Annotated[list[int] | None, Field(description="Nodes that take forces.")] = None,
        forces: Annotated[
            list[float] | None, Field(description="(Fx, Fy, Fz, Mx, My, Mz), global axes.")
        ] = None,
    ) -> dict[str, int]:
        """Add a uniform load on members, or forces on nodes, to a load pattern."""
        model = self._open()
        if elements and line_load is not None and not (nodes or forces):
            return {"members": model.add_line_load(pattern, elements, line_load)}
        if nodes and forces is not None and not (elements or line_load):
            return {"nodes": model.add_joint_load(pattern, nodes, forces)}
        raise api.ApiError("Give elements with line_load, or nodes with forces.")

    def add_code_combinations(
        self,
        code: Annotated[
            Literal["asce7_lrfd", "asce7_asd", "en1990", "tbdy", "rnc07", "nscm"],
            Field(description="rnc07 and nscm are Nicaragua's; tbdy is Turkey's."),
        ],
        roles: Annotated[
            dict[str, list[int]] | None,
            Field(description="D, L, Lr, S, R, W, E to case ids; by the cases' names if absent."),
        ] = None,
    ) -> dict[str, Any]:
        """Generate the load combinations of a design code from the load cases."""
        names = self._open().add_code_combinations(code, roles)
        return {"added": names[:MAX_ROWS], "total": len(names)}

    def create_building(
        self,
        spans_x: Annotated[list[float], Field(description="Bay widths along X.")],
        spans_y: Annotated[list[float], Field(description="Bay widths along Y.")],
        storey_heights: Annotated[list[float], Field(description="From the base upwards.")],
        frame: Annotated[Literal["steel", "concrete"], Field(description="Material.")] = "steel",
        base: Annotated[Literal["fixed", "pinned"], Field(description="Supports.")] = "fixed",
        loads: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Loads per area, positive down, in project units: code (rnc07, nscm, "
                    "asce7_lrfd, asce7_asd), floor_dead, roof_dead, floor_live, roof_live, "
                    "floor_live_seismic, roof_live_seismic (the part that is seismic mass), and "
                    "seismic: {method: rnc07|nscm|asce7, reduction, importance_class; a0 [g] and "
                    "soil for rnc07 (I-III) and nscm (A-D); sds, sd1, importance for asce7}."
                )
            ),
        ] = None,
        sections: Annotated[
            dict[str, int] | None,
            Field(description="Section ids of column, beam_x, beam_y; defaults when absent."),
        ] = None,
    ) -> dict[str, Any]:
        """Add a regular multi-storey frame, with its floor loads, earthquake and combinations."""
        model = self._open()
        spec = {
            "spans_x": spans_x,
            "spans_y": spans_y,
            "storey_heights": storey_heights,
            "frame": frame,
            "base": base,
        }
        notes = model.create_building(spec, loads, sections=sections)
        return {"notes": notes, "counts": model.summary()["counts"]}

    def create_warehouse(
        self,
        span: Annotated[float, Field(description="Width of one nave.")],
        eave_height: Annotated[float, Field(description="Height at the eave.")],
        frame_spacing: Annotated[float, Field(description="Between portal frames.")],
        n_frames: Annotated[int, Field(description="Portal frames.")],
        options: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Other fields: n_naves, roof (gable, mono), slope (0.1 is 10 %), support "
                    "(pinned, fixed), purlin_spacing, girt_spacing (0: no girts), "
                    "roof_structure (rafter, truss), truss_depth, truss_type, roof_bracing, "
                    "wall_bracing, end_wall_column_spacing, purlin_sag_rods, overhang."
                )
            ),
        ] = None,
        loads: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Loads per area, positive down, in project units: code (rnc07, nscm, "
                    "asce7_lrfd, asce7_asd, en1990), roof_dead, roof_live, midspan_point, "
                    "wind: {method: rnc07|asce7|en1991, speed [m/s], exposure (R1-R4; B-D; "
                    "0-IV), topography (T1-T5, rnc07)}, seismic: {method, a0 [g], soil, "
                    "reduction, sds}, snow: {method: ash|asce7|en1991, ground}."
                )
            ),
        ] = None,
        sections: Annotated[
            dict[str, int] | None,
            Field(description="Section ids of column, rafter, purlin, brace…"),
        ] = None,
    ) -> dict[str, Any]:
        """Add a steel warehouse, with its roof loads, wind, earthquake and combinations."""
        model = self._open()
        spec = {
            **(options or {}),
            "span": span,
            "eave_height": eave_height,
            "frame_spacing": frame_spacing,
            "n_frames": n_frames,
        }
        notes = model.create_warehouse(spec, loads, sections=sections)
        return {"notes": notes, "counts": model.summary()["counts"]}

    # ── checking and solving ─────────────────────────────────────────
    def check_model(self) -> dict[str, Any]:
        """Look for what would spoil an analysis: no supports, loose parts, mechanisms."""
        report = self._open().check()
        return {
            "summary": report.summary(),
            "findings": [
                {
                    "severity": f.severity.value,
                    "message": f.message,
                    "hint": f.hint,
                    "nodes": list(f.node_ids[:20]),
                    "elements": list(f.element_ids[:20]),
                }
                for f in report.findings[:MAX_ROWS]
            ],
        }

    def run_analysis(
        self,
        cases: Annotated[
            list[int | str] | None, Field(description="Case ids or names; all when left out.")
        ] = None,
        save_results: Annotated[
            bool,
            Field(
                description="Also save the project and keep the results beside it, so that the "
                "application shows them when it opens the file."
            ),
        ] = False,
    ) -> dict[str, Any]:
        """Solve the load cases. A long one answers "running": then use analysis_status."""
        with self.lock:
            model = self._open()
            if save_results:
                self._writes_files()
            self._failure, self._results = "", None
            self._cancel.clear()

            def work() -> None:
                try:
                    self._results = model.analyze(cases, store=save_results, cancel=self._cancel)
                except Exception as exc:  # reported by analysis_status, in the caller's thread
                    self._failure = str(exc) or type(exc).__name__

            self._thread = threading.Thread(target=work, daemon=True)
            self._thread.start()
        return self.analysis_status()

    def analysis_status(
        self,
        cancel: Annotated[bool, Field(description="Stop the solver instead of waiting.")] = False,
    ) -> dict[str, Any]:
        """Wait for the analysis that is running, or say how the last one ended."""
        if self._thread is None:
            raise api.ApiError("No analysis was started. Use run_analysis.")
        if cancel:
            self._cancel.set()
        self._thread.join(WAIT_SECONDS)
        if self._thread.is_alive():
            return {"status": "running"}
        if self._failure:
            return {"status": "failed", "message": self._failure}
        if self._results is None:
            return {"status": "discarded"}
        names = self._results.names()
        return {
            "status": "finished",
            "cases": names["cases"],
            "combinations": len(names["combinations"]),
            "combinations_left_out": names["left_out"][:20],
            "notes": self._results.notes,
        }

    def close(self) -> None:
        """The assistant left: do not leave a solver behind."""
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(15.0)

    def get_results(
        self,
        name: Annotated[str, Field(description="A case or a combination, by name.")],
        table: Annotated[
            str,
            Field(
                description="disp, reaction, force (member end forces), storey, modal, modes, "
                "curve, cut, wall, torsion: the ones the result has."
            ),
        ] = "reaction",
        ids: Annotated[
            list[int] | None, Field(description="Only these nodes or elements (first column).")
        ] = None,
        sort_by: Annotated[
            str | None, Field(description="A column: the largest absolute values first.")
        ] = None,
        offset: Offset = 0,
        limit: Limit = 50,
    ) -> dict[str, Any]:
        """A table of results. Combinations give the maximum and the minimum of each value."""
        return self._table(self._run().table(name, table), ids, sort_by, offset, limit)

    def member_forces(
        self,
        name: Annotated[str, Field(description="A static case, by name.")],
        element: Annotated[int, Field(description="Element id.")],
    ) -> dict[str, Any]:
        """Axial force, shears, torsion and moments along a member, as [x/L, value] pairs."""
        found = self._run().member_forces(name, element)
        return {component: _plain(_without_noise(pairs)) for component, pairs in found.items()}

    def reaction_totals(self, offset: Offset = 0, limit: Limit = 50) -> dict[str, Any]:
        """Sum of the reactions of each case and combination: compare it with the loads."""
        totals = self._run().reaction_totals()
        rows = [
            {"name": r.name, "bound": r.bound, "Fx,Fy,Fz,Mx,My,Mz": _plain(r.values)}
            for r in totals.rows
        ]
        return {
            "rows": rows[offset : offset + limit],
            "total_rows": len(rows),
            "notes": totals.notes,
        }

    def check_design(
        self,
        material: Annotated[
            Literal["steel", "concrete"],
            Field(description="steel: AISC 360 (AISI S100 if cold formed); concrete: ACI 318."),
        ],
        failing_only: Annotated[bool, Field(description="Only members over the limit.")] = False,
        limit: Limit = 30,
    ) -> dict[str, Any]:
        """Check the members with the project's design settings, the worst first."""
        run = self._run()
        report: Any = run.steel_check() if material == "steel" else run.concrete_check()
        members = report.failing if failing_only else report.members
        members = sorted(members, key=lambda m: -m.ratio)
        return {
            "summary": report.summary(),
            "members": [
                {
                    "element": m.element_id,
                    "section": getattr(m, "shape", "") or getattr(m, "section", ""),
                    "status": m.status,
                    "ratio": _number(m.ratio),
                    "check": m.check,
                    "clause": getattr(m, "equation", "") or getattr(m, "clause", ""),
                    "combination": m.load_set,
                    "notes": m.notes[:3],
                }
                for m in members[:limit]
            ],
            "total": len(members),
            "notes": report.notes[:20],
        }

    def material_quantities(self) -> dict[str, Any]:
        """Length [m], volume [m³] and mass [kg] of each material and section."""
        found = self._open().quantities()
        return {
            "rows": [
                {
                    "kind": r.kind,
                    "material": r.material,
                    "section": r.section,
                    "count": r.count,
                    "length_m": _number(r.length),
                    "volume_m3": _number(r.volume),
                    "mass_kg": _number(r.mass) if r.mass is not None else None,
                }
                for r in found.rows[:MAX_ROWS]
            ],
            "notes": found.notes,
        }

    def export_file(
        self,
        path: Annotated[
            str,
            Field(
                description="File in the folder; its extension is the format: .html (report), "
                ".xlsx or .ods (results workbook), .py (OpenSeesPy), .s2k, .ifc."
            ),
        ],
        language: Annotated[Literal["en", "es"], Field(description="Of the report.")] = "en",
        overwrite: Annotated[bool, Field(description="Replace an existing file.")] = False,
    ) -> dict[str, Any]:
        """Write the calculation report, the results workbook or the model in another format."""
        model = self._open()
        self._writes_files()
        target = self._path(path)
        source: Any = self._run() if self._results is not None else model
        written = source.export(target, language=language, overwrite=overwrite)
        return {
            "written": self._shown(written),
            "with_results": self._results is not None,
        }


def as_text(value: Any) -> str:
    """An answer as compact JSON."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
