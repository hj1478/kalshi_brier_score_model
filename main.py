import requests

def get_volume(s):
    return float(s["volume_fp"])

url = "https://api.elections.kalshi.com/trade-api/v2/markets"
params = {
    "limit": 100,
    "mve_filter": "exclude",
    "status": "settled"
}

response = requests.get(url,params=params)
data = response.json()
rows = []


for market in data["markets"]:
    v=[get_volume(market), market["title"]]
    rows.append(v)

rows.sort(reverse=True)

for row in rows[:20]:
    print(row)
