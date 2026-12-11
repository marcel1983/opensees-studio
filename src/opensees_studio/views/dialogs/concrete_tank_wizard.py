"""Concrete Tank Wizard: a rectangular reinforced concrete tank on the ground (ACI 350-20).

Two pages: the tank (plan, cells, walls, slabs and mesh), and the materials,
the ground and the loads. A wireframe preview on the side follows every field.

Everything it builds comes from :mod:`opensees_studio.core.tanks.concrete`; the
wizard is fields, the preview and their translation into a
:class:`~opensees_studio.core.tanks.concrete.ConcreteTankSpec` and
:class:`~opensees_studio.core.tanks.concrete.ConcreteTankLoads`. The caller
plans and inserts the result, so cancelling leaves nothing behind. Given a
``planner``, the last page plans the tank as the fields stand and shows what
the project would gain, or why it cannot be built.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace

from PySide6.QtWidgets import QCheckBox, QFormLayout, QLabel, QSpinBox, QWidget

from opensees_studio.core.number_format import format_number
from opensees_studio.core.tanks.concrete import (
    CONCRETE_TANK_GROUP_COLOURS,
    ConcreteTankError,
    ConcreteTankLoads,
    ConcreteTankPlan,
    ConcreteTankSpec,
    tank_outline,
)
from opensees_studio.core.units import UnitSystem, length_scale
from opensees_studio.views.dialogs.parametric_wizard import (
    CompletablePage,
    ParametricWizard,
    check_text,
    closing_note,
    number_field,
)
from opensees_studio.views.dialogs.wireframe_preview import WireframePreview
from opensees_studio.views.i18n import tr

#: What plans the tank the fields describe.
Planner = Callable[[ConcreteTankSpec, ConcreteTankLoads], ConcreteTankPlan]


class ConcreteTankPreview(WireframePreview):
    """An isometric wireframe of the walls and slabs of the tank."""

    def set_tank(self, spec: ConcreteTankSpec | None) -> None:
        """Draw the outline of ``spec``; None clears the preview."""
        if spec is None:
            self.clear()
            return
        nodes: list[SimpleNamespace] = []
        elements: list[SimpleNamespace] = []
        members: dict[str, list[int]] = {}
        for group, start, end in tank_outline(spec):
            a, b = len(nodes) + 1, len(nodes) + 2
            nodes += [SimpleNamespace(id=a, coords=start), SimpleNamespace(id=b, coords=end)]
            elements.append(SimpleNamespace(id=len(elements) + 1, nodes=(a, b)))
            members.setdefault(group, []).append(len(elements))
        self.set_members(nodes, elements, members, CONCRETE_TANK_GROUP_COLOURS, origin=spec.origin)


class ConcreteTankWizard(ParametricWizard):
    """Collects a rectangular concrete tank's geometry, materials and loads."""

    def __init__(
        self,
        *,
        units: UnitSystem = UnitSystem.SI_M_N,
        planner: Planner | None = None,
        parent: QWidget | None = None,
    ) -> None:
        preview = ConcreteTankPreview()
        super().__init__(
            title="Concrete Tank Wizard",
            topic="define.concrete_tank",
            units=units,
            preview=preview,
            parent=parent,
        )
        self._preview = preview
        self._planner = planner
        self._error = ""
        self._plan_error = ""
        self._metres = length_scale(units, UnitSystem.SI_M_N)
        self._build_geometry_page()
        self._build_loads_page()
        self.add_pages((self._page_geometry, self._page_loads))
        self._refresh()
        self.currentIdChanged.connect(lambda _id: self._refresh_plan())
        self.resize(880, 660)

    # ── pages ───────────────────────────────────────────────────────
    def _build_geometry_page(self) -> None:
        page = CompletablePage()
        page.complete_check = lambda: not self._error
        page.setTitle("Tank")
        page.setSubTitle("The plan, the cells, the walls, the slabs and the mesh.")
        form = QFormLayout(page)
        self._length = self.length_field(12.0)
        self._length.setToolTip("Along X, between the centre lines of the outer walls.")
        self._width = self.length_field(8.0)
        self._width.setToolTip("Along Y, between the centre lines of the outer walls.")
        self._height = self.length_field(4.0)
        self._height.setToolTip(
            "From the middle of the bottom slab to the middle of the roof slab (or the top "
            "of the walls of an open tank)."
        )
        self._depth = self.length_field(3.5)
        self._depth.setToolTip(
            "Depth of the liquid at its highest level, from the middle of the bottom slab."
        )
        self._cells_x = QSpinBox()
        self._cells_x.setRange(1, 20)
        self._cells_x.setToolTip("Cells along X: one partition wall parallel to Y between two.")
        self._cells_y = QSpinBox()
        self._cells_y.setRange(1, 20)
        self._cells_y.setToolTip("Cells along Y: one partition wall parallel to X between two.")
        self._wall = self.length_field(0.30)
        self._partition = self.length_field(0.25)
        self._bottom = self.length_field(0.35)
        self._covered = QCheckBox("Roof slab")
        self._covered.setChecked(True)
        self._covered.setToolTip("Unticked, the tank is open at the top.")
        self._roof = self.length_field(0.20)
        self._backfill = self.length_field(0.0)
        self._backfill.setToolTip(
            "Height of the soil against the outer walls, from the middle of the bottom slab "
            "(0: the tank stands free on the ground)."
        )
        self._groundwater = self.length_field(0.0)
        self._groundwater.setToolTip(
            "Height of the highest ground water level, from the middle of the bottom slab "
            "(0: none); at or below the top of the backfill."
        )
        self._mesh = self.length_field(0.5)
        self._mesh.setToolTip(
            "The longest side of a shell. The walls, the partitions and the liquid level "
            "always fall on element edges; a finer mesh gives sharper moments at the corners "
            "and where the walls meet the slabs."
        )
        form.addRow("Length (X):", self._length)
        form.addRow("Width (Y):", self._width)
        form.addRow("Wall height:", self._height)
        form.addRow("Liquid depth:", self._depth)
        form.addRow("Cells along X:", self._cells_x)
        form.addRow("Cells along Y:", self._cells_y)
        form.addRow("Wall thickness:", self._wall)
        form.addRow("Partition thickness:", self._partition)
        form.addRow("Bottom slab thickness:", self._bottom)
        form.addRow(self._covered)
        form.addRow("Roof slab thickness:", self._roof)
        form.addRow("Backfill height:", self._backfill)
        form.addRow("Ground water level:", self._groundwater)
        form.addRow("Mesh size:", self._mesh)
        self._geometry_summary = QLabel()
        form.addRow(closing_note(self._geometry_summary))
        for field in (
            self._length,
            self._width,
            self._height,
            self._depth,
            self._wall,
            self._partition,
            self._bottom,
            self._roof,
            self._backfill,
            self._groundwater,
            self._mesh,
        ):
            field.valueChanged.connect(self._refresh)
        for spin in (self._cells_x, self._cells_y):
            spin.valueChanged.connect(self._refresh)
        self._covered.toggled.connect(self._refresh)
        self._page_geometry = page

    def _build_loads_page(self) -> None:
        page = CompletablePage()
        page.complete_check = lambda: not self._plan_error
        page.setTitle("Materials and loads")
        page.setSubTitle("The concrete, the liquid, the ground, the backfill and the roof.")
        form = QFormLayout(page)
        self._fc = number_field(28.0, minimum=10.0, maximum=120.0, step=1.0, suffix="MPa")
        self._fc.setToolTip(
            "Specified compressive strength f'c. The plate modulus is Ec = 4700 √f'c "
            "(ACI 318-19 19.2.2.1), Poisson's ratio 0.2."
        )
        self._gamma_c = number_field(24.0, minimum=0.0, maximum=100.0, step=0.5, suffix="kN/m³")
        self._gamma_c.setToolTip("Unit weight of the reinforced concrete, for the self weight.")
        self._gamma_w = number_field(9.81, minimum=1.0, maximum=100.0, step=0.1, suffix="kN/m³")
        self._gamma_w.setToolTip(
            "Unit weight of the liquid: 9.81 for water, more for sludge or brine."
        )
        self._ks = number_field(20000.0, minimum=1.0, maximum=1e9, step=1000.0, suffix="kN/m³")
        self._ks.setToolTip(
            "Modulus of subgrade reaction under the bottom slab (Winkler springs per area, "
            "vertical). Take it from the geotechnical report."
        )
        self._roof_dead = number_field(0.0, minimum=0.0, maximum=1e4, step=0.5, suffix="kN/m²")
        self._roof_dead.setToolTip(
            "Superimposed dead load on the roof (finishes, fill), in the DEAD case."
        )
        self._roof_live = number_field(1.0, minimum=0.0, maximum=1e4, step=0.5, suffix="kN/m²")
        self._roof_live.setToolTip("Live load on the roof, its own case LIVE ROOF.")
        form.addRow("f'c:", self._fc)
        form.addRow("Concrete unit weight:", self._gamma_c)
        form.addRow("Liquid unit weight:", self._gamma_w)
        form.addRow("Subgrade modulus:", self._ks)
        form.addRow("Roof dead load:", self._roof_dead)
        self._gamma_s = number_field(18.0, minimum=0.0, maximum=100.0, step=0.5, suffix="kN/m³")
        self._gamma_s.setToolTip("Unit weight of the backfill above the ground water.")
        self._gamma_sat = number_field(20.0, minimum=0.0, maximum=100.0, step=0.5, suffix="kN/m³")
        self._gamma_sat.setToolTip(
            "Saturated unit weight of the backfill below the ground water (its buoyant weight "
            "is this less 9.81)."
        )
        self._k0 = number_field(0.5, minimum=0.0, maximum=5.0, step=0.05)
        self._k0.setToolTip(
            "Lateral earth pressure coefficient. At rest (K0 = 1 - sin φ' for a normally "
            "consolidated soil) since the walls of a tank do not yield; take it from the "
            "geotechnical report."
        )
        self._surcharge = number_field(0.0, minimum=0.0, maximum=1e4, step=1.0, suffix="kN/m²")
        self._surcharge.setToolTip("Uniform load on the ground around the tank, times K0.")
        form.addRow("Roof live load:", self._roof_live)
        form.addRow("Soil unit weight:", self._gamma_s)
        form.addRow("Saturated soil unit weight:", self._gamma_sat)
        form.addRow("Earth pressure coefficient K0:", self._k0)
        self._flotation = number_field(1.25, minimum=1.0, maximum=5.0, step=0.05)
        self._flotation.setToolTip(
            "Least weight of the empty tank over the ground water uplift. ACI 350-20 gives no "
            "factor; 1.25 is a usual one in practice."
        )
        form.addRow("Surcharge:", self._surcharge)
        form.addRow("Flotation safety factor:", self._flotation)
        self._loads_summary = QLabel()
        form.addRow(closing_note(self._loads_summary))
        for field in (
            self._fc,
            self._gamma_c,
            self._gamma_w,
            self._ks,
            self._roof_dead,
            self._roof_live,
            self._gamma_s,
            self._gamma_sat,
            self._k0,
            self._surcharge,
            self._flotation,
        ):
            field.valueChanged.connect(self._refresh_plan)
        self._page_loads = page

    # ── behaviour ───────────────────────────────────────────────────
    def _refresh(self, *_args: object) -> None:
        covered = self._covered.isChecked()
        self._roof.setEnabled(covered)
        multicell = self._cells_x.value() * self._cells_y.value() > 1
        self._partition.setEnabled(multicell)
        if hasattr(self, "_roof_dead"):
            self._roof_dead.setEnabled(covered)
            self._roof_live.setEnabled(covered)
            buried = self._backfill.value() > 0.0
            self._flotation.setEnabled(self._groundwater.value() > 0.0)
            for field in (self._gamma_s, self._gamma_sat, self._k0, self._surcharge):
                field.setEnabled(buried)
        try:
            spec = self.spec()
            spec.check()
        except ConcreteTankError as exc:
            self._error = str(exc)
            self._geometry_summary.setText(check_text(self._error))
            self._preview.set_tank(None)
        else:
            self._error = ""
            self._preview.set_tank(spec)
            self._geometry_summary.setText(
                tr(
                    "<b>{volume} m³</b> of liquid in {cells} cell(s), about {shells} shells."
                ).format(
                    volume=format_number(spec.capacity(self._metres)),
                    cells=spec.cells,
                    shells=spec.shell_count(),
                )
            )
        self._page_geometry.completeChanged.emit()
        self._refresh_plan()

    def _refresh_plan(self, *_args: object) -> None:
        """Plan the tank as the fields stand, when the last page is the one in sight."""
        if not hasattr(self, "_page_loads"):
            return
        self._plan_error = ""
        text = ""
        if self._planner is not None and not self._error and self.currentPage() is self._page_loads:
            planner = self._planner
            text, self._plan_error = self.dry_run(
                lambda: planner(self.spec(), self.loads()),
                self._plan_summary,
                cannot="Cannot create the tank:",
            )
        self._loads_summary.setText(text)
        self._page_loads.completeChanged.emit()

    def _plan_summary(self, plan: ConcreteTankPlan) -> str:
        model = plan.model
        summary = plan.summary
        return "<br>".join(
            [
                tr(
                    "<b>{nodes}</b> joints, <b>{shells}</b> shells, <b>{cases}</b> new load "
                    "cases and <b>{combinations}</b> combinations."
                ).format(
                    nodes=len(model.nodes),
                    shells=summary.shells,
                    cases=len(model.cases),
                    combinations=len(model.combinations),
                ),
                tr("Concrete: {concrete} kN; liquid, every cell full: {liquid} kN.").format(
                    concrete=format_number(summary.concrete_weight),
                    liquid=format_number(summary.water_weight),
                ),
                tr("Ec = {ec} MPa.").format(ec=format_number(summary.ec)),
                *self._flotation_lines(plan),
                "<i>"
                + tr(
                    "Combinations of ACI 350-20 9.2.1, tank full and empty, with their "
                    "service ones: Design → Concrete Tank Reinforcement."
                )
                + "</i>",
            ]
        )

    @staticmethod
    def _flotation_lines(plan: ConcreteTankPlan) -> list[str]:
        summary = plan.summary
        if summary.uplift <= 0.0:
            return []
        line = tr(
            "Flotation, tank empty: weight {weight} kN, uplift {uplift} kN, ratio <b>{ratio}</b>."
        ).format(
            weight=format_number(summary.empty_weight),
            uplift=format_number(summary.uplift),
            ratio=format_number(summary.flotation_ratio),
        )
        verdict = (
            tr("<b>Below the flotation safety factor {factor}</b>: the empty tank floats.")
            if summary.floats
            else tr("At least the flotation safety factor {factor}.")
        ).format(factor=format_number(summary.flotation_required))
        return [f"{line} {verdict}"]

    # ── results ─────────────────────────────────────────────────────
    def spec(self) -> ConcreteTankSpec:
        """The tank the fields describe (checked when it is built)."""
        return ConcreteTankSpec(
            length=self._length.value(),
            width=self._width.value(),
            wall_height=self._height.value(),
            water_depth=self._depth.value(),
            cells_x=self._cells_x.value(),
            cells_y=self._cells_y.value(),
            wall_thickness=self._wall.value(),
            partition_thickness=self._partition.value(),
            bottom_thickness=self._bottom.value(),
            roof_thickness=self._roof.value() if self._covered.isChecked() else 0.0,
            mesh_size=self._mesh.value(),
            backfill_height=self._backfill.value(),
            groundwater_height=self._groundwater.value(),
        )

    def loads(self) -> ConcreteTankLoads:
        """The materials, the ground and the roof loads."""
        covered = self._covered.isChecked()
        return ConcreteTankLoads(
            fc=self._fc.value(),
            concrete_unit_weight=self._gamma_c.value(),
            water_unit_weight=self._gamma_w.value(),
            subgrade_modulus=self._ks.value(),
            roof_dead=self._roof_dead.value() if covered else 0.0,
            roof_live=self._roof_live.value() if covered else 0.0,
            soil_unit_weight=self._gamma_s.value(),
            saturated_unit_weight=self._gamma_sat.value(),
            at_rest_coefficient=self._k0.value(),
            surcharge=self._surcharge.value(),
            flotation_safety_factor=self._flotation.value(),
        )


__all__ = ["ConcreteTankPreview", "ConcreteTankWizard"]
