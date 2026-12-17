import time
from datetime import datetime, timezone
import pandas as pd
import requests
import streamlit as st

BASE_URL = "https://api.india.delta.exchange"
DEFAULT_SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"]


@st.cache_data(ttl=2, show_spinner=False)
def fetch_ticker(symbol: str) -> dict:
    url = f"{BASE_URL}/v2/tickers/{symbol.strip().upper()}"
    resp = requests.get(url, timeout=8)
    resp.raise_for_status()
    payload = resp.json()
    result = payload.get("result")
    if not isinstance(result, dict):
        raise ValueError(f"Unexpected response structure for {symbol}: {payload}")
    return result


@st.cache_data(ttl=10, show_spinner=False)
def fetch_candles(symbol: str, resolution: str = "5m", lookback_minutes: int = 180) -> pd.DataFrame:
    end_ts = int(time.time())
    start_ts = end_ts - (lookback_minutes * 60)
    url = f"{BASE_URL}/v2/history/candles"
    params = {
        "symbol": symbol.strip().upper(),
        "resolution": resolution,
        "start": start_ts,
        "end": end_ts,
    }
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    rows = resp.json().get("result", [])
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    if "time" in df.columns:
        df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
        df = df.sort_values("timestamp")
    for col in ["open", "high", "low", "close", "volume"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["close"])


def safe_float(val, default=0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def extract_best_bid_ask(ticker: dict) -> tuple[float, float]:
    quotes = ticker.get("quotes") or {}
    bid = safe_float(quotes.get("best_bid") or ticker.get("best_bid"))
    ask = safe_float(quotes.get("best_ask") or ticker.get("best_ask"))
    return bid, ask


def compute_signals(
    ticker: dict,
    candles: pd.DataFrame,
    z_threshold: float,
    spread_bps_threshold: float,
) -> dict:
    mark_price = safe_float(ticker.get("mark_price") or ticker.get("close"))
    spot_price = safe_float(ticker.get("spot_price"))
    volume_24h = safe_float(ticker.get("volume"))
    oi = safe_float(ticker.get("oi"))
    bid, ask = extract_best_bid_ask(ticker)

    mid_price = (bid + ask) / 2.0 if (bid > 0 and ask > 0) else mark_price
    spread_abs = max(ask - bid, 0.0) if (bid > 0 and ask > 0) else 0.0
    spread_bps = (spread_abs / mid_price * 10_000) if mid_price > 0 else 0.0
    basis_bps = ((mark_price - spot_price) / spot_price * 10_000) if spot_price > 0 else 0.0

    z_score = 0.0
    pct_change = 0.0
    if not candles.empty and len(candles) >= 5:
        closes = candles["close"]
        mean_c = closes.mean()
        std_c = closes.std()
        if std_c and std_c > 0:
            z_score = float((mark_price - mean_c) / std_c)
        first_c = float(closes.iloc[0])
        if first_c > 0:
            pct_change = float((mark_price - first_c) / first_c * 100.0)

    alerts = []
    if abs(z_score) >= z_threshold:
        direction = "SPIKE" if z_score > 0 else "DROP"
        alerts.append(f"Price Z-Score {direction} ({z_score:+.2f}σ ≥ {z_threshold:.1f}σ)")
    if spread_bps >= spread_bps_threshold:
        alerts.append(f"Wide Bid-Ask Spread ({spread_bps:.2f} bps ≥ {spread_bps_threshold:.1f} bps)")
    if abs(basis_bps) >= 25.0:
        alerts.append(f"Mark-Spot Basis Divergence ({basis_bps:+.2f} bps)")

    status = "ANOMALY DETECTED" if alerts else "NORMAL"
    return {
        "mark_price": mark_price,
        "spot_price": spot_price,
        "bid": bid,
        "ask": ask,
        "spread_bps": spread_bps,
        "basis_bps": basis_bps,
        "volume_24h": volume_24h,
        "oi": oi,
        "z_score": z_score,
        "pct_change": pct_change,
        "status": status,
        "alerts": alerts,
    }


st.set_page_config(page_title="ALGO BLACK BOX AI", layout="wide")
st.title("ALGO BLACK BOX AI — Live Market Surveillance & Signal Monitor")
st.caption("Powered by public Delta Exchange India market endpoints (no API key or IP whitelist required)")

# Sidebar controls
st.sidebar.header("Surveillance Controls")
symbols_input = st.sidebar.text_input("Symbols (comma-separated)", value=", ".join(DEFAULT_SYMBOLS))
symbols = [s.strip().upper() for s in symbols_input.split(",") if s.strip()] or DEFAULT_SYMBOLS

active_symbol = st.sidebar.selectbox("Signal Monitor Focus Symbol", options=symbols, index=0)
resolution = st.sidebar.selectbox("Candle Resolution", options=["1m", "5m", "15m", "1h"], index=1)
z_threshold = st.sidebar.slider("Anomaly Z-Score Threshold", min_value=1.0, max_value=4.0, value=2.0, step=0.1)
spread_threshold = st.sidebar.slider("Spread Alert Threshold (bps)", min_value=1.0, max_value=50.0, value=10.0, step=0.5)

auto_refresh = st.sidebar.toggle("Auto-Refresh Live Feed", value=False)
refresh_sec = st.sidebar.select_slider("Refresh Interval (seconds)", options=[3, 5, 10], value=5)

if st.sidebar.button("Refresh Now"):
    st.cache_data.clear()

# Multi-symbol overview
st.subheader("1. Live Multi-Symbol Market Watch")
overview_rows = []
errors = []

for sym in symbols:
    try:
        t_data = fetch_ticker(sym)
        c_data = fetch_candles(sym, resolution=resolution, lookback_minutes=180)
        sig = compute_signals(t_data, c_data, z_threshold, spread_threshold)
        overview_rows.append(
            {
                "Symbol": sym,
                "Mark Price": round(sig["mark_price"], 4),
                "Spot Price": round(sig["spot_price"], 4) if sig["spot_price"] else None,
                "Spread (bps)": round(sig["spread_bps"], 2),
                "Basis (bps)": round(sig["basis_bps"], 2),
                "Z-Score": round(sig["z_score"], 2),
                "24h Volume": round(sig["volume_24h"], 2),
                "Status": sig["status"],
            }
        )
    except Exception as exc:
        errors.append(f"{sym}: {exc}")

if errors:
    st.warning("Some symbols had fetch issues: " + " | ".join(errors))

if overview_rows:
    st.dataframe(pd.DataFrame(overview_rows), use_container_width=True, hide_index=True)

st.divider()

# Module 2: Signal Monitor
st.subheader(f"2. Signal Monitor — {active_symbol}")
try:
    focus_ticker = fetch_ticker(active_symbol)
    focus_candles = fetch_candles(active_symbol, resolution=resolution, lookback_minutes=240)
    focus_sig = compute_signals(focus_ticker, focus_candles, z_threshold, spread_threshold)

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Mark Price", f"{focus_sig['mark_price']:,.4f}")
    m2.metric("Spread", f"{focus_sig['spread_bps']:.2f} bps")
    m3.metric("Basis (Mark vs Spot)", f"{focus_sig['basis_bps']:+.2f} bps")
    m4.metric("Lookback Z-Score", f"{focus_sig['z_score']:+.2f}σ")
    m5.metric("Signal State", focus_sig["status"])

    if focus_sig["alerts"]:
        st.error("Active Signal Triggers: " + " • ".join(focus_sig["alerts"]))
    else:
        st.success("All surveillance thresholds within normal bounds.")

    if not focus_candles.empty:
        st.line_chart(focus_candles.set_index("timestamp")["close"], height=260)
    else:
        st.info("No historical candle points returned for the selected window.")

    with st.expander("Inspect Raw Live Ticker Payload"):
        st.json(focus_ticker)

except Exception as exc:
    st.error(f"Could not load Signal Monitor for {active_symbol}: {exc}")

st.caption(f"Last updated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")

if auto_refresh:
    time.sleep(refresh_sec)
    st.rerun()