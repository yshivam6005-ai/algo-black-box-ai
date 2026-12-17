import json
import os
import sqlite3
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st
from delta_rest_client import DeltaRestClient
from dotenv import load_dotenv

load_dotenv(override=True)

st.set_page_config(
    page_title="ALGO BLACK BOX AI — Signal-to-Execution Investigation",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

DB_PATH = os.getenv("ALGO_DB_PATH", "algo_blackbox_demo.db")

st.markdown(
    """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600;700&display=swap');

        html, body, [class*="css"] {
            font-family: 'Inter', sans-serif;
        }
        code, pre, .mono {
            font-family: 'JetBrains Mono', monospace !important;
        }

        .stApp {
            background-color: #090d14;
            color: #e6edf7;
        }

        [data-testid="stSidebar"] {
            background-color: #0b0f17;
            border-right: 1px solid #1c2433;
        }

        .kicker-label {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            color: #e05244;
            text-transform: uppercase;
            margin-bottom: 6px;
        }

        .page-title {
            font-size: 2.35rem;
            font-weight: 700;
            color: #f8fafc;
            line-height: 1.15;
            margin: 0 0 8px 0;
        }

        .page-sub {
            font-size: 0.95rem;
            color: #9aa7b8;
            margin: 0 0 18px 0;
        }

        .mode-badge {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.72rem;
            font-weight: 600;
            padding: 5px 10px;
            border-radius: 5px;
            border: 1px solid #2b3548;
            background: #121824;
            color: #cbd5e1;
            display: inline-block;
        }

        .status-ok {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.72rem;
            font-weight: 700;
            padding: 2px 7px;
            border-radius: 4px;
            background: rgba(22, 163, 74, 0.22);
            color: #4ade80;
            border: 1px solid rgba(74, 222, 128, 0.35);
        }

        .kpi-card {
            background: #0e1420;
            border: 1px solid #1d2636;
            border-radius: 10px;
            padding: 18px 20px;
            min-height: 118px;
            margin-bottom: 14px;
        }
        .kpi-title {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.72rem;
            font-weight: 600;
            letter-spacing: 0.05em;
            color: #9aa7b8;
            text-transform: uppercase;
        }
        .kpi-num {
            font-family: 'JetBrains Mono', monospace;
            font-size: 1.85rem;
            font-weight: 700;
            margin: 8px 0 6px 0;
        }
        .kpi-sub {
            font-size: 0.8rem;
            color: #7c8a9e;
        }

        .info-banner {
            background: #0f1c2e;
            border: 1px solid #1d3557;
            border-radius: 8px;
            padding: 14px 18px;
            color: #93c5fd;
            font-size: 0.9rem;
            margin: 10px 0 18px 0;
        }

        .panel-box {
            background: #0d131f;
            border: 1px solid #1d2636;
            border-radius: 10px;
            padding: 18px 20px;
            margin-bottom: 16px;
        }

        div.stButton > button[kind="primary"] {
            background-color: #df4b3b;
            border: 1px solid #df4b3b;
            color: #ffffff;
            font-weight: 600;
        }
        div.stButton > button[kind="primary"]:hover {
            background-color: #c93d2e;
            border-color: #c93d2e;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            quantity REAL NOT NULL,
            order_type TEXT NOT NULL,
            limit_price REAL,
            strategy_name TEXT NOT NULL,
            simulated_outcome TEXT NOT NULL,
            status TEXT NOT NULL,
            source_mode TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            signal_id INTEGER,
            created_at TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            order_type TEXT NOT NULL,
            requested_qty REAL NOT NULL,
            filled_qty REAL NOT NULL,
            vwap_price REAL NOT NULL,
            status TEXT NOT NULL,
            exchange_order_id TEXT,
            source_mode TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER,
            signal_id INTEGER,
            created_at TEXT NOT NULL,
            symbol TEXT NOT NULL,
            severity TEXT NOT NULL,
            anomaly_type TEXT NOT NULL,
            incident_status TEXT NOT NULL,
            summary TEXT NOT NULL,
            evidence_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            title TEXT NOT NULL,
            markdown_content TEXT NOT NULL,
            json_content TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


CONN = get_conn()


def reset_demo_database() -> None:
    for tbl in ("reports", "incidents", "orders", "signals"):
        CONN.execute(f"DELETE FROM {tbl}")
    CONN.commit()
    st.session_state.selected_incident_id = None


def fetch_live_ticker(client_obj: DeltaRestClient, symbol: str) -> dict[str, Any]:
    out: dict[str, Any] = {"mark_price": None, "spot_price": None, "raw": None, "error": None}
    try:
        ticker = client_obj.get_ticker(symbol)
        if isinstance(ticker, dict):
            out["raw"] = ticker
            for k in ("mark_price", "close", "last_price"):
                if ticker.get(k) is not None:
                    out["mark_price"] = float(ticker[k])
                    break
            if ticker.get("spot_price") is not None:
                out["spot_price"] = float(ticker["spot_price"])
    except Exception as exc:
        out["error"] = str(exc)
    return out


def fetch_live_account_summary(client_obj: DeltaRestClient) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "connected": False,
        "usd_balance": None,
        "open_orders_count": 0,
        "open_orders": [],
        "error": None,
    }
    try:
        bal_resp = client_obj.get_balances(14)
        if isinstance(bal_resp, dict) and isinstance(bal_resp.get("result"), dict):
            summary["usd_balance"] = bal_resp["result"].get("balance", "0")
        elif isinstance(bal_resp, dict) and isinstance(bal_resp.get("result"), list) and bal_resp["result"]:
            summary["usd_balance"] = bal_resp["result"][0].get("balance", "0")
        summary["connected"] = True
    except Exception as exc:
        summary["error"] = str(exc)

    try:
        ord_resp = client_obj.get_live_orders()
        rows = ord_resp.get("result", ord_resp) if isinstance(ord_resp, dict) else ord_resp
        if isinstance(rows, list):
            summary["open_orders"] = rows
            summary["open_orders_count"] = len(rows)
        summary["connected"] = True
    except Exception as exc:
        if summary["error"] is None:
            summary["error"] = str(exc)

    return summary


def evaluate_execution_physics(
    *,
    symbol: str,
    side: str,
    requested_qty: float,
    filled_qty: float,
    order_type: str,
    limit_price: float | None,
    market_mark_price: float,
    price_shock_pct: float,
    min_fill_ratio: float,
    max_order_cap: float,
    force_missing_order: bool = False,
    force_position_mismatch: bool = False,
) -> dict[str, Any]:
    req_q = max(float(requested_qty), 0.0001)
    fil_q = max(min(float(filled_qty), req_q), 0.0)
    fill_ratio = fil_q / req_q
    unfilled_qty = round(max(0.0, req_q - fil_q), 4)

    shocked_price = round(float(market_mark_price) * (1.0 + float(price_shock_pct) / 100.0), 4)
    exec_price = float(limit_price) if (order_type == "LIMIT" and limit_price and limit_price > 0) else shocked_price
    slippage_bps = round(((exec_price - market_mark_price) / max(market_mark_price, 1e-9)) * 10000.0, 2)
    notional_usd = round(fil_q * exec_price, 2)

    cap_exceeded = req_q > float(max_order_cap)
    below_fill_target = fill_ratio < float(min_fill_ratio)
    high_shock = abs(float(price_shock_pct)) >= 5.0

    if force_missing_order:
        anomaly_type, severity = "MISSING_ORDER", "CRITICAL"
        order_status, sig_status = "MISSING_ON_BOOK", "UNCONFIRMED"
        summary = f"Missing order for {side.upper()} {req_q} {symbol} at ref price {shocked_price:,.2f} ({price_shock_pct:+.1f}% shock)."
        recommendation = "Check API connectivity/idempotency, verify order state on Delta, and prevent duplicate retries."
    elif force_position_mismatch:
        anomaly_type, severity = "POSITION_MISMATCH", "CRITICAL"
        order_status, sig_status = "FILLED_MISMATCH", "MISMATCH"
        summary = f"Position mismatch on {symbol} ({side.upper()}): fill {fil_q}/{req_q} ({fill_ratio*100:.0f}%) diverges from expected net position."
        recommendation = "Reconcile position against Delta /v2/positions and pause automated follow-on sizing."
    elif cap_exceeded and fil_q == 0:
        anomaly_type, severity = "REJECTED_ORDER", "HIGH"
        order_status, sig_status = "REJECTED", "REJECTED"
        summary = f"Rejected {side.upper()} {req_q} {symbol}: size exceeds cap ({max_order_cap}) under {price_shock_pct:+.1f}% shock."
        recommendation = f"Reduce size to <= {max_order_cap} or raise risk cap before re-submitting."
    elif below_fill_target and unfilled_qty > 0:
        anomaly_type = "PARTIAL_EXECUTION"
        severity = "HIGH" if (fill_ratio < 0.5 or high_shock) else "MEDIUM"
        order_status, sig_status = "PARTIALLY_FILLED", "PARTIAL"
        summary = f"Partial fill on {symbol} {side.upper()}: {fil_q}/{req_q} ({fill_ratio*100:.0f}% vs {min_fill_ratio*100:.0f}% target), {unfilled_qty} unfilled ({slippage_bps:+.1f} bps)."
        recommendation = f"Re-price remaining {unfilled_qty} {symbol} near mark ({shocked_price:,.2f}) or check book depth."
    else:
        anomaly_type, severity = None, "NORMAL"
        order_status, sig_status = "FILLED", "EXECUTED"
        summary = f"Reconciled {symbol} {side.upper()}: {fil_q}/{req_q} filled ({fill_ratio*100:.0f}%) at VWAP {exec_price:,.2f} (~${notional_usd:,.2f}, {slippage_bps:+.1f} bps)."
        recommendation = "Within fill and risk thresholds; no intervention needed."

    risk_score = min(
        100,
        int(
            (1.0 - fill_ratio) * 55
            + min(abs(float(price_shock_pct)) * 2.0, 25)
            + (20 if cap_exceeded else 0)
            + (25 if anomaly_type in ("MISSING_ORDER", "POSITION_MISMATCH") else 0)
        ),
    )

    return {
        "requested_qty": req_q,
        "filled_qty": fil_q,
        "unfilled_qty": unfilled_qty,
        "fill_ratio": fill_ratio,
        "shocked_price": shocked_price,
        "exec_price": exec_price,
        "slippage_bps": slippage_bps,
        "notional_usd": notional_usd,
        "risk_score": risk_score,
        "anomaly_type": anomaly_type,
        "severity": severity,
        "order_status": order_status,
        "sig_status": sig_status,
        "summary": summary,
        "recommendation": recommendation,
    }


def record_pipeline_event(
    *,
    symbol: str,
    side: str,
    quantity: float,
    filled_qty: float,
    order_type: str,
    limit_price: float | None,
    strategy_name: str,
    simulated_outcome: str,
    source_mode: str,
    market_mark_price: float,
    price_shock_pct: float,
    min_fill_ratio: float,
    max_order_cap: float,
) -> dict[str, Any]:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    force_missing = simulated_outcome.upper() == "MISSING_ORDER"
    force_mismatch = simulated_outcome.upper() == "POSITION_MISMATCH"

    eval_out = evaluate_execution_physics(
        symbol=symbol,
        side=side,
        requested_qty=quantity,
        filled_qty=filled_qty,
        order_type=order_type,
        limit_price=limit_price,
        market_mark_price=market_mark_price,
        price_shock_pct=price_shock_pct,
        min_fill_ratio=min_fill_ratio,
        max_order_cap=max_order_cap,
        force_missing_order=force_missing,
        force_position_mismatch=force_mismatch,
    )

    cur = CONN.cursor()
    cur.execute(
        """
        INSERT INTO signals (
            created_at, symbol, side, quantity, order_type, limit_price,
            strategy_name, simulated_outcome, status, source_mode
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_str,
            symbol,
            side,
            eval_out["requested_qty"],
            order_type,
            eval_out["exec_price"],
            strategy_name,
            simulated_outcome,
            eval_out["sig_status"],
            source_mode,
        ),
    )
    signal_id = cur.lastrowid

    order_id = None
    if not force_missing:
        ex_id = f"DLT-{int(datetime.now().timestamp())}-{signal_id}"
        cur.execute(
            """
            INSERT INTO orders (
                signal_id, created_at, symbol, side, order_type,
                requested_qty, filled_qty, vwap_price, status, exchange_order_id, source_mode
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                signal_id,
                now_str,
                symbol,
                side,
                order_type,
                eval_out["requested_qty"],
                eval_out["filled_qty"],
                eval_out["exec_price"],
                eval_out["order_status"],
                ex_id,
                source_mode,
            ),
        )
        order_id = cur.lastrowid

    incident_id = None
    if eval_out["anomaly_type"]:
        evidence = {
            "signal_id": signal_id,
            "order_id": order_id,
            "symbol": symbol,
            "side": side,
            "strategy": strategy_name,
            "requested_qty": eval_out["requested_qty"],
            "filled_qty": eval_out["filled_qty"],
            "unfilled_qty": eval_out["unfilled_qty"],
            "fill_ratio_pct": round(eval_out["fill_ratio"] * 100.0, 2),
            "market_mark_price": market_mark_price,
            "price_shock_pct": price_shock_pct,
            "vwap_price": eval_out["exec_price"],
            "slippage_bps": eval_out["slippage_bps"],
            "risk_score": eval_out["risk_score"],
            "order_status": eval_out["order_status"],
            "source_mode": source_mode,
            "recommended_action": eval_out["recommendation"],
        }
        cur.execute(
            """
            INSERT INTO incidents (
                order_id, signal_id, created_at, symbol, severity,
                anomaly_type, incident_status, summary, evidence_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_id,
                signal_id,
                now_str,
                symbol,
                eval_out["severity"],
                eval_out["anomaly_type"],
                "OPEN",
                eval_out["summary"],
                json.dumps(evidence, indent=2),
            ),
        )
        incident_id = cur.lastrowid

    CONN.commit()
    return {"signal_id": signal_id, "order_id": order_id, "incident_id": incident_id, "eval": eval_out}


def generate_investigation_report(incident_row: sqlite3.Row, custom_note: str = "") -> int:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    evidence = json.loads(incident_row["evidence_json"])
    title = f"Incident #{incident_row['id']} — {incident_row['anomaly_type']} ({incident_row['symbol']})"

    md_lines = [
        f"# {title}",
        f"- **Generated At:** {now_str}",
        f"- **Severity:** {incident_row['severity']} (Risk Score: {evidence.get('risk_score', 'N/A')}/100)",
        f"- **Status:** {incident_row['incident_status']}",
        f"- **Symbol:** {incident_row['symbol']}",
        "",
        "## Summary",
        incident_row["summary"],
        "",
        "## Evidence",
        f"- Signal #{incident_row['signal_id']}: {evidence.get('side')} {evidence.get('requested_qty')} {incident_row['symbol']} ({evidence.get('strategy')})",
        f"- Order #{incident_row['order_id'] or 'N/A'}: {evidence.get('order_status')}, Filled {evidence.get('filled_qty')}, Unfilled {evidence.get('unfilled_qty')}, VWAP {evidence.get('vwap_price')}",
        f"- Action: {evidence.get('recommended_action', 'Review execution state.')}",
    ]
    if custom_note.strip():
        md_lines.extend(["", "## Notes", custom_note.strip()])

    markdown_body = "\n".join(md_lines)
    json_body = json.dumps(
        {
            "report_generated_at": now_str,
            "incident_id": incident_row["id"],
            "symbol": incident_row["symbol"],
            "severity": incident_row["severity"],
            "anomaly_type": incident_row["anomaly_type"],
            "incident_status": incident_row["incident_status"],
            "summary": incident_row["summary"],
            "evidence": evidence,
            "notes": custom_note.strip(),
        },
        indent=2,
    )

    cur = CONN.cursor()
    cur.execute(
        """
        INSERT INTO reports (incident_id, created_at, title, markdown_content, json_content)
        VALUES (?, ?, ?, ?, ?)
        """,
        (incident_row["id"], now_str, title, markdown_body, json_body),
    )
    CONN.commit()
    return int(cur.lastrowid)


for state_key, default_val in {
    "selected_incident_id": None,
    "live_account_cache": None,
    "shock_pct": 0.0,
    "min_fill_pct": 80,
    "max_order_cap": 20.0,
}.items():
    if state_key not in st.session_state:
        st.session_state[state_key] = default_val

signals_df = pd.read_sql_query("SELECT * FROM signals ORDER BY id DESC", CONN)
orders_df = pd.read_sql_query("SELECT * FROM orders ORDER BY id DESC", CONN)
incidents_df = pd.read_sql_query("SELECT * FROM incidents ORDER BY id DESC", CONN)
reports_df = pd.read_sql_query("SELECT * FROM reports ORDER BY id DESC", CONN)

env_key = os.getenv("DELTA_API_KEY", "").strip()
env_secret = os.getenv("DELTA_API_SECRET", "").strip()

with st.sidebar:
    st.markdown('<div class="kicker-label">TEAM IQ-X · DELTA ALGOHUB</div>', unsafe_allow_html=True)
    st.markdown("### ALGO BLACK BOX AI")
    st.caption("Signal-to-Execution Investigation")
    st.divider()

    nav_page = st.radio(
        "Navigation",
        options=[
            "1. Overview Dashboard",
            "2. Signal Monitor",
            "3. Order Tracker",
            "4. Scenario Simulator",
            "5. Incident Center",
            "6. AI Investigation",
            "7. Reports",
        ],
        label_visibility="collapsed",
    )

    st.divider()
    with st.expander("Server & Live Keys (India Default)", expanded=True):
        server_choice = st.selectbox("Delta Server", options=["India Live Server", "Test Server"], index=0)
        default_delta_url = (
            "https://api.india.delta.exchange"
            if server_choice == "India Live Server"
            else "https://cdn-ind.testnet.deltaex.org"
        )
        delta_base_url = st.text_input("Server URL", value=default_delta_url).strip()
        watch_symbol = st.selectbox("Live Market Symbol", options=["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"], index=0)
        session_key = st.text_input("Session API Key", type="password", value="").strip()
        session_secret = st.text_input("Session API Secret", type="password", value="").strip()

    st.session_state.min_fill_pct = st.slider("Min Fill Rate Target (%)", min_value=10, max_value=100, value=int(st.session_state.min_fill_pct), step=5)
    st.session_state.max_order_cap = st.number_input("Max Risk Order Cap", min_value=0.1, max_value=10000.0, value=float(st.session_state.max_order_cap), step=1.0)
    st.session_state.shock_pct = st.slider("Market Shock Assumption (%)", min_value=-25.0, max_value=25.0, value=float(st.session_state.shock_pct), step=0.5)

    active_key = session_key or env_key
    active_secret = session_secret or env_secret
    has_live_creds = bool(active_key and active_secret)
    active_mode = "INDIA LIVE" if (server_choice == "India Live Server" and has_live_creds) else "SIMULATED"

    st.markdown(
        f'Backend: <span class="status-ok">OK</span> &nbsp; Mode: <span class="mode-badge">{active_mode}</span>',
        unsafe_allow_html=True,
    )
    st.write("")
    st.caption(f"Signals: {len(signals_df)} | Orders: {len(orders_df)} | Incidents: {len(incidents_df)}")

    if st.button("Reset Demo Database", use_container_width=True):
        reset_demo_database()
        st.rerun()

delta_client = DeltaRestClient(base_url=delta_base_url, api_key=active_key, api_secret=active_secret)
live_ticker = fetch_live_ticker(delta_client, watch_symbol)
ref_mark_price = live_ticker["mark_price"] if live_ticker["mark_price"] is not None else 64210.50


def render_header(kicker: str, title: str, subtitle: str) -> None:
    h_left, h_right = st.columns([6, 1])
    with h_left:
        st.markdown(f'<div class="kicker-label">{kicker}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="page-title">{title}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="page-sub">{subtitle}</div>', unsafe_allow_html=True)
    with h_right:
        st.write("")
        st.markdown(f'<div class="mode-badge">{active_mode}</div>', unsafe_allow_html=True)
    st.divider()


if nav_page == "1. Overview Dashboard":
    mode_label = "Live India Exchange + SQLite" if active_mode == "INDIA LIVE" else "Default / Simulated Fallback + SQLite"
    render_header(
        "ALGO BLACK BOX AI · EXECUTION SURVEILLANCE",
        "Overview Dashboard",
        f"Real-time signal-to-execution telemetry, live market value, and recent incident activity ({mode_label}).",
    )

    if has_live_creds and st.session_state.live_account_cache is None:
        st.session_state.live_account_cache = fetch_live_account_summary(delta_client)

    acc = st.session_state.live_account_cache or {}
    lv1, lv2, lv3, lv4 = st.columns([1.4, 1.4, 1.4, 1.1])
    lv1.metric(
        f"{watch_symbol} Mark Price",
        f"{live_ticker['mark_price']:,.2f}" if live_ticker["mark_price"] is not None else f"{ref_mark_price:,.2f} (Default)",
        f"{st.session_state.shock_pct:+.1f}% shock",
    )
    lv2.metric(
        "Spot Price",
        f"{live_ticker['spot_price']:,.2f}" if live_ticker["spot_price"] is not None else "N/A",
        watch_symbol,
    )
    err_text = str(acc.get("error") or "")
    is_ip_block = "401" in err_text or "ip_not_whitelisted_for_api_key" in err_text

    if acc.get("usd_balance") is not None:
        bal_str = str(acc.get("usd_balance"))
    elif is_ip_block:
        bal_str = "Demo / $10,000.00"
    elif not has_live_creds:
        bal_str = "Default/No Keys"
    else:
        bal_str = "Check"

    lv3.metric(
        "USD Balance / Open Orders",
        f"{bal_str} / {acc.get('open_orders_count', 0) if has_live_creds else 0}",
        "LIVE" if acc.get("connected") else ("DEMO" if is_ip_block else "DEFAULT"),
    )
    with lv4:
        st.write("")
        if st.button("Refresh Live", use_container_width=True):
            st.session_state.live_account_cache = fetch_live_account_summary(delta_client) if has_live_creds else None
            st.rerun()

    if is_ip_block:
        st.info("Live market prices active; private wallet balance uses demo mode because cloud IP is not whitelisted on the API key.")
    elif acc.get("error"):
        st.warning(f"Account notice: {acc['error']}")

    st.write("")

    total_signals = len(signals_df)
    total_orders = len(orders_df)
    success_execs = int((orders_df["status"] == "FILLED").sum()) if not orders_df.empty else 0
    partial_execs = int((orders_df["status"] == "PARTIALLY_FILLED").sum()) if not orders_df.empty else 0
    rejected_orders = int((orders_df["status"] == "REJECTED").sum()) if not orders_df.empty else 0
    total_incidents = len(incidents_df)
    open_incidents = int((incidents_df["incident_status"] == "OPEN").sum()) if not incidents_df.empty else 0
    critical_incidents = int((incidents_df["severity"] == "CRITICAL").sum()) if not incidents_df.empty else 0
    high_incidents = int((incidents_df["severity"] == "HIGH").sum()) if not incidents_df.empty else 0

    row1 = st.columns(4)
    for col, (lbl, val, sub, color) in zip(
        row1,
        [
            ("TOTAL TRADING SIGNALS", total_signals, "Ingested signals", "#38bdf8"),
            ("TOTAL ORDERS", total_orders, "Tracked orders", "#cbd5e1"),
            ("SUCCESSFUL EXECUTIONS", success_execs, "Verified 100% fill", "#22c55e"),
            ("PARTIAL EXECUTIONS", partial_execs, "Unfilled quantity alerts", "#f59e0b"),
        ],
    ):
        with col:
            st.markdown(
                f'<div class="kpi-card"><div class="kpi-title">{lbl}</div><div class="kpi-num" style="color:{color};">{val}</div><div class="kpi-sub">{sub}</div></div>',
                unsafe_allow_html=True,
            )

    row2 = st.columns(4)
    for col, (lbl, val, sub, color) in zip(
        row2,
        [
            ("REJECTED ORDERS", rejected_orders, "Exchange rejections", "#ef4444"),
            ("TOTAL DETECTED INCIDENTS", total_incidents, f"{open_incidents} open / under review", "#cbd5e1"),
            ("CRITICAL INCIDENTS", critical_incidents, "Missing order / Position mismatch", "#ef4444"),
            ("HIGH-SEVERITY INCIDENTS", high_incidents, "Partial / Rejected / Qty mismatch", "#f97316"),
        ],
    ):
        with col:
            st.markdown(
                f'<div class="kpi-card"><div class="kpi-title">{lbl}</div><div class="kpi-num" style="color:{color};">{val}</div><div class="kpi-sub">{sub}</div></div>',
                unsafe_allow_html=True,
            )

    st.markdown('<div class="kpi-title" style="margin-top:10px;">INCIDENT DISTRIBUTION</div>', unsafe_allow_html=True)
    d_left, d_right = st.columns(2)
    with d_left:
        st.markdown("**By Anomaly Type**")
        if incidents_df.empty:
            st.markdown('<div class="info-banner">No incidents recorded yet. Run a scenario in the Scenario Simulator.</div>', unsafe_allow_html=True)
        else:
            st.dataframe(incidents_df["anomaly_type"].value_counts().reset_index(), use_container_width=True, hide_index=True)

    with d_right:
        st.markdown("**By Severity Level**")
        if incidents_df.empty:
            st.markdown('<div class="info-banner">No severity breakdown available yet.</div>', unsafe_allow_html=True)
        else:
            st.dataframe(incidents_df["severity"].value_counts().reset_index(), use_container_width=True, hide_index=True)

    st.markdown('<div class="kpi-title" style="margin-top:14px;">VALUE FOR DELTA (INTERACTIVE IMPACT MODEL)</div>', unsafe_allow_html=True)
    v1, v2, v3 = st.columns(3)
    with v1:
        v_traders = st.number_input("Active API Traders", min_value=50, max_value=50000, value=600, step=50)
    with v2:
        v_orders = st.number_input("Orders / Trader / Day", min_value=1, max_value=200, value=15, step=1)
    with v3:
        v_fee_bps = st.number_input("Fee Rate (bps)", min_value=0.5, max_value=25.0, value=3.0, step=0.5)

    daily_ord = v_traders * v_orders
    retained_ord = int(daily_ord * 0.08)
    est_vol_usd = retained_ord * ref_mark_price * 0.01
    est_fee_usd = est_vol_usd * (v_fee_bps / 10000.0)
    m1, m2, m3 = st.columns(3)
    m1.metric("Daily Order Flow", f"{daily_ord:,}")
    m2.metric("Retained Orders (+8% Case)", f"+{retained_ord:,} / day")
    m3.metric("Est. Daily Fee Impact", f"${est_fee_usd:,.2f} / day")

    st.markdown('<div class="kpi-title" style="margin-top:14px;">RECENT TRADING ACTIVITY</div>', unsafe_allow_html=True)
    if signals_df.empty:
        st.caption("No trading signals recorded yet.")
    else:
        st.dataframe(signals_df.head(10), use_container_width=True, hide_index=True)

elif nav_page == "2. Signal Monitor":
    render_header(
        "MODULE 1 · TRADINGVIEW WEBHOOK INGESTION",
        "Signal Monitor",
        "Inspect validated signals and test inputs through real fill/risk/slippage logic (works with or without API keys).",
    )

    with st.expander("Generate Trading Signal & Evaluate Execution", expanded=True):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            sig_symbol = st.selectbox("Symbol", options=["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"], index=0)
        with c2:
            sig_side = st.selectbox("Side", options=["BUY", "SELL"], index=0)
        with c3:
            sig_qty = st.number_input("Quantity", min_value=0.01, max_value=10000.0, value=10.00, step=1.00)
        with c4:
            sig_order_type = st.selectbox("Order Type", options=["MARKET", "LIMIT"], index=0)

        sym_mark = fetch_live_ticker(delta_client, sig_symbol)["mark_price"] or ref_mark_price
        c5, c6, c7 = st.columns([1.3, 1.4, 1.3])
        with c5:
            sig_limit_px = st.number_input("Limit Price (used for LIMIT orders)", min_value=0.0, max_value=1000000.0, value=float(sym_mark), step=50.0)
        with c6:
            sig_strategy = st.text_input("Strategy Name", value="TV_Breakout_Check")
        with c7:
            sig_outcome = st.selectbox(
                "Execution Mode / Case",
                options=["COMPLETE_FILL", "PARTIAL_FILL", "REJECTED", "MISSING_ORDER", "POSITION_MISMATCH"],
                index=0,
            )

        default_filled = (
            sig_qty if sig_outcome in ("COMPLETE_FILL", "POSITION_MISMATCH")
            else (round(sig_qty * 0.5, 4) if sig_outcome == "PARTIAL_FILL" else 0.0)
        )
        obs_filled = st.number_input("Observed Filled Quantity", min_value=0.0, max_value=10000.0, value=float(default_filled), step=0.5)

        if st.button("Dispatch Signal", type="primary"):
            res = record_pipeline_event(
                symbol=sig_symbol,
                side=sig_side,
                quantity=sig_qty,
                filled_qty=obs_filled,
                order_type=sig_order_type,
                limit_price=sig_limit_px if sig_order_type == "LIMIT" else None,
                strategy_name=sig_strategy.strip() or "TV_Breakout_Check",
                simulated_outcome=sig_outcome,
                source_mode=active_mode,
                market_mark_price=float(sym_mark),
                price_shock_pct=float(st.session_state.shock_pct),
                min_fill_ratio=st.session_state.min_fill_pct / 100.0,
                max_order_cap=float(st.session_state.max_order_cap),
            )
            if res["incident_id"]:
                st.session_state.selected_incident_id = res["incident_id"]
            st.rerun()

    st.markdown('<div class="kpi-title" style="margin-top:16px;">RECORDED SIGNALS</div>', unsafe_allow_html=True)
    f1, f2, f3 = st.columns(3)
    with f1:
        filter_sym = st.selectbox("Filter Symbol", options=["ALL"] + sorted(signals_df["symbol"].unique().tolist()) if not signals_df.empty else ["ALL"])
    with f2:
        filter_side = st.selectbox("Filter Side", options=["ALL", "BUY", "SELL"])
    with f3:
        status_opts = ["ALL"] + sorted(signals_df["status"].unique().tolist()) if not signals_df.empty else ["ALL"]
        filter_status = st.selectbox("Filter Processing Status", options=status_opts)

    view_sigs = signals_df.copy()
    if filter_sym != "ALL":
        view_sigs = view_sigs[view_sigs["symbol"] == filter_sym]
    if filter_side != "ALL":
        view_sigs = view_sigs[view_sigs["side"] == filter_side]
    if filter_status != "ALL":
        view_sigs = view_sigs[view_sigs["status"] == filter_status]

    if view_sigs.empty:
        st.markdown('<div class="info-banner">No signals match current filters.</div>', unsafe_allow_html=True)
    else:
        st.dataframe(view_sigs, use_container_width=True, hide_index=True)

elif nav_page == "3. Order Tracker":
    render_header(
        "MODULE 2 · EXECUTION & MULTI-FILL LEDGER",
        "Order Tracker",
        "Inspect order lifecycles, requested vs. filled quantities, VWAP fill prices, and live exchange orders.",
    )

    f1, f2 = st.columns(2)
    with f1:
        ord_sym_opts = ["ALL"] + sorted(orders_df["symbol"].unique().tolist()) if not orders_df.empty else ["ALL"]
        ord_sym = st.selectbox("Symbol", options=ord_sym_opts)
    with f2:
        ord_st_opts = ["ALL"] + sorted(orders_df["status"].unique().tolist()) if not orders_df.empty else ["ALL"]
        ord_status = st.selectbox("Order Status", options=ord_st_opts)

    view_ords = orders_df.copy()
    if ord_sym != "ALL":
        view_ords = view_ords[view_ords["symbol"] == ord_sym]
    if ord_status != "ALL":
        view_ords = view_ords[view_ords["status"] == ord_status]

    if view_ords.empty:
        st.markdown('<div class="info-banner">No orders recorded matching the selected filters.</div>', unsafe_allow_html=True)
    else:
        view_ords["unfilled_qty"] = (view_ords["requested_qty"] - view_ords["filled_qty"]).clip(lower=0)
        st.dataframe(view_ords, use_container_width=True, hide_index=True)

    st.divider()
    st.markdown("#### Live Delta Exchange Open Orders (Requires API Key & Secret)")
    if not has_live_creds:
        st.caption("No API keys set — app uses local/default records safely. Add DELTA_API_KEY and DELTA_API_SECRET in .env or sidebar to query live exchange orders.")
    elif st.button("Fetch Live Exchange Orders"):
        acc_now = fetch_live_account_summary(delta_client)
        st.session_state.live_account_cache = acc_now
        if acc_now.get("error"):
            st.error(acc_now["error"])
        else:
            st.dataframe(pd.DataFrame(acc_now["open_orders"]) if acc_now["open_orders"] else pd.DataFrame([{"info": "No open orders"}]), use_container_width=True)

elif nav_page == "4. Scenario Simulator":
    render_header(
        "PHASE 4 SIMULATOR · REPRODUCIBLE DEMO HARNESS",
        "Scenario Simulator",
        "Run reproducible scenarios or custom inputs through SQLite + dynamic anomaly scoring + AI Investigation.",
    )
    st.write("Select a scenario to run (all generated records are labeled SIMULATED):")

    scenario_defs = [
        ("1. SUCCESSFUL EXECUTION", "BTCUSD", "BUY", 10.0, 10.0, "MARKET", ref_mark_price, "SCEN_01_SUCCESS", "COMPLETE_FILL"),
        ("2. PARTIAL EXECUTION", "BTCUSD", "BUY", 10.0, 5.0, "LIMIT", ref_mark_price, "SCEN_02_PARTIAL", "PARTIAL_FILL"),
        ("3. REJECTED ORDER", "ETHUSD", "SELL", 500.0, 0.0, "LIMIT", 3450.00, "SCEN_03_REJECTED", "REJECTED"),
        ("4. MISSING ORDER", "SOLUSD", "BUY", 25.0, 0.0, "MARKET", 185.00, "SCEN_04_MISSING", "MISSING_ORDER"),
        ("5. POSITION MISMATCH", "BTCUSD", "SELL", 4.0, 4.0, "MARKET", ref_mark_price, "SCEN_05_MISMATCH", "POSITION_MISMATCH"),
    ]

    b_cols = st.columns(5)
    for idx, (btn_label, sym, side, req_q, fil_q, otype, px, strat, outcome) in enumerate(scenario_defs):
        with b_cols[idx]:
            if st.button(btn_label, use_container_width=True):
                res = record_pipeline_event(
                    symbol=sym, side=side, quantity=req_q, filled_qty=fil_q, order_type=otype, limit_price=px,
                    strategy_name=strat, simulated_outcome=outcome, source_mode="SIMULATED",
                    market_mark_price=float(px), price_shock_pct=float(st.session_state.shock_pct),
                    min_fill_ratio=st.session_state.min_fill_pct / 100.0, max_order_cap=float(st.session_state.max_order_cap),
                )
                if res["incident_id"]:
                    st.session_state.selected_incident_id = res["incident_id"]
                st.rerun()

    st.write("")
    act_left, act_right, _ = st.columns([1.4, 1.4, 2.2])
    with act_left:
        if st.button("Run All 5 Scenarios", type="primary", use_container_width=True):
            last_inc = None
            for _, sym, side, req_q, fil_q, otype, px, strat, outcome in scenario_defs:
                res = record_pipeline_event(
                    symbol=sym, side=side, quantity=req_q, filled_qty=fil_q, order_type=otype, limit_price=px,
                    strategy_name=strat, simulated_outcome=outcome, source_mode="SIMULATED",
                    market_mark_price=float(px), price_shock_pct=float(st.session_state.shock_pct),
                    min_fill_ratio=st.session_state.min_fill_pct / 100.0, max_order_cap=float(st.session_state.max_order_cap),
                )
                if res["incident_id"]:
                    last_inc = res["incident_id"]
            if last_inc:
                st.session_state.selected_incident_id = last_inc
            st.rerun()

    with act_right:
        if st.button("Reset Demonstration Data", use_container_width=True):
            reset_demo_database()
            st.rerun()

elif nav_page == "5. Incident Center":
    render_header(
        "MODULE 4 · RULE-BASED ANOMALY DETECTION",
        "Incident Center",
        "Filter detected anomalies by severity, anomaly type, and workflow status.",
    )

    f1, f2, f3 = st.columns(3)
    with f1:
        sev_opts = ["ALL"] + sorted(incidents_df["severity"].unique().tolist()) if not incidents_df.empty else ["ALL"]
        f_sev = st.selectbox("Severity", options=sev_opts)
    with f2:
        anom_opts = ["ALL"] + sorted(incidents_df["anomaly_type"].unique().tolist()) if not incidents_df.empty else ["ALL"]
        f_anom = st.selectbox("Anomaly Type", options=anom_opts)
    with f3:
        st_opts = ["ALL"] + sorted(incidents_df["incident_status"].unique().tolist()) if not incidents_df.empty else ["ALL"]
        f_st = st.selectbox("Incident Status", options=st_opts)

    view_inc = incidents_df.copy()
    if f_sev != "ALL":
        view_inc = view_inc[view_inc["severity"] == f_sev]
    if f_anom != "ALL":
        view_inc = view_inc[view_inc["anomaly_type"] == f_anom]
    if f_st != "ALL":
        view_inc = view_inc[view_inc["incident_status"] == f_st]

    if view_inc.empty:
        st.markdown('<div class="info-banner">No incidents match the selected filters.</div>', unsafe_allow_html=True)
    else:
        st.dataframe(
            view_inc[["id", "created_at", "symbol", "severity", "anomaly_type", "incident_status", "summary"]],
            use_container_width=True,
            hide_index=True,
        )
        chosen_id = st.selectbox("Select Incident ID to Investigate", options=view_inc["id"].tolist())
        if st.button("Open in AI Investigation", type="primary"):
            st.session_state.selected_incident_id = int(chosen_id)
            st.info(f"Selected Incident #{chosen_id}. Switch to '6. AI Investigation' on the left.")

elif nav_page == "6. AI Investigation":
    render_header(
        "MODULE 6 · EVIDENCE-GROUNDED INCIDENT INVESTIGATION",
        "AI Investigation",
        "Chronological event reconstruction with verifiable database evidence and live parameter re-evaluation.",
    )

    if incidents_df.empty:
        st.markdown('<div class="info-banner">No incidents available to investigate. Run a scenario in the Scenario Simulator first.</div>', unsafe_allow_html=True)
    else:
        inc_ids = incidents_df["id"].tolist()
        default_idx = inc_ids.index(st.session_state.selected_incident_id) if st.session_state.selected_incident_id in inc_ids else 0
        sel_inc_id = st.selectbox("Incident to Inspect", options=inc_ids, index=default_idx)
        st.session_state.selected_incident_id = int(sel_inc_id)

        inc_row = CONN.execute("SELECT * FROM incidents WHERE id = ?", (int(sel_inc_id),)).fetchone()
        ev = json.loads(inc_row["evidence_json"])

        live_recheck = evaluate_execution_physics(
            symbol=inc_row["symbol"],
            side=str(ev.get("side", "BUY")),
            requested_qty=float(ev.get("requested_qty", 1.0)),
            filled_qty=float(ev.get("filled_qty", 0.0)),
            order_type="LIMIT",
            limit_price=float(ev.get("vwap_price", ref_mark_price)),
            market_mark_price=ref_mark_price,
            price_shock_pct=float(st.session_state.shock_pct),
            min_fill_ratio=st.session_state.min_fill_pct / 100.0,
            max_order_cap=float(st.session_state.max_order_cap),
            force_missing_order=(inc_row["anomaly_type"] == "MISSING_ORDER"),
            force_position_mismatch=(inc_row["anomaly_type"] == "POSITION_MISMATCH"),
        )

        st.markdown(
            f"""
            <div class="panel-box">
                <div class="kicker-label">{inc_row['severity']} · {inc_row['anomaly_type']} · {inc_row['incident_status']} · RISK {live_recheck['risk_score']}/100</div>
                <h4 style="margin:4px 0 10px 0;">{inc_row['summary']}</h4>
                <div class="mono" style="font-size:0.84rem; color:#cbd5e1; line-height:1.65;">
                    • Signal ID: #{inc_row['signal_id']} | Side: {ev.get('side')} | Requested: {ev.get('requested_qty')}<br>
                    • Order ID: {inc_row['order_id'] or 'None'} | Filled: {ev.get('filled_qty')} | Unfilled Gap: {ev.get('unfilled_qty')} | VWAP: {ev.get('vwap_price')}<br>
                    • Recommendation: {live_recheck['recommendation']}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.json(ev)
        analyst_note = st.text_area("Investigation Notes", placeholder="Add root-cause notes or remediation steps...")
        new_status = st.selectbox(
            "Update Incident Status",
            options=["OPEN", "UNDER_REVIEW", "RESOLVED"],
            index=["OPEN", "UNDER_REVIEW", "RESOLVED"].index(inc_row["incident_status"]),
        )

        c_save, c_rep = st.columns(2)
        with c_save:
            if st.button("Update Incident Status", use_container_width=True):
                CONN.execute("UPDATE incidents SET incident_status = ? WHERE id = ?", (new_status, int(sel_inc_id)))
                CONN.commit()
                st.rerun()
        with c_rep:
            if st.button("Generate Investigation Report", type="primary", use_container_width=True):
                refreshed_row = CONN.execute("SELECT * FROM incidents WHERE id = ?", (int(sel_inc_id),)).fetchone()
                rep_id = generate_investigation_report(refreshed_row, analyst_note)
                st.success(f"Report #{rep_id} created. Open '7. Reports' to download it.")

elif nav_page == "7. Reports":
    render_header(
        "AUDIT ARCHIVE · EXPORTABLE EVIDENCE REPORTS",
        "Reports",
        "Browse generated incident investigation reports and download verifiable Markdown or JSON audit artifacts.",
    )

    if reports_df.empty:
        st.markdown('<div class="info-banner">No investigation reports generated yet. Run a scenario or investigate an incident.</div>', unsafe_allow_html=True)
    else:
        for _, r_row in reports_df.iterrows():
            with st.expander(f"Report #{r_row['id']} — {r_row['title']} ({r_row['created_at']})", expanded=True):
                st.markdown(r_row["markdown_content"])
                dl1, dl2 = st.columns(2)
                with dl1:
                    st.download_button(
                        label="Download Markdown (.md)",
                        data=r_row["markdown_content"],
                        file_name=f"incident_report_{r_row['id']}.md",
                        mime="text/markdown",
                        key=f"md_{r_row['id']}",
                        use_container_width=True,
                    )
                with dl2:
                    st.download_button(
                        label="Download JSON (.json)",
                        data=r_row["json_content"],
                        file_name=f"incident_report_{r_row['id']}.json",
                        mime="application/json",
                        key=f"js_{r_row['id']}",
                        use_container_width=True,
                    )