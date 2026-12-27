"""One hourly run: check stops, scan the market, open paper trades, save.

No exchange account is involved. Every "trade" is a line in data/*.json.
"""
import json
import os
import sys
import time
from pathlib import Path

import market
from engine import (CFG, HOUR, MIN_BARS, can_buy, close_position, equity_of, new_account,
                    open_position, series, stop_hit, trail)

FIVE_MIN = 300_000


def load(folder, name, default):
    f = folder / name
    return json.loads(f.read_text("utf-8")) if f.exists() else default


def save(folder, name, obj):
    tmp = folder / (name + ".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False), "utf-8")
    os.replace(tmp, folder / name)


def replay_stop(p, now):
    """Walk 5-minute bars since the last check, so a stop fills when it was really touched."""
    start = -(-p["checked"] // FIVE_MIN) * FIVE_MIN  # first full bar after the last check
    while start + FIVE_MIN <= now:
        chunk = [b for b in market.bars(p["coin"], "5m", 1000, start) if b[0] + FIVE_MIN <= now]
        if not chunk:
            break
        for b in chunk:
            price = stop_hit(p, b)
            if price is not None:
                return price, b[0]
        start = chunk[-1][0] + FIVE_MIN
    p["checked"] = start
    return None


def run(folder, now):
    state = load(folder, "state.json", None)
    trades = load(folder, "trades.json", [])
    curve = load(folder, "equity.json", [])
    acct = state["account"] if state else new_account()
    hour = now // HOUR * HOUR  # bars that opened before this are finished
    new_hour = not state or hour > state["hour"]

    tick = market.tickers()
    coins = market.universe(tick, CFG["coins"])
    held = [p["coin"] for p in acct["positions"]]
    need = list(dict.fromkeys(coins + [c for c in held if c in tick] + ["BTC"]))
    data, failed = market.many(market.bars, need)
    if len(data) < 100 or "BTC" not in data:
        raise RuntimeError(f"only {len(data)} coins answered, nothing saved: {list(failed.items())[:3]}")

    price = {c: b[-1][4] for c, b in data.items() if b}
    rows = {}
    for c, b in data.items():
        done = [x for x in b if x[0] < hour]
        if len(done) >= MIN_BARS and done[-1][0] == hour - HOUR:
            rows[c] = series(done)[-1]

    # 1. Exits come first and free up room.
    closed = []
    for p in list(acct["positions"]):
        c = p["coin"]
        if c not in tick:
            closed.append(close_position(acct, p, p["last"], now, "delisted"))
            continue
        hit = replay_stop(p, now)
        if hit:
            closed.append(close_position(acct, p, hit[0], hit[1], "stop"))
            continue
        if c not in price:
            continue  # feed hiccup for this coin; look again next hour
        p["last"] = price[c]
        if now - p["opened"] >= CFG["max_hold_hours"] * HOUR:
            closed.append(close_position(acct, p, price[c], now, "time"))
        elif c in rows and hour - HOUR >= p["opened"] // HOUR * HOUR:
            trail(p, rows[c]["close"], rows[c]["atr"])
    trades += closed

    # 2. Entries, once per finished hour, strongest volume first.
    opened = []
    btc_up = "BTC" in rows and rows["BTC"]["trend"]
    if new_hour and (btc_up or not CFG["btc_filter"]):
        eq = equity_of(acct)
        for c in sorted((c for c in coins if c in rows and rows[c]["buy"]), key=lambda c: -rows[c]["vol"]):
            if can_buy(acct, c, now):
                p = open_position(acct, c, price[c], rows[c]["atr"], now, eq, rows[c])
                if p:
                    opened.append(p)

    # 3. Compare with simply holding BTC, bought at the first run with the same costs.
    if not state:
        state = {"started": now, "btc_units": CFG["start_cash"] / (
            price["BTC"] * (1 + CFG["slippage"]) * (1 + CFG["fee"]))}
    equity = equity_of(acct)
    curve.append([now, round(equity, 2), round(state["btc_units"] * price["BTC"], 2)])

    state.update(account=acct, hour=hour, updated=now, equity=equity, config=CFG)
    holding = {p["coin"] for p in acct["positions"]}
    scan = {"updated": now, "btc_up": btc_up, "failed": sorted(failed), "coins": [
        {"coin": c, "price": price[c], "level": rows[c]["level"], "day": round(float(tick[c]["lastPrice"]) / float(tick[c]["openPrice"]) * 100 - 100, 2),
         "gap": round(rows[c]["gap"] * 100, 2), "vol": round(rows[c]["vol"], 2),
         "breakout": rows[c]["breakout"], "trend": rows[c]["trend"], "volume": rows[c]["volume"],
         "held": c in holding} for c in coins if c in rows]}
    save(folder, "trades.json", trades)
    save(folder, "equity.json", curve)
    save(folder, "scan.json", scan)
    save(folder, "state.json", state)  # last: a crash before this repeats the run
    bits = [f"scanned {len(scan['coins'])}", f"equity ${equity:,.2f}"]
    bits += [f"bought {p['coin']}" for p in opened] + [f"sold {t['coin']} {t['pct']:+.1f}%" for t in closed]
    print(", ".join(bits))
    if failed:
        print("no data:", failed, file=sys.stderr)


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "data")
    out.mkdir(parents=True, exist_ok=True)
    run(out, int(time.time() * 1000))
