# Planta Térmica de Ciclo Combinado 1×1 (GE 7FA + Toshiba)

**Institución:** IPN — ESIME Unidad Culhuacán  
**Asignatura:** Plantas Térmicas — Dr. Luis Miró  
**Modelo:** Ciclo combinado 1×1 con turbina de gas GE 7FA (aire estándar de propiedades variables con `CoolProp Air`, equivalente a Tabla A-17 de Çengel), recuperador de calor (HRSG, gases saliendo a 100 °C) y turbina de vapor Toshiba (2 recalentamientos, 3 calentadores abiertos OFWH y 4 bombas con `CoolProp Water`).

---

## Instalación y ejecución rápida

### Linux / GitHub Codespaces (Bash)
```bash
pip install -r requirements.txt && python main.py
```

### Windows (PowerShell)
```powershell
python -m pip install -r requirements.txt; python main.py
```
*(Si usas el entorno virtual local `.venv`, sustituye `python` por `.\.venv\Scripts\python.exe` en Windows o `./.venv/bin/python` en Linux.)*

Para ejecutar la verificación automática con `pytest`:
```bash
python -m pytest -v
```

Al ejecutar `main.py` se imprimen las tablas en consola y se generan automáticamente `resultados_etapa2.xlsx`, `resultados_etapa2.csv` y `comparacion_ccpp.png`.

---

## Resultados finales — Incisos a) a n)

| Inciso | Subsistema | Concepto | Resultado |
| :---: | :--- | :--- | :--- |
| **a)** | Ciclo de Gas (GE 7FA) | Eficiencia isentrópica del compresor ($\eta_c$) | **0.872017 (87.20 %)** |
| **b)** | Ciclo de Gas (GE 7FA) | Eficiencia isentrópica de la turbina ($\eta_t$) | **0.855991 (85.60 %)** |
| **c)** | Ciclo de Gas (GE 7FA) | Eficiencia térmica ciclo simple ($\eta_{\text{th,GTE}}$) | **0.360000 (36.00 %)** |
| **d)** | Ciclo de Gas (GE 7FA) | Potencia neta del ciclo de gas ($\dot{W}_{\text{net,GTE}}$) | **159.00 MW** |
| **e)** | Ciclo de Gas (GE 7FA) | Eficiencia térmica con regenerador ($\varepsilon = 0.80$) | **0.458399 (45.84 %)** |
| **f)** | Ciclo de Vapor (Toshiba) | Fracciones de extracción OFWH (`w`, `y`, `z`) | **`w = 0.192259`, `y = 0.089226`, `z = 0.042242`** (suma `0.323726`) |
| **g)** | Ciclo de Vapor (Toshiba) | Potencia neta del ciclo de vapor (con reg. GTE) | **65.32 MW** |
| **h)** | Ciclo de Vapor (Toshiba) | Eficiencia térmica del ciclo Rankine ($\eta_{\text{th,Rankine}}$) | **0.429146 (42.91 %)** |
| **i)** | CCPP CON regenerador | Relación de flujos $\alpha_{\text{reg}} = \dot{m}_{\text{steam}} / \dot{m}_{\text{gas}}$ | **0.117947** ($\dot{m}_v = 50.32\text{ kg/s}$) |
| **j)** | CCPP CON regenerador | Potencia neta total CCPP con regenerador | **224.32 MW** |
| **k)** | CCPP CON regenerador | Eficiencia térmica global CCPP con regenerador\* | **0.646709 (64.67 %)\*** |
| **l)** | CCPP SIN regenerador | Relación de flujos $\alpha_{\text{sin\_reg}} = \dot{m}_{\text{steam}} / \dot{m}_{\text{gas}}$ | **0.191417** ($\dot{m}_v = 81.67\text{ kg/s}$) |
| **m)** | CCPP SIN regenerador | Potencia neta total CCPP sin regenerador | **265.00 MW** |
| **n)** | CCPP SIN regenerador | Eficiencia térmica global CCPP sin regenerador | **0.600007 (60.00 %)** |

---

## Notas técnicas clave

- **Correspondencia de extracciones y presiones (base unitaria en entrada de HPT `S9`):** `w` corresponde a la extracción de **4.5 MPa** (OFWH3 en el enunciado), `y` a **450 kPa** (OFWH2) y `z` a **50 kPa** (OFWH1).
- **Nota técnica del HRSG con regenerador (\*):** con $\varepsilon = 0.80$ en la GTE, los gases entran al HRSG a `T_G6 = 442.85 °C < 550 °C` (`T_S9`), presentando un cruce térmico de 2.ª Ley en el sobrecalentador; los incisos **g)** y **i)–k)** se reportan estrictamente bajo el balance de 1.ª Ley hasta `100 °C` conforme al enunciado.
- **Verificación numérica:** todos los balances de masa y energía en `gas_turbine.py`, `steam_turbine.py` y `combined_cycle.py` cierran con residuo $< 10^{-13}$ (tolerancia $< 10^{-6}$).

---

## Estructura del repositorio

- `SPEC.md` — Especificaciones congeladas, numeración de estados (`G1`–`G7`, `S1`–`S16`) y ecuaciones.
- `gas_turbine.py` — Ciclo de gas GE 7FA simple y con regenerador (incisos `a`–`e`).
- `steam_turbine.py` — Ciclo Rankine Toshiba con 2 recalentamientos y 3 OFWH (incisos `f`–`h`).
- `combined_cycle.py` — Acoplamiento en el HRSG y evaluación CCPP con y sin regenerador (incisos `i`–`n`).
- `main.py` — Ejecutable maestro (consola, Excel, CSV y gráfica `comparacion_ccpp.png`).
- `test_combined_cycle.py` — Suite de pruebas automáticas con `pytest`.
- `requirements.txt` — Dependencias mínimas de Python.
