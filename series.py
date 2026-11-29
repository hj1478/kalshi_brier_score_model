import json
import time
import requests
from datetime import datetime


def get_volume(row):
    return row[1]


def to_ts(text):
    # Turns "2026-10-28T18:00:00Z" into a Unix timestamp.
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())


markets_url = "https://api.elections.kalshi.com/trade-api/v2/historical/markets"
series_url = "https://api.elections.kalshi.com/trade-api/v2/series"
WANTED = ["Politics", "Elections", "Economics"]


# parsing series
series_params = {
    "include_volume": "true",
}
series_data = requests.get(series_url, params=series_params).json()

parsed_dataset = []

for s in series_data["series"]:
    if s["category"] in WANTED and float(s["volume_fp"]) > 100:
        parsed_dataset.append([s["title"], float(s["volume_fp"]), s["ticker"]])

parsed_dataset.sort(key=get_volume, reverse=True)


# markets
markets = []

for row in parsed_dataset[:10]:
    title = row[0]
    ticker = row[2]
    market_params = {
        "series_ticker": ticker,
        "status": "settled",
        "limit": 1000,
    }
    found = requests.get(markets_url, params=market_params).json()["markets"]
    for market in found:
        market["series_title"] = title
    print(title, len(found))
    markets.extend(found)
    time.sleep(0.2)


# price history for each market
market_price = {}

for m in markets:
    candle_url = "https://api.elections.kalshi.com/trade-api/v2/historical/markets/" + m["ticker"] + "/candlesticks"
    candle_params = {
        "start_ts": to_ts(m["open_time"]),
        "end_ts": to_ts(m["close_time"]),
        "period_interval": 1440,
    }
    candle_data = requests.get(candle_url, params=candle_params).json()
    candles = candle_data.get("candlesticks", [])
    market_price[m["ticker"]] = {
        "title": m["title"],
        "series_title": m["series_title"],
        "result": m["result"],
        "candles": candles,
    }
    time.sleep(0.2)


# save everything fetched from Kalshi
with open("market_price.json", "w") as f:
    json.dump(market_price, f, indent=2)

print()
print("saved", len(market_price), "markets to market_price.json")


# daily closing prices
processed_data = {}

for t in market_price:
    entry = market_price[t]

    prices = []
    for p in entry["candles"]:
        if p["price"]["close"] is not None:
            prices.append(float(p["price"]["close"]))

    processed_data[t] = {
        "title": entry["title"],
        "series_title": entry["series_title"],
        "result": entry["result"],
        "prices": prices,
    }


# brier score for every day
brier_score = {}

for t in processed_data:
    entry = processed_data[t]
    if entry["result"] == "no":
        outcome = 0.0
    elif entry["result"] == "yes":
        outcome = 1.0
    else:
        # skip markets without a yes/no result (e.g. void or scalar)
        continue

    scores = []
    for price in entry["prices"]:
        scores.append((price - outcome) ** 2)

    brier_score[t] = {
        "title": entry["title"],
        "series_title": entry["series_title"],
        "scores": scores,
    }

print(len(brier_score), "markets with a yes/no result")


# average brier score at each horizon
print()
for days_before in [1, 7, 30, 90, 180]:
    collected = []
    for t in brier_score:
        scores = brier_score[t]["scores"]
        if len(scores) > days_before:
            collected.append(scores[-(days_before + 1)])

    if len(collected) > 0:
        average = sum(collected) / len(collected)
        print(days_before, "days out:", len(collected), "markets, average brier", round(average, 4))
    else:
        print(days_before, "days out: no markets with enough history")