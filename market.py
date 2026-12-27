"""Public market data from Binance. Read-only: no key, no account, no orders."""
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://data-api.binance.vision/api/v3/"
# Not coins with a price of their own: gold, wrapped coins, currencies, stablecoins.
SKIP = {"XAUT", "PAXG", "WBTC", "WBETH", "BNSOL", "EUR", "EURI", "AEUR", "USDC", "FDUSD",
        "TUSD", "USDP", "USD1", "USDE", "USDS", "RLUSD", "BFUSD", "RWUSD", "XUSD", "U", "DAI"}
# Binance lists tokenized stocks with a trailing B (NVDAB, TSLAB). These are the real coins.
COINS_ENDING_B = {"BNB", "DGB", "TRB", "CKB", "SHIB", "ARB", "BB", "YB"}


def get(path):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(BASE + path, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (418, 429, 500, 502, 503, 504) or attempt == 3:
                raise
            time.sleep(int(e.headers.get("Retry-After") or 2 ** attempt))
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def is_coin(base, ticker):
    if base in SKIP or (base.endswith("B") and base not in COINS_ENDING_B):
        return False
    lo, hi, last = (float(ticker[k]) for k in ("lowPrice", "highPrice", "lastPrice"))
    pegged = 0.95 < last < 1.35 and lo > 0 and hi / lo < 1.012
    return last > 0 and not pegged


def tickers():
    """{coin: 24h ticker} for every coin trading against USDT right now."""
    info = get("exchangeInfo?permissions=SPOT&symbolStatus=TRADING")
    live = {s["symbol"]: s["baseAsset"] for s in info["symbols"] if s["quoteAsset"] == "USDT"}
    return {live[t["symbol"]]: t for t in get("ticker/24hr?type=MINI") if t["symbol"] in live}


def universe(tick, n):
    """The n most-traded coins over the last 24 hours."""
    ok = [c for c, t in tick.items() if is_coin(c, t)]
    return sorted(ok, key=lambda c: -float(tick[c]["quoteVolume"]))[:n]


def bars(coin, interval="1h", limit=400, start=None, end=None):
    q = f"klines?symbol={urllib.request.quote(coin)}USDT&interval={interval}&limit={limit}"
    if start is not None:
        q += f"&startTime={start}"
    if end is not None:
        q += f"&endTime={end}"
    return [[r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7])] for r in get(q)]


def many(fn, items, workers=8):
    """Run fn over items; items that fail are left out and named."""
    def one(x):
        try:
            return x, fn(x), None
        except Exception as e:  # one bad coin must not stop the scan
            return x, None, f"{type(e).__name__}: {e}"
    good, bad = {}, {}
    with ThreadPoolExecutor(workers) as ex:
        for x, r, err in ex.map(one, items):
            if err:
                bad[x] = err
            else:
                good[x] = r
    return good, bad
