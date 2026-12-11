"""Módulo del ciclo de gas (GE 7FA — Ciclo Brayton simple y con regenerador).

Modelo termodinámico congelado en SPEC.md:
- Aire estándar con propiedades variables (`Air` en CoolProp evaluado a baja
  presión de referencia para entalpías ideales h(T) y entropías estándar s°(T),
  equivalente a la Tabla A-17 de Çengel).
- Incisos cubiertos: a) η_c, b) η_t, c) η_th simple, d) W_net (solo en MW),
  e) η_th con regenerador (ε = 0.80).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict

from CoolProp.CoolProp import PropsSI
from tabulate import tabulate

FLUID = "Air"
# Presión baja de referencia para comportamiento de gas ideal (equiv. Tabla A-17)
P_IDEAL_REF_PA = 1_000.0  # 1 kPa (Z ≈ 1.00000 en todo el rango de 290 K a 1600 K)
R_AIR_J_KG_K = PropsSI("gas_constant", FLUID) / PropsSI("molar_mass", FLUID)
RESIDUAL_TOL = 1e-6


@dataclass(frozen=True)
class GasTurbineConfig:
    """Parámetros de operación del ciclo de gas GE 7FA (unidades SI internas)."""

    t1_c: float = 17.0
    p1_pa: float = 100_000.0
    rp: float = 14.7
    t3_c: float = 1288.0
    m_dot_kg_h: float = 1_536_000.0
    eta_th_simple_target: float = 0.36
    w_net_mw_target: float = 159.0
    epsilon_reg: float = 0.80
    t7_c: float = 100.0

    @property
    def t1_k(self) -> float:
        return self.t1_c + 273.15

    @property
    def t3_k(self) -> float:
        return self.t3_c + 273.15

    @property
    def t7_k(self) -> float:
        return self.t7_c + 273.15

    @property
    def p2_pa(self) -> float:
        return self.p1_pa * self.rp

    @property
    def m_dot_kg_s(self) -> float:
        return self.m_dot_kg_h / 3600.0

    @property
    def w_net_w_target(self) -> float:
        return self.w_net_mw_target * 1e6


@dataclass(frozen=True)
class GasState:
    """Estado termodinámico de aire ideal en el ciclo de gas (unidades SI)."""

    code: str
    description: str
    p_pa: float
    t_k: float
    h_j_kg: float
    s0_j_kg_k: float

    @property
    def p_kpa(self) -> float:
        return self.p_pa / 1e3

    @property
    def t_c(self) -> float:
        return self.t_k - 273.15

    @property
    def h_kj_kg(self) -> float:
        return self.h_j_kg / 1e3


@dataclass(frozen=True)
class GasTurbineResults:
    """Resultados completos del ciclo de gas (sin y con regenerador)."""

    config: GasTurbineConfig
    states_simple: Dict[str, GasState]
    states_regen: Dict[str, GasState]
    state_g2s: GasState
    state_g4s: GasState
    eta_c: float
    eta_t: float
    eta_th_simple: float
    w_net_mw: float
    eta_th_regen: float
    w_c_j_kg: float
    w_t_j_kg: float
    w_net_j_kg: float
    q_in_simple_j_kg: float
    q_in_regen_j_kg: float
    q_in_simple_mw: float
    q_in_regen_mw: float
    residuals: Dict[str, float]


def air_h_from_t(t_k: float) -> float:
    """Entalpía específica ideal h(T) [J/kg] evaluada con CoolProp Air a baja presión."""
    return float(PropsSI("H", "T", t_k, "P", P_IDEAL_REF_PA, FLUID))


def air_s0_from_t(t_k: float) -> float:
    """Entropía estándar ideal s°(T) [J/(kg·K)] evaluada a P_IDEAL_REF_PA."""
    return float(PropsSI("S", "T", t_k, "P", P_IDEAL_REF_PA, FLUID))


def air_t_from_h(h_j_kg: float) -> float:
    """Temperatura ideal T(h) [K] invirtiendo h(T) a P_IDEAL_REF_PA."""
    return float(PropsSI("T", "H", h_j_kg, "P", P_IDEAL_REF_PA, FLUID))


def air_t_from_s0(s0_j_kg_k: float) -> float:
    """Temperatura ideal T(s°) [K] invirtiendo s°(T) a P_IDEAL_REF_PA."""
    return float(PropsSI("T", "S", s0_j_kg_k, "P", P_IDEAL_REF_PA, FLUID))


def _make_state_from_t(code: str, description: str, p_pa: float, t_k: float) -> GasState:
    return GasState(
        code=code,
        description=description,
        p_pa=p_pa,
        t_k=t_k,
        h_j_kg=air_h_from_t(t_k),
        s0_j_kg_k=air_s0_from_t(t_k),
    )


def _make_state_from_h(code: str, description: str, p_pa: float, h_j_kg: float) -> GasState:
    t_k = air_t_from_h(h_j_kg)
    return GasState(
        code=code,
        description=description,
        p_pa=p_pa,
        t_k=t_k,
        h_j_kg=h_j_kg,
        s0_j_kg_k=air_s0_from_t(t_k),
    )


def solve_gas_turbine(config: GasTurbineConfig | None = None) -> GasTurbineResults:
    """Resuelve el ciclo de gas GE 7FA (incisos a–e) y verifica balances de 1ª Ley."""
    cfg = config or GasTurbineConfig()

    p1 = cfg.p1_pa
    p2 = cfg.p2_pa
    p3 = p2
    p4 = p1
    m_dot = cfg.m_dot_kg_s

    # 1. Estados conocidos por temperatura: G1 (ambiente), G3 (entrada turbina), G7 (chimenea)
    g1 = _make_state_from_t("G1", "Entrada compresor (ambiente)", p1, cfg.t1_k)
    g3 = _make_state_from_t("G3", "Entrada turbina de gas", p3, cfg.t3_k)
    g7 = _make_state_from_t("G7", "Salida gases HRSG (chimenea)", p1, cfg.t7_k)

    # 2. Sistema de 1ª Ley en ciclo simple (W_net = 159 MW, η_th = 0.36)
    w_net_j_kg = cfg.w_net_w_target / m_dot
    q_in_simple_j_kg = w_net_j_kg / cfg.eta_th_simple_target

    # De q_in_simple = h_G3 - h_G2 -> h_G2
    h_g2 = g3.h_j_kg - q_in_simple_j_kg
    g2 = _make_state_from_h("G2", "Salida compresor", p2, h_g2)
    w_c_j_kg = g2.h_j_kg - g1.h_j_kg

    # De w_net = w_t - w_c -> w_t y h_G4
    w_t_j_kg = w_net_j_kg + w_c_j_kg
    h_g4 = g3.h_j_kg - w_t_j_kg
    g4 = _make_state_from_h("G4", "Salida turbina de gas", p4, h_g4)

    # 3. Estados isentrópicos (gas ideal de cp variable: Δs = s°(T2) - s°(T1) - R*ln(P2/P1) = 0)
    s0_g2s = g1.s0_j_kg_k + R_AIR_J_KG_K * math.log(cfg.rp)
    t_g2s = air_t_from_s0(s0_g2s)
    g2s = _make_state_from_t("G2s", "Salida compresor isentrópica", p2, t_g2s)

    s0_g4s = g3.s0_j_kg_k - R_AIR_J_KG_K * math.log(cfg.rp)
    t_g4s = air_t_from_s0(s0_g4s)
    g4s = _make_state_from_t("G4s", "Salida turbina isentrópica", p4, t_g4s)

    # Incisos a) y b): eficiencias isentrópicas
    eta_c = (g2s.h_j_kg - g1.h_j_kg) / (g2.h_j_kg - g1.h_j_kg)
    eta_t = (g3.h_j_kg - g4.h_j_kg) / (g3.h_j_kg - g4s.h_j_kg)

    # Verificación incisos c) y d) a partir de las entalpías resueltas
    w_net_calc_j_kg = (g3.h_j_kg - g4.h_j_kg) - (g2.h_j_kg - g1.h_j_kg)
    q_in_simple_calc_j_kg = g3.h_j_kg - g2.h_j_kg
    eta_th_simple = w_net_calc_j_kg / q_in_simple_calc_j_kg
    w_net_mw = (m_dot * w_net_calc_j_kg) / 1e6

    # 4. Ciclo con regenerador (efectividad ε = 0.80)
    if g4.h_j_kg <= g2.h_j_kg:
        raise ValueError("Regeneración inviable: h_G4 debe ser mayor que h_G2.")

    h_g5_reg = g2.h_j_kg + cfg.epsilon_reg * (g4.h_j_kg - g2.h_j_kg)
    h_g6_reg = g4.h_j_kg - (h_g5_reg - g2.h_j_kg)
    g5_reg = _make_state_from_h(
        "G5", "Salida lado frío regenerador (entrada combustión)", p2, h_g5_reg
    )
    g6_reg = _make_state_from_h(
        "G6", "Salida lado caliente regenerador (entrada HRSG)", p4, h_g6_reg
    )

    q_in_regen_j_kg = g3.h_j_kg - g5_reg.h_j_kg
    eta_th_regen = w_net_calc_j_kg / q_in_regen_j_kg

    # Estados G5 y G6 en ciclo simple (bypass de regenerador para mantener índices G1–G7)
    g5_simple = GasState(
        code="G5",
        description="Bypass regenerador (= G2, entrada combustión)",
        p_pa=g2.p_pa,
        t_k=g2.t_k,
        h_j_kg=g2.h_j_kg,
        s0_j_kg_k=g2.s0_j_kg_k,
    )
    g6_simple = GasState(
        code="G6",
        description="Bypass regenerador (= G4, entrada HRSG)",
        p_pa=g4.p_pa,
        t_k=g4.t_k,
        h_j_kg=g4.h_j_kg,
        s0_j_kg_k=g4.s0_j_kg_k,
    )

    states_simple = {
        "G1": g1,
        "G2": g2,
        "G3": g3,
        "G4": g4,
        "G5": g5_simple,
        "G6": g6_simple,
        "G7": g7,
    }
    states_regen = {
        "G1": g1,
        "G2": g2,
        "G3": g3,
        "G4": g4,
        "G5": g5_reg,
        "G6": g6_reg,
        "G7": g7,
    }

    # 5. Verificación de residuos de 1ª Ley y consistencia numérica (< 1e-6)
    q_out_simple_j_kg = g4.h_j_kg - g1.h_j_kg
    q_out_regen_j_kg = g6_reg.h_j_kg - g1.h_j_kg
    residuals = {
        "balance_1ra_ley_simple_rel": abs(
            q_in_simple_calc_j_kg - q_out_simple_j_kg - w_net_calc_j_kg
        )
        / q_in_simple_calc_j_kg,
        "balance_regenerador_rel": abs(
            (g5_reg.h_j_kg - g2.h_j_kg) - (g4.h_j_kg - g6_reg.h_j_kg)
        )
        / (g4.h_j_kg - g2.h_j_kg),
        "balance_1ra_ley_regen_rel": abs(
            q_in_regen_j_kg - q_out_regen_j_kg - w_net_calc_j_kg
        )
        / q_in_regen_j_kg,
        "error_eta_th_simple": abs(eta_th_simple - cfg.eta_th_simple_target),
        "error_w_net_mw": abs(w_net_mw - cfg.w_net_mw_target),
        "inversion_h_T_max_rel": max(
            abs(air_h_from_t(st.t_k) - st.h_j_kg) / abs(st.h_j_kg)
            for st in (g2, g4, g5_reg, g6_reg)
        ),
    }

    for name, res in residuals.items():
        if res >= RESIDUAL_TOL:
            raise AssertionError(
                f"Residuo fuera de tolerancia ({name} = {res:.3e} >= {RESIDUAL_TOL:.1e})"
            )

    return GasTurbineResults(
        config=cfg,
        states_simple=states_simple,
        states_regen=states_regen,
        state_g2s=g2s,
        state_g4s=g4s,
        eta_c=eta_c,
        eta_t=eta_t,
        eta_th_simple=eta_th_simple,
        w_net_mw=w_net_mw,
        eta_th_regen=eta_th_regen,
        w_c_j_kg=w_c_j_kg,
        w_t_j_kg=w_t_j_kg,
        w_net_j_kg=w_net_calc_j_kg,
        q_in_simple_j_kg=q_in_simple_calc_j_kg,
        q_in_regen_j_kg=q_in_regen_j_kg,
        q_in_simple_mw=(m_dot * q_in_simple_calc_j_kg) / 1e6,
        q_in_regen_mw=(m_dot * q_in_regen_j_kg) / 1e6,
        residuals=residuals,
    )


def _format_states_table(states: Dict[str, GasState]) -> str:
    headers = ["Estado", "Descripción", "P [kPa]", "T [°C]", "T [K]", "h [kJ/kg]"]
    rows = [
        [
            st.code,
            st.description,
            f"{st.p_kpa:,.2f}",
            f"{st.t_c:,.2f}",
            f"{st.t_k:,.2f}",
            f"{st.h_kj_kg:,.2f}",
        ]
        for st in states.values()
    ]
    return tabulate(rows, headers=headers, tablefmt="github")


def print_report(res: GasTurbineResults) -> None:
    """Imprime en consola los incisos a–e, tablas de estados G1–G7 y residuos."""
    print("=" * 84)
    print("CICLO DE GAS GE 7FA — PROPIEDADES VARIABLES DE AIRE IDEAL (CoolProp Air)")
    print("=" * 84)
    print(f"Flujo másico de aire : {res.config.m_dot_kg_h:,.0f} kg/h ({res.config.m_dot_kg_s:.4f} kg/s)")
    print(f"R_air (CoolProp)     : {R_AIR_J_KG_K:.4f} J/(kg·K)  |  P_ref ideal: {P_IDEAL_REF_PA/1e3:.1f} kPa")
    print(f"Estados isentrópicos : T_G2s = {res.state_g2s.t_c:.2f} °C ({res.state_g2s.t_k:.2f} K), "
          f"T_G4s = {res.state_g4s.t_c:.2f} °C ({res.state_g4s.t_k:.2f} K)")
    print()

    print("--- RESULTADOS INCISOS a) a e) ---")
    incisos_rows = [
        ["a)", "Eficiencia isentrópica del compresor (η_c)", f"{res.eta_c:.6f}  ({res.eta_c * 100:.2f} %)"],
        ["b)", "Eficiencia isentrópica de la turbina (η_t)", f"{res.eta_t:.6f}  ({res.eta_t * 100:.2f} %)"],
        ["c)", "Eficiencia térmica ciclo simple (η_th,simple)", f"{res.eta_th_simple:.6f}  ({res.eta_th_simple * 100:.2f} %)"],
        ["d)", "Potencia neta ciclo de gas (W_net)", f"{res.w_net_mw:.2f} MW"],
        ["e)", "Eficiencia térmica con regenerador (ε = 0.80)", f"{res.eta_th_regen:.6f}  ({res.eta_th_regen * 100:.2f} %)"],
    ]
    print(tabulate(incisos_rows, headers=["Inciso", "Concepto", "Valor"], tablefmt="github"))
    print()

    print("--- PARÁMETROS ENERGÉTICOS AUXILIARES ---")
    aux_rows = [
        ["Trabajo específico compresor (w_c)", f"{res.w_c_j_kg / 1e3:.2f} kJ/kg"],
        ["Trabajo específico turbina (w_t)", f"{res.w_t_j_kg / 1e3:.2f} kJ/kg"],
        ["Calor suministrado SIN regenerador (q_in / Q_in)", f"{res.q_in_simple_j_kg / 1e3:.2f} kJ/kg  |  {res.q_in_simple_mw:.2f} MW"],
        ["Calor suministrado CON regenerador (q_in / Q_in)", f"{res.q_in_regen_j_kg / 1e3:.2f} kJ/kg  |  {res.q_in_regen_mw:.2f} MW"],
    ]
    print(tabulate(aux_rows, headers=["Parámetro", "Valor"], tablefmt="github"))
    print()

    print("--- TABLA DE ESTADOS G1–G7 (SIN REGENERADOR) ---")
    print(_format_states_table(res.states_simple))
    print()

    print("--- TABLA DE ESTADOS G1–G7 (CON REGENERADOR, ε = 0.80) ---")
    print(_format_states_table(res.states_regen))
    print()
    print("* Nota: h [kJ/kg] usa el estado de referencia interno de CoolProp para Air;")
    print("  todas las diferencias Δh y relaciones isentrópicas equivalen a la Tabla A-17 de Çengel.")
    print()

    print("--- VERIFICACIÓN DE RESIDUOS (< 1e-6) ---")
    res_rows = [
        [name, f"{val:.3e}", "OK" if val < RESIDUAL_TOL else "FALLA"]
        for name, val in res.residuals.items()
    ]
    print(tabulate(res_rows, headers=["Verificación", "Residuo", "Estado"], tablefmt="github"))


if __name__ == "__main__":
    results = solve_gas_turbine()
    print_report(results)
