"""Módulo integrador del Ciclo Combinado 1x1 (GE 7FA + HRSG + Toshiba).

Integra `gas_turbine.py` y `steam_turbine.py` sin modificarlos para evaluar
los incisos i) a n) bajo los dos escenarios:
- CON regenerador en la GTE (ε = 0.80): incisos i), j), k) + advertencia técnica HRSG.
- SIN regenerador en la GTE: incisos l), m), n).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from gas_turbine import GasTurbineConfig, GasTurbineResults, solve_gas_turbine
from steam_turbine import SteamTurbineConfig, SteamTurbineResults, solve_steam_turbine

RESIDUAL_TOL = 1e-6


@dataclass(frozen=True)
class ScenarioCCPP:
    """Resultados de un escenario de operación del ciclo combinado (CCPP)."""

    name: str
    has_regenerator: bool
    t_gas_in_hrsg_c: float
    t_gas_out_hrsg_c: float
    t_steam_max_c: float
    hrsg_temp_feasible: bool
    hrsg_warning: str
    delta_h_gas_hrsg_j_kg: float
    q_hrsg_mw: float
    alpha: float
    m_dot_steam_kg_s: float
    w_net_gte_mw: float
    w_net_steam_mw: float
    w_net_cc_mw: float
    q_in_mw: float
    q_stack_mw: float
    q_cond_mw: float
    eta_th_cc: float
    residuals: Dict[str, float]


@dataclass(frozen=True)
class CombinedCycleResults:
    """Resultados integrados completos (incisos a–n) de la planta 1x1."""

    gas: GasTurbineResults
    steam: SteamTurbineResults
    with_regen: ScenarioCCPP
    without_regen: ScenarioCCPP
    all_residuals: Dict[str, float]


def _solve_scenario(
    name: str,
    has_regenerator: bool,
    gas: GasTurbineResults,
    steam: SteamTurbineResults,
) -> ScenarioCCPP:
    gas_states = gas.states_regen if has_regenerator else gas.states_simple
    g1 = gas_states["G1"]
    g_in_hrsg = gas_states["G6"]  # G6 = salida regenerador (con reg.) o G4 (sin reg.)
    g7 = gas_states["G7"]  # 100 °C salida chimenea HRSG

    m_dot_air = gas.config.m_dot_kg_s
    q_hrsg_vapor_j_kg = steam.q_hrsg_vapor_j_kg
    w_net_vapor_j_kg = steam.w_net_vapor_j_kg
    q_cond_vapor_j_kg = steam.q_cond_j_kg

    # Balance de 1ª Ley en el HRSG hasta T_G7 = 100 °C
    delta_h_gas_hrsg = g_in_hrsg.h_j_kg - g7.h_j_kg
    if delta_h_gas_hrsg <= 0.0:
        raise ValueError(f"Escenario {name}: caída de entalpía en HRSG no positiva.")

    q_hrsg_w = m_dot_air * delta_h_gas_hrsg
    alpha = delta_h_gas_hrsg / q_hrsg_vapor_j_kg
    m_dot_steam = alpha * m_dot_air

    w_net_gte_w = gas.w_net_mw * 1e6
    w_net_steam_w = m_dot_steam * w_net_vapor_j_kg
    w_net_cc_w = w_net_gte_w + w_net_steam_w

    q_in_w = (gas.q_in_regen_mw if has_regenerator else gas.q_in_simple_mw) * 1e6
    eta_th_cc = w_net_cc_w / q_in_w

    # Rechazos de calor del volumen de control global del CCPP
    q_stack_w = m_dot_air * (g7.h_j_kg - g1.h_j_kg)
    q_cond_w = m_dot_steam * q_cond_vapor_j_kg

    # Verificación térmica (2ª Ley) en extremo caliente del HRSG
    t_steam_max_c = steam.states["S9"].t_c
    t_gas_in_c = g_in_hrsg.t_c
    hrsg_temp_feasible = t_gas_in_c > t_steam_max_c
    if not hrsg_temp_feasible:
        hrsg_warning = (
            f"ADVERTENCIA TÉCNICA (HRSG — {name}): T_gas_entrada_HRSG "
            f"(G6 = {t_gas_in_c:.2f} °C) es menor que T_S9 ({t_steam_max_c:.2f} °C), "
            f"cruce térmico de 2.ª ley en el sobrecalentador/recalentador. "
            f"Se mantiene el balance de 1.ª ley hasta T_G7 = {g7.t_c:.2f} °C según enunciado."
        )
    else:
        hrsg_warning = ""

    # Verificación de residuos de 1ª Ley (< 1e-6)
    prefix = "ccpp_con_reg" if has_regenerator else "ccpp_sin_reg"
    res_hrsg = abs(q_hrsg_w - m_dot_steam * q_hrsg_vapor_j_kg) / q_hrsg_w
    res_global = abs(q_in_w - (w_net_cc_w + q_stack_w + q_cond_w)) / q_in_w

    residuals: Dict[str, float] = {
        f"{prefix}_balance_HRSG_rel": res_hrsg,
        f"{prefix}_balance_global_1ra_ley_rel": res_global,
    }
    if has_regenerator:
        # Consistencia exacta contra steam_turbine.py (inciso g)
        residuals["consistencia_W_steam_reg_MW"] = abs(
            (w_net_steam_w / 1e6) - steam.w_net_vapor_reg_mw
        )
        residuals["consistencia_alpha_reg"] = abs(alpha - steam.alpha_reg)

    for r_name, r_val in residuals.items():
        if r_val >= RESIDUAL_TOL:
            raise AssertionError(
                f"Residuo fuera de tolerancia ({r_name} = {r_val:.3e} >= {RESIDUAL_TOL:.1e})"
            )

    return ScenarioCCPP(
        name=name,
        has_regenerator=has_regenerator,
        t_gas_in_hrsg_c=t_gas_in_c,
        t_gas_out_hrsg_c=g7.t_c,
        t_steam_max_c=t_steam_max_c,
        hrsg_temp_feasible=hrsg_temp_feasible,
        hrsg_warning=hrsg_warning,
        delta_h_gas_hrsg_j_kg=delta_h_gas_hrsg,
        q_hrsg_mw=q_hrsg_w / 1e6,
        alpha=alpha,
        m_dot_steam_kg_s=m_dot_steam,
        w_net_gte_mw=w_net_gte_w / 1e6,
        w_net_steam_mw=w_net_steam_w / 1e6,
        w_net_cc_mw=w_net_cc_w / 1e6,
        q_in_mw=q_in_w / 1e6,
        q_stack_mw=q_stack_w / 1e6,
        q_cond_mw=q_cond_w / 1e6,
        eta_th_cc=eta_th_cc,
        residuals=residuals,
    )


def solve_combined_cycle(
    gas_config: GasTurbineConfig | None = None,
    steam_config: SteamTurbineConfig | None = None,
) -> CombinedCycleResults:
    """Resuelve el ciclo combinado completo (incisos a–n) CON y SIN regenerador."""
    gas_res = solve_gas_turbine(gas_config)
    steam_res = solve_steam_turbine(steam_config, gas_results=gas_res)

    with_regen = _solve_scenario(
        name="CCPP CON regenerador (ε = 0.80)",
        has_regenerator=True,
        gas=gas_res,
        steam=steam_res,
    )
    without_regen = _solve_scenario(
        name="CCPP SIN regenerador",
        has_regenerator=False,
        gas=gas_res,
        steam=steam_res,
    )

    all_residuals: Dict[str, float] = {}
    for k, v in gas_res.residuals.items():
        all_residuals[f"gte_{k}"] = v
    for k, v in steam_res.residuals.items():
        all_residuals[f"vapor_{k}"] = v
    all_residuals.update(with_regen.residuals)
    all_residuals.update(without_regen.residuals)

    for name, val in all_residuals.items():
        if val >= RESIDUAL_TOL:
            raise AssertionError(
                f"Residuo global fuera de tolerancia ({name} = {val:.3e} >= {RESIDUAL_TOL:.1e})"
            )

    return CombinedCycleResults(
        gas=gas_res,
        steam=steam_res,
        with_regen=with_regen,
        without_regen=without_regen,
        all_residuals=all_residuals,
    )


def build_incisos_records(res: CombinedCycleResults) -> List[Dict[str, object]]:
    """Construye la tabla estructurada de resultados para los incisos a) a n)."""
    g = res.gas
    s = res.steam
    cc_reg = res.with_regen
    cc_sin = res.without_regen

    return [
        {
            "Inciso": "a)",
            "Subsistema": "Ciclo de Gas (GE 7FA)",
            "Concepto": "Eficiencia isentrópica del compresor (η_c)",
            "Valor": round(g.eta_c, 6),
            "Unidad": "adim.",
            "Resultado": f"{g.eta_c:.6f} ({g.eta_c * 100:.2f} %)",
        },
        {
            "Inciso": "b)",
            "Subsistema": "Ciclo de Gas (GE 7FA)",
            "Concepto": "Eficiencia isentrópica de la turbina (η_t)",
            "Valor": round(g.eta_t, 6),
            "Unidad": "adim.",
            "Resultado": f"{g.eta_t:.6f} ({g.eta_t * 100:.2f} %)",
        },
        {
            "Inciso": "c)",
            "Subsistema": "Ciclo de Gas (GE 7FA)",
            "Concepto": "Eficiencia térmica ciclo simple (η_th,GTE)",
            "Valor": round(g.eta_th_simple, 6),
            "Unidad": "adim.",
            "Resultado": f"{g.eta_th_simple:.6f} ({g.eta_th_simple * 100:.2f} %)",
        },
        {
            "Inciso": "d)",
            "Subsistema": "Ciclo de Gas (GE 7FA)",
            "Concepto": "Potencia neta del ciclo de gas (W_net,GTE)",
            "Valor": round(g.w_net_mw, 4),
            "Unidad": "MW",
            "Resultado": f"{g.w_net_mw:.2f} MW",
        },
        {
            "Inciso": "e)",
            "Subsistema": "Ciclo de Gas (GE 7FA)",
            "Concepto": "Eficiencia térmica con regenerador (ε = 0.80)",
            "Valor": round(g.eta_th_regen, 6),
            "Unidad": "adim.",
            "Resultado": f"{g.eta_th_regen:.6f} ({g.eta_th_regen * 100:.2f} %)",
        },
        {
            "Inciso": "f)",
            "Subsistema": "Ciclo de Vapor (Toshiba)",
            "Concepto": "Fracciones de extracción OFWH (w, y, z)",
            "Valor": round(s.w + s.y + s.z, 6),
            "Unidad": "kg/kg_S9",
            "Resultado": f"w={s.w:.6f}, y={s.y:.6f}, z={s.z:.6f} (suma={s.w+s.y+s.z:.6f})",
        },
        {
            "Inciso": "g)",
            "Subsistema": "Ciclo de Vapor (Toshiba)",
            "Concepto": "Potencia neta del ciclo de vapor (con reg. GTE)",
            "Valor": round(s.w_net_vapor_reg_mw, 4),
            "Unidad": "MW",
            "Resultado": f"{s.w_net_vapor_reg_mw:.2f} MW",
        },
        {
            "Inciso": "h)",
            "Subsistema": "Ciclo de Vapor (Toshiba)",
            "Concepto": "Eficiencia térmica del ciclo Rankine (η_th,Rankine)",
            "Valor": round(s.eta_th_rankine, 6),
            "Unidad": "adim.",
            "Resultado": f"{s.eta_th_rankine:.6f} ({s.eta_th_rankine * 100:.2f} %)",
        },
        {
            "Inciso": "i)",
            "Subsistema": "CCPP CON regenerador",
            "Concepto": "Relación de flujos α_reg = m_dot_steam / m_dot_gas",
            "Valor": round(cc_reg.alpha, 6),
            "Unidad": "kg_v/kg_g",
            "Resultado": f"{cc_reg.alpha:.6f} (m_dot_v = {cc_reg.m_dot_steam_kg_s:.2f} kg/s)",
        },
        {
            "Inciso": "j)",
            "Subsistema": "CCPP CON regenerador",
            "Concepto": "Potencia neta total CCPP con regenerador",
            "Valor": round(cc_reg.w_net_cc_mw, 4),
            "Unidad": "MW",
            "Resultado": f"{cc_reg.w_net_cc_mw:.2f} MW",
        },
        {
            "Inciso": "k)",
            "Subsistema": "CCPP CON regenerador",
            "Concepto": "Eficiencia térmica global CCPP con regenerador*",
            "Valor": round(cc_reg.eta_th_cc, 6),
            "Unidad": "adim.",
            "Resultado": f"{cc_reg.eta_th_cc:.6f} ({cc_reg.eta_th_cc * 100:.2f} %)*",
        },
        {
            "Inciso": "l)",
            "Subsistema": "CCPP SIN regenerador",
            "Concepto": "Relación de flujos α_sin_reg = m_dot_steam / m_dot_gas",
            "Valor": round(cc_sin.alpha, 6),
            "Unidad": "kg_v/kg_g",
            "Resultado": f"{cc_sin.alpha:.6f} (m_dot_v = {cc_sin.m_dot_steam_kg_s:.2f} kg/s)",
        },
        {
            "Inciso": "m)",
            "Subsistema": "CCPP SIN regenerador",
            "Concepto": "Potencia neta total CCPP sin regenerador",
            "Valor": round(cc_sin.w_net_cc_mw, 4),
            "Unidad": "MW",
            "Resultado": f"{cc_sin.w_net_cc_mw:.2f} MW",
        },
        {
            "Inciso": "n)",
            "Subsistema": "CCPP SIN regenerador",
            "Concepto": "Eficiencia térmica global CCPP sin regenerador",
            "Valor": round(cc_sin.eta_th_cc, 6),
            "Unidad": "adim.",
            "Resultado": f"{cc_sin.eta_th_cc:.6f} ({cc_sin.eta_th_cc * 100:.2f} %)",
        },
    ]
