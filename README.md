# ALGO BLACK BOX AI

**Signal-to-Execution Surveillance & Incident Triage for Algorithmic Trading**

**ALGO BLACK BOX AI** is a Streamlit workbench built with **Python**, **Pandas**, **SQLite**, and **`delta-rest-client`** for **Delta Exchange India**. It connects live market telemetry with deterministic execution-physics checks so teams can catch partial fills, rejections, missing orders, position mismatches, and price-shock slippage—and export audit-ready incident reports in one click.

---

## Page 1: System Overview & Core Capabilities

### Core Problem Solved
Trading strategies are often evaluated on signal logic alone, leaving execution failures invisible until capital or PnL takes a hit. **ALGO BLACK BOX AI** turns signal-to-execution tracking into a closed, inspectable loop:
* **Ingest & Simulate:** Dispatch `BUY` or `SELL` (`MARKET` or `LIMIT`) signals across `BTCUSD`, `ETHUSD`, `SOLUSD`, and `XRPUSD`, or test adverse market shocks (`-25%` to `+25%`), fill shortfalls, and order-cap breaches.
* **Evaluate Execution Physics:** Automatically compute fill ratios against minimum fill targets, shocked reference prices, basis-point slippage, risk-cap violations, and a `0–100` risk score.
* **Detect & Triage Anomalies:** Classify incidents (`PARTIAL_EXECUTION`, `REJECTED_ORDER`, `MISSING_ORDER`, `POSITION_MISMATCH`) with severity levels (`NORMAL`, `MEDIUM`, `HIGH`, `CRITICAL`) and structured JSON evidence.
* **Document & Export:** Generate timestamped **Markdown** and **JSON** investigation reports complete with recommended remediation actions and operator notes.

### Workspace Modules
* **1. Overview Dashboard:** Live mark/spot ticker cards, account/order summary, execution KPIs, anomaly and severity breakdowns, an interactive daily order-flow and fee-impact calculator, and recent signals.
* **2. Signal Monitor:** Signal generator and filterable signal log wired directly into execution evaluation and SQLite persistence.
* **3. Order Tracker:** Order execution ledger tracking requested vs. filled quantity, VWAP price, status, and exchange order IDs.
* **4. Scenario Simulator:** Stress-testing controls for price shocks, fill-rate thresholds, and maximum order caps.
* **5. Incident Center:** Centralized queue of detected incidents with severity, anomaly type, and evidence inspection.
* **6. AI Investigation:** Focused triage view combining risk scores, execution context, and concrete next-step recommendations.
* **7. Reports:** One-click generation and export of Markdown and JSON incident reports.

### Data Model (SQLite)
Backed by `algo_blackbox_demo.db` (override via `ALGO_DB_PATH`):
* `signals` — Incoming signals, sizing, pricing/order type, strategy label, simulated case, and status.
* `orders` — Order execution records, fill counts, VWAP, status, order IDs, and source mode.
* `incidents` — Triggered anomalies, severity, status, human-readable summary, and JSON evidence payload.
* `reports` — Saved Markdown and JSON investigation reports tied to incident IDs.

---

## Page 2: Setup, Cloud Reliability & Judge Demo Flow

### Quickstart (Local)
```bash
git clone [https://github.com/yshivam6005-ai/algo-black-box-ai.git](https://github.com/yshivam6005-ai/algo-black-box-ai.git)
cd algo-black-box-ai
pip install -r requirements.txt
streamlit run app.py
