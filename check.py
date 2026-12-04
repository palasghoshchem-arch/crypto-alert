import os
import requests

COINS = ["BTC", "ETH", "BNB", "SOL", "XRP", "ADA", "DOGE", "AVAX", "LINK", "DOT",
         "LTC", "TRX", "ATOM", "NEAR", "UNI", "APT", "ARB", "OP", "SUI", "INJ"]
N = 20                       # koto candle er range
INTERVAL = "15m"
WINDOW_MS = 20 * 60 * 1000   # shudhu shomprotik closed candle er signal

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]
BASE = "https://data-api.binance.vision/api/v3"


def send(text):
    r = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT, "text": text},
        timeout=20,
    )
    print("telegram:", r.status_code)


def check(coin, now_ms):
    r = requests.get(
        BASE + "/klines",
        params={"symbol": coin + "USDT", "interval": INTERVAL, "limit": 40},
        timeout=20,
    )
    r.raise_for_status()
    k = r.json()[:-1]  # cholte thaka (open) candle bad
    last, prev = k[-1], k[-2]

    def range_high(i):
        return max(float(c[2]) for c in k[i - N:i])

    hi_last = range_high(len(k) - 1)
    hi_prev = range_high(len(k) - 2)
    close_last = float(last[4])
    close_prev = float(prev[4])
    age = now_ms - int(last[6])

    fresh = close_last > hi_last and close_prev <= hi_prev
    if fresh and age < WINDOW_MS:
        avg_vol = sum(float(c[5]) for c in k[-N - 1:-1]) / N
        vol_ratio = float(last[5]) / avg_vol if avg_vol else 0
        return (
            f"🚀 {coin}/USDT {INTERVAL} breakout\n"
            f"Close: {close_last}\n"
            f"{N}-candle high: {hi_last}\n"
            f"Volume: {vol_ratio:.1f}x average\n\n"
            f"Claude e likho: has {coin} broken out? / where is my stop"
        )
    return None


def main():
    if os.environ.get("EVENT") == "workflow_dispatch":
        send("✅ Crypto alert bot chalu ache. Breakout hole ekhane message ashbe.")
    now_ms = int(requests.get(BASE + "/time", timeout=20).json()["serverTime"])
    for coin in COINS:
        try:
            msg = check(coin, now_ms)
            if msg:
                send(msg)
            print(coin, "signal" if msg else "no signal")
        except Exception as e:
            print(coin, "error:", e)


main()
