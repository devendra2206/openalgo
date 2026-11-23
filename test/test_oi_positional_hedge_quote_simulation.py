"""OI Positional: a hedge needs a real bid and ask. Two-session simulation.

Author 2026-11-23. select_hedge_strike used to accept any strike with a last
price, so a stale contract could be chosen. Part one drives the real selector.
Part two runs the REAL script through run_cycle, one tick every 10 seconds, for
two full sessions (Thu 05-Nov entry, Fri 06-Nov opposite-signal exit and weekly
hedge roll) against a simulated broker in which the strikes nearest the hedge
target have a last price but NO bid or ask. The broker fails the run if a side
is ever short more than it holds long.

Run: .venv/Scripts/python.exe -I test/test_oi_positional_hedge_quote_simulation.py
"""
import datetime as dt
import logging
import math
import re
import sys
import tempfile
import time as real_time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
_pandas = pd                       # imported before the stubs below replace anything
import test_oi_positional_strategy as O  # noqa: E402

SPOT = 25000.0
EXPIRIES = ["09-NOV-26", "17-NOV-26", "23-NOV-26", "01-DEC-26", "29-DEC-26", "30-MAR-27"]
WEEKLY = {"09NOV26", "17NOV26", "01DEC26"}
SYMBOL = re.compile(r"^NIFTY(\d{2}[A-Z]{3}\d{2})(\d+)(CE|PE)$")
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((bool(cond), name, detail))


class Broker:
    def __init__(self, now):
        self.now = now
        self.orders, self.status, self.net, self.violations = [], {}, {}, []
        self.accumulating = set()
        self.fill_px = {}
        self.stale_bought = []

    @staticmethod
    def _distance(strike, side):
        return strike - SPOT if side == "CE" else SPOT - strike

    def _is_stale(self, expiry, strike, side):
        return expiry in WEEKLY and 950 <= self._distance(strike, side) <= 1050

    def _premium(self, expiry, strike, side):
        d = max(0.0, self._distance(strike, side))
        base = (60.0 if expiry in WEEKLY else 200.0) * math.exp(-d / 450.0)
        return round(max(0.5, base), 2)

    def _factor(self, side):
        return 1.3 if side in self.accumulating else 1.0

    # ---------------------------------------------------------------- orders
    def placeorder(self, **kw):
        symbol, action, qty = kw["symbol"], kw["action"], int(kw["quantity"])
        oid = f"O{len(self.orders) + 1}"
        self.orders.append((self.now().strftime("%d-%b %H:%M"), action, symbol))
        self.status[oid] = "complete"
        self.fill_px[oid] = self.ltp_of(symbol)
        self.net[symbol] = self.net.get(symbol, 0) + (qty if action == "BUY" else -qty)
        m = SYMBOL.match(symbol)
        if action == "BUY" and self._is_stale(m.group(1), float(m.group(2)), m.group(3)):
            self.stale_bought.append(symbol)
        for side in ("CE", "PE"):
            held = [v for k, v in self.net.items() if k.endswith(side)]
            short, long_ = -sum(v for v in held if v < 0), sum(v for v in held if v > 0)
            if short > long_:
                self.violations.append(f"{side}: short {short} > long {long_} after {action} {symbol}")
        return {"status": "success", "orderid": oid}

    def orderstatus(self, order_id, strategy=None):
        return {"status": "success", "data": {"order_status": self.status.get(order_id, "open"),
                                              "average_price": self.fill_px.get(order_id, 0.0)}}

    def modifyorder(self, **kw):
        return {"status": "success"}

    def cancelorder(self, **kw):
        return {"status": "success"}

    # ---------------------------------------------------------------- data
    def expiry(self, **kw):
        if kw.get("instrumenttype") == "futures":     # futures list only the monthlies
            return {"status": "success", "data": ["23-NOV-26", "29-DEC-26", "27-JAN-27"]}
        return {"status": "success", "data": EXPIRIES}

    def ltp_of(self, symbol):
        if symbol == "NIFTY":
            return SPOT
        m = SYMBOL.match(symbol)
        return round(self._premium(m.group(1), float(m.group(2)), m.group(3)) * self._factor(m.group(3)), 2)

    def quotes(self, symbol, exchange):
        ltp = self.ltp_of(symbol)
        return {"status": "success", "data": {"ltp": ltp, "bid": ltp - 0.05, "ask": ltp + 0.05}}

    def optionchain(self, underlying, exchange, expiry_date, strike_count, with_quotes=True, with_greeks=False):
        rows = []
        for i in range(-strike_count, strike_count + 1):
            k = SPOT + 50.0 * i
            row = {"strike": k}
            for side, key, sign in (("CE", "ce", 1), ("PE", "pe", -1)):
                d = self._distance(k, side)
                if d < 0:
                    row[key] = None
                    continue
                ltp = round(self._premium(expiry_date, k, side) * self._factor(side), 2)
                quoted = not self._is_stale(expiry_date, k, side)
                row[key] = {"ltp": ltp, "bid": ltp - 0.05 if quoted else 0.0,
                            "ask": ltp + 0.05 if quoted else 0.0, "oi": 1000.0,
                            "delta": sign * max(0.01, 0.5 - d / 2000.0)}
            rows.append(row)
        return {"status": "success", "chain": rows}

    def history(self, symbol, exchange, interval, start_date, end_date):
        step = int(interval.rstrip("m"))
        now = self.now()
        rows, index = [], []
        day = dt.date.fromisoformat(start_date)
        while day <= dt.date.fromisoformat(end_date):
            if day.weekday() < 5:
                t = dt.datetime.combine(day, dt.time(9, 15))
                while t.time() < dt.time(15, 30) and t <= now:
                    if symbol == "NIFTY":
                        close, oi = SPOT, 0.0
                    else:
                        m = SYMBOL.match(symbol)
                        base = self._premium(m.group(1), float(m.group(2)), m.group(3))
                        today = day == now.date()
                        close = round(base * (self._factor(m.group(3)) if today else 1.1), 2)
                        oi = 1000.0 if today else 900.0
                    index.append(self.tz.localize(t))
                    rows.append((close, close, close, close, 100.0, oi))
                    t += dt.timedelta(minutes=step)
            day += dt.timedelta(days=1)
        return pd.DataFrame(rows, index=pd.DatetimeIndex(index),
                            columns=["open", "high", "low", "close", "volume", "oi"])


class Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.rows = []

    def emit(self, record):
        self.rows.append(record.getMessage()[:220])


def selector_cases(m):
    def chain(stale=()):
        rows = []
        for k in range(25100, 26501, 100):
            q = 0.0 if k in stale else 1.0
            ltp = round(100 * math.exp(-(k - 25000) / 300.0), 2)
            rows.append({"strike": float(k), "ce": {"ltp": ltp, "bid": q, "ask": q}, "pe": None})
        return {"status": "success", "chain": rows}

    class C:
        def __init__(self, resp):
            self.resp = resp

        def optionchain(self, **k):
            return self.resp

    premium = 60.0                                       # target 6.0, nearest strike 25800
    full = chain()
    want = min(full["chain"], key=lambda r: abs(r["ce"]["ltp"] - 6.0))["strike"]
    got = m.select_hedge_strike(C(full), "09NOV26", "CE", 25000.0, premium, full)
    check("the quoted strike nearest the target is chosen", got and got["strike"] == want, got)

    stale = chain(stale=[int(want)])
    got = m.select_hedge_strike(C(stale), "09NOV26", "CE", 25000.0, premium, stale)
    check("a target with a price but no bid/ask is skipped",
          got and got["strike"] != want and got["bid"] and got["ask"], got)

    dead = chain(stale=list(range(25100, 26501, 100)))
    got = m.select_hedge_strike(C(dead), "09NOV26", "CE", 25000.0, premium, dead)
    check("no strike with a bid and ask means no hedge", got is None, got)

    suspect = chain()
    for row in suspect["chain"]:
        if row["strike"] == want:
            row["ce"]["quote_suspect"] = True
    got = m.select_hedge_strike(C(suspect), "09NOV26", "CE", 25000.0, premium, suspect)
    check("a quote flagged suspect is skipped", got and got["strike"] != want, got)


def two_sessions(m):
    when = {"t": dt.datetime(2026, 11, 5, 9, 15)}

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            when["t"] += dt.timedelta(milliseconds=1)
            return m.IST.localize(when["t"]) if tz is not None else when["t"]

    b = Broker(lambda: when["t"])
    b.tz = m.IST
    m.datetime = Clock
    prev = lambda d: d - dt.timedelta(days=3 if d.weekday() == 0 else 1)  # noqa: E731
    m.resolve_previous_trading_day = prev
    m._calendar_loaded = lambda year: False
    if hasattr(m, "_REFERENCE_CACHE"):
        m._REFERENCE_CACHE.clear()
    if hasattr(m, "clear_option_expiry_cache"):
        m.clear_option_expiry_cache()
    trades = []
    m.append_trade_log = lambda *a, **k: trades.append(a)
    for fn in ("notify_trade_closed", "push_leg_error", "ack_pending_action", "ack_force_exit_complete",
               "report_pnl_to_platform"):
        if hasattr(m, fn):
            setattr(m, fn, lambda *a, **k: None)
    m.check_pending_action = lambda *a, **k: None
    m.check_force_exit = lambda *a, **k: False
    alerts = []
    m.notify_telegram_error = lambda env, msg, **k: alerts.append(msg)
    c = m.config
    c.fill_poll_interval, c.fill_poll_timeout, c.place_order_retry_delay = 0.001, 0.01, 0.0
    c.oi_freshness_retry_delay_sec = 0.0

    class Stream:
        def add_instruments(self, items):
            pass

        def remove_instruments(self, items):
            pass

        def get_ltp(self, symbol, *a, **k):
            return b.ltp_of(symbol)

    errs = Errors()
    logging.getLogger().addHandler(errs)
    for lg in logging.root.manager.loggerDict.values():
        if isinstance(lg, logging.Logger):
            lg.addHandler(errs)
    ticks = 0
    with tempfile.TemporaryDirectory() as folder:
        env = m.Environment()
        env.api_key, env.strategy_tag = "K", "SIM"
        store = m.StateStore(env)
        store.path = Path(folder) / "state.json"
        store.save()
        eng = m.StrategyEngine(b, store, env, Stream(), execution_id=1, ltp_client=b, hedge_chain_client=b)

        def idle():
            deadline = real_time.monotonic() + 30
            while real_time.monotonic() < deadline:
                for ex in (eng._fill_executor, eng._bg_executor):
                    ex.submit(lambda: None).result(timeout=30)
                if not eng._pending_fills and not eng._eval_pending:
                    return
                real_time.sleep(0.001)
            raise AssertionError(f"engine did not go idle: {eng._pending_fills} {eng._eval_pending}")

        try:
            for day in ((2026, 11, 5), (2026, 11, 6)):
                t, end = dt.datetime(*day, 9, 15), dt.datetime(*day, 15, 30)
                while t <= end:
                    if day[2] == 6 and t.time() >= dt.time(13, 15):
                        b.accumulating = {"CE"}
                    when["t"] = t
                    eng.run_cycle()
                    idle()
                    ticks += 1
                    t += dt.timedelta(seconds=10)
            legs = {k: (v.position.short_symbol, v.position.hedge_symbol, v.position.error_state,
                        list(v.leftover_hedges)) for k, v in eng.state.legs.items()}
        finally:
            for ex in (eng._fill_executor, eng._bg_executor):
                ex.shutdown(wait=True)
    logging.getLogger().removeHandler(errs)
    for lg in logging.root.manager.loggerDict.values():
        if isinstance(lg, logging.Logger):
            lg.removeHandler(errs)

    print(f"\n=== {ticks} ticks over 2 sessions")
    for row in b.orders:
        print("  ", *row)
    for k, v in legs.items():
        print("  ", k, v)

    actions = [(a, s) for _, a, s in b.orders]
    first_sell = {}
    for i, (a, s) in enumerate(actions):
        if a == "SELL" and not s.split("NIFTY")[1].startswith("09NOV"):
            first_sell.setdefault(s[-2:], i)
    for side, i in first_sell.items():
        check(f"{side}: the hedge is bought before the first short",
              any(a == "BUY" and s.endswith(side) for a, s in actions[:i]), actions[:i + 1])
    check("never short more than long", not b.violations, b.violations)
    check("no contract without a bid and ask was bought", not b.stale_bought, b.stale_bought)
    ce = [(a, s) for a, s in actions if s.endswith("CE")]
    check("CE: opposite signal closes the short, then the hedge",
          len(ce) == 4 and ce[2][0] == "BUY" and ce[2][1] == ce[1][1] and ce[3] == ("SELL", ce[0][1]), ce)
    pe = [(a, s) for a, s in actions if s.endswith("PE")]
    check("PE: weekly roll buys 17-Nov first, then sells 09-Nov",
          len(pe) == 4 and pe[2][0] == "BUY" and "17NOV26" in pe[2][1]
          and pe[3] == ("SELL", pe[0][1]) and "09NOV26" in pe[3][1], pe)
    check("broker holds only the PE short and its new hedge",
          sorted(k[-2:] for k, v in b.net.items() if v) == ["PE", "PE"], b.net)
    check("no error state and nothing left to sell",
          not any(v[2] or v[3] for v in legs.values()), legs)
    check("no errors logged and no alerts", not errs.rows and not alerts, (errs.rows[:4], alerts[:4]))


def main():
    m = O.load_module()
    selector_cases(m)
    try:
        two_sessions(m)
    except Exception as exc:
        check("the two-session simulation ran", False, f"{type(exc).__name__}: {exc}")
    ok = sum(1 for p, _, _ in RESULTS if p)
    for passed, label, detail in RESULTS:
        print(f"  {'PASS' if passed else 'FAIL'}  {label}" + ("" if passed else f"  -> {detail}"))
    print(f"{ok}/{len(RESULTS)} passed")
    return 0 if ok == len(RESULTS) else 1


def test_oi_positional_hedge_quote_simulation():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
