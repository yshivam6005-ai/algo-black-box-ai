import json
import os
from dotenv import load_dotenv
from delta_rest_client import DeltaRestClient

load_dotenv(override=True)

BASE_URL = os.getenv("DELTA_BASE_URL", "https://api.india.delta.exchange").strip()
API_KEY = os.getenv("DELTA_API_KEY", "").strip()
API_SECRET = os.getenv("DELTA_API_SECRET", "").strip()
SYMBOL = os.getenv("DELTA_SYMBOL", "BTCUSD").strip().upper()


def main() -> None:
    print(f"Base URL   : {BASE_URL}")
    print(f"Symbol     : {SYMBOL}")
    print(f"API Key    : {'SET (len=' + str(len(API_KEY)) + ')' if API_KEY else 'MISSING'}")
    print(f"API Secret : {'SET (len=' + str(len(API_SECRET)) + ')' if API_SECRET else 'MISSING'}")
    print("-" * 60)

    client = DeltaRestClient(
        base_url=BASE_URL,
        api_key=API_KEY,
        api_secret=API_SECRET,
    )

    # 1. Public ticker check
    print("[1] Fetching public ticker...")
    try:
        ticker = client.get_ticker(SYMBOL)
        mark = ticker.get("mark_price") if isinstance(ticker, dict) else None
        spot = ticker.get("spot_price") if isinstance(ticker, dict) else None
        print(f"    OK -> mark_price={mark}, spot_price={spot}")
    except Exception as exc:
        print(f"    ERR -> {exc}")

    # 2. Authenticated wallet balance check (asset_id=14 for USD, 204 for INR)
    if not API_KEY or not API_SECRET:
        print("\n[2] Skipping authenticated checks because DELTA_API_KEY / DELTA_API_SECRET are not set.")
        return

    print("\n[2] Checking wallet balances...")
    for asset_id, label in ((14, "USD"), (204, "INR")):
        try:
            bal = client.get_balances(asset_id)
            print(f"    {label} (asset_id={asset_id}) -> {json.dumps(bal)}")
        except Exception as exc:
            print(f"    {label} (asset_id={asset_id}) ERR -> {exc}")

    # 3. Authenticated open orders check
    print("\n[3] Checking live/open orders...")
    for method_name in ("get_live_orders", "get_orders"):
        fn = getattr(client, method_name, None)
        if callable(fn):
            try:
                orders = fn()
                print(f"    {method_name}() OK -> {json.dumps(orders)[:500]}")
                break
            except Exception as exc:
                print(f"    {method_name}() ERR -> {exc}")
        else:
            print(f"    Method '{method_name}' not found on DeltaRestClient")


if __name__ == "__main__":
    main()