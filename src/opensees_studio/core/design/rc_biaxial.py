"""Axial force with bending about any axis: the interaction surface of a concrete section.

The rules of ACI 318 for a rectangle bent about both axes (load contour, reciprocal load)
join two curves whose neutral axis is parallel to a side. A T or an L has no such pair: its
neutral axis turns with the moment. Here the neutral axis is swept through every direction
and depth, with the stress block and the strains of :func:`core.design.aci318.interaction_curve`,
and a demand is measured on the slice of the surface at its own axial force.
"""

from __future__ import annotations

import math

import numpy as np

from opensees_studio.core.design.aci318 import EPS_CU, RcSection, balanced_depth, phi_ceiling

ANGLES = 72
DEPTHS = 96


class BiaxialSurface:
    """``(Pn, My, Mz)`` of ``section`` for every direction and depth of the neutral axis.

    ``My`` puts the fibres' y in play (compression at +y positive, the curve ``y``) and
    ``Mz`` their z, both about the centroid of the gross section. ``nominal`` leaves φ and
    the cap of 22.4.2.1 out.
    """

    def __init__(self, section: RcSection, *, nominal: bool = False) -> None:
        self.section = section
        concrete, bars = section.concrete, section.bars
        area = section.gross_area
        centre = (concrete[:, :2] * concrete[:, 2:3]).sum(axis=0) / area
        at_c, at_s = concrete[:, :2] - centre, bars[:, :2] - centre
        block = 0.85 * section.fc
        phi_of = np.vectorize(section.phi, otypes=[float])
        axial, moment_y, moment_z = [], [], []
        for angle in np.arange(ANGLES) * 2.0 * math.pi / ANGLES:
            towards = np.array([math.cos(angle), math.sin(angle)])  # the compressed side
            along_c, along_s = at_c @ towards, at_s @ towards
            top = float(along_c.max())
            depth_c, depth_s = top - along_c, top - along_s
            height = float(depth_c.max())
            depths = np.geomspace(0.02 * height, 20.0 * height, DEPTHS)
            balanced = balanced_depth(section, depth_s)
            depths = np.append(depths, balanced)[:, None]
            blocks = section.beta1 * depths
            force_c = block * concrete[:, 2] * (depth_c <= blocks)
            strain = EPS_CU * (depths - depth_s) / depths
            stress = np.clip(strain * section.es, -section.fy, section.fy)
            force_s = (stress - block * (depth_s <= blocks)) * bars[:, 2]
            pn = force_c.sum(axis=1) + force_s.sum(axis=1)
            mn = force_c @ at_c + force_s @ at_s
            if nominal:
                phi = np.ones(len(pn))
            else:
                phi = phi_of(-strain.min(axis=1))
                if section.limit_phi:
                    phi = np.minimum(phi, phi_ceiling(section, pn, float(pn[-1])))
            order = np.argsort(depths[:, 0])
            p, m = (phi * pn)[order], (phi[:, None] * mn)[order]
            if not nominal:
                p = np.minimum(p, section.pn_max)
            # Every direction starts at pure tension.
            tension = -(1.0 if nominal else 0.9) * section.fy * section.steel_area
            axial.append(np.concatenate(([tension], p)))
            moment_y.append(np.concatenate(([0.0], m[:, 0])))
            moment_z.append(np.concatenate(([0.0], m[:, 1])))
        self._axial = np.asarray(axial)
        self._y, self._z = np.asarray(moment_y), np.asarray(moment_z)

    def slice_at(self, pu: float) -> np.ndarray:
        """The points ``(My, Mz)`` of the surface at the axial force ``pu``, one per direction
        that reaches it."""
        p1, p2 = self._axial[:, :-1], self._axial[:, 1:]
        crossed = ((p1 - pu) * (p2 - pu) <= 0.0) & (p1 != p2)
        share = np.divide(pu - p1, p2 - p1, out=np.zeros_like(p1), where=crossed)
        y = self._y[:, :-1] + share * np.diff(self._y, axis=1)
        z = self._z[:, :-1] + share * np.diff(self._z, axis=1)
        size = np.where(crossed, np.hypot(y, z), -1.0)
        best = np.argmax(size, axis=1)
        rows = np.arange(len(best))
        found = size[rows, best] >= 0.0
        return np.column_stack((y[rows, best], z[rows, best]))[found]

    def ratio(self, pu: float, my: float, mz: float) -> float:
        """How much of the slice at ``pu`` the moments ``(my, mz)`` use (1: on the surface)."""
        points = self.slice_at(pu)
        if len(points) < 3:
            return math.inf
        demand = np.array([my, mz])
        origin = np.zeros(2)
        scale = np.abs(points).max()
        if not _inside(points, origin):
            # Near the largest axial force a section without symmetry holds no pure
            # compression: the use is measured from the middle of the slice.
            origin = points.mean(axis=0)
        ray = demand - origin
        if math.hypot(*ray) <= 1e-9 * scale:
            return 0.0
        reach = _reach(points - origin, ray)
        return 1.0 / reach if reach > 0.0 else math.inf

    def worst(self, pu: float, my: float, mz: float) -> float:
        """The largest :meth:`ratio` with ``mz`` in both senses."""
        if mz == 0.0:
            return self.ratio(pu, my, 0.0)
        return max(self.ratio(pu, my, mz), self.ratio(pu, my, -mz))


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    out: np.ndarray = a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]
    return out


def _inside(points: np.ndarray, at: np.ndarray) -> bool:
    turned = _cross(points - at, np.roll(points, -1, axis=0) - at)
    scale = float(np.abs(turned).max())
    return bool((turned >= -1e-9 * scale).all() or (turned <= 1e-9 * scale).all())


def _reach(points: np.ndarray, ray: np.ndarray) -> float:
    """How many times ``ray`` fits from the origin to the closed line through ``points``."""
    side = np.roll(points, -1, axis=0) - points
    turn = _cross(np.broadcast_to(ray, side.shape), side)
    ok = np.abs(turn) > 0.0
    t = np.divide(_cross(points, side), turn, out=np.full(len(turn), -1.0), where=ok)
    u = np.divide(
        _cross(points, np.broadcast_to(ray, side.shape)),
        turn,
        out=np.full(len(turn), -1.0),
        where=ok,
    )
    hits = t[(t > 0.0) & (u >= -1e-9) & (u <= 1.0 + 1e-9)]
    return float(hits.min()) if hits.size else 0.0


__all__ = ["BiaxialSurface"]
