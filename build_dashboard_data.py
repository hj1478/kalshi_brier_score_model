"""Turn market_price_extended.json into the small files the dashboard reads.

Run collect_more.py first. Writes four JSON files into dashboard_data/:

  markets.json      one row per settled yes/no market, with its price 1/7/30/90 days before close
  horizon.json      Brier score for every day-before-close, per category and for all markets
  calibration.json  how often markets priced in each 10-point band resolved Yes
  paths.json        daily price paths for the markets in the biggest events

How a price is read: the price "h days before close" is the last traded
price at or before (close_time - h days). Days with no trade carry the last
trade forward. A market only counts at a horizon once it has traded.
(series.py instead counts back through the candles that had a trade, so its
"7 days out" can be more than 7 calendar days.)
"""

import json
import os
from datetime import datetime, timezone

DAY = 86400
MAX_HORIZON = 120
CALIBRATION_HORIZONS = [1, 3, 7, 14, 30, 60, 90]
MIN_MARKETS_PER_POINT = 20   # horizon rows with fewer markets are left out
PATH_EVENTS = 30             # biggest events by volume
PATH_MARKETS_PER_EVENT = 8
PATH_DAYS = 180


def to_ts(text):
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())


def price_at(candles, cutoff_ts):
    # last traded price at or before cutoff_ts, or None if it had not traded yet
    price = None
    for c in candles:
        if c[0] > cutoff_ts:
            break
        if c[1] is not None:
            price = c[1]
    return price


with open("market_price_extended.json") as f:
    raw = json.load(f)

with open(__file__) as f:
    this_script = f.read()

meta = [
    {"label": "build_dashboard_data.py", "value": this_script, "type": "code", "lang": "python"},
    {"label": "Input", "value": "market_price_extended.json (Kalshi public API, collected by collect_more.py)"},
]


# keep yes/no markets, with candles sorted by time
markets = []
for ticker in raw:
    m = raw[ticker]
    if m["result"] not in ("yes", "no"):
        continue
    candles = sorted(m["candles"], key=lambda c: c[0])
    if not any(c[1] is not None for c in candles):
        continue
    markets.append({
        "ticker": ticker,
        "title": m["title"],
        "subtitle": m["subtitle"],
        "event": m["event_ticker"],
        "series": m["series_title"],
        "category": m["category"],
        "outcome": 1.0 if m["result"] == "yes" else 0.0,
        "result": m["result"],
        "close_ts": to_ts(m["close_time"]),
        "volume": m["volume"],
        "candles": candles,
    })

print(len(markets), "yes/no markets with at least one trade")

# price at every horizon, once per market
for m in markets:
    m["at"] = {}
    for h in range(1, MAX_HORIZON + 1):
        p = price_at(m["candles"], m["close_ts"] - h * DAY)
        if p is not None:
            m["at"][h] = p

categories = sorted(set(m["category"] for m in markets))
groups = [("All", markets)] + [(c, [m for m in markets if m["category"] == c]) for c in categories]


# 1. markets.json
market_rows = []
for m in markets:
    market_rows.append({
        "ticker": m["ticker"],
        "title": m["title"],
        "series": m["series"],
        "category": m["category"],
        "result": m["result"],
        "close_date": datetime.fromtimestamp(m["close_ts"], timezone.utc).strftime("%Y-%m-%d"),
        "volume": round(m["volume"]),
        "p1": m["at"].get(1),
        "p7": m["at"].get(7),
        "p30": m["at"].get(30),
        "p90": m["at"].get(90),
    })


# 2. horizon.json
horizon_rows = []
for name, group in groups:
    for h in range(1, MAX_HORIZON + 1):
        pairs = [(m["at"][h], m["outcome"]) for m in group if h in m["at"]]
        n = len(pairs)
        if n < MIN_MARKETS_PER_POINT:
            continue
        brier = sum((p - o) ** 2 for p, o in pairs) / n
        yes_rate = sum(o for p, o in pairs) / n
        horizon_rows.append({
            "category": name,
            "days_before": h,
            "markets": n,
            "brier": round(brier, 3),
            # what you would score by always quoting the share that resolved Yes
            "base_brier": round(yes_rate * (1 - yes_rate), 3),
            "yes_rate": round(yes_rate, 4),
        })


# 3. calibration.json
calibration_rows = []
for name, group in groups:
    for h in CALIBRATION_HORIZONS:
        bins = [[] for i in range(10)]
        for m in group:
            if h in m["at"]:
                p = m["at"][h]
                bins[min(int(p * 10), 9)].append((p, m["outcome"]))
        for i in range(10):
            n = len(bins[i])
            if n == 0:
                continue
            calibration_rows.append({
                "category": name,
                "days_before": h,
                "bin": i * 10,   # 30 means priced from 30 up to 40 cents
                "markets": n,
                "avg_price": round(sum(p for p, o in bins[i]) / n, 4),
                "yes_rate": round(sum(o for p, o in bins[i]) / n, 4),
            })


# 4. paths.json
by_event = {}
for m in markets:
    by_event.setdefault(m["event"], []).append(m)

events = sorted(by_event.values(), key=lambda ms: sum(m["volume"] for m in ms), reverse=True)

path_rows = []
for ms in events[:PATH_EVENTS]:
    ms = sorted(ms, key=lambda m: m["volume"], reverse=True)[:PATH_MARKETS_PER_EVENT]
    event = ms[0]["event"]
    suffix = event.split("-", 1)[1] if "-" in event else event
    for m in ms:
        cents = []
        for h in range(PATH_DAYS, -1, -1):   # oldest first, last one is the close
            p = price_at(m["candles"], m["close_ts"] - h * DAY)
            cents.append("" if p is None else str(round(p * 100)))
        path_rows.append({
            "event": event,
            "event_label": m["series"] + " · " + suffix,
            "ticker": m["ticker"],
            "label": m["subtitle"] or m["title"],
            "result": m["result"],
            "volume": round(m["volume"]),
            # cents per day for the 180 days up to close, oldest first; blank = no trade yet
            "prices": ",".join(cents),
        })


os.makedirs("dashboard_data", exist_ok=True)
for name, rows in [
    ("markets", market_rows),
    ("horizon", horizon_rows),
    ("calibration", calibration_rows),
    ("paths", path_rows),
]:
    path = os.path.join("dashboard_data", name + ".json")
    with open(path, "w") as f:
        json.dump({"rows": rows, "meta": meta}, f)
    print(path, len(rows), "rows", os.path.getsize(path), "bytes")

# the same rows as one script file, so dashboard.html opens straight from disk
with open(os.path.join("dashboard_data", "data.js"), "w") as f:
    f.write("window.KX_DATA = ")
    json.dump({
        "markets": market_rows,
        "horizon": horizon_rows,
        "calibration": calibration_rows,
        "paths": path_rows,
    }, f)
    f.write(";\n")

for h in [1, 7, 30, 90]:
    for r in horizon_rows:
        if r["category"] == "All" and r["days_before"] == h:
            print(h, "days out:", r["markets"], "markets, brier", r["brier"], "base", r["base_brier"])
