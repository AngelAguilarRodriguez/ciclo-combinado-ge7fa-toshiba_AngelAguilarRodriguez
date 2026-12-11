"""Pruebas unitarias e integración para el proyecto de Ciclo Combinado 1x1."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

from combined_cycle import solve_combined_cycle

BASE_DIR = Path(__file__).resolve().parent
TOL = 1e-6


@pytest.fixture(scope="module")
def cc_results():
    """Resuelve una sola vez el ciclo combinado completo para la suite de pruebas."""
    return solve_combined_cycle()


def test_gas_turbine_simple_cycle_targets(cc_results) -> None:
    """Reproduce exactamente W_net_GTE = 159.00 MW y η_th_simple = 0.36 (< 1e-6)."""
    gas = cc_results.gas
    assert abs(gas.w_net_mw - 159.0) < TOL
    assert abs(gas.eta_th_simple - 0.36) < TOL
    assert 0.0 < gas.eta_c < 1.0
    assert 0.0 < gas.eta_t < 1.0
    assert gas.eta_th_regen > gas.eta_th_simple


def test_all_cycle_balances_close(cc_results) -> None:
    """Todos los residuos de balances de masa y energía cierran con residuo < 1e-6."""
    assert len(cc_results.all_residuals) > 0
    for name, residual in cc_results.all_residuals.items():
        assert residual < TOL, f"Residuo {name} = {residual:.3e} supera {TOL:.1e}"


def test_steam_fractions_and_lpt_superheated_outlet(cc_results) -> None:
    """Verifica 0 < w + y + z < 1 y que la salida de LPT (S16) sea vapor sobrecalentado."""
    steam = cc_results.steam
    assert 0.0 < steam.w < 1.0
    assert 0.0 < steam.y < 1.0
    assert 0.0 < steam.z < 1.0
    assert 0.0 < (steam.w + steam.y + steam.z) < 1.0

    s16 = steam.states["S16"]
    assert s16.phase_label == "Vapor sobrecalentado"
    assert s16.quality is None


def test_second_law_entropy_increase_steam_turbines_and_pumps(cc_results) -> None:
    """Las entropías de salida deben ser >= entrada en todas las turbinas y bombas de vapor."""
    st = cc_results.steam.states

    pump_pairs = [
        ("S1", "S2"),  # P1
        ("S3", "S4"),  # P2
        ("S5", "S6"),  # P3
        ("S7", "S8"),  # P4
    ]
    turbine_pairs = [
        ("S9", "S10"),   # HPT
        ("S11", "S12"),  # IPT tramo 1
        ("S12", "S13"),  # IPT tramo 2
        ("S14", "S15"),  # LPT tramo 1
        ("S15", "S16"),  # LPT tramo 2
    ]

    for s_in, s_out in pump_pairs + turbine_pairs:
        assert st[s_out].s_j_kg_k >= st[s_in].s_j_kg_k, (
            f"Violación 2.ª ley en {s_in}->{s_out}: "
            f"s_out={st[s_out].s_j_kg_k:.4f} < s_in={st[s_in].s_j_kg_k:.4f}"
        )


def test_main_runs_and_generates_deliverables() -> None:
    """main.py ejecuta sin errores y genera Excel, CSV y gráfica PNG no vacíos."""
    proc = subprocess.run(
        [sys.executable, str(BASE_DIR / "main.py")],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0

    for filename in (
        "resultados_etapa2.xlsx",
        "resultados_etapa2.csv",
        "comparacion_ccpp.png",
    ):
        file_path = BASE_DIR / filename
        assert file_path.is_file(), f"No se generó {filename}"
        assert file_path.stat().st_size > 0, f"El archivo {filename} está vacío"
