import os
import time
from datetime import datetime, timezone
import requests
from supabase import create_client

SUPABASE_URL = os.environ["SUPABASE_URL"].strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"].strip()
INTERVAL_SECONDS = int(os.environ.get("CHECK_INTERVAL", "900"))
RUN_ONCE = os.environ.get("RUN_ONCE", "false").lower() == "true"

supabase = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_btc_price() -> float:
    url = "https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT"
    r = requests.get(url, timeout=15)
    r.raise_for_status()
    return float(r.json()["price"])


def get_bot_state():
    res = supabase.table("bot_state").select("*").limit(1).execute()
    return res.data[0] if res.data else None


def get_open_trade():
    res = (
        supabase.table("demo_trades")
        .select("*")
        .eq("status", "OPEN")
        .order("id", desc=True)
        .limit(1)
        .execute()
    )
    return res.data[0] if res.data else None


def run_once():
    state = get_bot_state()
    if not state or not state.get("is_active"):
        print("Bot paused or state missing.")
        return

    price = get_btc_price()
    balance = float(state.get("demo_balance") or 100.0)
    risk_pct = float(state.get("risk_percent") or 1.0) / 100.0
    total_pnl = float(state.get("total_pnl") or 0.0)
    open_trade = get_open_trade()

    if not open_trade:
        risk_amount = balance * risk_pct
        stop_loss_pct = 0.02
        stop_loss = price * (1 - stop_loss_pct)
        position_value = min(balance * 0.25, risk_amount / stop_loss_pct)
        qty = round(position_value / price, 8)

        if qty > 0:
            supabase.table("demo_trades").insert({
                "symbol": "BTC/USDT",
                "side": "BUY",
                "entry_price": price,
                "quantity": qty,
                "stop_loss": stop_loss,
                "status": "OPEN",
                "ai_reason": "Demo trend entry (no open position)",
            }).execute()
            print(f"Opened BUY @ {price}")
        return

    entry = float(open_trade["entry_price"])
    qty = float(open_trade["quantity"])
    sl = float(open_trade["stop_loss"])
    tp = entry * 1.03

    if price <= sl or price >= tp:
        pnl = (price - entry) * qty
        new_balance = round(balance + pnl, 4)
        new_total_pnl = round(total_pnl + pnl, 4)
        now_iso = utc_now_iso()

        supabase.table("demo_trades").update({
            "exit_price": price,
            "pnl": round(pnl, 4),
            "status": "CLOSED",
            "closed_at": now_iso,
        }).eq("id", open_trade["id"]).execute()

        supabase.table("bot_state").update({
            "demo_balance": new_balance,
            "total_pnl": new_total_pnl,
            "updated_at": now_iso,
        }).eq("id", state["id"]).execute()
        print(f"Closed trade @ {price}, PnL: {pnl:.4f}")
    else:
        print(f"Holding open trade @ {entry}, current: {price}")


if __name__ == "__main__":
    if RUN_ONCE:
        run_once()
    else:
        while True:
            try:
                run_once()
            except Exception as e:
                print("Error:", e)
            time.sleep(INTERVAL_SECONDS)
