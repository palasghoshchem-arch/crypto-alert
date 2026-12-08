import os
import io
import time
from datetime import datetime, timezone, timedelta

import requests
import pandas as pd
import yfinance as yf

# ---------------- Settings ----------------
N = 20                 # range koto candle er
INTERVAL = "15m"
CANDLE_MS = 15 * 60 * 1000
WINDOW_MS = 14 * 60 * 1000   # candle close hoyar 14 min er moddhe hole fresh (duplicate alert thamate)
CHASED_PCT = 0.5       # breakout level theke 0.5% er beshi upore hole skip
REWARD_R = 2           # target = 2R
WIDE_STOP_PCT = 4      # stop 4% er beshi door hole warning
MIN_VOL = 1.5          # volume average er koto gun na hole signal pathabe na (0 dile filter bondho)
TREND_FILTER = True    # False korle trend check bondho
EXIT_WARNING = False   # True korle breakdown warning-o ashbe
MIN_CANDLES = 60       # kom data thakle stock skip
MIN_PRICE = 20         # Rs 20 er niche stock skip
MIN_AVG_TURNOVER = 500000   # protyek 15m candle e gor Rs 5 lakh er kom trade hole skip (illiquid stock bad)
MAX_ALERTS = 15        # ekbar e maximum koto alert pathabe (volume beshi gulo age)
BATCH_SIZE = 100       # ekbar e koto stock download hobe
BSE_EXTRA_FILE = "bse_extra.txt"   # optional: BSE-only stock, Yahoo ticker e (jemon 543320.BO), ek line e ekta

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]

IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "text/csv,*/*",
}
NSE_ALL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
NSE_500 = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"
FALLBACK = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "BHARTIARTL",
            "ITC", "LT", "AXISBANK", "KOTAKBANK", "HINDUNILVR", "BAJFINANCE", "MARUTI",
            "SUNPHARMA", "TATASTEEL", "NTPC", "ONGC", "POWERGRID", "M&M", "ADANIENT",
            "ADANIPORTS", "WIPRO", "HCLTECH", "ASIANPAINT", "TITAN", "ULTRACEMCO",
            "COALINDIA", "JSWSTEEL"]


def send(text):
    r = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT, "text": text},
        timeout=20,
    )
    print("telegram:", r.status_code)


def fmt(x):
    return f"{x:.2f}"


def ema(vals, p):
    k = 2 / (p + 1)
    e = vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def market_open_now():
    n = datetime.now(IST)
    if n.weekday() >= 5:
        return False
    mins = n.hour * 60 + n.minute
    return 9 * 60 + 15 <= mins <= 15 * 60 + 45


def load_symbols():
    try:
        r = requests.get(NSE_ALL, headers=HEADERS, timeout=30)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = [c.strip() for c in df.columns]
        df = df[df["SERIES"].astype(str).str.strip() == "EQ"]
        syms = [str(s).strip() for s in df["SYMBOL"]]
        if len(syms) > 500:
            return syms, "NSE all EQ stocks"
    except Exception as e:
        print("NSE full list error:", e)
    try:
        r = requests.get(NSE_500, headers=HEADERS, timeout=30)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        syms = [str(s).strip() for s in df["Symbol"]]
        if len(syms) > 100:
            return syms, "Nifty 500 (full list download hoyni)"
    except Exception as e:
        print("Nifty500 list error:", e)
    return FALLBACK, "chhoto fallback list (NSE list download hoyni)"


def load_extra():
    if not os.path.exists(BSE_EXTRA_FILE):
        return []
    with open(BSE_EXTRA_FILE) as f:
        return [x.strip() for x in f if x.strip() and not x.startswith("#")]


def fetch_batch(tickers):
    out = {}
    try:
        data = yf.download(tickers, period="10d", interval=INTERVAL, group_by="ticker",
                           auto_adjust=False, threads=True, progress=False)
    except Exception as e:
        print("download error:", e)
        return out
    if data is None or data.empty:
        return out
    for t in tickers:
        try:
            df = data[t] if isinstance(data.columns, pd.MultiIndex) else data
            df = df.dropna(subset=["Close"])
            if len(df):
                out[t] = df
        except KeyError:
            pass
    return out


def to_candles(df, now_ms):
    vols = df["Volume"].fillna(0)
    out = []
    for ts, o, h, l, c, v in zip(df.index, df["Open"], df["High"], df["Low"], df["Close"], vols):
        t = int(ts.timestamp() * 1000)
        close_t = t + CANDLE_MS - 1
        if close_t < now_ms:   # sudhu closed candle
            out.append([t, o, h, l, c, v, close_t])
    return out


def check(name, k, now_ms, stats):
    if len(k) < MIN_CANDLES:
        stats["kom data"] += 1
        return None
    last, prev = k[-1], k[-2]

    age = now_ms - int(last[6])
    if age >= WINDOW_MS:
        stats["purono candle"] += 1
        return None

    def rng(i):
        w = k[i - N:i]
        return max(float(c[2]) for c in w), min(float(c[3]) for c in w)

    hi_last, lo_last = rng(len(k) - 1)
    hi_prev, lo_prev = rng(len(k) - 2)
    close_last = float(last[4])
    close_prev = float(prev[4])

    if close_last < MIN_PRICE:
        stats["dam kom"] += 1
        return None

    closes = [float(c[4]) for c in k]
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    uptrend = close_last > ema50 and ema20 > ema50

    # BUY: fresh breakout
    if close_last > hi_last and close_prev <= hi_prev:
        if TREND_FILTER and not uptrend:
            stats["downtrend"] += 1
            return None
        over = (close_last - hi_last) / hi_last * 100
        if over > CHASED_PCT:
            stats["chased"] += 1
            return None
        window = k[-N - 1:-1]
        avg_vol = sum(float(c[5]) for c in window) / N
        avg_turn = sum(float(c[4]) * float(c[5]) for c in window) / N
        if avg_turn < MIN_AVG_TURNOVER:
            stats["illiquid"] += 1
            return None
        vol = float(last[5]) / avg_vol if avg_vol else 0
        if vol < MIN_VOL:
            stats["volume kom"] += 1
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
        ct = datetime.fromtimestamp(int(last[0]) / 1000, IST).strftime("%H:%M")
        return vol, (
            f"🟢 BUY signal: {name} (NSE) ({INTERVAL} breakout)\n"
            f"Candle: {ct} IST\n"
            f"Entry: ₹{fmt(entry)}\n"
            f"Stop-loss: ₹{fmt(stop)} (-{stop_pct:.2f}%)\n"
            f"Target: ₹{fmt(target)} (+{stop_pct * REWARD_R:.2f}%)\n"
            f"Volume: {vol:.1f}x average\n"
            f"Trend: Uptrend ✅ (price > EMA50)"
            f"{warn}"
        )

    # EXIT warning (optional)
    if EXIT_WARNING and close_last < lo_last and close_prev >= lo_prev:
        return 0, (
            f"🔴 EXIT warning: {name} ({INTERVAL})\n"
            f"Price {N}-candle low (₹{fmt(lo_last)}) er niche close korlo.\n"
            f"Tumi {name} kine thakle sell/stop check koro."
        )
    return None


def main():
    manual = os.environ.get("EVENT") == "workflow_dispatch"
    if not manual and not market_open_now():
        print("Market bondho, skip")
        return

    syms, source = load_symbols()
    tickers = [s + ".NS" for s in syms] + load_extra()
    print("Stocks:", len(tickers), "|", source)

    now_ms = int(time.time() * 1000)
    stats = {k: 0 for k in ["kom data", "purono candle", "dam kom", "downtrend",
                            "chased", "illiquid", "volume kom"]}
    signals = []
    got = 0

    for i in range(0, len(tickers), BATCH_SIZE):
        batch = tickers[i:i + BATCH_SIZE]
        data = fetch_batch(batch)
        got += len(data)
        for t, df in data.items():
            try:
                name = t.replace(".NS", "")
                res = check(name, to_candles(df, now_ms), now_ms, stats)
                if res:
                    signals.append(res)
            except Exception as e:
                print(t, "error:", e)
        time.sleep(1)

    print(f"Data pawa gese: {got}/{len(tickers)}, signal: {len(signals)}")
    print("Skip details:", stats)

    if manual:
        send(f"✅ Stock alert bot chalu ache.\nScan: {got}/{len(tickers)} stock ({source})\n"
             f"Ekhon signal: {len(signals)}")

    signals.sort(key=lambda x: x[0], reverse=True)
    for _, msg in signals[:MAX_ALERTS]:
        send(msg)
    if len(signals) > MAX_ALERTS:
        send(f"ℹ️ Aro {len(signals) - MAX_ALERTS} ta signal ache, volume kom tai pathano hoyni.")


main()
