"""Curved member wizard: an arch or a beam curved in plan, from a few numbers.

The geometry lives in :mod:`opensees_studio.core.curved_frames`; this is fields, a
sketch, a live summary and their translation into a
:class:`~opensees_studio.core.curved_frames.CurvedMemberSpec`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from PySide6.QtWidgets import QComboBox, QFormLayout, QLabel, QSpinBox, QWidget

from opensees_studio.core.curved_frames import (
    CurvedMemberError,
    CurvedMemberSpec,
    build_curved_member,
    span_rise,
)
from opensees_studio.core.number_format import format_number
from opensees_studio.core.units import UnitSystem
from opensees_studio.views.dialogs.parametric_wizard import (
    CompletablePage,
    ParametricWizard,
    check_text,
    closing_note,
    number_field,
)
from opensees_studio.views.dialogs.wireframe_preview import WireframePreview
from opensees_studio.views.dialogs.wizard_sections import chosen_section, new_section_combo
from opensees_studio.views.i18n import tr

FORMS = (("Circular arc", "circular"), ("Parabola", "parabolic"))
PLANES = (
    ("Arch in elevation, along X (XZ)", "XZ"),
    ("Arch in elevation, along Y (YZ)", "YZ"),
    ("Curved in plan (XY)", "XY"),
)
SUPPORTS = (
    ("Pinned (free to rotate in the plane of the curve)", "pinned"),
    ("Fixed", "fixed"),
    ("None", "free"),
)
SPAN_AND_RISE, RADIUS_AND_ANGLE = 0, 1


class CurvedMemberWizard(ParametricWizard):
    """Collects a :class:`CurvedMemberSpec` (minus the section, when it is to be created)."""

    def __init__(
        self,
        sections: Sequence[Any],
        *,
        ndm: int,
        units: UnitSystem = UnitSystem.SI_M_N,
        parent: QWidget | None = None,
    ) -> None:
        self._preview = WireframePreview()
        super().__init__(
            title="Curved Member Wizard",
            topic="define.curved_member",
            units=units,
            preview=self._preview,
            parent=parent,
        )
        self._ndm = ndm
        self.add_pages([self._geometry_page(), self._member_page(sections)])
        self._refresh()

    # ── pages ───────────────────────────────────────────────────────
    def _geometry_page(self) -> CompletablePage:
        page = CompletablePage()
        page.complete_check = lambda: self._problem() is None
        page.setTitle("Geometry")
        page.setSubTitle("An arch, or a beam curved in plan, as straight pieces on the curve.")
        form = QFormLayout(page)

        self._plane = QComboBox()
        for label, code in PLANES[:1] if self._ndm == 2 else PLANES:
            self._plane.addItem(tr(label), userData=code)
        self._form = QComboBox()
        for label, code in FORMS:
            self._form.addItem(tr(label), userData=code)
        self._given = QComboBox()
        self._given.addItems([tr("Span and rise"), tr("Radius and angle")])
        self._span = self.length_field(12.0)
        self._rise = self.length_field(3.0)
        self._radius = self.length_field(7.5)
        self._angle = number_field(90.0, minimum=0.0, maximum=359.0, step=5.0, suffix="°")
        self._pieces = QSpinBox()
        self._pieces.setRange(3, 200)
        self._pieces.setValue(16)
        self._pieces.setToolTip(
            "Straight pieces the curve is divided into. AISC Design Guide 33 finds 10 to 20 "
            "enough for a semicircle."
        )
        form.addRow("Position:", self._plane)
        form.addRow("Form:", self._form)
        form.addRow("Given by:", self._given)
        form.addRow("Span:", self._span)
        form.addRow("Rise:", self._rise)
        form.addRow("Radius:", self._radius)
        form.addRow("Angle turned:", self._angle)
        form.addRow("Straight pieces:", self._pieces)
        self._summary = QLabel()
        form.addRow(closing_note(self._summary))

        for box in (self._span, self._rise, self._radius, self._angle, self._pieces):
            box.valueChanged.connect(self._refresh)
        for combo in (self._plane, self._form, self._given):
            combo.currentIndexChanged.connect(self._refresh)
        self._page = page
        return page

    def _member_page(self, sections: Sequence[Any]) -> CompletablePage:
        page = CompletablePage()
        page.setTitle("Section and supports")
        page.setSubTitle("The section of the member, its two ends and where it starts.")
        form = QFormLayout(page)
        self._section = new_section_combo(tr("Default elastic section (will be created)"), sections)
        if sections:
            self._section.setCurrentIndex(1)
        self._support = QComboBox()
        for label, code in SUPPORTS:
            self._support.addItem(tr(label), userData=code)
        self._origin = [
            number_field(0.0, minimum=-1e9, maximum=1e9, step=1.0, suffix=self._unit)
            for _ in range(3)
        ]
        form.addRow("Section:", self._section)
        form.addRow("Both ends:", self._support)
        for axis, box in zip("XYZ", self._origin, strict=True):
            form.addRow(f"{axis}₀:", box)
        if self._ndm == 2:
            self._origin[1].setEnabled(False)  # a 2D model lives in the plane y = 0
        form.addRow(
            closing_note(
                QLabel(
                    "An arch pushes its supports outwards: they must resist that thrust, or "
                    "a tie must join them. A beam curved in plan twists, so its ends need "
                    "torsional restraint."
                )
            )
        )
        return page

    # ── live summary ────────────────────────────────────────────────
    def _refresh(self) -> None:
        circular = self._form.currentData() == "circular"
        if not circular and self._given.currentIndex() != SPAN_AND_RISE:
            self._given.setCurrentIndex(SPAN_AND_RISE)  # comes back here
            return
        self._given.setEnabled(circular)
        by_span = self._given.currentIndex() == SPAN_AND_RISE
        for box, used in (
            (self._span, by_span),
            (self._rise, by_span),
            (self._radius, not by_span),
            (self._angle, not by_span),
        ):
            box.setEnabled(used)
        problem = self._problem()
        self._page.completeChanged.emit()
        if problem is not None:
            self._summary.setText(check_text(problem))
            self._preview.clear()
            return
        spec = self.spec(section_id=1)
        self._summary.setText(
            tr(
                "Span <b>{span} {unit}</b>, rise <b>{rise} {unit}</b>, <b>{length} {unit}</b> "
                "along the curve."
            ).format(
                span=format_number(spec.span),
                rise=format_number(spec.rise),
                length=format_number(spec.length()),
                unit=self._unit,
            )
        )
        member = build_curved_member(spec, ndm=3, ndf=6)
        self._preview.set_members(
            member.nodes,
            member.elements,
            {"member": [e.id for e in member.elements]},
            {"member": "#2563eb"},
            origin=spec.origin,
        )

    def _problem(self) -> str | None:
        try:
            self.spec(section_id=1)
        except CurvedMemberError as exc:
            return str(exc)
        return None

    # ── results ─────────────────────────────────────────────────────
    def section_choice(self) -> int | None:
        """The chosen section id; None means "create the default one"."""
        return chosen_section(self._section)

    def spec(self, *, section_id: int) -> CurvedMemberSpec:
        """The member to build with the section the caller resolved.

        Raises:
            CurvedMemberError: if the fields do not describe a curved member.
        """
        if self._given.currentIndex() == SPAN_AND_RISE:
            span, rise = self._span.value(), self._rise.value()
        else:
            span, rise = span_rise(self._radius.value(), math.radians(self._angle.value()))
        x, y, z = (box.value() for box in self._origin)
        return CurvedMemberSpec(
            span=span,
            rise=rise,
            section_id=section_id,
            pieces=self._pieces.value(),
            form=self._form.currentData(),
            plane=self._plane.currentData(),
            origin=(x, y, z),
            support=self._support.currentData(),
        )
