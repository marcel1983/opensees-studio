"""Boxes of plates, cover-plated I-shapes and pairs of rolled shapes to AISC 360.

Three kinds of doubly symmetric section, all with the strong axis ``x`` across the
depth. Welds are left out of the properties.

**Box of four plates** (:class:`BoxShape`), flanges ``b x tf`` over webs ``tw``:
E3 with E7 (Table B4.1a case 8, ``1.49 sqrt(E/Fy)``), F7 with the flange limits of
Table B4.1b case 21, the web limits of case 19, F7-5 for a slender flange and F7-7
(``Rpg``) for a slender web, F7.4 lateral-torsional buckling, G4 with both webs.
A box with a slender web and a slender flange is outside F7: both reductions are
taken together and a note says so.

**I-shape with cover plates** (:class:`CoveredShape`), an equal plate on each flange:
E3, E4-2 and E7 with the plate between its welds as a stiffened element (case 7)
and what sticks out as an unstiffened one (case 1); F2 and F3 with the properties
of the whole section, a slender plate by its effective width; F6; G2.1 on the
rolled web. ``shear_flow`` is ``Q / Ix``, what F13.3(b) asks the welds to carry
per unit of shear.

**Pair of rolled shapes** (:class:`PairShape`), two C, MC, W, M, S, HP or HSS joined
every ``a``: ``Iy = 2 (Iy1 + A1 e²)``. E3 about ``x``; about ``y`` the slenderness
modified for the connectors (E6-1, or E6-2a/b with ``Ki = 0.75`` for channels back
to back and ``0.86`` for the rest); E4-2 with
``Cw = 2 (Cw1 + Ix1 es²)``, the two shapes held to twist together; E7 with the
walls of each. E6.2(a), ``a / ri ≤ 3/4`` of the member's slenderness, is reported
when it is not met.

* Bending about ``x``: twice one shape's Chapter F strength over the length between
  connectors, and the lateral-torsional buckling of the pair (F2).
* Bending about ``y``: the pair works as two chords. ``Fy Sy``, or the compressive
  strength of one chord between connectors times the distance between chords.
* Shear along ``x``: the shear of both shapes, and the bending of each chord between
  connectors, ``V a / 4``. With battens, also their own shear and bending
  (F11 for the plate), after the 2 % of the compressive strength E6.2(e) asks
  of lacing is taken off. AISC 360 gives no rule of its own for battens without
  lacing: this is the statics of a Vierendeel panel with hinges at mid-panel.

No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from opensees_studio.core.design.aisc360 import (
    TORSION_NOTE,
    IShape,
    Method,
    Steel,
    Strength,
    _available,
    _critical_stress,
    _effective_width,
    tension,
)
from opensees_studio.core.design.aisc360_shapes import (
    Channel,
    RectHSS,
    _compression_strength,
    _cv2,
    _flexural_buckling,
    _steps,
    _with_note,
)
from opensees_studio.core.design.compound_model import CoverPlatedShape, DoubleSection, PlateBox
from opensees_studio.core.number_format import format_number

#: E6-2b: Ki of channels back to back, and of every other pair.
KI_CHANNELS, KI_OTHERS = 0.75, 0.86
#: E6.2(e): the shear of lacing, a share of the member's available compressive strength.
_LACING_SHEAR = 0.02


def _weakest(
    candidates: Sequence[tuple[float, str]], method: Method, notes: Sequence[str] = ()
) -> Strength:
    """The flexural strength of the lowest candidate, each one a step."""
    nominal, equation = min(candidates)
    return Strength(
        nominal,
        _available(nominal, "flexure", method),
        equation,
        tuple(notes),
        _steps(*((name, "Mn", value) for value, name in candidates)),
    )


def _between(ratio: float, low: float, high: float) -> float:
    return (ratio - low) / (high - low)


@dataclass(frozen=True)
class _Torsional:
    """What F2 needs of a doubly symmetric section."""

    Sx: float
    ry: float
    Iy: float
    J: float
    Cw: float
    ho: float


def _ltb(
    s: _Torsional, mp: float, steel: Steel, unbraced: float, cb: float
) -> tuple[float, str] | None:
    """F2-2 to F2-6 with ``c = 1``; None within ``Lp``."""
    e, fy = steel.E, steel.Fy
    lp = 1.76 * s.ry * math.sqrt(e / fy)
    if unbraced <= lp:
        return None
    rts = math.sqrt(math.sqrt(s.Iy * s.Cw) / s.Sx)
    jc = s.J / (s.Sx * s.ho)
    stress = 0.7 * fy
    lr = 1.95 * rts * e / stress * math.sqrt(jc + math.sqrt(jc**2 + 6.76 * (stress / e) ** 2))
    if unbraced <= lr:
        mn = cb * (mp - (mp - stress * s.Sx) * _between(unbraced, lp, lr))
        return min(mn, mp), "F2-2 inelastic LTB"
    ratio = unbraced / rts
    fcr = cb * math.pi**2 * e / ratio**2 * math.sqrt(1.0 + 0.078 * jc * ratio**2)
    return min(fcr * s.Sx, mp), "F2-3 elastic LTB"


# ──────────────────────────── the box ────────────────────────────
@dataclass(frozen=True)
class BoxShape:
    """A box of four plates as the member check sees it."""

    name: str
    d: float
    b: float
    tf: float
    tw: float
    steel_family: str = "BU"

    @property
    def h_clear(self) -> float:
        return self.d - 2.0 * self.tf

    @property
    def b_clear(self) -> float:
        return self.b - 2.0 * self.tw

    @property
    def A(self) -> float:
        return 2.0 * self.b * self.tf + 2.0 * self.h_clear * self.tw

    @property
    def Ix(self) -> float:
        return (self.b * self.d**3 - self.b_clear * self.h_clear**3) / 12.0

    @property
    def Iy(self) -> float:
        return (self.d * self.b**3 - self.h_clear * self.b_clear**3) / 12.0

    @property
    def Zx(self) -> float:
        return self.b * self.tf * (self.d - self.tf) + self.tw * self.h_clear**2 / 2.0

    @property
    def Zy(self) -> float:
        return (self.d * self.b**2 - self.h_clear * self.b_clear**2) / 4.0

    @property
    def rx(self) -> float:
        return math.sqrt(self.Ix / self.A)

    @property
    def ry(self) -> float:
        return math.sqrt(self.Iy / self.A)

    @property
    def J(self) -> float:
        """The closed cell (Bredt)."""
        width, depth = self.b - self.tw, self.d - self.tf
        return 4.0 * (width * depth) ** 2 / (2.0 * width / self.tf + 2.0 * depth / self.tw)

    def tension(self, steel: Steel, method: Method) -> Strength:
        return tension(self, steel, method)  # type: ignore[arg-type]

    def compression(
        self,
        steel: Steel,
        method: Method,
        *,
        length_x: float,
        length_y: float,
        k_x: float = 1.0,
        k_y: float = 1.0,
    ) -> Strength:
        e, fy = steel.E, steel.Fy
        found = _flexural_buckling(
            e, [(k_x * length_x, self.rx, "x"), (k_y * length_y, self.ry, "y")]
        )
        fe, which = found if found is not None else (math.inf, "no buckling length")
        fcr = fy if math.isinf(fe) else _critical_stress(fy, fe)
        limit = 1.49 * math.sqrt(e / fy)
        b, h = self.b_clear, self.h_clear
        lost = 2.0 * self.tf * (b - _effective_width(b, b / self.tf, limit, 0.18, 1.31, fy, fcr))
        lost += 2.0 * self.tw * (h - _effective_width(h, h / self.tw, limit, 0.18, 1.31, fy, fcr))
        return _compression_strength(fy, fe, which, self.A, self.A - lost, method)

    def _flexure(
        self,
        steel: Steel,
        method: Method,
        *,
        z: float,
        inertia: float,
        depth: float,
        flange: tuple[float, float],
        web: tuple[float, float],
        unbraced: float,
        cb: float,
    ) -> Strength:
        """F7 with ``flange`` and ``web`` as (clear width, thickness)."""
        e, fy = steel.E, steel.Fy
        root = math.sqrt(e / fy)
        s = 2.0 * inertia / depth
        mp, my = fy * z, fy * s
        candidates = [(mp, "F7-1 yielding")]
        notes: list[str] = []
        b, tf = flange
        lam_f, lam_w = b / tf, web[0] / web[1]
        slender_web = lam_w > 5.70 * root
        se = s
        if lam_f > 1.49 * root:
            be = min(b, 1.92 * tf * root * (1.0 - 0.34 / lam_f * root))
            lost = (b - be) * tf
            arm = (depth - tf) / 2.0
            shift = lost * arm / (self.A - lost)
            reduced = inertia - lost * (arm**2 + tf**2 / 12.0) - (self.A - lost) * shift**2
            se = reduced / (depth / 2.0 + shift)
            candidates.append((fy * se, "F7-3 flange local buckling"))
        elif lam_f > 1.12 * root:
            mn = mp - (mp - my) * _between(lam_f, 1.12 * root, 1.49 * root)
            candidates.append((mn, "F7-2 flange local buckling"))
        if slender_web:
            aw = 2.0 * web[0] * web[1] / (b * tf)
            rpg = min(1.0 - aw / (1200.0 + 300.0 * aw) * (lam_w - 5.70 * root), 1.0)
            candidates.append((rpg * fy * se, "F7-7 web local buckling"))
            if se < s:
                notes.append(
                    "Slender web and slender flange: outside F7; both reductions were applied."
                )
        elif lam_w > 2.42 * root:
            mn = mp - (mp - my) * _between(lam_w, 2.42 * root, 5.70 * root)
            candidates.append((mn, "F7-6 web local buckling"))
        if unbraced > 0.0:
            root_ja = math.sqrt(self.J * self.A)
            r = min(self.rx, self.ry)
            lp = 0.13 * e * r * root_ja / mp
            lr = 2.0 * e * r * root_ja / (0.7 * my)
            if lp < unbraced <= lr:
                mn = cb * (mp - (mp - 0.7 * my) * _between(unbraced, lp, lr))
                candidates.append((min(mn, mp), "F7-10 LTB"))
            elif unbraced > lr:
                candidates.append((min(2.0 * e * cb * root_ja / (unbraced / r), mp), "F7-11 LTB"))
        return _weakest(candidates, method, notes)

    def flexure_major(
        self, steel: Steel, method: Method, *, unbraced: float, cb: float = 1.0
    ) -> Strength:
        return self._flexure(
            steel,
            method,
            z=self.Zx,
            inertia=self.Ix,
            depth=self.d,
            flange=(self.b_clear, self.tf),
            web=(self.h_clear, self.tw),
            unbraced=unbraced if self.Ix > self.Iy else 0.0,
            cb=cb,
        )

    def flexure_minor(
        self, steel: Steel, method: Method, *, unbraced: float, cb: float = 1.0
    ) -> Strength:
        return self._flexure(
            steel,
            method,
            z=self.Zy,
            inertia=self.Iy,
            depth=self.b,
            flange=(self.h_clear, self.tw),
            web=(self.b_clear, self.tf),
            unbraced=unbraced if self.Iy > self.Ix else 0.0,
            cb=cb,
        )

    def _shear(self, steel: Steel, method: Method, h: float, t: float) -> Strength:
        cv2 = _cv2(h / t, 5.0, steel.E, steel.Fy)
        nominal = 0.6 * steel.Fy * 2.0 * h * t * cv2
        return Strength(
            nominal,
            _available(nominal, "shear", method),
            f"G4-1 (Cv2 = {cv2:.3f})",
            (),
            _steps(
                ("Web area", "Aw = 2 h t", 2.0 * h * t),
                ("Shear coefficient", "Cv2 from G2-9 to G2-11", cv2),
                ("G4-1", "Vn = 0.6 Fy Aw Cv2", nominal),
            ),
        )

    def shear_major(self, steel: Steel, method: Method, *, length: float) -> Strength:
        return _with_note(self._shear(steel, method, self.h_clear, self.tw), TORSION_NOTE)

    def shear_minor(self, steel: Steel, method: Method, *, length: float) -> Strength:
        return self._shear(steel, method, self.b_clear, self.tf)


# ──────────────────────────── cover plates ────────────────────────────
@dataclass(frozen=True)
class CoveredShape:
    """A rolled I-shape with a plate on each flange as the member check sees it."""

    name: str
    base: IShape
    bp: float
    tp: float
    steel_family: str = "W"

    @property
    def d(self) -> float:
        return self.base.d + 2.0 * self.tp

    @property
    def plate(self) -> float:
        """Area of one plate."""
        return self.bp * self.tp

    @property
    def arm(self) -> float:
        """From the centre of the section to that of a plate."""
        return (self.base.d + self.tp) / 2.0

    @property
    def width(self) -> float:
        return max(self.base.bf, self.bp)

    @property
    def A(self) -> float:
        return self.base.A + 2.0 * self.plate

    @property
    def Ix(self) -> float:
        return self.base.Ix + 2.0 * self.plate * (self.arm**2 + self.tp**2 / 12.0)

    @property
    def Iy(self) -> float:
        return self.base.Iy + self.tp * self.bp**3 / 6.0

    @property
    def Zx(self) -> float:
        return self.base.Zx + 2.0 * self.plate * self.arm

    @property
    def Zy(self) -> float:
        return self.base.Zy + self.tp * self.bp**2 / 2.0

    @property
    def Sx(self) -> float:
        return 2.0 * self.Ix / self.d

    @property
    def Sy(self) -> float:
        return 2.0 * self.Iy / self.width

    @property
    def rx(self) -> float:
        return math.sqrt(self.Ix / self.A)

    @property
    def ry(self) -> float:
        return math.sqrt(self.Iy / self.A)

    @property
    def J(self) -> float:
        return self.base.J + 2.0 * self.bp * self.tp**3 / 3.0

    @property
    def ho(self) -> float:
        """Between the centroids of the two flanges, each with its plate."""
        flange = self.base.bf * self.base.tf
        moment = flange * (self.base.d - self.base.tf) / 2.0 + self.plate * self.arm
        return 2.0 * moment / (flange + self.plate)

    @property
    def Cw(self) -> float:
        return self.Iy * self.ho**2 / 4.0

    @property
    def shear_flow(self) -> float:
        """``Q / Ix``: the force per length each plate's welds carry, per unit of shear."""
        return self.plate * self.arm / self.Ix

    def outstanding(self) -> list[tuple[float, float]]:
        """(width, thickness) of the free halves of flange and plate."""
        flange = (self.base.bf / 2.0, self.base.tf)
        beyond = (self.bp - self.base.bf) / 2.0
        return [flange] if beyond <= 0.0 else [flange, (beyond, self.tp)]

    @property
    def between_welds(self) -> float:
        """Width of the plate between its two lines of welds."""
        return min(self.bp, self.base.bf)

    def tension(self, steel: Steel, method: Method) -> Strength:
        return tension(self, steel, method)  # type: ignore[arg-type]

    def compression(
        self,
        steel: Steel,
        method: Method,
        *,
        length_x: float,
        length_y: float,
        k_x: float = 1.0,
        k_y: float = 1.0,
    ) -> Strength:
        e, fy = steel.E, steel.Fy
        lcy = k_y * length_y
        found = _flexural_buckling(e, [(k_x * length_x, self.rx, "x"), (lcy, self.ry, "y")])
        fe, which = found if found is not None else (math.inf, "no buckling length")
        if lcy > 0.0:
            fez = (math.pi**2 * e * self.Cw / lcy**2 + steel.G * self.J) / (self.Ix + self.Iy)
            if fez < fe:
                fe, which = fez, "E4-2 torsional"
        fcr = fy if math.isinf(fe) else _critical_stress(fy, fe)
        root = math.sqrt(e / fy)
        lost = 0.0
        for width, t in self.outstanding():
            be = _effective_width(width, width / t, 0.56 * root, 0.22, 1.49, fy, fcr)
            lost += 4.0 * (width - be) * t
        w, h, tw = self.between_welds, self.base.h, self.base.tw
        be = _effective_width(w, w / self.tp, 1.40 * root, 0.18, 1.31, fy, fcr)
        lost += 2.0 * (w - be) * self.tp
        lost += (h - _effective_width(h, h / tw, 1.49 * root, 0.18, 1.31, fy, fcr)) * tw
        return _compression_strength(fy, fe, which, self.A, self.A - lost, method)

    def flexure_major(
        self, steel: Steel, method: Method, *, unbraced: float, cb: float = 1.0
    ) -> Strength:
        e, fy = steel.E, steel.Fy
        root = math.sqrt(e / fy)
        mp, residual = fy * self.Zx, 0.7 * fy * self.Sx
        candidates = [(mp, "F2-1 yielding")]
        notes: list[str] = []
        section = _Torsional(self.Sx, self.ry, self.Iy, self.J, self.Cw, self.ho)
        if (buckling := _ltb(section, mp, steel, unbraced, cb)) is not None:
            candidates.append(buckling)
        for width, t in self.outstanding():
            ratio = width / t
            if ratio > 1.0 * root:
                kc = min(max(4.0 / math.sqrt(self.base.web_ratio), 0.35), 0.76)
                candidates.append((0.9 * e * kc * self.Sx / ratio**2, "F3-2 flange local buckling"))
            elif ratio > 0.38 * root:
                mn = mp - (mp - residual) * _between(ratio, 0.38 * root, root)
                candidates.append((mn, "F3-1 flange local buckling"))
        w = self.between_welds
        ratio = w / self.tp
        if ratio > 1.40 * root:
            be = min(w, 1.92 * self.tp * root * (1.0 - 0.38 / ratio * root))
            se = 2.0 / self.d * (self.Ix - 2.0 * (w - be) * self.tp * self.arm**2)
            candidates.append((fy * se, "F7-3 cover plate local buckling"))
        elif ratio > 1.12 * root:
            mn = mp - (mp - residual) * _between(ratio, 1.12 * root, 1.40 * root)
            candidates.append((mn, "F3-1 cover plate local buckling"))
        if self.base.web_ratio > 3.76 * root:
            candidates.append((fy * self.Sx, "Fy Sx, noncompact web"))
            notes.append("Noncompact web under cover plates: the yield moment was taken.")
        return _weakest(candidates, method, notes)

    def flexure_minor(
        self, steel: Steel, method: Method, *, unbraced: float, cb: float = 1.0
    ) -> Strength:
        e, fy = steel.E, steel.Fy
        root = math.sqrt(e / fy)
        mp = min(fy * self.Zy, 1.6 * fy * self.Sy)
        candidates = [(mp, "F6-1 yielding")]
        for width, t in self.outstanding():
            ratio = width / t
            if ratio > 1.0 * root:
                factor = 0.69 if steel.edition == "AISC 360-16" else 0.70
                candidates.append((factor * e / ratio**2 * self.Sy, "F6-3 flange local buckling"))
            elif ratio > 0.38 * root:
                mn = mp - (mp - 0.7 * fy * self.Sy) * _between(ratio, 0.38 * root, root)
                candidates.append((mn, "F6-2 flange local buckling"))
        return _weakest(candidates, method)

    def shear_major(self, steel: Steel, method: Method, *, length: float) -> Strength:
        return self.base.shear_major(steel, method, length=length)

    def shear_minor(self, steel: Steel, method: Method, *, length: float) -> Strength:
        ratio = max(width / t for width, t in self.outstanding())
        cv2 = _cv2(ratio, 1.2, steel.E, steel.Fy)
        area = 2.0 * (self.base.bf * self.base.tf + self.plate)
        nominal = 0.6 * steel.Fy * area * cv2
        return Strength(
            nominal,
            _available(nominal, "shear", method),
            f"G6-1 (Cv2 = {cv2:.3f})",
            (),
            _steps(
                ("Flange area", "Aw = 2 (bf tf + bp tp)", area),
                ("Shear coefficient", "Cv2 from G2-9 to G2-11", cv2),
                ("G6-1", "Vn = 0.6 Fy Aw Cv2", nominal),
            ),
        )


# ──────────────────────────── pairs ────────────────────────────
@dataclass(frozen=True)
class PairShape:
    """Two equal rolled shapes joined every ``a`` as the member check sees them."""

    name: str
    part: IShape | Channel | RectHSS
    e: float
    """From the centre of the pair to the centroid of one shape."""
    half_width: float
    """From the centre of the pair to its outer fibre along ``x``."""
    shear_centre: float
    """From the centre of the pair to the shear centre of one shape."""
    gap: float
    a: float
    ki: float
    snug: bool = False
    batten: tuple[float, float] | None = None
    """(length along the member, thickness) of the batten on each side."""
    steel_family: str = "W"

    @property
    def A(self) -> float:
        return 2.0 * self.part.A

    @property
    def Ix(self) -> float:
        return 2.0 * self.part.Ix

    @property
    def Iy(self) -> float:
        return 2.0 * (self.part.Iy + self.part.A * self.e**2)

    @property
    def Zx(self) -> float:
        return 2.0 * self.part.Zx

    @property
    def Sx(self) -> float:
        return 2.0 * self.part.Sx

    @property
    def Sy(self) -> float:
        return self.Iy / self.half_width

    @property
    def rx(self) -> float:
        return self.part.rx

    @property
    def ry(self) -> float:
        return math.sqrt(self.Iy / self.A)

    @property
    def ri(self) -> float:
        """Least radius of gyration of one shape."""
        return min(self.part.rx, self.part.ry)

    @property
    def J(self) -> float:
        return 2.0 * self.part.J

    @property
    def Cw(self) -> float:
        own = 0.0 if isinstance(self.part, RectHSS) else self.part.Cw
        return 2.0 * (own + self.part.Ix * self.shear_centre**2)

    @property
    def depth(self) -> float:
        return self.part.H if isinstance(self.part, RectHSS) else self.part.d

    def modified_slenderness(self, slenderness: float) -> tuple[float, str]:
        """``(Lc/r)m`` of E6.1 about ``y``, and its equation."""
        ratio = self.a / self.ri
        if self.snug:
            return math.hypot(slenderness, ratio), "E6-1"
        if ratio <= 40.0:
            return slenderness, "E6-2a"
        return math.hypot(slenderness, self.ki * ratio), "E6-2b"

    def _effective(self, e: float, fy: float, fcr: float) -> float:
        """E7: the effective area of both shapes at ``fcr``."""
        part, root = self.part, math.sqrt(e / fy)
        if isinstance(part, RectHSS):
            lost = 0.0
            for width in (part.b_flat, part.h_flat):
                be = _effective_width(width, width / part.t, 1.40 * root, 0.20, 1.38, fy, fcr)
                lost += 2.0 * (width - be) * part.t
            return self.A - 2.0 * lost
        channel = isinstance(part, Channel)
        width, halves = (part.bf, 2.0) if channel else (part.bf / 2.0, 4.0)
        be = _effective_width(width, width / part.tf, 0.56 * root, 0.22, 1.49, fy, fcr)
        he = _effective_width(part.h, part.h / part.tw, 1.49 * root, 0.18, 1.31, fy, fcr)
        return self.A - 2.0 * (halves * (width - be) * part.tf + (part.h - he) * part.tw)

    def tension(self, steel: Steel, method: Method) -> Strength:
        return tension(self, steel, method)  # type: ignore[arg-type]

    def compression(
        self,
        steel: Steel,
        method: Method,
        *,
        length_x: float,
        length_y: float,
        k_x: float = 1.0,
        k_y: float = 1.0,
    ) -> Strength:
        e, fy = steel.E, steel.Fy
        lcx, lcy = k_x * length_x, k_y * length_y
        fe, which = math.inf, "no buckling length"
        governing = 0.0
        notes: list[str] = []
        if lcx > 0.0:
            governing = lcx / self.rx
            fe, which = math.pi**2 * e / governing**2, "E3-4 about x"
        if lcy > 0.0:
            plain = lcy / self.ry
            modified, equation = self.modified_slenderness(plain)
            governing = max(governing, modified)
            fey = math.pi**2 * e / modified**2
            if fey < fe:
                fe, which = fey, f"E3-4 about y, {equation}"
            fez = (math.pi**2 * e * self.Cw / lcy**2 + steel.G * self.J) / (self.Ix + self.Iy)
            if fez < fe:
                fe, which = fez, "E4-2 torsional"
            notes.append(
                f"(Lc/r)m = {format_number(modified)} from (Lc/r)o = "
                f"{format_number(plain)} ({equation})."
            )
        ratio = self.a / self.ri
        if governing > 0.0 and ratio > 0.75 * governing:
            notes.append(
                f"E6.2: a/ri = {format_number(ratio)} exceeds 3/4 of the member's "
                f"slenderness ({format_number(0.75 * governing)})."
            )
        fcr = fy if math.isinf(fe) else _critical_stress(fy, fe)
        strength = _compression_strength(fy, fe, which, self.A, self._effective(e, fy, fcr), method)
        return replace(strength, notes=(*strength.notes, *notes))

    def _pair_ltb(
        self, mp: float, about_x: bool, steel: Steel, unbraced: float, cb: float
    ) -> tuple[float, str] | None:
        """F2-2 and F2-3 of the pair bent about its stronger axis."""
        s, r, weak = (self.Sx, self.ry, self.Iy) if about_x else (self.Sy, self.rx, self.Ix)
        # The ho of the I-shape with this inertia and Cw, so F2-4 is the pair's buckling moment.
        ho = 2.0 * math.sqrt(self.Cw / weak)
        return _ltb(_Torsional(s, r, weak, self.J, self.Cw, ho), mp, steel, unbraced, cb)

    def flexure_major(
        self, steel: Steel, method: Method, *, unbraced: float, cb: float = 1.0
    ) -> Strength:
        own = self.part.flexure_major(steel, method, unbraced=min(unbraced, self.a), cb=1.0)
        candidates = [(2.0 * own.nominal, own.equation)]
        mp = steel.Fy * self.Zx
        if self.Iy < self.Ix and (found := self._pair_ltb(mp, True, steel, unbraced, cb)):
            candidates.append(found)
        return _weakest(candidates, method, own.notes)

    def flexure_minor(
        self, steel: Steel, method: Method, *, unbraced: float, cb: float = 1.0
    ) -> Strength:
        chord = self.part.compression(steel, method, length_x=self.a, length_y=self.a)
        my = steel.Fy * self.Sy
        candidates = [
            (my, "Fy Sy, yielding"),
            (chord.nominal * 2.0 * self.e, "E3 chord between connectors"),
        ]
        if self.Ix < self.Iy and (found := self._pair_ltb(my, False, steel, unbraced, cb)):
            candidates.append(found)
        return _weakest(
            candidates,
            method,
            ("Bent as two chords joined by the connectors: elastic strength.",),
        )

    def shear_major(self, steel: Steel, method: Method, *, length: float) -> Strength:
        own = self.part.shear_major(steel, method, length=length)
        return Strength(2.0 * own.nominal, 2.0 * own.available, own.equation, own.notes, own.steps)

    def shear_minor(self, steel: Steel, method: Method, *, length: float) -> Strength:
        """Along the line between the two shapes: their shear, the chords' and the battens'."""
        own = self.part.shear_minor(steel, method, length=length)
        chord = self.part.flexure_minor(steel, method, unbraced=self.a)
        found = [
            (2.0 * own.available, 2.0 * own.nominal, own.equation),
            (
                4.0 * chord.available / self.a,
                4.0 * chord.nominal / self.a,
                "chord bending, 4 Mny1 / a",
            ),
        ]
        notes: list[str] = []
        if self.batten is not None:
            length_b, t = self.batten
            # Each plane takes V / 2: the batten's shear is (V / 2) a / (2 e).
            per_shear = 4.0 * self.e / self.a
            shear = 0.6 * steel.Fy * length_b * t
            bending = steel.Fy * t * length_b**2 / 4.0 * 2.0 / self.gap
            lacing = _LACING_SHEAR * _available(steel.Fy * self.A, "compression", method)
            for nominal, kind, equation in (
                (shear * per_shear, "shear", "batten shear, G4 (2 % Pc off)"),
                (bending * per_shear, "flexure", "batten bending, F11 (2 % Pc off)"),
            ):
                available = _available(nominal, kind, method)
                found.append((max(available - lacing, 0.0), nominal, equation))
            notes += self.batten_notes()
        elif self.gap > 0.0:
            notes.append("Battens or lacing of the pair not given: they are not checked.")
        available, nominal, equation = min(found)
        return Strength(
            nominal,
            available,
            equation,
            tuple(notes),
            _steps(*((name, "Vc", value) for value, _n, name in found)),
        )

    def batten_notes(self) -> list[str]:
        """What E6.2(d) asks of tie plates and the battens do not meet.

        They lap onto the two shapes: their lines of welds are the gap apart.
        """
        if self.batten is None:
            return []
        length, t = self.batten
        out: list[str] = []
        if length < self.gap / 2.0 * (1.0 - 1e-9):
            out.append(
                "E6.2(d): a batten is shorter than half the distance between its lines of welds."
            )
        elif length < self.gap * (1.0 - 1e-9):
            out.append(
                "E6.2(d): the battens at the ends must be as long as the distance between "
                "their lines of welds."
            )
        if t < self.gap / 50.0 * (1.0 - 1e-9):
            out.append(
                "E6.2(d): a batten is thinner than 1/50 of the distance between its lines of welds."
            )
        return out


CompoundShape = BoxShape | CoveredShape | PairShape


def box_shape(spec: PlateBox) -> BoxShape:
    return BoxShape(spec.name, spec.d, spec.b, spec.tf, spec.tw)


def covered_shape(spec: CoverPlatedShape, base: object, family: str) -> CoveredShape:
    """``spec`` over ``base``, its rolled shape in the project's units.

    Raises:
        ValueError: ``base`` is not an I-shape.
    """
    if not isinstance(base, IShape):
        raise ValueError(f"{spec.name}: {spec.shape} is not an I-shape")
    return CoveredShape(spec.name, base, spec.plate_width, spec.plate_thickness, family)


def pair_shape(spec: DoubleSection, part: object, family: str) -> PairShape:
    """``spec`` with ``part``, one of its shapes in the project's units.

    Raises:
        ValueError: ``part`` is not a channel, an I-shape or a rectangular HSS.
    """
    half = spec.gap / 2.0
    ki = KI_OTHERS
    if isinstance(part, Channel):
        x_bar = part.bf - part.Iy / part.Sy
        width = part.bf
        if spec.facing == "backs":
            e, ki = x_bar + half, KI_CHANNELS
            shear_centre = abs(e - part.xo)
        else:
            e = width - x_bar + half
            shear_centre = e + part.xo
    elif isinstance(part, IShape | RectHSS):
        width = part.B if isinstance(part, RectHSS) else part.bf
        e = shear_centre = width / 2.0 + half
    else:
        raise ValueError(f"{spec.name}: a pair takes channels, I-shapes or rectangular HSS")
    batten = None
    if spec.batten_length is not None and spec.batten_thickness is not None:
        batten = (spec.batten_length, spec.batten_thickness)
    return PairShape(
        name=spec.name,
        part=part,
        e=e,
        half_width=width + half,
        shear_centre=shear_centre,
        gap=spec.gap,
        a=spec.connector_spacing,
        ki=ki,
        snug=spec.connectors == "snug",
        batten=batten,
        steel_family=family,
    )


__all__ = [
    "KI_CHANNELS",
    "KI_OTHERS",
    "BoxShape",
    "CompoundShape",
    "CoveredShape",
    "PairShape",
    "box_shape",
    "covered_shape",
    "pair_shape",
]
