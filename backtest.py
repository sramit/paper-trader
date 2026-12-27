"""Replay the same rules over past hourly bars, next to random entries with the same exits.

The coins are today's most traded, so past results are flattered (survivorship bias).
"""
import argparse
import json
import random
import statistics
import time
from pathlib import Path

import market
from engine import (CFG, HOUR, can_buy, close_position, equity_of, new_account, open_position,
                    series, stop_hit, trail)

DAYS = 180
CACHE = Path(__file__).parent / "cache"


def history(coin, end):
    out, start = [], end - DAYS * 24 * HOUR
    while start < end:
        b = market.bars(coin, "1h", 1000, start, end - 1)
        if not b:
            break
        out += b
        start = b[-1][0] + HOUR
    return out


def simulate(bars, sig, hours, pick):
    acct, trades, curve = new_account(), [], []
    for t in hours:
        for p in list(acct["positions"]):
            b = bars[p["coin"]].get(t)
            if not b:
                continue
            hit = stop_hit(p, b)
            if hit is not None:
                trades.append(close_position(acct, p, hit, t, "stop"))
                continue
            p["last"] = b[4]
            trail(p, b[4], sig[p["coin"]][t]["atr"])
            if t + HOUR - p["opened"] >= CFG["max_hold_hours"] * HOUR:
                trades.append(close_position(acct, p, b[4], t + HOUR, "time"))
        eq, nxt = equity_of(acct), t + HOUR
        curve.append(eq)
        for c in pick(t):
            if nxt in bars[c] and can_buy(acct, c, nxt):
                open_position(acct, c, bars[c][nxt][1], sig[c][t]["atr"], nxt, eq, sig[c][t])
    peak = dd = 0
    for e in curve:
        peak = max(peak, e)
        dd = max(dd, 1 - e / peak)
    return {"return": curve[-1] / CFG["start_cash"] * 100 - 100, "drawdown": dd * 100, "trades": len(trades),
            "win": 100 * sum(x["pnl"] > 0 for x in trades) / max(1, len(trades)),
            "fees": sum(x["fees"] for x in trades)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--random", type=int, default=20, help="random-entry runs, 0 to skip")
    ap.add_argument("--set", nargs="*", default=[], metavar="rule=value", help="try other rule values")
    args = ap.parse_args()
    for kv in args.set:
        k, v = kv.split("=")
        CFG[k] = type(CFG[k])(json.loads(v))
    end = int(time.time() * 1000) // HOUR * HOUR
    f = CACHE / f"bars-{time.strftime('%Y%m%d')}.json"
    if f.exists():
        raw = json.loads(f.read_text("utf-8"))
    else:
        raw, bad = market.many(lambda c: history(c, end), market.universe(market.tickers(), CFG["coins"]), 12)
        print("failed:", bad)
        CACHE.mkdir(exist_ok=True)
        f.write_text(json.dumps(raw), "utf-8")
    sig = {c: {b[0]: s for b, s in zip(bs, series(bs)) if s} for c, bs in raw.items()}
    bars = {c: {b[0]: b for b in bs} for c, bs in raw.items()}
    hours = sorted(sig["BTC"])[:-1]
    live = {t: [c for c in sig if t in sig[c]] for t in hours}
    buys = {t: sorted((c for c in live[t] if sig[c][t]["buy"] and (sig["BTC"][t]["trend"] or not CFG["btc_filter"])), key=lambda c: -sig[c][t]["vol"]) for t in hours}
    allowed = {t: live[t] if sig["BTC"][t]["trend"] or not CFG["btc_filter"] else [] for t in hours}
    rate = sum(map(len, buys.values())) / sum(map(len, allowed.values()))
    btc = bars["BTC"][hours[-1]][4] / bars["BTC"][hours[0]][4] * 100 - 100
    show = lambda r: ", ".join(f"{k} {v:.1f}" for k, v in r.items())
    print(f"{len(sig)} coins, {len(hours) / 24:.0f} days, {sum(map(len, buys.values()))} signals")
    print("holding BTC:", f"{btc:.1f}%")
    mid = bars["BTC"][hours[len(hours) // 2]][4]
    print(f"holding BTC, halves: {mid / bars['BTC'][hours[0]][4] * 100 - 100:.1f}%, {bars['BTC'][hours[-1]][4] / mid * 100 - 100:.1f}%")
    print("bot:", show(simulate(bars, sig, hours, lambda t: buys[t])))
    for name, sel in (("first half", hours[:len(hours) // 2]), ("second half", hours[len(hours) // 2:])):
        print(f"bot, {name}:", show(simulate(bars, sig, sel, lambda t: buys[t])))
    if not args.random:
        return
    rnd = []
    for seed in range(args.random):
        r = random.Random(seed)
        rnd.append(simulate(bars, sig, hours, lambda t: r.sample(allowed[t], sum(r.random() < rate for _ in allowed[t]))))
    got = sorted(x["return"] for x in rnd)
    print(f"random entries, {len(got)} runs: median {statistics.median(got):.1f}%, range {got[0]:.1f}% to {got[-1]:.1f}%, "
          f"median trades {statistics.median(x['trades'] for x in rnd):.0f}")


if __name__ == "__main__":
    main()
