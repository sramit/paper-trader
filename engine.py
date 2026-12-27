"""Trading rules and paper-account arithmetic. Used by both bot.py and backtest.py.

A bar is [open_time_ms, open, high, low, close, quote_volume].
"""
HOUR = 3_600_000

CFG = {
    "start_cash": 10_000.0,
    "coins": 120,            # most-traded coins scanned each hour
    "breakout_hours": 168,   # close must beat the highest high of this window
    "ema_fast": 50,
    "ema_slow": 200,
    "volume_ratio": 1.5,     # last hour's volume against its average over the same window
    "atr_hours": 24,
    "stop_atrs": 6.0,        # stop sits this many ATRs under the highest close
    "max_positions": 10,
    "max_weight": 0.10,      # most of the account one trade may use
    "risk": 0.01,            # share of the account lost if the first stop is hit
    "btc_filter": True,      # buy only while BTC itself is in an uptrend
    "max_hold_hours": 336,
    "cooldown_hours": 24,    # wait before buying the same coin again
    "fee": 0.001,            # each side
    "slippage": 0.001,       # each side
}
MIN_BARS = CFG["ema_slow"] + 50


def series(bars):
    """Signal inputs for every bar; row i uses only bars up to and including i."""
    n, look = len(bars), CFG["breakout_hours"]
    kf, ks = 2 / (CFG["ema_fast"] + 1), 2 / (CFG["ema_slow"] + 1)
    out, fast, slow, atr, prev = [], None, None, None, None
    vol_sum = 0.0
    for i in range(n):
        _, _, h, l, c, v = bars[i]
        fast = c if fast is None else fast + kf * (c - fast)
        slow = c if slow is None else slow + ks * (c - slow)
        tr = h - l if prev is None else max(h - l, abs(h - prev), abs(l - prev))
        atr = tr if atr is None else atr + (tr - atr) / CFG["atr_hours"]
        prev = c
        if i >= MIN_BARS - 1:
            high = max(b[2] for b in bars[i - look:i])
            avg = vol_sum / look
            ratio = v / avg if avg > 0 else 0.0
            checks = [c > high, fast > slow, ratio >= CFG["volume_ratio"]]
            out.append({"close": c, "level": high, "gap": c / high - 1, "vol": ratio,
                        "atr": atr, "breakout": checks[0], "trend": checks[1],
                        "volume": checks[2], "buy": all(checks)})
        else:
            out.append(None)
        vol_sum += v - (bars[i - look][5] if i >= look else 0.0)
    return out


def open_position(acct, coin, price, atr, now, equity, signal):
    """Buy at price plus slippage. Returns the position, or None if there's no room."""
    if len(acct["positions"]) >= CFG["max_positions"] or atr <= 0:
        return None
    fill = price * (1 + CFG["slippage"])
    dist = CFG["stop_atrs"] * atr
    if dist >= fill:
        return None
    cost = min(equity * CFG["max_weight"], equity * CFG["risk"] * fill / dist,
               acct["cash"] / (1 + CFG["fee"]))
    if cost < 10:
        return None
    acct["next_id"] += 1
    p = {"id": acct["next_id"], "coin": coin, "opened": now, "entry": fill,
         "qty": cost / fill, "cost": cost, "fee_in": cost * CFG["fee"],
         "stop": fill - dist, "first_stop": fill - dist, "high_close": fill,
         "checked": now, "last": price,
         "why": {k: signal[k] for k in ("close", "level", "vol")}}
    acct["cash"] -= cost + p["fee_in"]
    acct["positions"].append(p)
    return p


def close_position(acct, p, price, when, reason):
    """Sell at price less slippage and return the finished trade."""
    fill = price * (1 - CFG["slippage"])
    gross = p["qty"] * fill
    fee = gross * CFG["fee"]
    acct["cash"] += gross - fee
    acct["positions"].remove(p)
    acct["cooldown"][p["coin"]] = when
    pnl = gross - fee - p["cost"] - p["fee_in"]
    return {**{k: p[k] for k in ("id", "coin", "opened", "entry", "qty", "cost", "first_stop", "stop", "why")},
            "closed": when, "exit": fill, "reason": reason, "fees": p["fee_in"] + fee,
            "pnl": pnl, "pct": pnl / (p["cost"] + p["fee_in"]) * 100}


def stop_hit(p, bar):
    """Price the stop fills at inside this bar, or None. A gap down fills at the open."""
    return min(p["stop"], bar[1]) if bar[3] <= p["stop"] else None


def trail(p, close, atr):
    """Raise the stop as the price makes new highs. It never moves down."""
    p["high_close"] = max(p["high_close"], close)
    p["stop"] = max(p["stop"], p["high_close"] - CFG["stop_atrs"] * atr)


def can_buy(acct, coin, now):
    return (all(p["coin"] != coin for p in acct["positions"])
            and now - acct["cooldown"].get(coin, 0) >= CFG["cooldown_hours"] * HOUR)


def equity_of(acct):
    return acct["cash"] + sum(p["qty"] * p["last"] for p in acct["positions"])


def new_account():
    return {"cash": CFG["start_cash"], "positions": [], "cooldown": {}, "next_id": 0}
