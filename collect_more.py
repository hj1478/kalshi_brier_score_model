"""Collect a wider set of settled Kalshi markets than series.py does.

series.py takes the 10 biggest series in three categories. This script takes
the biggest series in more categories, pages through all their settled
markets, keeps the ones that ran long enough for daily candles to mean
something, and saves a slim copy of each market's daily candles.

Output: market_price_extended.json
"""

import json
import time
import requests
from datetime import datetime

BASE = "https://api.elections.kalshi.com/trade-api/v2"

CATEGORIES = [
    "Politics",
    "Elections",
    "Economics",
    "Financials",
    "Entertainment",
    "Science and Technology",
    "Companies",
    "World",
    "Climate and Weather",
]
SERIES_PER_CATEGORY = 10
MARKETS_PER_SERIES = 40      # keep the highest-volume ones
MAX_PAGES_PER_SERIES = 5     # 1000 markets per page
MIN_DAYS_OPEN = 7            # shorter markets have too few daily candles
MIN_VOLUME = 1000


def to_ts(text):
    # Turns "2026-10-28T18:00:00Z" into a Unix timestamp.
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())


def get_json(url, params):
    # GET with a few retries, backing off when Kalshi rate-limits us.
    for attempt in range(6):
        try:
            response = requests.get(url, params=params, timeout=60)
        except requests.RequestException:
            time.sleep(2 + attempt * 2)
            continue
        if response.status_code == 429 or response.status_code >= 500:
            time.sleep(2 + attempt * 2)
            continue
        if response.status_code != 200:
            return {}
        return response.json()
    return {}


def num(text):
    if text is None:
        return None
    return float(text)


# 1. pick the biggest series in each category
all_series = get_json(BASE + "/series", {"include_volume": "true"})["series"]

chosen = []
for category in CATEGORIES:
    in_category = [s for s in all_series if s["category"] == category]
    in_category.sort(key=lambda s: float(s["volume_fp"] or 0), reverse=True)
    chosen.extend(in_category[:SERIES_PER_CATEGORY])

print("series chosen:", len(chosen))


# 2. settled markets for each series (paged)
markets = []
for s in chosen:
    found = []
    cursor = ""
    for page in range(MAX_PAGES_PER_SERIES):
        params = {"series_ticker": s["ticker"], "status": "settled", "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        data = get_json(BASE + "/historical/markets", params)
        found.extend(data.get("markets", []))
        cursor = data.get("cursor", "")
        if not cursor:
            break
        time.sleep(0.1)

    keep = []
    for m in found:
        days_open = (to_ts(m["close_time"]) - to_ts(m["open_time"])) / 86400
        if days_open >= MIN_DAYS_OPEN and float(m["volume_fp"] or 0) >= MIN_VOLUME:
            keep.append(m)
    keep.sort(key=lambda m: float(m["volume_fp"]), reverse=True)
    keep = keep[:MARKETS_PER_SERIES]

    for m in keep:
        m["series_title"] = s["title"]
        m["series_ticker"] = s["ticker"]
        m["category"] = s["category"]
    markets.extend(keep)
    print(s["category"], "|", s["title"], "| settled:", len(found), "kept:", len(keep), flush=True)
    time.sleep(0.1)

print("markets to fetch:", len(markets), flush=True)


# 3. daily candles for each market, slimmed down
out = {}
for i, m in enumerate(markets):
    url = BASE + "/historical/markets/" + m["ticker"] + "/candlesticks"
    params = {
        "start_ts": to_ts(m["open_time"]),
        "end_ts": to_ts(m["close_time"]),
        "period_interval": 1440,
    }
    candles = get_json(url, params).get("candlesticks", [])

    slim = []
    for c in candles:
        slim.append([
            c["end_period_ts"],
            num(c["price"]["close"]),
            num(c["yes_bid"]["close"]),
            num(c["yes_ask"]["close"]),
            num(c["volume"]),
            num(c["open_interest"]),
        ])

    out[m["ticker"]] = {
        "title": m["title"],
        "subtitle": m.get("yes_sub_title", ""),
        "event_ticker": m["event_ticker"],
        "series_title": m["series_title"],
        "series_ticker": m["series_ticker"],
        "category": m["category"],
        "result": m["result"],
        "open_time": m["open_time"],
        "close_time": m["close_time"],
        "volume": float(m["volume_fp"]),
        # each candle: [end_ts, last trade close, yes bid close, yes ask close, volume, open interest]
        "candles": slim,
    }
    if (i + 1) % 100 == 0:
        print("fetched", i + 1, "of", len(markets), flush=True)
    time.sleep(0.12)


with open("market_price_extended.json", "w") as f:
    json.dump(out, f)

print("saved", len(out), "markets to market_price_extended.json")
