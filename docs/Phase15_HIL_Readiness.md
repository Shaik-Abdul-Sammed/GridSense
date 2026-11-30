# GridSense Phase 15 Hardware-in-the-Loop (HIL) & Real-Time Deployment Roadmap

## 1. Scientific Role of Hardware-in-the-Loop Validation
While software digital twins evaluate algorithmic convergence, physical grid integration introduces non-ideal phenomena:
- Converter switching deadtimes and semiconductor thermal dissipation ($IGBT/SiC$).
- Phase-locked loop (PLL) synchronization slips during distribution voltage sags.
- Communication bus jitter ($CANbus$, $RS-485$, $Ethernet\ IP$) and buffer overrun.
- Discrete inverter PWM modulation harmonic injection ($THD_i$).

---

## 2. HIL Architecture Architecture (Target Blueprint)

```
+-------------------------------------------------------------------------------+
|               Real-Time Digital Grid Simulator (OPAL-RT / Typhoon HIL)         |
|  - IEEE 33-Bus Feeder Model (Time-step dt = 25 microseconds)                  |
|  - Non-linear distribution transformers with magnetic saturation              |
|  - High-penetration rooftop PV strings with irradiance ramp profiles          |
+-----------------------------------+-------------------------------------------+
                                    | Analog I/O (0-10V) / Digital I/O
                                    | High-Speed Fiber Optic (Aurora Protocol)
                                    v
+-------------------------------------------------------------------------------+
|                      Physical Power Hardware / Testbed                        |
|  - 10 kW / 15 kWh LiFePO4 Battery Energy Storage System (BESS)                |
|  - Bi-directional 3-Phase 400V Grid-Tied Inverter (SiC MOSFET Bridge)         |
|  - Microgrid Protection Relay (SEL-751 or Schneider Easergy P3)              |
+-----------------------------------+-------------------------------------------+
                                    | Modbus TCP / IEEE 2030.5 / OpenADR 2.0b
                                    v
+-------------------------------------------------------------------------------+
|                      GridSense Autonomous Edge Digital Twin                   |
|  - Hardware Platform: Industrial ARM Cortex-A72 / Raspberry Pi CM4 (Linux RT)  |
|  - Sub-second Control Loop (dt = 50 ms):                                      |
|      1. HMAC-SHA256 telemetry ingestion (< 1.5 us)                            |
|      2. Fortescue symmetrical component decomposition (< 1.1 ms)              |
|      3. IEC 60076-7 RK4 dynamic thermal solver (< 0.4 ms)                     |
|      4. Ridge regression load forecast (< 0.0006 ms)                          |
|      5. Constrained multi-BESS dispatch solver (< 1.2 ms)                     |
+-------------------------------------------------------------------------------+
```

---

## 3. Software-in-the-Loop (SIL) Verification Test Matrix
Prior to physical rack coupling, GridSense passes 6 automated SIL test scenarios:
1. **Nominal Voltage & Frequency Droop:** Verification of inverter $P-f$ and $Q-V$ droop response curves.
2. **Phase Interruption (Loss of Phase A):** Emergency islanding trip within $100\text{ ms}$ complying with **IEEE 1547-2018**.
3. **Severe Voltage Sag (0.70 p.u. for 300 ms):** Low-Voltage Ride-Through (LVRT) reactive current injection.
4. **BESS Over-temperature Cut-off:** Rapid discharge inhibiting at cell temperature $T > 45^\circ\text{C}$.
5. **Gateway Loss of Signal (LoS):** Autonomous fallback to local droop control within $150\text{ ms}$.
6. **False Telemetry Storm:** Ingestion of 1,000 invalid HMAC frames while maintaining control loop stability.

---

## 4. Current Stage & Academic Honesty Statement
- **Current Stage:** **Stage 4 (Software-in-the-Loop Validated Prototype)**.
- **Academic Distinction:** All multi-node power flow and battery response results in this manuscript are generated via mathematical and Software-in-the-Loop (SIL) simulation. No physical hardware connection is claimed.
