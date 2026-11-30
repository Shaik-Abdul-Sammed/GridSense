# GridSense IEEE 33-Bus Radial Distribution Feeder Integration

## 1. Overview and Scientific Motivation
In single-node microgrid approximations (Point of Common Coupling - PCC lumped model), spatial voltage drops across line impedances, branch active/reactive power losses ($3 I^2 R, 3 I^2 X$), and localized node voltage violations ($\pm 5\%$ ANSI C84.1 limit) are neglected. 

To achieve scientific validity, **GridSense Phase 15** incorporates a multi-node distribution simulation engine based on the recognized **IEEE 33-Bus Radial Distribution Feeder**.

---

## 2. Feeder Topography and Electrical Parameters
- **Base Voltage ($V_{\text{base}}$):** $12.66\text{ kV}$ (Line-to-Line)
- **Base Apparent Power ($S_{\text{base}}$):** $10.0\text{ MVA}$
- **Base Current ($I_{\text{base}}$):** $456.0\text{ A}$
- **Base Impedance ($Z_{\text{base}}$):** $16.0276\ \Omega$
- **Nominal Real Load:** $3,715\text{ kW}$
- **Nominal Reactive Load:** $2,300\text{ kvar}$
- **Total Branches:** 32 radial line segments

---

## 3. Power Flow Formulation: Forward-Backward Sweep (FBS)
Because radial distribution networks exhibit high $R/X$ ratios, traditional Newton-Raphson or fast-decoupled methods frequently fail to converge. GridSense employs the **Forward-Backward Sweep (FBS)** method:

1. **Current Injection Calculation:**
   $$I_{\text{inj}, k}^{(m)} = \left( \frac{P_k + j Q_k}{V_k^{(m-1)}} \right)^*$$
2. **Backward Sweep (Branch Current Summation):**
   $$I_{ij}^{(m)} = I_{\text{inj}, j}^{(m)} + \sum_{k \in \mathcal{C}(j)} I_{jk}^{(m)}$$
3. **Forward Sweep (Nodal Voltage Propagation):**
   $$V_j^{(m)} = V_i^{(m)} - Z_{ij} I_{ij}^{(m)}$$
4. **Convergence Criterion:**
   $$\max_{k} \left| |V_k^{(m)}| - |V_k^{(m-1)}| \right| < 10^{-6}\text{ p.u.}$$

---

## 4. Benchmark Operational Scenarios & Results

| Scenario | Load Scale | PV Injection (kW) | BESS Injection (kW) | $V_{\min}$ (p.u.) | Min Bus | Total Losses (kW) | Substation Input (kW) | Grid Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **1. Nominal Load** | 1.0 | 0.0 | 0.0 | 0.9131 | 18 | 202.68 | 3917.68 | Baseline (Under-voltage) |
| **2. Peak Load (140%)** | 1.4 | 0.0 | 0.0 | 0.8738 | 18 | 424.65 | 5625.65 | Severe under-voltage |
| **3. Solar Surplus** | 1.0 | 1800.0 | 0.0 | 0.9662 | 33 | 86.23 | 2001.23 | Losses cut by 57.5% |
| **4. Cloud Ramp Down** | 1.0 | 200.0 | 0.0 | 0.9214 | 18 | 178.01 | 3693.01 | Rapid voltage drop |
| **5. Peak + Multi-BESS** | 1.4 | 0.0 | +1000.0 | 0.9096 | 17 | 269.14 | 4470.14 | Loss reduced 36.6% |
| **6. Optimal Dispatch** | 1.2 | 1800.0 | +700.0 | 0.9702 | 31 | 126.80 | 2084.80 | Voltage within IEEE limits |
| **7. Solar Absorption** | 0.5 | 2500.0 | -1000.0 | 0.9906 | 25 | 33.52 | 391.02 | Absorption prevents overvoltage |
| **8. Droop Fallback** | 1.3 | 0.0 | +500.0 | 0.9022 | 18 | 280.00 | 4609.50 | Autonomous regulation |

---

## 5. Physical Architecture & Limitations
- **Model Assumption:** Symmetrical positive-sequence line impedance matrices. 
- **Limitations:** Does not model single-phase lateral taps or phase untransposed mutual impedances ($Z_{ab}, Z_{bc}$). 
- **Code Reference:** [`core/multinode_feeder.py`](file:///home/rgukt/Github/hulk/core/multinode_feeder.py)
