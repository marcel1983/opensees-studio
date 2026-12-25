"""How many cases run at a time: cores, memory and the user's setting."""

from __future__ import annotations

import pytest

from opensees_studio.services import cpu_budget


def test_the_cores_of_this_computer_are_found() -> None:
    assert 1 <= cpu_budget.physical_cores() <= cpu_budget.logical_cores()
    free = cpu_budget.available_memory()
    assert free is None or free > 0


@pytest.mark.parametrize(("cores", "expected"), [(1, 1), (2, 2), (4, 3), (8, 7), (64, 16)])
def test_automatic_leaves_a_core_free(monkeypatch, cores: int, expected: int) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cpu_budget, "physical_cores", lambda: cores)
    assert cpu_budget.automatic_workers() == expected
    assert cpu_budget.requested_workers(0) == expected


def test_a_setting_never_passes_the_processor(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cpu_budget, "logical_cores", lambda: 8)
    assert cpu_budget.requested_workers(3) == 3
    assert cpu_budget.requested_workers(100) == 8


def test_memory_limits_the_workers_but_never_to_none(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cpu_budget, "available_memory", lambda: 8_000)
    assert cpu_budget.fit_memory(8, 2_000) == 3
    assert cpu_budget.fit_memory(8, 100_000) == 1
    monkeypatch.setattr(cpu_budget, "available_memory", lambda: None)
    assert cpu_budget.fit_memory(8, 2_000) == 8


def test_an_unreadable_probe_falls_back_to_the_logical_cores(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def _fail(*_args: object) -> int:
        raise OSError

    for name in ("_linux_cores", "_windows_cores", "_sysctl"):
        monkeypatch.setattr(cpu_budget, name, _fail)
    assert cpu_budget.physical_cores() == cpu_budget.logical_cores()
