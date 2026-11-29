"""The calculation memory of the masonry simplified check, in English or Spanish.

:func:`simplified_report` writes the result of
:func:`core.masonry.simplified.simplified_check` as Markdown: the method and
its clauses, the data, the storey table per direction, the walls, and the
conditions of the method. Masonry → Simplified Check saves it (Save Report…),
in the interface language. No Qt.
"""

from __future__ import annotations

from opensees_studio.core.masonry.simplified import (
    SimplifiedCheck,
    SimplifiedCheckSettings,
)
from opensees_studio.core.units import UnitSystem, labels_for

_ES = {
    "title": "Revisión rápida de muros de mampostería: método simplificado (NTC-M 2023)",
    "method": (
        "Método simplificado de la NTC-Mampostería 2023 (CDMX), 12.3.2.4, para "
        "estructuras Tipo II (1.6.1). El cortante de cada entrepiso se reparte entre "
        "los muros en proporción a su área efectiva AE = FAE·AT, con "
        "FAE = (1.33 L/H)² ≤ 1 (12.3.2.4.2.a), y cada muro se revisa con "
        "VmR = FR (0.5 v'm AT + 0.3 P) ≤ 1.5 FR v'm AT (12.4.3.2.1), P la carga "
        "vertical sin factorizar a media altura. No se cuenta el refuerzo horizontal (VsR)."
    ),
    "data": "Datos",
    "seismic": "Sismo",
    "storeys": "Entrepisos",
    "walls": "Muros",
    "conditions": "Condiciones del método",
    "storey": "Entrepiso",
    "floor": "Nivel del piso",
    "area": "Área de piso",
    "weight": "Peso W",
    "force": "Fuerza F",
    "shear": "Cortante Vu",
    "ratio_x": "Relación X",
    "ratio_y": "Relación Y",
    "direction": "Dirección",
    "wall": "Muro",
    "ratio": "Relación",
    "status": "Estado",
    "clause": "Inciso",
    "condition": "Condición",
    "ok": "Cumple",
    "fails": "No cumple",
    "confirm": "Confirmar",
    "passes": "Todos los muros resisten el cortante de su entrepiso.",
    "not_passes": "Hay muros cuya relación demanda/resistencia pasa de 1.",
    "not_applies": "La estructura no cumple las condiciones del método simplificado: "
    "analizar con el método general (12.3.2.4.1).",
    "vm": "v'm",
    "fr": "FR",
    "unit_weight": "Peso volumétrico de la mampostería",
    "dead": "Carga muerta de piso",
    "live": "Carga viva de piso con sismo",
    "roof_live": "Carga viva de azotea con sismo",
    "load_factor": "Factor de carga del sismo",
    "c": "Coeficiente sísmico c",
    "total_weight": "Peso total W",
    "base_shear": "Cortante basal c·W",
    "templates": {
        "area": "Área construida {area} m² (a lo sumo 250 m²).",
        "storeys": "{n} entrepiso(s) de muros (a lo sumo 2).",
        "height": "Altura {h} m (a lo sumo 5.5 m).",
        "plan_ratio": "Planta de {a} × {b} m: relación {r} (a lo sumo 2).",
        "slenderness": "Altura entre el lado menor de la planta {r} (a lo sumo 1.5).",
        "walls": "Entrepiso {i}: no hay muros de carga en {d}.",
        "perimeter": "Entrepiso {i}, {d}: los muros perimetrales del lado {side} miden {l}; "
        "la mitad del lado de la planta es {half}.",
        "eccentricity": "Entrepiso {i}, {d}: excentricidad de las áreas efectivas {e}, "
        "0.1 B = {limit}.",
        "floors": "Pisos y techo son losas que ligan los muros y son rígidas al corte.",
        "flexible": "Techo o piso liviano (flexible): el método simplificado no se aplica.",
        "continuity": "Al menos 75 % de la carga vertical en muros continuos desde la cimentación.",
        "rooms": "Áreas internas aproximadamente rectangulares, lado corto de 4 m a lo sumo.",
        "appendix": "Cubo de escaleras o cuarto de azotea de 15 % del área de la planta alta a lo sumo.",
    },
}

_EN = {
    "title": "Quick check of masonry walls: simplified method (NTC-M 2023)",
    "method": (
        "Simplified method of the NTC-Mampostería 2023 (Mexico City), 12.3.2.4, for "
        "Type II structures (1.6.1). The shear of each storey is shared among the "
        "walls in proportion to their effective area AE = FAE·AT, with "
        "FAE = (1.33 L/H)² ≤ 1 (12.3.2.4.2.a), and each wall is checked with "
        "VmR = FR (0.5 v'm AT + 0.3 P) ≤ 1.5 FR v'm AT (12.4.3.2.1), P the unfactored "
        "vertical load at mid-height. Horizontal reinforcement (VsR) is not counted."
    ),
    "data": "Data",
    "seismic": "Earthquake",
    "storeys": "Storeys",
    "walls": "Walls",
    "conditions": "Conditions of the method",
    "storey": "Storey",
    "floor": "Floor level",
    "area": "Floor area",
    "weight": "Weight W",
    "force": "Force F",
    "shear": "Shear Vu",
    "ratio_x": "Ratio X",
    "ratio_y": "Ratio Y",
    "direction": "Direction",
    "wall": "Wall",
    "ratio": "Ratio",
    "status": "Status",
    "clause": "Clause",
    "condition": "Condition",
    "ok": "Met",
    "fails": "Not met",
    "confirm": "Confirm",
    "passes": "Every wall resists the shear of its storey.",
    "not_passes": "Some walls have a demand over strength ratio above 1.",
    "not_applies": "The structure does not meet the conditions of the simplified method: "
    "use the general method (12.3.2.4.1).",
    "vm": "v'm",
    "fr": "FR",
    "unit_weight": "Unit weight of the masonry",
    "dead": "Floor dead load",
    "live": "Floor live load with earthquake",
    "roof_live": "Roof live load with earthquake",
    "load_factor": "Load factor of the earthquake",
    "c": "Seismic coefficient c",
    "total_weight": "Total weight W",
    "base_shear": "Base shear c·W",
    "templates": {},
}


#: The words of a coefficient's note (``core.rnc07.reduced_coefficient``) in Spanish.
_NOTE_ES = (
    ("given by hand", "dado a mano"),
    ("without a rigid diaphragm", "sin diafragma rígido"),
    ("no rigid diaphragm", "sin diafragma rígido"),
    ("less than 4 m", "menos de 4 m"),
    ("4 to 7 m", "entre 4 y 7 m"),
    ("7 to 13 m", "entre 7 y 13 m"),
    ("solid pieces", "piezas macizas"),
    ("hollow pieces", "piezas huecas"),
    ("Group A x 1.5", "Grupo A × 1.5"),
    ("zone", "zona"),
    ("soil", "suelo"),
)


def _note(note: str, language: str) -> str:
    if language == "es":
        for en, es in _NOTE_ES:
            note = note.replace(en, es)
    return note


def _f(value: float) -> str:
    return f"{value:.4g}"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def simplified_report(
    result: SimplifiedCheck,
    settings: SimplifiedCheckSettings,
    units: UnitSystem = UnitSystem.SI_M_N,
    language: str = "en",
) -> str:
    """The memory of ``result`` as Markdown, in ``language`` (``"en"`` or ``"es"``)."""
    t = _ES if language == "es" else _EN
    templates: dict[str, str] = t["templates"]  # type: ignore[assignment]
    labels = labels_for(units)
    length, force = labels.length, labels.force
    out = [f"# {t['title']}", "", str(t["method"]), "", f"## {t['data']}", ""]
    out += _table(
        ["", ""],
        [
            [str(t["vm"]), f"{settings.vm_mpa:g} MPa"],
            [str(t["fr"]), f"{settings.fr:g}"],
            [str(t["unit_weight"]), f"{settings.unit_weight_kn_m3:g} kN/m³"],
            [str(t["dead"]), f"{settings.floor_dead_kpa:g} kPa"],
            [str(t["live"]), f"{settings.floor_live_kpa:g} kPa"],
            [str(t["roof_live"]), f"{settings.roof_live_kpa:g} kPa"],
            [str(t["load_factor"]), f"{settings.load_factor:g}"],
        ],
    )
    out += ["", f"## {t['seismic']}", ""]
    out += _table(
        ["", ""],
        [
            [str(t["c"]), f"{_f(result.coefficient)} ({_note(result.code_note, language)})"],
            [str(t["total_weight"]), f"{_f(result.total_weight)} {force}"],
            [str(t["base_shear"]), f"{_f(result.base_shear)} {force}"],
        ],
    )
    out += ["", f"## {t['storeys']}", ""]
    out += _table(
        [
            str(t["storey"]),
            f"{t['floor']} ({length})",
            f"{t['area']} ({length}²)",
            f"{t['weight']} ({force})",
            f"{t['force']} ({force})",
            f"{t['shear']} ({force})",
            str(t["ratio_x"]),
            str(t["ratio_y"]),
        ],
        [
            [
                str(s.index),
                _f(s.floor),
                _f(s.floor_area),
                _f(s.weight),
                _f(s.force),
                _f(s.shear),
                f"{s.ratio(0):.3f}",
                f"{s.ratio(1):.3f}",
            ]
            for s in result.storeys
        ],
    )
    out += ["", f"## {t['walls']}", ""]
    out += _table(
        [
            str(t["storey"]),
            str(t["direction"]),
            str(t["wall"]),
            f"L ({length})",
            f"H ({length})",
            f"AT ({length}²)",
            "FAE",
            f"AE ({length}²)",
            f"P ({force})",
            f"Vu ({force})",
            f"VmR ({force})",
            str(t["ratio"]),
        ],
        [
            [
                str(s.index),
                "XY"[w.direction],
                w.name,
                _f(w.length),
                _f(w.height),
                _f(w.at),
                f"{w.fae:.3f}",
                _f(w.ae),
                _f(w.p),
                _f(w.demand),
                _f(w.capacity),
                f"{w.ratio:.3f}",
            ]
            for s in result.storeys
            for w in s.walls
        ],
    )
    out += ["", f"## {t['conditions']}", ""]
    out += _table(
        [str(t["status"]), str(t["clause"]), str(t["condition"])],
        [
            [
                str(t[c.status]),
                c.clause,
                templates.get(c.key, c.template).format(**dict(c.values)),
            ]
            for c in result.conditions
        ],
    )
    out += ["", str(t["passes"] if result.passes else t["not_passes"])]
    if not result.method_applies:
        out += ["", str(t["not_applies"])]
    return "\n".join(out) + "\n"


__all__ = ["simplified_report"]
