"""Punto de entrada principal del proyecto de Plantas Térmicas (Ciclo Combinado 1x1).

Ejecuta el modelo completo (incisos a–n), imprime el resumen en consola con
verificación de residuos y advertencia técnica del HRSG, exporta los archivos
`resultados_etapa2.xlsx` y `resultados_etapa2.csv`, y genera `comparacion_ccpp.png`.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from tabulate import tabulate

from combined_cycle import (
    RESIDUAL_TOL,
    CombinedCycleResults,
    build_incisos_records,
    solve_combined_cycle,
)

BASE_DIR = Path(__file__).resolve().parent
XLSX_PATH = BASE_DIR / "resultados_etapa2.xlsx"
CSV_PATH = BASE_DIR / "resultados_etapa2.csv"
PNG_PATH = BASE_DIR / "comparacion_ccpp.png"


def _build_gas_states_df(res: CombinedCycleResults) -> pd.DataFrame:
    rows: List[Dict[str, object]] = []
    for label, states in (
        ("SIN regenerador", res.gas.states_simple),
        ("CON regenerador (ε=0.80)", res.gas.states_regen),
    ):
        for st in states.values():
            rows.append(
                {
                    "Escenario": label,
                    "Estado": st.code,
                    "Descripción": st.description,
                    "P [kPa]": round(st.p_kpa, 2),
                    "T [°C]": round(st.t_c, 2),
                    "T [K]": round(st.t_k, 2),
                    "h [kJ/kg]": round(st.h_kj_kg, 2),
                }
            )
    return pd.DataFrame(rows)


def _build_steam_states_df(res: CombinedCycleResults) -> pd.DataFrame:
    rows = [
        {
            "Estado": st.code,
            "Descripción": st.description,
            "P [kPa]": round(st.p_kpa, 2),
            "T [°C]": round(st.t_c, 2),
            "h [kJ/kg]": round(st.h_kj_kg, 2),
            "s [kJ/(kg·K)]": round(st.s_kj_kg_k, 4),
            "Calidad / Fase": st.phase_label,
            "Flujo rel. [kg/kg_S9]": round(st.mass_fraction, 6),
        }
        for st in res.steam.states.values()
    ]
    return pd.DataFrame(rows)


def _build_comparison_df(res: CombinedCycleResults) -> pd.DataFrame:
    g = res.gas
    s = res.steam
    cc_reg = res.with_regen
    cc_sin = res.without_regen
    return pd.DataFrame(
        [
            {
                "Escenario": "GTE Simple (GE 7FA)",
                "W_GTE [MW]": round(g.w_net_mw, 2),
                "W_Vapor [MW]": 0.00,
                "W_Total [MW]": round(g.w_net_mw, 2),
                "Q_in [MW]": round(g.q_in_simple_mw, 2),
                "η_th [%]": round(g.eta_th_simple * 100.0, 2),
                "α [kg_v/kg_g]": None,
                "m_dot_vapor [kg/s]": 0.00,
                "T_gas_in_HRSG [°C]": round(g.states_simple["G4"].t_c, 2),
            },
            {
                "Escenario": "GTE CON regenerador (ε=0.80)",
                "W_GTE [MW]": round(g.w_net_mw, 2),
                "W_Vapor [MW]": 0.00,
                "W_Total [MW]": round(g.w_net_mw, 2),
                "Q_in [MW]": round(g.q_in_regen_mw, 2),
                "η_th [%]": round(g.eta_th_regen * 100.0, 2),
                "α [kg_v/kg_g]": None,
                "m_dot_vapor [kg/s]": 0.00,
                "T_gas_in_HRSG [°C]": round(g.states_regen["G6"].t_c, 2),
            },
            {
                "Escenario": "Ciclo Vapor Rankine (Toshiba)",
                "W_GTE [MW]": 0.00,
                "W_Vapor [MW]": round(s.w_net_vapor_reg_mw, 2),
                "W_Total [MW]": round(s.w_net_vapor_reg_mw, 2),
                "Q_in [MW]": round(s.q_hrsg_gas_reg_mw, 2),
                "η_th [%]": round(s.eta_th_rankine * 100.0, 2),
                "α [kg_v/kg_g]": round(s.alpha_reg, 6),
                "m_dot_vapor [kg/s]": round(s.m_dot_steam_reg_kg_s, 4),
                "T_gas_in_HRSG [°C]": round(g.states_regen["G6"].t_c, 2),
            },
            {
                "Escenario": "CCPP CON regenerador*",
                "W_GTE [MW]": round(cc_reg.w_net_gte_mw, 2),
                "W_Vapor [MW]": round(cc_reg.w_net_steam_mw, 2),
                "W_Total [MW]": round(cc_reg.w_net_cc_mw, 2),
                "Q_in [MW]": round(cc_reg.q_in_mw, 2),
                "η_th [%]": round(cc_reg.eta_th_cc * 100.0, 2),
                "α [kg_v/kg_g]": round(cc_reg.alpha, 6),
                "m_dot_vapor [kg/s]": round(cc_reg.m_dot_steam_kg_s, 4),
                "T_gas_in_HRSG [°C]": round(cc_reg.t_gas_in_hrsg_c, 2),
            },
            {
                "Escenario": "CCPP SIN regenerador",
                "W_GTE [MW]": round(cc_sin.w_net_gte_mw, 2),
                "W_Vapor [MW]": round(cc_sin.w_net_steam_mw, 2),
                "W_Total [MW]": round(cc_sin.w_net_cc_mw, 2),
                "Q_in [MW]": round(cc_sin.q_in_mw, 2),
                "η_th [%]": round(cc_sin.eta_th_cc * 100.0, 2),
                "α [kg_v/kg_g]": round(cc_sin.alpha, 6),
                "m_dot_vapor [kg/s]": round(cc_sin.m_dot_steam_kg_s, 4),
                "T_gas_in_HRSG [°C]": round(cc_sin.t_gas_in_hrsg_c, 2),
            },
        ]
    )


def _build_residuals_df(res: CombinedCycleResults) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Verificación": name,
                "Residuo": val,
                "Tolerancia": RESIDUAL_TOL,
                "Estado": "OK" if val < RESIDUAL_TOL else "FALLA",
            }
            for name, val in res.all_residuals.items()
        ]
    )


def export_excel(
    res: CombinedCycleResults,
    df_incisos: pd.DataFrame,
    df_comp: pd.DataFrame,
    df_gas: pd.DataFrame,
    df_steam: pd.DataFrame,
    df_res: pd.DataFrame,
    path: Path = XLSX_PATH,
) -> None:
    """Exporta resultados completos a Excel con formato limpio y ancho automático."""
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        sheets = {
            "Incisos_a_n": df_incisos,
            "Comparacion_Escenarios": df_comp,
            "Estados_Gas_G1_G7": df_gas,
            "Estados_Vapor_S1_S16": df_steam,
            "Verificacion_Residuos": df_res,
        }
        for sheet_name, df in sheets.items():
            df.to_excel(writer, sheet_name=sheet_name, index=False)
            ws = writer.sheets[sheet_name]
            ws.freeze_panes = "A2"

            for col_idx, col_name in enumerate(df.columns, start=1):
                cell = ws.cell(row=1, column=col_idx)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")

                max_len = max(
                    len(str(col_name)),
                    *(len(str(val)) for val in df[col_name].tolist()),
                )
                ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 4, 52)

        # Nota de advertencia técnica en hoja de incisos
        ws_inc = writer.sheets["Incisos_a_n"]
        note_row = len(df_incisos) + 3
        ws_inc.cell(row=note_row, column=1, value="* Nota técnica:")
        ws_inc.cell(row=note_row, column=1).font = Font(bold=True, color="9C0006")
        ws_inc.cell(row=note_row, column=2, value=res.with_regen.hrsg_warning)


def export_csv(
    res: CombinedCycleResults,
    df_incisos: pd.DataFrame,
    df_gas: pd.DataFrame,
    df_steam: pd.DataFrame,
    df_res: pd.DataFrame,
    path: Path = CSV_PATH,
) -> None:
    """Exporta tabla de incisos a–n y tablas de estados G1–G7 y S1–S16 a CSV (UTF-8 BOM)."""
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)

        def write_section(title: str, df: pd.DataFrame) -> None:
            writer.writerow([title])
            writer.writerow(list(df.columns))
            for row in df.itertuples(index=False, name=None):
                writer.writerow(list(row))
            writer.writerow([])

        write_section("# TABLA RESUMEN INCISOS a) a n)", df_incisos)
        writer.writerow(["# ADVERTENCIA TECNICA HRSG (CON REGENERADOR)", res.with_regen.hrsg_warning])
        writer.writerow([])
        write_section("# ESTADOS CICLO DE GAS G1-G7 (SIN Y CON REGENERADOR)", df_gas)
        write_section("# ESTADOS CICLO DE VAPOR S1-S16", df_steam)
        write_section("# VERIFICACION DE RESIDUOS (< 1e-6)", df_res)


def generate_comparison_chart(res: CombinedCycleResults, path: Path = PNG_PATH) -> None:
    """Genera comparacion_ccpp.png comparando potencias (MW) y eficiencias (%)."""
    g = res.gas
    s = res.steam
    cc_reg = res.with_regen
    cc_sin = res.without_regen

    plt.rcParams.update(
        {
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.edgecolor": "#444444",
        }
    )

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.5, 6.2), dpi=200)
    fig.patch.set_facecolor("white")

    # --- Panel 1: Potencias Netas (MW) apiladas Gas + Vapor ---
    labels_p = [
        "GTE Simple\n(GE 7FA)",
        "GTE + Reg.\n(ε = 0.80)",
        "CCPP CON\nRegenerador*",
        "CCPP SIN\nRegenerador",
    ]
    w_gas = np.array([g.w_net_mw, g.w_net_mw, cc_reg.w_net_gte_mw, cc_sin.w_net_gte_mw])
    w_steam = np.array([0.0, 0.0, cc_reg.w_net_steam_mw, cc_sin.w_net_steam_mw])
    w_tot = w_gas + w_steam
    x1 = np.arange(len(labels_p))
    width = 0.56

    bars_gas = ax1.bar(x1, w_gas, width, label="Turbina de Gas (GE 7FA)", color="#1F4E78")
    bars_steam = ax1.bar(
        x1, w_steam, width, bottom=w_gas, label="Turbina de Vapor (Toshiba)", color="#2E8B57"
    )

    for idx in range(len(labels_p)):
        ax1.text(
            x1[idx],
            w_gas[idx] / 2.0,
            f"{w_gas[idx]:.1f} MW",
            ha="center",
            va="center",
            color="white",
            fontweight="bold",
            fontsize=9.5,
        )
        if w_steam[idx] > 0:
            ax1.text(
                x1[idx],
                w_gas[idx] + w_steam[idx] / 2.0,
                f"+{w_steam[idx]:.2f} MW",
                ha="center",
                va="center",
                color="white",
                fontweight="bold",
                fontsize=9.5,
            )
            ax1.text(
                x1[idx],
                w_tot[idx] + 5.5,
                f"{w_tot[idx]:.2f} MW",
                ha="center",
                va="bottom",
                color="#111111",
                fontweight="bold",
                fontsize=10.5,
            )
        else:
            ax1.text(
                x1[idx],
                w_tot[idx] + 5.5,
                f"{w_tot[idx]:.2f} MW",
                ha="center",
                va="bottom",
                color="#111111",
                fontweight="bold",
                fontsize=10,
            )

    ax1.set_title("Potencia Neta por Escenario (MW)")
    ax1.set_ylabel("Potencia Neta [MW]")
    ax1.set_xticks(x1)
    ax1.set_xticklabels(labels_p)
    ax1.set_ylim(0, max(w_tot) * 1.18)
    ax1.grid(axis="y", linestyle="--", alpha=0.45)
    ax1.set_axisbelow(True)
    ax1.legend(loc="upper left", frameon=True)

    # --- Panel 2: Eficiencias Térmicas (%) ---
    labels_e = [
        "GTE\nSimple",
        "GTE\n+ Reg.",
        "Rankine\nToshiba",
        "CCPP\nCON Reg.*",
        "CCPP\nSIN Reg.",
    ]
    etas = [
        g.eta_th_simple * 100.0,
        g.eta_th_regen * 100.0,
        s.eta_th_rankine * 100.0,
        cc_reg.eta_th_cc * 100.0,
        cc_sin.eta_th_cc * 100.0,
    ]
    colors_e = ["#4A77A8", "#2B5B84", "#59A14F", "#D97724", "#1B7A43"]
    x2 = np.arange(len(labels_e))

    bars_e = ax2.bar(x2, etas, width=0.58, color=colors_e, edgecolor="#333333", linewidth=0.6)
    for bar, val in zip(bars_e, etas):
        ax2.text(
            bar.get_x() + bar.get_width() / 2.0,
            val + 1.2,
            f"{val:.2f} %",
            ha="center",
            va="bottom",
            fontweight="bold",
            fontsize=10,
            color="#111111",
        )

    ax2.set_title("Eficiencia Térmica Global por Escenario (%)")
    ax2.set_ylabel("Eficiencia Térmica [%]")
    ax2.set_xticks(x2)
    ax2.set_xticklabels(labels_e)
    ax2.set_ylim(0, max(etas) * 1.18)
    ax2.grid(axis="y", linestyle="--", alpha=0.45)
    ax2.set_axisbelow(True)

    fig.suptitle(
        "Planta Térmica de Ciclo Combinado 1×1 (GE 7FA + Toshiba) — Comparación de Escenarios",
        fontsize=13.5,
        fontweight="bold",
        y=0.98,
    )
    fig.text(
        0.5,
        0.015,
        f"*Nota técnica (CCPP CON regenerador): balance de 1.ª ley hasta T_G7 = 100 °C; "
        f"T_G6 ({cc_reg.t_gas_in_hrsg_c:.2f} °C) < T_S9 ({cc_reg.t_steam_max_c:.0f} °C) "
        f"(cruce térmico de 2.ª ley en HRSG).",
        ha="center",
        fontsize=9,
        color="#8B0000",
        style="italic",
    )

    plt.tight_layout(rect=[0.0, 0.05, 1.0, 0.94])
    fig.savefig(path, dpi=200)
    plt.close(fig)


def print_console_report(
    res: CombinedCycleResults,
    df_incisos: pd.DataFrame,
    df_comp: pd.DataFrame,
    df_res: pd.DataFrame,
) -> None:
    """Imprime reporte maestro en consola: incisos a–n, advertencia HRSG y residuos."""
    print("=" * 104)
    print("PLANTA TÉRMICA DE CICLO COMBINADO 1x1 (GE 7FA + HRSG + TOSHIBA) — RESULTADOS INCISOS a) a n)")
    print("=" * 104)
    print()

    print("--- TABLA RESUMEN DE INCISOS a) a n) ---")
    print(
        tabulate(
            df_incisos[["Inciso", "Subsistema", "Concepto", "Resultado"]],
            headers="keys",
            tablefmt="github",
            showindex=False,
            disable_numparse=True,
        )
    )
    print()

    if res.with_regen.hrsg_warning:
        print("!" * 104)
        print(res.with_regen.hrsg_warning)
        print("!" * 104)
        print()

    print("--- COMPARACIÓN DE ESCENARIOS ---")
    comp_display = df_comp.copy()
    comp_display["α [kg_v/kg_g]"] = comp_display["α [kg_v/kg_g]"].apply(
        lambda v: "-" if pd.isna(v) else f"{v:.6f}"
    )
    print(
        tabulate(
            comp_display,
            headers="keys",
            tablefmt="github",
            showindex=False,
            disable_numparse=True,
        )
    )
    print()

    print("--- VERIFICACIÓN DE RESIDUOS DE BALANCES (< 1e-6) ---")
    res_display = pd.DataFrame(
        {
            "Verificación": df_res["Verificación"],
            "Residuo": df_res["Residuo"].map(lambda v: f"{v:.3e}"),
            "Estado": df_res["Estado"],
        }
    )
    print(
        tabulate(
            res_display,
            headers="keys",
            tablefmt="github",
            showindex=False,
            disable_numparse=True,
        )
    )
    print()
    print("--- ARCHIVOS GENERADOS ---")
    print(f"  - Excel   : {XLSX_PATH.name}")
    print(f"  - CSV     : {CSV_PATH.name}")
    print(f"  - Gráfica : {PNG_PATH.name}")


def main() -> None:
    res = solve_combined_cycle()

    df_incisos = pd.DataFrame(build_incisos_records(res))
    df_comp = _build_comparison_df(res)
    df_gas = _build_gas_states_df(res)
    df_steam = _build_steam_states_df(res)
    df_res = _build_residuals_df(res)

    export_excel(res, df_incisos, df_comp, df_gas, df_steam, df_res, XLSX_PATH)
    export_csv(res, df_incisos, df_gas, df_steam, df_res, CSV_PATH)
    generate_comparison_chart(res, PNG_PATH)

    print_console_report(res, df_incisos, df_comp, df_res)


if __name__ == "__main__":
    main()
