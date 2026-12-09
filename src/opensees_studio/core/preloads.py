"""The static cases that run before a case, through chains of preloads.

A case's ``preload_case_ids`` name static cases that run first; each of those
may have preloads of its own. The analysis applies the whole history, oldest
first: case 1 preloaded by 2, itself preloaded by 3, runs 3, then 2, then 1.
A case reached through two branches (1 preloaded by 2 and 3, both preloaded by
4) runs once, the first time it is reached: a preload is a load already on the
structure, so applying it twice would double it.

No Qt, no OpenSees.
"""

from __future__ import annotations

from typing import Any

from opensees_studio.core.analysis import StaticCase


def preload_history(analyses: list[Any], case: Any) -> list[StaticCase]:
    """Every static case that runs before ``case``, oldest first, each once.

    Args:
        analyses: The project's analysis cases.
        case: The case whose preloads are wanted (it need not be in ``analyses``).

    Raises:
        ValueError: A preload is missing or the preloads form a cycle.
        TypeError: A preload is not a static case.
    """
    by_id = {c.id: c for c in analyses}
    history: list[StaticCase] = []
    seen: set[int] = set()

    def visit(current: Any, chain: tuple[int, ...]) -> None:
        for preload_id in getattr(current, "preload_case_ids", None) or []:
            if preload_id in chain or preload_id == current.id:
                raise ValueError(
                    f"AnalysisCase {current.id}: preload case {preload_id} creates a cycle."
                )
            if preload_id in seen:
                continue
            preload = by_id.get(preload_id)
            if preload is None:
                raise ValueError(
                    f"AnalysisCase {current.id}: preload_case_ids "
                    f"references missing AnalysisCase id={preload_id}."
                )
            if not isinstance(preload, StaticCase):
                raise TypeError(
                    f"AnalysisCase {current.id}: preload_case_ids only "
                    f"supports StaticCase entries; got {type(preload).__name__}."
                )
            visit(preload, (*chain, current.id))
            seen.add(preload_id)
            history.append(preload)

    visit(case, ())
    return history


def preload_pattern_ids(analyses: list[Any], case: Any) -> list[int]:
    """The patterns ``case``'s whole preload history applies, in order."""
    return [pid for preload in preload_history(analyses, case) for pid in preload.pattern_ids]
