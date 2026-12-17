from __future__ import annotations
import time
import html
import json
import os
import sqlite3
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st
from delta_rest_client import DeltaRestClient, OrderType
from dotenv import load_dotenv

load_dotenv(override=True)

st.set_page_config(
    page_title="ALGO BLACK BOX AI — Signal-to-Execution Investigation",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

DB_PATH = os.getenv("ALGO_DB_PATH", "algo_blackbox_live.db")

# Approximate prices used ONLY when the live ticker cannot be fetched (per symbol).
FALLBACK_PRICES: dict[str, float] = {
    "BTCUSD": 64210.50,
    "ETHUSD": 3240.0,
    "SOLUSD": 148.5,
    "XRPUSD": 2.0,
}


def _st_version() -> tuple[int, int]:
    parts: list[int] = []
    for p in st.__version__.split(".")[:2]:
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 2:
        parts.append(0)
    return parts[0], parts[1]


# Newer Streamlit removed `use_container_width`; older versions don't know `width="stretch"`.
STRETCH: dict[str, Any] = (
    {"width": "stretch"} if _st_version() >= (1, 50) else {"use_container_width": True}
)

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


@st.cache_resource
def get_conn() -> sqlite3.Connection:
    """One shared SQLite connection (Streamlit reruns the script on every interaction)."""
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
            execution_mode TEXT NOT NULL,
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


def reset_database() -> None:
    for tbl in ("reports", "incidents", "orders", "signals"):
        CONN.execute(f"DELETE FROM {tbl}")
    CONN.commit()
    st.session_state.selected_incident_id = None


@st.cache_data(ttl=5, show_spinner=False)
def fetch_live_ticker(_client_obj: DeltaRestClient, symbol: str, base_url: str = "") -> dict[str, Any]:
    """Fetch ticker + product id. `_client_obj` is excluded from the cache key; `base_url` is included."""
    out: dict[str, Any] = {
        "mark_price": None,
        "spot_price": None,
        "product_id": None,
        "raw": None,
        "error": None,
    }
    try:
        ticker = _client_obj.get_ticker(symbol)
        if isinstance(ticker, dict):
            out["raw"] = ticker
            for k in ("mark_price", "close", "last_price"):
                if ticker.get(k) is not None:
                    out["mark_price"] = float(ticker[k])
                    break
            if ticker.get("spot_price") is not None:
                out["spot_price"] = float(ticker["spot_price"])
            if ticker.get("product_id") is not None:
                out["product_id"] = int(ticker["product_id"])
    except Exception as exc:
        out["error"] = str(exc)

    if out["product_id"] is None:
        # NOTE: DeltaRestClient.get_product() looks products up by numeric id, not by symbol,
        # so resolve the symbol through the public REST endpoint instead.
        try:
            import requests

            resp = requests.get(f"{base_url.rstrip('/')}/v2/products/{symbol}", timeout=10)
            resp.raise_for_status()
            result = resp.json().get("result")
            if isinstance(result, dict) and result.get("id") is not None:
                out["product_id"] = int(result["id"])
        except Exception:
            pass
    return out


def fetch_live_account(client_obj: DeltaRestClient, product_id: int | None = None) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "connected": False,
        "usd_balance": None,
        "open_orders_count": 0,
        "open_orders": [],
        "position": None,
        "error": None,
    }
    try:
        bal_resp = client_obj.get_balances(14)  # USD asset_id=14
        if isinstance(bal_resp, dict) and isinstance(bal_resp.get("result"), dict):
            summary["usd_balance"] = bal_resp["result"].get("balance", "0")
        elif isinstance(bal_resp, dict) and isinstance(bal_resp.get("result"), list) and bal_resp["result"]:
            summary["usd_balance"] = bal_resp["result"][0].get("balance", "0")
        elif isinstance(bal_resp, dict) and "balance" in bal_resp:
            # delta_rest_client returns the single asset balance dict directly (no "result" wrapper)
            summary["usd_balance"] = bal_resp.get("balance", "0")
        elif isinstance(bal_resp, list) and bal_resp:
            summary["usd_balance"] = bal_resp[0].get("balance", "0")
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

    if product_id is not None:
        try:
            pos_resp = client_obj.get_position(product_id)
            summary["position"] = pos_resp.get("result", pos_resp) if isinstance(pos_resp, dict) else pos_resp
        except Exception:
            pass

    return summary


def compute_decision_engine(
    *,
    symbol: str,
    side: str,
    requested_qty: float,
    filled_qty: float,
    order_type: str,
    limit_price: float | None,
    market_mark_price: float,
    spot_price: float | None,
    price_shock_pct: float,
    min_fill_ratio: float,
    max_order_cap: float,
    exchange_error: str | None = None,
    position_mismatch_flag: bool = False,
) -> dict[str, Any]:
    """Computes live signal posture, fill/risk metrics, anomaly classification, and root-cause explanation."""
    req_q = max(float(requested_qty), 0.0001)
    fil_q = max(min(float(filled_qty), req_q), 0.0)
    fill_ratio = fil_q / req_q
    unfilled_qty = round(max(0.0, req_q - fil_q), 4)

    shocked_mark = round(float(market_mark_price) * (1.0 + float(price_shock_pct) / 100.0), 4)
    exec_price = float(limit_price) if (order_type == "LIMIT" and limit_price and limit_price > 0) else shocked_mark
    slippage_bps = round(((exec_price - market_mark_price) / max(market_mark_price, 1e-9)) * 10000.0, 2)
    basis_bps = (
        round(((market_mark_price - spot_price) / max(spot_price, 1e-9)) * 10000.0, 2)
        if spot_price and spot_price > 0
        else 0.0
    )

    # Signal posture derived from basis, shock, and side
    if side.upper() == "BUY":
        signal_action = "BUY_EXECUTION" if price_shock_pct <= 2.0 else "CAUTIOUS_BUY_SPIKE"
    else:
        signal_action = "SELL_EXECUTION" if price_shock_pct >= -2.0 else "CAUTIOUS_SELL_DROP"

    cap_breached = req_q > float(max_order_cap)
    below_fill_target = fill_ratio < float(min_fill_ratio)
    large_shock = abs(float(price_shock_pct)) >= 5.0

    if exchange_error and fil_q == 0:
        anomaly_type = "EXCHANGE_REJECT_OR_AUTH"
        severity = "HIGH"
        order_status = "REJECTED_BY_EXCHANGE"
        sig_status = "REJECTED"
        why = (
            f"Delta Exchange rejected or blocked {side.upper()} {req_q} {symbol} ({exchange_error}). "
            f"Check order size against risk cap ({max_order_cap}), margin/balance, or API permissions."
        )
        action = f"Cap order size <= {max_order_cap}, verify available balance/margin, and re-test on Delta API."
    elif position_mismatch_flag:
        anomaly_type = "POSITION_MISMATCH"
        severity = "CRITICAL"
        order_status = "POSITION_DIVERGENCE"
        sig_status = "MISMATCH"
        why = (
            f"Reconciliation detected position divergence on {symbol} ({side.upper()}): observed fill {fil_q}/{req_q} "
            f"({fill_ratio*100:.0f}%) at {exec_price:,.2f} with {slippage_bps:+.1f} bps vs mark {market_mark_price:,.2f}."
        )
        action = "Sync exchange position via get_position(), pause automated follow-on orders, and reconcile ledger."
    elif cap_breached and fil_q == 0:
        anomaly_type = "RISK_CAP_BREACH"
        severity = "HIGH"
        order_status = "BLOCKED_BY_GUARDRAIL"
        sig_status = "GUARDED_HOLD"
        why = (
            f"Requested size {req_q} exceeds configured max order cap ({max_order_cap}) by {round(req_q - max_order_cap, 4)} units "
            f"under {price_shock_pct:+.1f}% shock."
        )
        action = f"Lower order size to <= {max_order_cap} or raise max risk cap after checking margin."
    elif below_fill_target and unfilled_qty > 0:
        anomaly_type = "PARTIAL_EXECUTION"
        severity = "HIGH" if (fill_ratio < 0.5 or large_shock) else "MEDIUM"
        order_status = "PARTIALLY_FILLED"
        sig_status = "PARTIAL"
        why = (
            f"Only {fil_q}/{req_q} ({fill_ratio*100:.0f}%) filled vs {min_fill_ratio*100:.0f}% target, leaving {unfilled_qty} unfilled "
            f"({slippage_bps:+.1f} bps price difference vs live mark {market_mark_price:,.2f})."
        )
        action = (
            f"Re-price or cancel/replace remaining {unfilled_qty} {symbol} units toward mark {shocked_mark:,.2f}."
        )
    else:
        anomaly_type = None
        severity = "NORMAL"
        order_status = "FILLED"
        sig_status = "EXECUTED"
        why = (
            f"Execution reconciled: {fil_q}/{req_q} ({fill_ratio*100:.0f}%) filled at {exec_price:,.2f} "
            f"(mark {market_mark_price:,.2f}, basis {basis_bps:+.1f} bps, slippage {slippage_bps:+.1f} bps)."
        )
        action = "Execution is within fill and risk bounds."

    risk_score = min(
        100,
        int(
            (1.0 - fill_ratio) * 50
            + min(abs(float(price_shock_pct)) * 2.5, 25)
            + (20 if cap_breached else 0)
            + (25 if anomaly_type in ("POSITION_MISMATCH", "EXCHANGE_REJECT_OR_AUTH") else 0)
        ),
    )

    return {
        "signal_action": signal_action,
        "requested_qty": req_q,
        "filled_qty": fil_q,
        "unfilled_qty": unfilled_qty,
        "fill_ratio": fill_ratio,
        "shocked_mark": shocked_mark,
        "exec_price": exec_price,
        "slippage_bps": slippage_bps,
        "basis_bps": basis_bps,
        "risk_score": risk_score,
        "anomaly_type": anomaly_type,
        "severity": severity,
        "order_status": order_status,
        "sig_status": sig_status,
        "why": why,
        "action": action,
    }


def execute_and_persist(
    *,
    client_obj: DeltaRestClient,
    live_armed: bool,
    product_id: int | None,
    symbol: str,
    side: str,
    quantity: float,
    observed_filled_qty: float,
    order_type: str,
    limit_price: float | None,
    strategy_name: str,
    market_mark_price: float,
    spot_price: float | None,
    price_shock_pct: float,
    min_fill_ratio: float,
    max_order_cap: float,
    position_mismatch_flag: bool = False,
) -> dict[str, Any]:
    """Executes via DeltaRestClient when live_armed is enabled (or evaluates live market/account inputs), then persists to SQLite."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    exchange_order_id = None
    exchange_err = None
    guard_blocked = False
    actual_filled = float(observed_filled_qty)
    eff_qty = float(quantity)
    source_mode = "LIVE_API" if live_armed else "LIVE_MARKET_EVAL"

    if live_armed:
        # Delta contract sizes are whole numbers; the size actually sent is what must be recorded/checked.
        order_size = max(1, int(round(float(quantity))))
        if product_id is None:
            exchange_err = f"Could not resolve product_id for {symbol}"
            actual_filled = 0.0
        elif max(float(quantity), float(order_size)) > float(max_order_cap):
            # Blocked locally by the risk guardrail: nothing was sent, so nothing was filled.
            guard_blocked = True
            eff_qty = max(float(quantity), float(order_size))
            actual_filled = 0.0
        else:
            eff_qty = float(order_size)
            try:
                sdk_type = OrderType.MARKET if order_type.upper() == "MARKET" else OrderType.LIMIT
                if sdk_type == OrderType.LIMIT and not (limit_price and limit_price > 0):
                    raise ValueError("LIMIT order requires a positive limit price")
                kwargs: dict[str, Any] = {
                    "product_id": int(product_id),
                    "size": order_size,
                    "side": side.lower(),
                    "order_type": sdk_type,
                }
                if sdk_type == OrderType.LIMIT:
                    kwargs["limit_price"] = str(limit_price)
                api_res = client_obj.place_order(**kwargs)
                if isinstance(api_res, dict):
                    res_obj = api_res.get("result", api_res)
                    if isinstance(res_obj, dict):
                        exchange_order_id = str(res_obj.get("id") or res_obj.get("client_order_id") or "LIVE_OK")
                        if res_obj.get("unfilled_size") is not None:
                            unfil = float(res_obj["unfilled_size"])
                            actual_filled = max(0.0, float(order_size) - unfil)
                        elif res_obj.get("size") is not None:
                            actual_filled = float(res_obj["size"])
                if exchange_order_id is None:
                    exchange_order_id = "DELTA_ORDER_SENT"
            except Exception as exc:
                exchange_err = str(exc)
                actual_filled = 0.0

    decision = compute_decision_engine(
        symbol=symbol,
        side=side,
        requested_qty=eff_qty,
        filled_qty=actual_filled,
        order_type=order_type,
        limit_price=limit_price,
        market_mark_price=market_mark_price,
        spot_price=spot_price,
        price_shock_pct=price_shock_pct,
        min_fill_ratio=min_fill_ratio,
        max_order_cap=max_order_cap,
        exchange_error=exchange_err,
        position_mismatch_flag=position_mismatch_flag,
    )

    cur = CONN.cursor()
    cur.execute(
        """
        INSERT INTO signals (
            created_at, symbol, side, quantity, order_type, limit_price,
            strategy_name, execution_mode, status, source_mode
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_str,
            symbol,
            side.upper(),
            decision["requested_qty"],
            order_type.upper(),
            decision["exec_price"],
            strategy_name,
            "REAL_ORDER" if live_armed else "LIVE_EVAL",
            decision["sig_status"],
            source_mode,
        ),
    )
    signal_id = cur.lastrowid

    if exchange_order_id:
        stored_order_ref = exchange_order_id
    elif exchange_err:
        stored_order_ref = "ERR"
    elif guard_blocked:
        stored_order_ref = "BLOCKED"
    else:
        stored_order_ref = "EVAL_ONLY"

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
            side.upper(),
            order_type.upper(),
            decision["requested_qty"],
            decision["filled_qty"],
            decision["exec_price"],
            decision["order_status"],
            stored_order_ref,
            source_mode,
        ),
    )
    order_id = cur.lastrowid

    incident_id = None
    if decision["anomaly_type"]:
        evidence = {
            "signal_id": signal_id,
            "order_id": order_id,
            "exchange_order_id": exchange_order_id,
            "exchange_error": exchange_err,
            "symbol": symbol,
            "side": side.upper(),
            "strategy": strategy_name,
            "signal_action": decision["signal_action"],
            "requested_qty": decision["requested_qty"],
            "filled_qty": decision["filled_qty"],
            "unfilled_qty": decision["unfilled_qty"],
            "fill_ratio_pct": round(decision["fill_ratio"] * 100.0, 2),
            "market_mark_price": market_mark_price,
            "spot_price": spot_price,
            "basis_bps": decision["basis_bps"],
            "price_shock_pct": price_shock_pct,
            "vwap_price": decision["exec_price"],
            "slippage_bps": decision["slippage_bps"],
            "risk_score": decision["risk_score"],
            "why": decision["why"],
            "recommended_action": decision["action"],
            "source_mode": source_mode,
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
                decision["severity"],
                decision["anomaly_type"],
                "OPEN",
                decision["why"],
                json.dumps(evidence, indent=2),
            ),
        )
        incident_id = cur.lastrowid

    CONN.commit()
    return {
        "signal_id": signal_id,
        "order_id": order_id,
        "incident_id": incident_id,
        "decision": decision,
        "exchange_order_id": exchange_order_id,
        "exchange_error": exchange_err,
    }


def flash_result(res: dict[str, Any]) -> None:
    """Queue a message that survives the st.rerun() that follows every action button."""
    if res["exchange_error"]:
        st.session_state.flash = ("error", f"Exchange error: {res['exchange_error']}")
    elif res["incident_id"]:
        st.session_state.flash = (
            "warning",
            f"Incident #{res['incident_id']} logged: {res['decision']['anomaly_type']} — {res['decision']['why']}",
        )
    else:
        st.session_state.flash = (
            "success",
            f"Signal #{res['signal_id']} / Order #{res['order_id']} logged: {res['decision']['why']}",
        )


def generate_investigation_report(incident_row: sqlite3.Row, custom_note: str = "") -> int:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    evidence = json.loads(incident_row["evidence_json"])
    title = f"Incident #{incident_row['id']} — {incident_row['anomaly_type']} ({incident_row['symbol']})"
    slippage = evidence.get("slippage_bps")
    slippage_txt = f"{float(slippage):+.1f} bps" if slippage is not None else "N/A"

    md_lines = [
        f"# {title}",
        f"- **Generated At:** {now_str}",
        f"- **Severity:** {incident_row['severity']} (Risk Score: {evidence.get('risk_score', 'N/A')}/100)",
        f"- **Status:** {incident_row['incident_status']}",
        f"- **Symbol & Action:** {incident_row['symbol']} · `{evidence.get('signal_action', 'N/A')}`",
        "",
        "## Why This Triggered (Computed Evidence)",
        evidence.get("why", incident_row["summary"]),
        "",
        "## Telemetry Breakdown",
        f"- **Signal #{incident_row['signal_id']}:** {evidence.get('side')} {evidence.get('requested_qty')} {incident_row['symbol']} ({evidence.get('strategy')})",
        f"- **Order #{incident_row['order_id']}:** Filled `{evidence.get('filled_qty')}` / `{evidence.get('requested_qty')}` (Unfilled `{evidence.get('unfilled_qty')}`), Price `{evidence.get('vwap_price')}`, Slippage `{slippage_txt}` vs live mark `{evidence.get('market_mark_price')}`.",
        f"- **Recommended Action:** {evidence.get('recommended_action', 'Check live orderbook and risk settings.')}",
    ]
    if custom_note.strip():
        md_lines.extend(["", "## Analyst Notes", custom_note.strip()])

    markdown_body = "\n".join(md_lines)
    json_body = json.dumps(
        {
            "report_generated_at": now_str,
            "incident_id": incident_row["id"],
            "symbol": incident_row["symbol"],
            "severity": incident_row["severity"],
            "anomaly_type": incident_row["anomaly_type"],
            "incident_status": incident_row["incident_status"],
            "evidence": evidence,
            "analyst_notes": custom_note.strip(),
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
    "max_order_cap": 10.0,
    "flash": None,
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
    with st.expander("Delta India Server & Keys", expanded=True):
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

    st.session_state.min_fill_pct = st.slider(
        "Min Fill Rate Target (%)",
        min_value=10,
        max_value=100,
        value=int(st.session_state.min_fill_pct),
        step=5,
    )
    st.session_state.max_order_cap = st.number_input(
        "Max Order Size Cap",
        min_value=0.1,
        max_value=10000.0,
        value=float(st.session_state.max_order_cap),
        step=1.0,
    )
    st.session_state.shock_pct = st.slider(
        "Price Stress Shift (%)",
        min_value=-25.0,
        max_value=25.0,
        value=float(st.session_state.shock_pct),
        step=0.5,
    )

    arm_real_orders = st.checkbox("Arm Real Delta Order Placement", value=False)
    confirm_real_orders = st.checkbox("Confirm live key, symbol & risk cap", value=False)

    active_key = session_key or env_key
    active_secret = session_secret or env_secret
    has_live_creds = bool(active_key and active_secret)
    live_orders_armed = bool(arm_real_orders and confirm_real_orders and has_live_creds)
    active_mode = "INDIA LIVE" if (server_choice == "India Live Server" and has_live_creds) else "LIVE MARKET"

    st.markdown(
        f'Backend: <span class="status-ok">OK</span> &nbsp; Mode: <span class="mode-badge">{active_mode}</span>',
        unsafe_allow_html=True,
    )
    st.write("")
    st.caption(f"Signals: {len(signals_df)} | Orders: {len(orders_df)} | Incidents: {len(incidents_df)}")

    # Unique key: this label is also used on the Scenario Simulator page (duplicate widget IDs crash Streamlit).
    if st.button("Reset Database", key="reset_db_sidebar", **STRETCH):
        reset_database()
        st.rerun()

delta_client = DeltaRestClient(
    base_url=delta_base_url,
    api_key=active_key,
    api_secret=active_secret,
)
live_ticker = fetch_live_ticker(delta_client, watch_symbol, delta_base_url)
ref_mark_price = (
    live_ticker["mark_price"]
    if live_ticker["mark_price"] is not None
    else FALLBACK_PRICES.get(watch_symbol, 100.0)
)
ref_spot_price = live_ticker["spot_price"]
ref_product_id = live_ticker["product_id"]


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

    flash = st.session_state.get("flash")
    if flash:
        level, msg = flash
        getattr(st, level)(msg)
        st.session_state.flash = None


# ---------------------------------------------------------------------------
# 1. OVERVIEW DASHBOARD
# ---------------------------------------------------------------------------
if nav_page == "1. Overview Dashboard":
    if live_stream:
        time.sleep(stream_sec)
        st.rerun()
    render_header(
        "ALGO BLACK BOX AI · EXECUTION SURVEILLANCE",
        "Overview Dashboard",
        "Real-time Delta Exchange telemetry, input-driven anomaly counts, and Value for Delta impact.",
    )
    
    
    if has_live_creds and st.session_state.live_account_cache is None:
        st.session_state.live_account_cache = fetch_live_account(delta_client, ref_product_id)

    acc = st.session_state.live_account_cache or {}
    lv1, lv2, lv3, lv4 = st.columns([1.4, 1.4, 1.5, 1.1])
    lv1.metric(
        f"{watch_symbol} Mark Price",
        f"{live_ticker['mark_price']:,.2f}" if live_ticker["mark_price"] is not None else "Retrying",
        f"{st.session_state.shock_pct:+.1f}% shock",
    )
    lv2.metric(
        "Spot Price",
        f"{live_ticker['spot_price']:,.2f}" if live_ticker["spot_price"] is not None else "N/A",
        f"ID: {ref_product_id or 'N/A'}",
    )
    bal_str = str(acc.get("usd_balance")) if acc.get("usd_balance") is not None else ("Set Keys" if not has_live_creds else "Check")
    lv3.metric(
        "USD Bal / Open Orders",
        f"{bal_str} / {acc.get('open_orders_count', 0) if has_live_creds else 0}",
        "LIVE AUTH" if acc.get("connected") else "PUBLIC FEED",
    )
    with lv4:
        st.write("")
        if st.button("Refresh Live", **STRETCH):
            fetch_live_ticker.clear()
            st.session_state.live_account_cache = fetch_live_account(delta_client, ref_product_id) if has_live_creds else None
            st.rerun()

    if live_ticker.get("error"):
        st.warning(f"Ticker notice: {live_ticker['error']}")
    if acc.get("error"):
        st.warning(f"Account notice: {acc['error']}")

    st.write("")
    stream_col1, stream_col2, stream_col3 = st.columns([2, 1, 1])
    with stream_col1:
        st.markdown('<div class="kpi-title" style="margin-top:8px;">LIVE MARKET BOARD (DELTA TICKER)</div>', unsafe_allow_html=True)
    with stream_col2:
        live_stream = st.toggle("Live Stream", value=False, key="overview_live_stream")
    with stream_col3:
        stream_sec = st.selectbox("Interval (s)", [3, 5, 10], index=1, key="overview_stream_sec", label_visibility="collapsed")

    m_cols = st.columns(4)
    for col, sym in zip(m_cols, ["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"]):
        t = fetch_live_ticker(delta_client, sym)
        mark_val = t["mark_price"]
        spot_val = t["spot_price"]
        with col:
            if mark_val is not None:
                st.metric(
                    label=f"{sym} Mark",
                    value=f"{mark_val:,.2f}",
                    delta=f"Spot {spot_val:,.2f}" if spot_val is not None else ("Live" if not t["error"] else "Fallback"),
                    delta_color="off",
                )
            else:
                st.metric(
                    label=f"{sym} Mark",
                    value="Unavailable",
                    delta=t["error"][:28] if t["error"] else "No ticker",
                    delta_color="off",
                )

    total_signals = len(signals_df)
    total_orders = len(orders_df)
    success_execs = int((orders_df["status"] == "FILLED").sum()) if not orders_df.empty else 0
    partial_execs = int((orders_df["status"] == "PARTIALLY_FILLED").sum()) if not orders_df.empty else 0
    rejected_orders = int(orders_df["status"].isin(["REJECTED", "REJECTED_BY_EXCHANGE", "BLOCKED_BY_GUARDRAIL"]).sum()) if not orders_df.empty else 0
    total_incidents = len(incidents_df)
    open_incidents = int((incidents_df["incident_status"] == "OPEN").sum()) if not incidents_df.empty else 0
    critical_incidents = int((incidents_df["severity"] == "CRITICAL").sum()) if not incidents_df.empty else 0
    high_incidents = int((incidents_df["severity"] == "HIGH").sum()) if not incidents_df.empty else 0

    row1 = st.columns(4)
    for col, (lbl, val, sub, color) in zip(
        row1,
        [
            ("TOTAL TRADING SIGNALS", total_signals, "Evaluated & logged signals", "#38bdf8"),
            ("TOTAL ORDERS", total_orders, "Tracked order records", "#cbd5e1"),
            ("SUCCESSFUL EXECUTIONS", success_execs, "Reconciled fills", "#22c55e"),
            ("PARTIAL EXECUTIONS", partial_execs, "Below target fill rate", "#f59e0b"),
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
            ("REJECTED / GUARDED", rejected_orders, "Exchange or risk-cap blocks", "#ef4444"),
            ("TOTAL DETECTED INCIDENTS", total_incidents, f"{open_incidents} open / under review", "#cbd5e1"),
            ("CRITICAL INCIDENTS", critical_incidents, "Position / exchange alerts", "#ef4444"),
            ("HIGH-SEVERITY INCIDENTS", high_incidents, "Partial / risk-cap anomalies", "#f97316"),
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
            st.markdown('<div class="info-banner">No incidents detected yet. Submit a signal/order in Signal Monitor or run a live evaluation in Scenario Simulator.</div>', unsafe_allow_html=True)
        else:
            st.dataframe(incidents_df["anomaly_type"].value_counts().reset_index(), hide_index=True, **STRETCH)

    with d_right:
        st.markdown("**By Severity Level**")
        if incidents_df.empty:
            st.markdown('<div class="info-banner">No severity breakdown available yet.</div>', unsafe_allow_html=True)
        else:
            st.dataframe(incidents_df["severity"].value_counts().reset_index(), hide_index=True, **STRETCH)

    st.markdown('<div class="kpi-title" style="margin-top:14px;">VALUE FOR DELTA EXCHANGE</div>', unsafe_allow_html=True)
    v1, v2, v3 = st.columns(3)
    with v1:
        v_traders = st.number_input("Active API Traders", min_value=50, max_value=100000, value=600, step=50)
    with v2:
        v_orders = st.number_input("Orders / Trader / Day", min_value=1, max_value=500, value=15, step=1)
    with v3:
        v_fee_bps = st.number_input("Fee Assumption (bps)", min_value=0.1, max_value=25.0, value=3.0, step=0.5)

    daily_ord = int(v_traders) * int(v_orders)
    retained_ord = int(daily_ord * 0.08)
    est_vol_usd = retained_ord * ref_mark_price * 0.01
    est_fee_usd = est_vol_usd * (float(v_fee_bps) / 10000.0)
    m1, m2, m3 = st.columns(3)
    m1.metric("Daily Order Volume", f"{daily_ord:,} orders")
    m2.metric("Retained Orders (+8% Case)", f"+{retained_ord:,} / day")
    m3.metric("Est. Daily Fee Lift", f"${est_fee_usd:,.2f} / day")
    st.caption(
        "Why Delta benefits: Faster root-cause clarity on partial fills, risk-cap blocks, and order/position checks reduces API trader churn and support load without requiring heavy exchange infrastructure."
    )


# ---------------------------------------------------------------------------
# 2. SIGNAL MONITOR
# ---------------------------------------------------------------------------
elif nav_page == "2. Signal Monitor":
    render_header(
        "MODULE 1 · LIVE SIGNAL & EXECUTION ENGINE",
        "Signal Monitor",
        "Evaluate live Delta market inputs, execute or assess orders with real risk/fill logic, and log results.",
    )

    with st.expander("Evaluate & Dispatch Signal Against Live Market", expanded=True):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            sig_symbol = st.selectbox("Symbol", options=["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"], index=0)
        with c2:
            sig_side = st.selectbox("Side", options=["BUY", "SELL"], index=0)
        with c3:
            sig_qty = st.number_input("Requested Quantity", min_value=0.01, max_value=10000.0, value=5.00, step=1.00)
        with c4:
            sig_order_type = st.selectbox("Order Type", options=["MARKET", "LIMIT"], index=0)

        sym_ticker = fetch_live_ticker(delta_client, sig_symbol, delta_base_url)
        sym_mark_live = sym_ticker["mark_price"]
        sym_mark = sym_mark_live if sym_mark_live is not None else FALLBACK_PRICES.get(sig_symbol, 100.0)
        sym_spot = sym_ticker["spot_price"]
        sym_pid = sym_ticker["product_id"]
        if sym_mark_live is None:
            st.warning(
                f"Live ticker for {sig_symbol} unavailable ({sym_ticker.get('error') or 'no price returned'}); "
                f"using fallback reference price {sym_mark:,.2f}."
            )

        # Seed the limit price once per symbol. Using a changing `value=` would reset the widget on every
        # rerun as the live price ticks.
        limit_key = f"sig_limit_px_{sig_symbol}"
        if limit_key not in st.session_state:
            st.session_state[limit_key] = round(float(sym_mark), 4)

        c5, c6, c7 = st.columns([1.3, 1.4, 1.3])
        with c5:
            sig_limit_px = st.number_input(
                "Limit Price (for LIMIT orders)",
                min_value=0.0,
                max_value=1000000.0,
                step=0.01,
                format="%.4f",
                key=limit_key,
            )
        with c6:
            sig_strategy = st.text_input("Strategy Name", value="Delta_Live_Reconciler")
        with c7:
            obs_filled = st.number_input(
                "Observed / Expected Filled Qty",
                min_value=0.0,
                max_value=10000.0,
                value=float(sig_qty),
                step=0.5,
            )

        pos_mismatch_toggle = st.checkbox("Flag position divergence check on this run", value=False)

        preview = compute_decision_engine(
            symbol=sig_symbol,
            side=sig_side,
            requested_qty=sig_qty,
            filled_qty=obs_filled,
            order_type=sig_order_type,
            limit_price=sig_limit_px if sig_order_type == "LIMIT" else None,
            market_mark_price=float(sym_mark),
            spot_price=sym_spot,
            price_shock_pct=float(st.session_state.shock_pct),
            min_fill_ratio=st.session_state.min_fill_pct / 100.0,
            max_order_cap=float(st.session_state.max_order_cap),
            position_mismatch_flag=pos_mismatch_toggle,
        )
        st.info(
            f"Live Preview ({sig_symbol} mark {sym_mark:,.2f}) -> **{preview['signal_action']}** | "
            f"Risk Score: **{preview['risk_score']}/100** | {preview['why']}"
        )

        btn_label = "Execute on Delta Live API & Log" if live_orders_armed else "Run Live Market Evaluation & Log"
        if st.button(btn_label, type="primary"):
            res = execute_and_persist(
                client_obj=delta_client,
                live_armed=live_orders_armed,
                product_id=sym_pid,
                symbol=sig_symbol,
                side=sig_side,
                quantity=sig_qty,
                observed_filled_qty=obs_filled,
                order_type=sig_order_type,
                limit_price=sig_limit_px if sig_order_type == "LIMIT" else None,
                strategy_name=sig_strategy.strip() or "Delta_Live_Reconciler",
                market_mark_price=float(sym_mark),
                spot_price=sym_spot,
                price_shock_pct=float(st.session_state.shock_pct),
                min_fill_ratio=st.session_state.min_fill_pct / 100.0,
                max_order_cap=float(st.session_state.max_order_cap),
                position_mismatch_flag=pos_mismatch_toggle,
            )
            if res["incident_id"]:
                st.session_state.selected_incident_id = res["incident_id"]
            if live_orders_armed:
                st.session_state.live_account_cache = fetch_live_account(delta_client, sym_pid)
            flash_result(res)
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
        st.markdown('<div class="info-banner">No signals recorded matching current filters.</div>', unsafe_allow_html=True)
    else:
        st.dataframe(view_sigs, hide_index=True, **STRETCH)


# ---------------------------------------------------------------------------
# 3. ORDER TRACKER
# ---------------------------------------------------------------------------
elif nav_page == "3. Order Tracker":
    render_header(
        "MODULE 2 · EXECUTION & LIVE ORDER LEDGER",
        "Order Tracker",
        "Inspect recorded orders, requested vs. filled quantities, price slippage, and live Delta Exchange open orders.",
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
    view_ords = view_ords.copy()  # avoid SettingWithCopyWarning on the filtered frame

    if view_ords.empty:
        st.markdown('<div class="info-banner">No orders recorded matching the selected filters.</div>', unsafe_allow_html=True)
    else:
        view_ords["unfilled_qty"] = (view_ords["requested_qty"] - view_ords["filled_qty"]).clip(lower=0)
        st.dataframe(view_ords, hide_index=True, **STRETCH)

    st.divider()
    st.markdown("#### Live Delta Exchange Open Orders & Order Cancellation")
    if not has_live_creds:
        st.info("Set DELTA_API_KEY and DELTA_API_SECRET in .env or sidebar to fetch and cancel live exchange orders.")
    else:
        if st.button("Sync Live Open Orders from Delta"):
            st.session_state.live_account_cache = fetch_live_account(delta_client, ref_product_id)
            st.rerun()

        acc_now = st.session_state.live_account_cache or {}
        if acc_now.get("error"):
            st.error(f"Live exchange check error: {acc_now['error']}")
        elif acc_now.get("open_orders"):
            st.dataframe(pd.DataFrame(acc_now["open_orders"]), **STRETCH)
        else:
            st.caption("No open orders currently active on Delta Exchange.")

        cx1, cx2, cx3 = st.columns([1, 2, 1])
        with cx1:
            cancel_pid = st.number_input("Product ID", min_value=1, value=int(ref_product_id or 27), step=1)
        with cx2:
            cancel_oid = st.text_input("Open Order ID", value="").strip()
        with cx3:
            st.write("")
            st.write("")
            if st.button("Cancel Live Order", **STRETCH):
                if not live_orders_armed:
                    st.warning("Arm real order actions in the sidebar first.")
                elif not cancel_oid:
                    st.error("Enter an Order ID.")
                elif not cancel_oid.isdigit():
                    st.error("Order ID must be numeric.")
                else:
                    try:
                        c_res = delta_client.cancel_order(int(cancel_pid), int(cancel_oid))
                        st.session_state.live_account_cache = fetch_live_account(delta_client, int(cancel_pid))
                        st.success(f"Order cancelled: {c_res}")
                    except Exception as exc:
                        st.error(f"Cancel failed: {exc}")


# ---------------------------------------------------------------------------
# 4. SCENARIO SIMULATOR
# ---------------------------------------------------------------------------
elif nav_page == "4. Scenario Simulator":
    render_header(
        "LIVE MARKET STRESS & RECONCILIATION RUNNER",
        "Scenario Simulator",
        "Test custom or stress-shifted market/fill inputs against live Delta mark prices and real reconciliation rules.",
    )

    st.write("Adjust inputs below or run quick stress tests on live Delta market data:")

    s_col1, s_col2, s_col3, s_col4 = st.columns(4)
    with s_col1:
        test_sym = st.selectbox("Test Symbol", options=["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"], index=0)
    with s_col2:
        test_side = st.selectbox("Test Side", options=["BUY", "SELL"], index=0)
    with s_col3:
        test_req_q = st.number_input("Test Order Size", min_value=0.1, max_value=1000.0, value=10.0, step=1.0)
    with s_col4:
        test_fil_q = st.number_input("Test Filled Qty", min_value=0.0, max_value=1000.0, value=4.0, step=1.0)

    t_ticker = fetch_live_ticker(delta_client, test_sym, delta_base_url)
    t_mark = t_ticker["mark_price"] if t_ticker["mark_price"] is not None else FALLBACK_PRICES.get(test_sym, 100.0)
    if t_ticker["mark_price"] is None:
        st.warning(
            f"Live ticker for {test_sym} unavailable ({t_ticker.get('error') or 'no price returned'}); "
            f"using fallback reference price {t_mark:,.2f}."
        )

    live_eval = compute_decision_engine(
        symbol=test_sym,
        side=test_side,
        requested_qty=test_req_q,
        filled_qty=test_fil_q,
        order_type="LIMIT",
        limit_price=t_mark,
        market_mark_price=float(t_mark),
        spot_price=t_ticker["spot_price"],
        price_shock_pct=float(st.session_state.shock_pct),
        min_fill_ratio=st.session_state.min_fill_pct / 100.0,
        max_order_cap=float(st.session_state.max_order_cap),
    )

    st.markdown(
        f"""
        <div class="panel-box">
            <div class="kicker-label">LIVE INPUT EVALUATION · RISK SCORE {live_eval['risk_score']}/100</div>
            <div><b>Live Mark:</b> {t_mark:,.2f} | <b>Shocked Price:</b> {live_eval['shocked_mark']:,.2f} | <b>Slippage:</b> {live_eval['slippage_bps']:+.1f} bps</div>
            <div style="margin-top:8px; color:#cbd5e1;">{html.escape(live_eval['why'])}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    b1, b2, b3 = st.columns(3)
    with b1:
        if st.button("Evaluate Current Inputs & Log", type="primary", **STRETCH):
            res = execute_and_persist(
                client_obj=delta_client,
                live_armed=False,
                product_id=t_ticker["product_id"],
                symbol=test_sym,
                side=test_side,
                quantity=test_req_q,
                observed_filled_qty=test_fil_q,
                order_type="LIMIT",
                limit_price=t_mark,
                strategy_name="Interactive_Input_Test",
                market_mark_price=float(t_mark),
                spot_price=t_ticker["spot_price"],
                price_shock_pct=float(st.session_state.shock_pct),
                min_fill_ratio=st.session_state.min_fill_pct / 100.0,
                max_order_cap=float(st.session_state.max_order_cap),
            )
            if res["incident_id"]:
                st.session_state.selected_incident_id = res["incident_id"]
            flash_result(res)
            st.rerun()

    with b2:
        if st.button("Run -5% Shock Partial Fill Check", **STRETCH):
            res = execute_and_persist(
                client_obj=delta_client,
                live_armed=False,
                product_id=t_ticker["product_id"],
                symbol=test_sym,
                side=test_side,
                quantity=test_req_q,
                observed_filled_qty=round(test_req_q * 0.3, 4),
                order_type="LIMIT",
                limit_price=t_mark,
                strategy_name="Shock_30pct_Fill_Test",
                market_mark_price=float(t_mark),
                spot_price=t_ticker["spot_price"],
                price_shock_pct=-5.0,
                min_fill_ratio=st.session_state.min_fill_pct / 100.0,
                max_order_cap=float(st.session_state.max_order_cap),
            )
            if res["incident_id"]:
                st.session_state.selected_incident_id = res["incident_id"]
            flash_result(res)
            st.rerun()

    with b3:
        # Unique key: the sidebar already has a button with this label.
        if st.button("Reset Database", key="reset_db_scenario", **STRETCH):
            reset_database()
            st.rerun()


# ---------------------------------------------------------------------------
# 5. INCIDENT CENTER
# ---------------------------------------------------------------------------
elif nav_page == "5. Incident Center":
    render_header(
        "MODULE 4 · ANOMALY & RISK TRIAGE",
        "Incident Center",
        "Filter detected execution, fill, risk-cap, or position anomalies by severity, type, and workflow status.",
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
            hide_index=True,
            **STRETCH,
        )
        chosen_id = st.selectbox("Select Incident ID to Investigate", options=view_inc["id"].tolist())
        if st.button("Open in AI Investigation", type="primary"):
            st.session_state.selected_incident_id = int(chosen_id)
            st.info(f"Selected Incident #{chosen_id}. Switch to '6. AI Investigation' on the left.")


# ---------------------------------------------------------------------------
# 6. AI INVESTIGATION
# ---------------------------------------------------------------------------
elif nav_page == "6. AI Investigation":
    render_header(
        "MODULE 6 · EXPLAINABLE ROOT-CAUSE INVESTIGATION",
        "AI Investigation",
        "Dynamic root-cause evaluation grounded in live market data, fill ratios, risk caps, and stored evidence.",
    )

    if incidents_df.empty:
        st.markdown(
            '<div class="info-banner">No incidents available to investigate yet. Trigger an anomaly via Signal Monitor or Scenario Simulator.</div>',
            unsafe_allow_html=True,
        )
    else:
        inc_ids = incidents_df["id"].tolist()
        default_idx = inc_ids.index(st.session_state.selected_incident_id) if st.session_state.selected_incident_id in inc_ids else 0
        sel_inc_id = st.selectbox("Incident to Inspect", options=inc_ids, index=default_idx)
        st.session_state.selected_incident_id = int(sel_inc_id)

        inc_row = CONN.execute("SELECT * FROM incidents WHERE id = ?", (int(sel_inc_id),)).fetchone()
        ev = json.loads(inc_row["evidence_json"])

        # Use the incident's OWN symbol for the live mark (not the sidebar watch symbol).
        inc_ticker = fetch_live_ticker(delta_client, inc_row["symbol"], delta_base_url)
        if inc_ticker["mark_price"] is not None:
            inc_mark = float(inc_ticker["mark_price"])
        else:
            inc_mark = float(ev.get("market_mark_price") or FALLBACK_PRICES.get(inc_row["symbol"], 100.0))
        inc_spot = inc_ticker["spot_price"]

        recomputed = compute_decision_engine(
            symbol=inc_row["symbol"],
            side=str(ev.get("side", "BUY")),
            requested_qty=float(ev.get("requested_qty", 1.0)),
            filled_qty=float(ev.get("filled_qty", 0.0)),
            order_type="LIMIT",
            limit_price=float(ev.get("vwap_price", inc_mark)),
            market_mark_price=inc_mark,
            spot_price=inc_spot,
            price_shock_pct=float(st.session_state.shock_pct),
            min_fill_ratio=st.session_state.min_fill_pct / 100.0,
            max_order_cap=float(st.session_state.max_order_cap),
            exchange_error=ev.get("exchange_error"),
            position_mismatch_flag=(inc_row["anomaly_type"] == "POSITION_MISMATCH"),
        )

        st.markdown(
            f"""
            <div class="panel-box">
                <div class="kicker-label">{html.escape(str(inc_row['severity']))} · {html.escape(str(inc_row['anomaly_type']))} · {html.escape(str(inc_row['incident_status']))} · LIVE RISK {recomputed['risk_score']}/100</div>
                <h4 style="margin:4px 0 10px 0;">{html.escape(recomputed['why'])}</h4>
                <div class="mono" style="font-size:0.84rem; color:#cbd5e1; line-height:1.65;">
                    • Signal #{inc_row['signal_id']} | Order #{inc_row['order_id']} | Action Posture: {recomputed['signal_action']}<br>
                    • Requested: {ev.get('requested_qty')} | Filled: {ev.get('filled_qty')} | Unfilled: {ev.get('unfilled_qty')} | Slippage vs Live Mark: {recomputed['slippage_bps']:+.1f} bps<br>
                    • Recommended Action: {html.escape(recomputed['action'])}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.json(ev)
        analyst_note = st.text_area("Investigation Notes", placeholder="Record root-cause notes or follow-up checks...")
        status_options = ["OPEN", "UNDER_REVIEW", "RESOLVED"]
        current_status = inc_row["incident_status"]
        new_status = st.selectbox(
            "Update Incident Status",
            options=status_options,
            index=status_options.index(current_status) if current_status in status_options else 0,
        )

        c_save, c_rep = st.columns(2)
        with c_save:
            if st.button("Save Status", **STRETCH):
                CONN.execute("UPDATE incidents SET incident_status = ? WHERE id = ?", (new_status, int(sel_inc_id)))
                CONN.commit()
                st.rerun()
        with c_rep:
            if st.button("Generate Investigation Report", type="primary", **STRETCH):
                refreshed_row = CONN.execute("SELECT * FROM incidents WHERE id = ?", (int(sel_inc_id),)).fetchone()
                rep_id = generate_investigation_report(refreshed_row, analyst_note)
                st.success(f"Report #{rep_id} created. Open '7. Reports' to download it.")


# ---------------------------------------------------------------------------
# 7. REPORTS
# ---------------------------------------------------------------------------
elif nav_page == "7. Reports":
    render_header(
        "AUDIT ARCHIVE · EXPORTABLE EVIDENCE REPORTS",
        "Reports",
        "Browse generated incident investigation reports and download verifiable Markdown or JSON audit artifacts.",
    )

    if reports_df.empty:
        st.markdown(
            '<div class="info-banner">No investigation reports generated yet. Investigate an incident and click Generate Investigation Report.</div>',
            unsafe_allow_html=True,
        )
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
                        **STRETCH,
                    )
                with dl2:
                    st.download_button(
                        label="Download JSON (.json)",
                        data=r_row["json_content"],
                        file_name=f"incident_report_{r_row['id']}.json",
                        mime="application/json",
                        key=f"js_{r_row['id']}",
                        **STRETCH,
                    )