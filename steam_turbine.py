"""Módulo del ciclo de vapor (Toshiba — Ciclo Rankine con 2 recalentamientos y 3 OFWH).

Modelo termodinámico congelado en SPEC.md:
- Fluido: `Water` en CoolProp (IAPWS-95).
- Numeración de estados: S1–S16 (línea de condensado/alimentación S1–S8;
  línea de vapor/turbinas/recalentadores S9–S16).
- Fracciones de vapor (base unitaria en S9, entrada HPT):
    w = extracción a 4.5 MPa (OFWH 1, alta presión)
    y = extracción a 450 kPa (OFWH 2, presión intermedia)
    z = extracción a 50 kPa  (OFWH 3, baja presión)
- Incisos cubiertos:
    f) Fracciones w, y, z
    g) Potencia neta del ciclo de vapor con regenerador en GTE (únicamente en MW)
    h) Eficiencia térmica del ciclo Rankine
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Literal, Optional

from CoolProp.CoolProp import PropsSI
from tabulate import tabulate

from gas_turbine import GasTurbineResults, solve_gas_turbine

FLUID = "Water"
P_CRIT_PA = float(PropsSI("Pcrit", FLUID))
BALANCE_TOL = 1e-9


@dataclass(frozen=True)
class SteamTurbineConfig:
    """Parámetros de operación del ciclo Rankine Toshiba (unidades SI internas)."""

    p_hpt_in_pa: float = 12.5e6
    t_hpt_in_c: float = 550.0
    p_rh1_pa: float = 4.5e6
    t_rh1_out_c: float = 500.0
    p_ofwh2_pa: float = 450e3
    p_rh2_pa: float = 150e3
    t_rh2_out_c: float = 450.0
    p_ofwh3_pa: float = 50e3
    p_cond_pa: float = 7.5e3
    eta_hpt: float = 0.87
    eta_ipt: float = 0.88
    eta_lpt: float = 0.90
    eta_pump: float = 0.85
    # "sequential": cada tramo con extracción parte de la entropía real previa (SPEC.md)
    # "casing": referencia isentrópica global desde la entrada de la carcasa (IPT/LPT)
    extraction_mode: Literal["sequential", "casing"] = "sequential"

    @property
    def t_hpt_in_k(self) -> float:
        return self.t_hpt_in_c + 273.15

    @property
    def t_rh1_out_k(self) -> float:
        return self.t_rh1_out_c + 273.15

    @property
    def t_rh2_out_k(self) -> float:
        return self.t_rh2_out_c + 273.15


@dataclass(frozen=True)
class SteamState:
    """Estado termodinámico de agua/vapor en el ciclo Rankine (unidades SI)."""

    code: str
    description: str
    p_pa: float
    t_k: float
    h_j_kg: float
    s_j_kg_k: float
    quality: Optional[float]
    phase_label: str
    mass_fraction: float

    @property
    def p_kpa(self) -> float:
        return self.p_pa / 1e3

    @property
    def t_c(self) -> float:
        return self.t_k - 273.15

    @property
    def h_kj_kg(self) -> float:
        return self.h_j_kg / 1e3

    @property
    def s_kj_kg_k(self) -> float:
        return self.s_j_kg_k / 1e3


@dataclass(frozen=True)
class SteamTurbineResults:
    """Resultados completos del ciclo de vapor (incisos f, g, h y estados S1–S16)."""

    config: SteamTurbineConfig
    states: Dict[str, SteamState]
    # Inciso f): fracciones de extracción
    w: float
    y: float
    z: float
    # Trabajos y calores específicos [J/kg de vapor en S9]
    w_hpt_j_kg: float
    w_ipt_j_kg: float
    w_lpt_j_kg: float
    w_turb_total_j_kg: float
    w_p1_j_kg: float
    w_p2_j_kg: float
    w_p3_j_kg: float
    w_p4_j_kg: float
    w_pump_total_j_kg: float
    w_net_vapor_j_kg: float
    q_boiler_j_kg: float
    q_rh1_j_kg: float
    q_rh2_j_kg: float
    q_hrsg_vapor_j_kg: float
    q_cond_j_kg: float
    # Inciso h): eficiencia térmica del ciclo Rankine
    eta_th_rankine: float
    # Inciso g): acoplamiento HRSG con regenerador en GTE (G6 -> G7)
    delta_h_gas_hrsg_reg_j_kg: float
    q_hrsg_gas_reg_mw: float
    alpha_reg: float
    m_dot_steam_reg_kg_s: float
    w_net_vapor_reg_mw: float
    # Verificación de residuos (< 1e-9)
    residuals: Dict[str, float]


def _classify_phase_from_ph(p_pa: float, h_j_kg: float) -> tuple[Optional[float], str]:
    """Determina calidad y fase sin asumir estado húmedo (0 < x < 1)."""
    if p_pa >= P_CRIT_PA:
        return None, "Supercrítico"

    q = float(PropsSI("Q", "P", p_pa, "H", h_j_kg, FLUID))
    if 0.0 <= q <= 1.0:
        if q <= 1e-9:
            return 0.0, "Líq. sat. (x = 0.0000)"
        if q >= 1.0 - 1e-9:
            return 1.0, "Vap. sat. (x = 1.0000)"
        return q, f"Mezcla (x = {q:.4f})"

    hf = float(PropsSI("H", "P", p_pa, "Q", 0.0, FLUID))
    hg = float(PropsSI("H", "P", p_pa, "Q", 1.0, FLUID))
    if h_j_kg <= hf:
        return None, "Líq. subenfriado"
    if h_j_kg >= hg:
        return None, "Vapor sobrecalentado"
    # Respaldo numérico en frontera de saturación
    q_calc = (h_j_kg - hf) / (hg - hf)
    return q_calc, f"Mezcla (x = {q_calc:.4f})"


def _state_sat_liquid(code: str, description: str, p_pa: float, mass_fraction: float) -> SteamState:
    t_k = float(PropsSI("T", "P", p_pa, "Q", 0.0, FLUID))
    h_j_kg = float(PropsSI("H", "P", p_pa, "Q", 0.0, FLUID))
    s_j_kg_k = float(PropsSI("S", "P", p_pa, "Q", 0.0, FLUID))
    return SteamState(
        code=code,
        description=description,
        p_pa=p_pa,
        t_k=t_k,
        h_j_kg=h_j_kg,
        s_j_kg_k=s_j_kg_k,
        quality=0.0,
        phase_label="Líq. sat. (x = 0.0000)",
        mass_fraction=mass_fraction,
    )


def _state_from_pt(
    code: str, description: str, p_pa: float, t_k: float, mass_fraction: float
) -> SteamState:
    h_j_kg = float(PropsSI("H", "P", p_pa, "T", t_k, FLUID))
    s_j_kg_k = float(PropsSI("S", "P", p_pa, "T", t_k, FLUID))
    q, label = _classify_phase_from_ph(p_pa, h_j_kg)
    return SteamState(
        code=code,
        description=description,
        p_pa=p_pa,
        t_k=t_k,
        h_j_kg=h_j_kg,
        s_j_kg_k=s_j_kg_k,
        quality=q,
        phase_label=label,
        mass_fraction=mass_fraction,
    )


def _state_from_ph(
    code: str, description: str, p_pa: float, h_j_kg: float, mass_fraction: float
) -> SteamState:
    t_k = float(PropsSI("T", "P", p_pa, "H", h_j_kg, FLUID))
    s_j_kg_k = float(PropsSI("S", "P", p_pa, "H", h_j_kg, FLUID))
    q, label = _classify_phase_from_ph(p_pa, h_j_kg)
    return SteamState(
        code=code,
        description=description,
        p_pa=p_pa,
        t_k=t_k,
        h_j_kg=h_j_kg,
        s_j_kg_k=s_j_kg_k,
        quality=q,
        phase_label=label,
        mass_fraction=mass_fraction,
    )


def _pump_outlet_h(inlet_h: float, inlet_s: float, p_out_pa: float, eta_p: float) -> float:
    h_s = float(PropsSI("H", "P", p_out_pa, "S", inlet_s, FLUID))
    return inlet_h + (h_s - inlet_h) / eta_p


def _turbine_outlet_h(ref_h: float, ref_s: float, p_out_pa: float, eta_t: float) -> float:
    h_s = float(PropsSI("H", "P", p_out_pa, "S", ref_s, FLUID))
    return ref_h - eta_t * (ref_h - h_s)


def solve_steam_turbine(
    config: SteamTurbineConfig | None = None,
    gas_results: GasTurbineResults | None = None,
) -> SteamTurbineResults:
    """Resuelve el ciclo de vapor Toshiba (S1–S16) y los incisos f), g) y h)."""
    cfg = config or SteamTurbineConfig()
    gas_res = gas_results or solve_gas_turbine()

    # 1. Estados termodinámicos (entalpías, temperaturas y entropías independientes del flujo)
    # Línea de líquido y bombas (S1–S8)
    s1_tmp = _state_sat_liquid("S1", "Salida condensador / Entrada P1", cfg.p_cond_pa, 0.0)
    h2 = _pump_outlet_h(s1_tmp.h_j_kg, s1_tmp.s_j_kg_k, cfg.p_ofwh3_pa, cfg.eta_pump)
    s2_tmp = _state_from_ph("S2", "Salida P1 / Entrada agua OFWH 3", cfg.p_ofwh3_pa, h2, 0.0)

    s3_tmp = _state_sat_liquid("S3", "Salida OFWH 3 / Entrada P2", cfg.p_ofwh3_pa, 0.0)
    h4 = _pump_outlet_h(s3_tmp.h_j_kg, s3_tmp.s_j_kg_k, cfg.p_ofwh2_pa, cfg.eta_pump)
    s4_tmp = _state_from_ph("S4", "Salida P2 / Entrada agua OFWH 2", cfg.p_ofwh2_pa, h4, 0.0)

    s5_tmp = _state_sat_liquid("S5", "Salida OFWH 2 / Entrada P3", cfg.p_ofwh2_pa, 0.0)
    h6 = _pump_outlet_h(s5_tmp.h_j_kg, s5_tmp.s_j_kg_k, cfg.p_rh1_pa, cfg.eta_pump)
    s6_tmp = _state_from_ph("S6", "Salida P3 / Entrada agua OFWH 1", cfg.p_rh1_pa, h6, 0.0)

    s7_tmp = _state_sat_liquid("S7", "Salida OFWH 1 / Entrada P4", cfg.p_rh1_pa, 1.0)
    h8 = _pump_outlet_h(s7_tmp.h_j_kg, s7_tmp.s_j_kg_k, cfg.p_hpt_in_pa, cfg.eta_pump)
    s8_tmp = _state_from_ph("S8", "Salida P4 / Entrada agua al HRSG", cfg.p_hpt_in_pa, h8, 1.0)

    # Línea de vapor, turbinas y recalentadores (S9–S16)
    s9_tmp = _state_from_pt(
        "S9", "Salida vapor principal HRSG / Entrada HPT", cfg.p_hpt_in_pa, cfg.t_hpt_in_k, 1.0
    )

    h10 = _turbine_outlet_h(s9_tmp.h_j_kg, s9_tmp.s_j_kg_k, cfg.p_rh1_pa, cfg.eta_hpt)
    s10_tmp = _state_from_ph(
        "S10", "Salida HPT (extr. w -> OFWH 1; 1-w -> RH1)", cfg.p_rh1_pa, h10, 1.0
    )

    s11_tmp = _state_from_pt(
        "S11", "Salida RH1 / Entrada IPT", cfg.p_rh1_pa, cfg.t_rh1_out_k, 0.0
    )

    h12 = _turbine_outlet_h(s11_tmp.h_j_kg, s11_tmp.s_j_kg_k, cfg.p_ofwh2_pa, cfg.eta_ipt)
    s12_tmp = _state_from_ph(
        "S12", "Extracción IPT (y -> OFWH 2)", cfg.p_ofwh2_pa, h12, 0.0
    )

    if cfg.extraction_mode == "sequential":
        h13 = _turbine_outlet_h(s12_tmp.h_j_kg, s12_tmp.s_j_kg_k, cfg.p_rh2_pa, cfg.eta_ipt)
    elif cfg.extraction_mode == "casing":
        h13 = _turbine_outlet_h(s11_tmp.h_j_kg, s11_tmp.s_j_kg_k, cfg.p_rh2_pa, cfg.eta_ipt)
    else:
        raise ValueError(f"extraction_mode no válido: {cfg.extraction_mode}")
    s13_tmp = _state_from_ph("S13", "Salida IPT / Entrada RH2", cfg.p_rh2_pa, h13, 0.0)

    s14_tmp = _state_from_pt(
        "S14", "Salida RH2 / Entrada LPT", cfg.p_rh2_pa, cfg.t_rh2_out_k, 0.0
    )

    h15 = _turbine_outlet_h(s14_tmp.h_j_kg, s14_tmp.s_j_kg_k, cfg.p_ofwh3_pa, cfg.eta_lpt)
    s15_tmp = _state_from_ph(
        "S15", "Extracción LPT (z -> OFWH 3)", cfg.p_ofwh3_pa, h15, 0.0
    )

    if cfg.extraction_mode == "sequential":
        h16 = _turbine_outlet_h(s15_tmp.h_j_kg, s15_tmp.s_j_kg_k, cfg.p_cond_pa, cfg.eta_lpt)
    else:
        h16 = _turbine_outlet_h(s14_tmp.h_j_kg, s14_tmp.s_j_kg_k, cfg.p_cond_pa, cfg.eta_lpt)
    s16_tmp = _state_from_ph("S16", "Salida LPT / Entrada condensador", cfg.p_cond_pa, h16, 0.0)

    # 2. Balances en cascada de los 3 calentadores abiertos (OFWH 1 -> 2 -> 3) [Inciso f)]
    # OFWH 1 (4.5 MPa): w*h10 + (1 - w)*h6 = 1*h7
    w = (s7_tmp.h_j_kg - s6_tmp.h_j_kg) / (s10_tmp.h_j_kg - s6_tmp.h_j_kg)
    # OFWH 2 (450 kPa): y*h12 + (1 - w - y)*h4 = (1 - w)*h5
    y = (1.0 - w) * (s5_tmp.h_j_kg - s4_tmp.h_j_kg) / (s12_tmp.h_j_kg - s4_tmp.h_j_kg)
    # OFWH 3 (50 kPa): z*h15 + (1 - w - y - z)*h2 = (1 - w - y)*h3
    z = (1.0 - w - y) * (s3_tmp.h_j_kg - s2_tmp.h_j_kg) / (s15_tmp.h_j_kg - s2_tmp.h_j_kg)

    if not (0.0 < w < 1.0 and 0.0 < y < 1.0 and 0.0 < z < 1.0 and (w + y + z) < 1.0):
        raise ValueError(
            f"Fracciones físicamente inválidas: w={w:.6f}, y={y:.6f}, z={z:.6f}, suma={w+y+z:.6f}"
        )

    f_1 = 1.0
    f_1_w = 1.0 - w
    f_1_wy = 1.0 - w - y
    f_cond = 1.0 - w - y - z

    # Construir diccionario final S1–S16 con sus flujos relativos exactos
    def _with_flow(st: SteamState, flow: float) -> SteamState:
        return SteamState(
            code=st.code,
            description=st.description,
            p_pa=st.p_pa,
            t_k=st.t_k,
            h_j_kg=st.h_j_kg,
            s_j_kg_k=st.s_j_kg_k,
            quality=st.quality,
            phase_label=st.phase_label,
            mass_fraction=flow,
        )

    states: Dict[str, SteamState] = {
        "S1": _with_flow(s1_tmp, f_cond),
        "S2": _with_flow(s2_tmp, f_cond),
        "S3": _with_flow(s3_tmp, f_1_wy),
        "S4": _with_flow(s4_tmp, f_1_wy),
        "S5": _with_flow(s5_tmp, f_1_w),
        "S6": _with_flow(s6_tmp, f_1_w),
        "S7": _with_flow(s7_tmp, f_1),
        "S8": _with_flow(s8_tmp, f_1),
        "S9": _with_flow(s9_tmp, f_1),
        "S10": _with_flow(s10_tmp, f_1),
        "S11": _with_flow(s11_tmp, f_1_w),
        "S12": _with_flow(s12_tmp, f_1_w),
        "S13": _with_flow(s13_tmp, f_1_wy),
        "S14": _with_flow(s14_tmp, f_1_wy),
        "S15": _with_flow(s15_tmp, f_1_wy),
        "S16": _with_flow(s16_tmp, f_cond),
    }

    # 3. Trabajos y calores específicos [J/kg de vapor principal en S9]
    w_hpt = f_1 * (states["S9"].h_j_kg - states["S10"].h_j_kg)
    w_ipt = f_1_w * (states["S11"].h_j_kg - states["S12"].h_j_kg) + f_1_wy * (
        states["S12"].h_j_kg - states["S13"].h_j_kg
    )
    w_lpt = f_1_wy * (states["S14"].h_j_kg - states["S15"].h_j_kg) + f_cond * (
        states["S15"].h_j_kg - states["S16"].h_j_kg
    )
    w_turb_total = w_hpt + w_ipt + w_lpt

    w_p1 = f_cond * (states["S2"].h_j_kg - states["S1"].h_j_kg)
    w_p2 = f_1_wy * (states["S4"].h_j_kg - states["S3"].h_j_kg)
    w_p3 = f_1_w * (states["S6"].h_j_kg - states["S5"].h_j_kg)
    w_p4 = f_1 * (states["S8"].h_j_kg - states["S7"].h_j_kg)
    w_pump_total = w_p1 + w_p2 + w_p3 + w_p4

    w_net_vapor = w_turb_total - w_pump_total

    q_boiler = f_1 * (states["S9"].h_j_kg - states["S8"].h_j_kg)
    q_rh1 = f_1_w * (states["S11"].h_j_kg - states["S10"].h_j_kg)
    q_rh2 = f_1_wy * (states["S14"].h_j_kg - states["S13"].h_j_kg)
    q_hrsg_vapor = q_boiler + q_rh1 + q_rh2

    q_cond = f_cond * (states["S16"].h_j_kg - states["S1"].h_j_kg)

    # Inciso h): Eficiencia térmica del ciclo Rankine
    eta_th_rankine = w_net_vapor / q_hrsg_vapor

    # 4. Inciso g): Acoplamiento en HRSG con regenerador instalado en la GTE (G6 -> G7)
    g6_reg = gas_res.states_regen["G6"]
    g7_reg = gas_res.states_regen["G7"]
    m_dot_air = gas_res.config.m_dot_kg_s

    delta_h_gas_hrsg_reg = g6_reg.h_j_kg - g7_reg.h_j_kg
    q_hrsg_gas_reg_w = m_dot_air * delta_h_gas_hrsg_reg
    alpha_reg = delta_h_gas_hrsg_reg / q_hrsg_vapor
    m_dot_steam_reg = alpha_reg * m_dot_air
    w_net_vapor_reg_mw = (m_dot_steam_reg * w_net_vapor) / 1e6

    # 5. Verificación estricta de residuos de masa y energía (< 1e-9)
    res_ofwh1 = abs(w * states["S10"].h_j_kg + f_1_w * states["S6"].h_j_kg - f_1 * states["S7"].h_j_kg) / (
        f_1 * states["S7"].h_j_kg
    )
    res_ofwh2 = abs(
        y * states["S12"].h_j_kg + f_1_wy * states["S4"].h_j_kg - f_1_w * states["S5"].h_j_kg
    ) / (f_1_w * states["S5"].h_j_kg)
    res_ofwh3 = abs(
        z * states["S15"].h_j_kg + f_cond * states["S2"].h_j_kg - f_1_wy * states["S3"].h_j_kg
    ) / (f_1_wy * states["S3"].h_j_kg)
    res_rankine_1st_law = abs(q_hrsg_vapor - q_cond - w_net_vapor) / q_hrsg_vapor
    res_hrsg_reg = abs(q_hrsg_gas_reg_w - m_dot_steam_reg * q_hrsg_vapor) / q_hrsg_gas_reg_w

    residuals = {
        "balance_OFWH1_rel": res_ofwh1,
        "balance_OFWH2_rel": res_ofwh2,
        "balance_OFWH3_rel": res_ofwh3,
        "balance_1ra_ley_rankine_rel": res_rankine_1st_law,
        "balance_HRSG_reg_rel": res_hrsg_reg,
    }

    for name, val in residuals.items():
        if val >= BALANCE_TOL:
            raise AssertionError(
                f"Residuo fuera de tolerancia ({name} = {val:.3e} >= {BALANCE_TOL:.1e})"
            )

    return SteamTurbineResults(
        config=cfg,
        states=states,
        w=w,
        y=y,
        z=z,
        w_hpt_j_kg=w_hpt,
        w_ipt_j_kg=w_ipt,
        w_lpt_j_kg=w_lpt,
        w_turb_total_j_kg=w_turb_total,
        w_p1_j_kg=w_p1,
        w_p2_j_kg=w_p2,
        w_p3_j_kg=w_p3,
        w_p4_j_kg=w_p4,
        w_pump_total_j_kg=w_pump_total,
        w_net_vapor_j_kg=w_net_vapor,
        q_boiler_j_kg=q_boiler,
        q_rh1_j_kg=q_rh1,
        q_rh2_j_kg=q_rh2,
        q_hrsg_vapor_j_kg=q_hrsg_vapor,
        q_cond_j_kg=q_cond,
        eta_th_rankine=eta_th_rankine,
        delta_h_gas_hrsg_reg_j_kg=delta_h_gas_hrsg_reg,
        q_hrsg_gas_reg_mw=q_hrsg_gas_reg_w / 1e6,
        alpha_reg=alpha_reg,
        m_dot_steam_reg_kg_s=m_dot_steam_reg,
        w_net_vapor_reg_mw=w_net_vapor_reg_mw,
        residuals=residuals,
    )


def _format_states_table(states: Dict[str, SteamState]) -> str:
    headers = [
        "Estado",
        "Descripción",
        "P [kPa]",
        "T [°C]",
        "h [kJ/kg]",
        "s [kJ/(kg·K)]",
        "Calidad / Fase",
        "Flujo rel.",
    ]
    rows = [
        [
            st.code,
            st.description,
            f"{st.p_kpa:,.2f}",
            f"{st.t_c:,.2f}",
            f"{st.h_kj_kg:,.2f}",
            f"{st.s_kj_kg_k:,.4f}",
            st.phase_label,
            f"{st.mass_fraction:.4f}",
        ]
        for st in states.values()
    ]
    return tabulate(rows, headers=headers, tablefmt="github", disable_numparse=True)


def print_report(res: SteamTurbineResults) -> None:
    """Imprime incisos f), g), h), desglose energético, tabla S1–S16 y residuos."""
    print("=" * 100)
    print("CICLO DE VAPOR TOSHIBA — RANKINE CON 2 RECALENTAMIENTOS Y 3 OFWH (CoolProp Water)")
    print("=" * 100)
    print(f"Modelo de expansión en IPT/LPT : {res.config.extraction_mode}")
    print(f"Condición salida LPT (S16)     : T = {res.states['S16'].t_c:.2f} °C  |  {res.states['S16'].phase_label}")
    print()

    print("--- RESULTADOS INCISOS f), g) y h) ---")
    incisos_rows = [
        [
            "f)",
            "Fracción w (extracción a 4.5 MPa -> OFWH 1)",
            f"{res.w:.6f}  ({res.w * 100:.2f} %)",
        ],
        [
            "f)",
            "Fracción y (extracción a 450 kPa -> OFWH 2)",
            f"{res.y:.6f}  ({res.y * 100:.2f} %)",
        ],
        [
            "f)",
            "Fracción z (extracción a 50 kPa -> OFWH 3)",
            f"{res.z:.6f}  ({res.z * 100:.2f} %)",
        ],
        [
            "f)",
            "Verificación suma (w + y + z < 1) | flujo cond. (1-w-y-z)",
            f"{res.w + res.y + res.z:.6f} < 1  |  {1.0 - res.w - res.y - res.z:.6f}",
        ],
        [
            "g)",
            "Potencia neta del ciclo de vapor (con regenerador GTE)",
            f"{res.w_net_vapor_reg_mw:.2f} MW",
        ],
        [
            "h)",
            "Eficiencia térmica del ciclo Rankine (η_th,Rankine)",
            f"{res.eta_th_rankine:.6f}  ({res.eta_th_rankine * 100:.2f} %)",
        ],
    ]
    print(tabulate(incisos_rows, headers=["Inciso", "Concepto", "Valor"], tablefmt="github", disable_numparse=True))
    print()

    print("--- PARÁMETROS ESPECÍFICOS Y ACOPLAMIENTO HRSG (CON REGENERADOR GTE) ---")
    aux_rows = [
        ["Trabajo específico HPT (w_HPT)", f"{res.w_hpt_j_kg / 1e3:.2f} kJ/kg"],
        ["Trabajo específico IPT (w_IPT)", f"{res.w_ipt_j_kg / 1e3:.2f} kJ/kg"],
        ["Trabajo específico LPT (w_LPT)", f"{res.w_lpt_j_kg / 1e3:.2f} kJ/kg"],
        ["Trabajo específico total turbinas (w_turb)", f"{res.w_turb_total_j_kg / 1e3:.2f} kJ/kg"],
        [
            "Trabajo específico bombas (P1 + P2 + P3 + P4)",
            f"{res.w_pump_total_j_kg / 1e3:.2f} kJ/kg "
            f"({res.w_p1_j_kg/1e3:.2f} + {res.w_p2_j_kg/1e3:.2f} + "
            f"{res.w_p3_j_kg/1e3:.2f} + {res.w_p4_j_kg/1e3:.2f})",
        ],
        ["Trabajo específico neto del vapor (w_net_vapor)", f"{res.w_net_vapor_j_kg / 1e3:.2f} kJ/kg"],
        ["Calor caldera principal (S8 -> S9)", f"{res.q_boiler_j_kg / 1e3:.2f} kJ/kg"],
        ["Calor 1er Recalentador RH1 (S10 -> S11)", f"{res.q_rh1_j_kg / 1e3:.2f} kJ/kg"],
        ["Calor 2do Recalentador RH2 (S13 -> S14)", f"{res.q_rh2_j_kg / 1e3:.2f} kJ/kg"],
        ["Calor específico total HRSG (q_HRSG,vapor)", f"{res.q_hrsg_vapor_j_kg / 1e3:.2f} kJ/kg"],
        ["Calor rechazado en condensador (q_cond)", f"{res.q_cond_j_kg / 1e3:.2f} kJ/kg"],
        ["Caída entalpía gases HRSG con reg. (h_G6 - h_G7)", f"{res.delta_h_gas_hrsg_reg_j_kg / 1e3:.2f} kJ/kg_aire"],
        ["Calor transferido en HRSG con reg. (Q_HRSG,reg)", f"{res.q_hrsg_gas_reg_mw:.2f} MW"],
        ["Relación de flujos α_reg = m_dot_steam / m_dot_air", f"{res.alpha_reg:.6f}"],
        ["Flujo másico de vapor en S9 (m_dot_steam,reg)", f"{res.m_dot_steam_reg_kg_s:.4f} kg/s ({res.m_dot_steam_reg_kg_s * 3600:,.1f} kg/h)"],
    ]
    print(tabulate(aux_rows, headers=["Parámetro", "Valor"], tablefmt="github", disable_numparse=True))
    print()

    print("--- TABLA COMPLETA DE ESTADOS S1–S16 ---")
    print(_format_states_table(res.states))
    print()

    print("--- VERIFICACIÓN DE RESIDUOS (< 1e-9) ---")
    res_rows = [
        [name, f"{val:.3e}", "OK" if val < BALANCE_TOL else "FALLA"]
        for name, val in res.residuals.items()
    ]
    print(tabulate(res_rows, headers=["Verificación", "Residuo", "Estado"], tablefmt="github", disable_numparse=True))


if __name__ == "__main__":
    results = solve_steam_turbine()
    print_report(results)
