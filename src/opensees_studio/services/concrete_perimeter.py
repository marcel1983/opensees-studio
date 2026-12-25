"""The stirrups of perimeter beams (ACI 318-25 9.7.7.1(c)) for the frame check and the design.

``core.perimeter_beams`` finds the beams in the model and ``beam_spans`` where they are held
up, so a beam modelled in several elements only has the close stirrups at its supports.
"""

from __future__ import annotations

import math
from typing import Any

from opensees_studio.core.design.aci318 import Check, RcSection, ShearReinforcement
from opensees_studio.core.design.aci318_perimeter import perimeter_checks
from opensees_studio.core.design.rc_detail_model import RcBeamDetail
from opensees_studio.core.design.rc_shapes import CircGeometry
from opensees_studio.core.design.settings import ConcreteDesign
from opensees_studio.core.perimeter_beams import perimeter_beams
from opensees_studio.core.units import UnitSystem, length_scale
from opensees_studio.services.rc_detail_sections import bar
from opensees_studio.services.rc_frame_geometry import RcFrame, rc_frame

NOTE = (
    "Perimeter beams, those around the outside of each floor: closed stirrups spaced after "
    "9.7.7.1(c)."
)
PLANE_NOTE = (
    "A plane model does not tell which beams are along the perimeter: the stirrup spacing of "
    "9.7.7.1(c) is not in these results."
)


class PerimeterBeams:
    """The RC beams 9.7.7.1 applies to, and which of them are within ``2 h`` of a support."""

    def __init__(self, project: Any, frame: RcFrame) -> None:
        from opensees_studio.services.concrete_serviceability import beam_spans

        self.units: UnitSystem = project.meta.units
        self.mm = length_scale(UnitSystem.SI_MM_N, self.units)
        self.frame = frame
        around = perimeter_beams(project)
        self.members = {
            eid
            for eid, m in frame.members.items()
            if m.kind == "beam" and eid in around and not isinstance(m.geometry, CircGeometry)
        }
        self.reach: dict[int, float] = {}
        """How much of the element is within ``2 h`` of a support, from the end nearest to it."""
        self.close: set[int] = set()
        """Those with a part within ``2 h`` of the face of a support."""
        for span in beam_spans(project, frame):
            for k, eid in enumerate(span.elements):
                if eid not in self.members:
                    continue
                member = frame.members[eid]
                zone = 2.0 * member.geometry.h
                away = (span.stations[k], span.length - span.stations[k + 1])
                for held, node, distance in zip(
                    span.held, (span.nodes[0], span.nodes[-1]), away, strict=True
                ):
                    if not held:
                        continue
                    if distance < zone + frame.support_depth(eid, node) / 2.0 - 1e-9:
                        self.close.add(eid)
                    inside = min(max(zone - distance, 0.0), member.length)
                    self.reach[eid] = max(self.reach.get(eid, 0.0), inside)

    def at_support(self, element_id: int) -> bool:
        """Whether part of a perimeter beam is within ``2 h`` of a support."""
        return element_id in self.close

    def checks(
        self,
        element_id: int,
        zones: list[RcSection],
        detail: RcBeamDetail | None,
        default: ShearReinforcement,
    ) -> list[Check]:
        if element_id not in self.members:
            return []
        geometry = self.frame.members[element_id].geometry
        areas = [float(a) for zone in zones for a in zone.bars[:, 2]]
        diameters = [math.sqrt(4.0 * a / math.pi) for a in areas] or [20.0 * self.mm]
        ends = middle = default.spacing
        stirrup = default.tie_diameter
        if detail is not None:
            ends, middle = detail.spacing_end, detail.spacing_middle
            stirrup = bar(detail.stirrup, self.units).diameter
            if self.reach.get(element_id, 0.0) > detail.end_length * (1.0 + 1e-6):
                ends = max(ends, middle)
        return perimeter_checks(
            spacing_end=ends if self.at_support(element_id) else None,
            spacing=max(ends, middle),
            d=geometry.h - geometry.cover - max(diameters) / 2.0,
            smallest_bar=min(diameters),
            stirrup=stirrup,
            mm=self.mm,
        )


def perimeter_of(
    project: Any, concrete: ConcreteDesign, frame: RcFrame | None = None
) -> PerimeterBeams | None:
    """The perimeter beams when the edition asks for their stirrups; None with 318-19 or 2D."""
    if not concrete.latest_edition or project.ndm != 3:
        return None
    return PerimeterBeams(project, frame or rc_frame(project, concrete))


def perimeter_notes(
    project: Any, concrete: ConcreteDesign, perimeter: PerimeterBeams | None
) -> list[str]:
    """What the report says of them."""
    if perimeter is not None:
        return [NOTE] if perimeter.members else []
    return [PLANE_NOTE] if concrete.latest_edition else []


__all__ = ["NOTE", "PLANE_NOTE", "PerimeterBeams", "perimeter_notes", "perimeter_of"]
