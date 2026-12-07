import os
import time
import requests

COINS = ["BTC", "ETH", "BNB", "SOL", "XRP", "ADA", "DOGE", "AVAX", "LINK", "DOT",
         "LTC", "TRX", "ATOM", "NEAR", "UNI", "APT", "ARB", "OP", "SUI", "INJ"]
N = 20                # range koto candle er
INTERVAL = "15m"
CANDLE_MS = 15 * 60 * 1000
WINDOW_MS = 20 * 60 * 1000
CHASED_PCT = 0.5      # breakout level theke 0.5% er beshi upore hole skip
REWARD_R = 2          # target = 2R
WIDE_STOP_PCT = 4     # stop 4% er beshi door hole warning
MIN_VOL = 1.5         # volume average er koto gun na hole signal pathabe na (0 dile filter bondho)
TREND_FILTER = True   # False korle trend check bondho
EXIT_WARNING = False  # True korle breakdown warning-o ashbe

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]

# India account hole eta, global Delta hole: https://api.delta.exchange/v2
BASE = "https://api.india.delta.exchange/v2"


def send(text):
    r = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT, "text": text},
        timeout=20,
    )
    print("telegram:", r.status_code)


def fmt(x):
    return f"{x:.6g}"


def ema(vals, p):
    k = 2 / (p + 1)
    e = vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def get_candles(coin, now_ms):
    end = int(time.time())
    start = end - 150 * 15 * 60
    r = requests.get(
        BASE + "/history/candles",
        params={"symbol": coin + "USD", "resolution": INTERVAL,
                "start": start, "end": end},
        timeout=20,
    )
    r.raise_for_status()
    res = sorted(r.json()["result"], key=lambda c: c["time"])
    out = []
    for c in res:
        t = c["time"] * 1000
        close_t = t + CANDLE_MS - 1
        if close_t < now_ms:  # sudhu closed candle
            out.append([t, c["open"], c["high"], c["low"], c["close"],
                        c["volume"], close_t])
    return out


def check(coin, now_ms):
    k = get_candles(coin, now_ms)
    if len(k) < N + 2:
        return None
    last, prev = k[-1], k[-2]

    def rng(i):
        w = k[i - N:i]
        return max(float(c[2]) for c in w), min(float(c[3]) for c in w)

    hi_last, lo_last = rng(len(k) - 1)
    hi_prev, lo_prev = rng(len(k) - 2)
    close_last = float(last[4])
    close_prev = float(prev[4])
    age = now_ms - int(last[6])
    if age >= WINDOW_MS:
        return None

    closes = [float(c[4]) for c in k]
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    uptrend = close_last > ema50 and ema20 > ema50

    # BUY: fresh breakout
    if close_last > hi_last and close_prev <= hi_prev:
        if TREND_FILTER and not uptrend:
            print(coin, "breakout but downtrend, skip")
            return None
        over = (close_last - hi_last) / hi_last * 100
        if over > CHASED_PCT:
            print(coin, "chased, skip", round(over, 2))
            return None
        avg_vol = sum(float(c[5]) for c in k[-N - 1:-1]) / N
        vol = float(last[5]) / avg_vol if avg_vol else 0
        if vol < MIN_VOL:
            print(coin, "volume kom, skip", round(vol, 2))
            return None
        entry = close_last
        stop = (hi_last + lo_last) / 2
        risk = entry - stop
        if risk <= 0:
            return None
        target = entry + REWARD_R * risk
        stop_pct = risk / entry * 100
        warn = ""
        if stop_pct > WIDE_STOP_PCT:
            warn = f"\n⚠️ Stop onek door ({stop_pct:.1f}%), choto size nao"
        return (
            f"🟢 BUY signal: {coin}USD ({INTERVAL} breakout)\n"
            f"Entry: {fmt(entry)}\n"
            f"Stop-loss: {fmt(stop)} (-{stop_pct:.2f}%)\n"
            f"Target: {fmt(target)} (+{stop_pct * REWARD_R:.2f}%)\n"
            f"Volume: {vol:.1f}x average\n"
            f"Trend: Uptrend ✅ (price > EMA50)"
            f"{warn}"
        )

    # EXIT warning (optional)
    if EXIT_WARNING and close_last < lo_last and close_prev >= lo_prev:
        return (
            f"🔴 EXIT warning: {coin}USD ({INTERVAL})\n"
            f"Price {N}-candle low ({fmt(lo_last)}) er niche close korlo.\n"
            f"Tumi {coin} kine thakle sell/stop check koro."
        )
    return None


def main():
    if os.environ.get("EVENT") == "workflow_dispatch":
        send("✅ Crypto alert bot chalu ache (Delta data, trend filter ON). Breakout hole ekhane message ashbe.")
    now_ms = int(time.time() * 1000)
    for coin in COINS:
        try:
            msg = check(coin, now_ms)
            if msg:
                send(msg)
            print(coin, "signal" if msg else "no signal")
        except Exception as e:
            print(coin, "error:", e)


main()
