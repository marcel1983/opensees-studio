"""The elevation of one masonry wall: panels, openings, columns and beams.

:class:`WallElevation` draws a wall as seen from its left side (its start on
the left): the masonry panels in grey, the doors and windows blank with their
names, the confining columns (castillos) in red and the bond beams (dalas) in
blue, each as wide as the wall is thick. The tool tip of a column or a beam
says why the code puts it there (:func:`reason_text`) and the clause.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from opensees_studio.core.masonry import Castillo, ConfinementLayout, Dala, MasonryWall
from opensees_studio.core.masonry import layout as rules
from opensees_studio.core.masonry.geometry import wall_panels
from opensees_studio.views.i18n import tr

CASTILLO_COLOUR = QColor("#d62728")
DALA_COLOUR = QColor("#1f77b4")
PANEL_COLOUR = QColor("#d9d2c5")
OPENING_COLOUR = QColor("#ffffff")


def reason_text(rule: str) -> str:
    """What a rule key of the layout means, in the interface language."""
    texts = {
        rules.FREE_EDGE: tr("free edge of the wall"),
        rules.WALL_END: tr("end of the wall, in line with another"),
        rules.INTERSECTION: tr("another wall meets it"),
        rules.OPENING: tr("edge of a door or window"),
        rules.CASTILLO_SPACING: tr("maximum spacing of columns"),
        rules.MANUAL: tr("added by hand"),
        rules.FLOOR_LEVEL: tr("floor or roof"),
        rules.DALA_SPACING: tr("maximum spacing of beams up the wall"),
    }
    return texts.get(rule, rule)


def element_tip(item: Castillo | Dala) -> str:
    """The tool tip of a column or a beam: what it is, why, and the clause."""
    why = ", ".join(reason_text(r) for r in item.reasons)
    if isinstance(item, Castillo):
        head = tr("Confining column at {s} along the wall").format(s=f"{item.s:g}")
    else:
        head = tr("Bond beam at elevation {z}").format(z=f"{item.z:g}")
    clauses = "; ".join(item.clauses)
    return f"{head}\n{why}" + (f"\n{tr('Clause')}: {clauses}" if clauses else "")


class WallElevation(QWidget):
    """A painted elevation of one wall and its confinement."""

    MARGIN = 14.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._wall: MasonryWall | None = None
        self._layout: ConfinementLayout | None = None
        #: Screen rectangle of each drawn column and beam, for the tool tips.
        self._hits: list[tuple[QRectF, Castillo | Dala]] = []

    def sizeHint(self) -> QSize:
        return QSize(520, 220)

    def set_wall(self, wall: MasonryWall | None, layout: ConfinementLayout | None) -> None:
        self._wall = wall
        self._layout = layout
        self.update()

    def hits(self) -> list[tuple[QRectF, Castillo | Dala]]:
        """The rectangles the last paint gave each column and beam."""
        return list(self._hits)

    # ── painting ────────────────────────────────────────────────────
    def _scale(self, wall: MasonryWall) -> float:
        width = max(self.width() - 2 * self.MARGIN, 1.0)
        height = max(self.height() - 2 * self.MARGIN, 1.0)
        return min(width / wall.length, height / wall.height)

    def _rect(self, wall: MasonryWall, s0: float, s1: float, z0: float, z1: float) -> QRectF:
        k = self._scale(wall)
        x0 = (self.width() - k * wall.length) / 2
        y_base = (self.height() + k * wall.height) / 2
        return QRectF(x0 + k * s0, y_base - k * z1, k * (s1 - s0), k * (z1 - z0))

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._hits = []
        wall = self._wall
        if wall is None:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("No wall selected"))
            return
        layout = self._layout
        painter.setPen(QPen(QColor("#8c8273"), 0.8))
        painter.setBrush(QBrush(PANEL_COLOUR))
        for s0, s1, z0, z1 in wall_panels(wall, layout):
            painter.drawRect(self._rect(wall, s0, s1, z0, z1))
        painter.setBrush(QBrush(OPENING_COLOUR))
        painter.setPen(QPen(QColor("#555555"), 1.0, Qt.PenStyle.DashLine))
        for opening in wall.openings:
            rect = self._rect(wall, opening.x, opening.end, opening.sill, opening.top)
            painter.drawRect(rect)
            if opening.name:
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, opening.name)
        if layout is None:
            return
        half = wall.thickness / 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(DALA_COLOUR))
        for dala in layout.dalas_of(wall.id):
            h = dala.z - wall.base
            rect = self._rect(wall, dala.s0, dala.s1, max(h - wall.thickness, 0.0), h)
            painter.drawRect(rect)
            self._hits.append((rect, dala))
        painter.setBrush(QBrush(CASTILLO_COLOUR))
        for castillo in layout.castillos_of(wall.id):
            s0 = min(max(castillo.s - half, 0.0), wall.length - wall.thickness)
            rect = self._rect(wall, s0, s0 + wall.thickness, 0.0, wall.height)
            painter.drawRect(rect)
            self._hits.append((rect, castillo))

    # ── tool tips ───────────────────────────────────────────────────
    def item_at(self, point: QPointF) -> Castillo | Dala | None:
        """The column or beam drawn under ``point`` (columns first), or None."""
        grown = 3.0
        found: Castillo | Dala | None = None
        for rect, item in self._hits:
            if rect.adjusted(-grown, -grown, grown, grown).contains(point):
                found = item  # later hits (the columns) are on top
        return found

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        item = self.item_at(event.position())
        if item is None:
            QToolTip.hideText()
        else:
            QToolTip.showText(event.globalPosition().toPoint(), element_tip(item), self)
        super().mouseMoveEvent(event)


__all__ = ["WallElevation", "element_tip", "reason_text"]
