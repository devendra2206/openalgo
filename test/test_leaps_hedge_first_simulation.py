"""End-to-end simulation of both LEAPS strategies: hedge first, short second.

Runs the REAL scripts through their REAL run_cycle, place(), poll_fill(), strike
and hedge selection, expiry resolution, roll, exit, reversal, Force Exit and
restart recovery, on a simulated clock across trading days. Only the broker,
the price stream, the platform calls and the candle signal are simulated.

The broker checks one invariant on EVERY order: on each side (CE, PE) the
quantity held short must never exceed the quantity held long. A short that is
open without its hedge, at any instant, fails the run.

Run: .venv/Scripts/python.exe -I test/test_leaps_hedge_first_simulation.py
"""
import datetime as dt
import importlib.util
import logging
import sys
import tempfile
import time as real_time
import types
from pathlib import Path
from unittest.mock import MagicMock

DEPLOYED = Path(__file__).resolve().parent.parent / "strategies" / "deployed"
SCRIPTS = {
    "RSI": (DEPLOYED / "Nifty_LEAPS_OptionsSell_1_20260823190000.py",
            ["10:17", "11:17", "12:17", "13:17", "14:17", "15:17"]),
    "HAMACD": (DEPLOYED / "Nifty_LEAPS_HAMACD_2h_1.py", ["11:17", "13:17", "15:17"]),
}
SPOT = 25400.0
EXPIRIES = ["24-NOV-26", "01-DEC-26", "08-DEC-26", "29-DEC-26", "26-JAN-27", "23-FEB-27", "30-MAR-27", "29-JUN-27"]


def load(path, name):
    spc = types.ModuleType("_strategy_platform_client")
    spc.notify_trade_closed = lambda *a, **k: None
    spc.notify_telegram_error = lambda *a, **k: None
    spc.filter_known_fields = lambda cls, raw: {k: v for k, v in dict(raw or {}).items()
                                                if k in cls.__dataclass_fields__}
    sys.modules["_strategy_platform_client"] = spc
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Broker:
    """rules: {(symbol-suffix, action): "reject" | "unclear"}, consumed once each."""

    def __init__(self):
        self.orders, self.status, self.net, self.violations = [], {}, {}, []
        self.rules = {}
        self.unquoted = set()

    # ------------------------------------------------------------ orders
    def _rule(self, symbol, action):
        for key in list(self.rules):
            if symbol.endswith(key[0]) and action == key[1]:
                return self.rules.pop(key)
        return None

    def placeorder(self, strategy, symbol, exchange, action, product, price_type, quantity,
                   price, trigger_price, disclosed_quantity):
        rule = self._rule(symbol, action)
        if rule == "reject":
            return {"status": "error", "message": "Rejected: margin"}
        oid = f"O{len(self.orders) + 1}"
        qty = int(quantity)
        self.orders.append((symbol, action))
        self.status[oid] = "complete"
        self.net[symbol] = self.net.get(symbol, 0) + (qty if action == "BUY" else -qty)
        for side in ("CE", "PE"):
            held = [v for k, v in self.net.items() if k.endswith(side)]
            short, long_ = -sum(v for v in held if v < 0), sum(v for v in held if v > 0)
            if short > long_:
                self.violations.append(f"{side}: short {short} > long {long_} after {action} {symbol}")
        if rule == "unclear":                      # worst case: it DID reach the broker
            raise ConnectionError("connection dropped after sending")
        return {"status": "success", "orderid": oid}

    def orderstatus(self, order_id, strategy):
        return {"status": "success", "data": {"order_status": self.status.get(order_id, "open"),
                                              "average_price": 50.0}}

    def cancelorder(self, order_id, strategy):
        self.status[order_id] = "cancelled"
        return {"status": "success"}

    def modifyorder(self, **kw):
        return {"status": "success"}

    # ------------------------------------------------------------ data
    def expiry(self, symbol, exchange, instrumenttype):
        return {"status": "success", "data": EXPIRIES}

    def quotes(self, symbol, exchange):
        return {"status": "success", "data": {"ltp": SPOT, "bid": 50.0, "ask": 50.5}}

    def optionchain(self, underlying, exchange, expiry_date, strike_count, with_quotes):
        rows = []
        for k in range(22000, 29001, 500):
            ce = 350.0 if k == 27000 else 150.0 if k > 27000 else 700.0
            pe = 350.0 if k == 24000 else 150.0 if k < 24000 else 700.0
            rows.append({"strike": float(k), "ce": {"ltp": ce, "bid": ce - 1, "ask": ce + 1},
                         "pe": {"ltp": pe, "bid": pe - 1, "ask": pe + 1}})
        return {"status": "success", "chain": rows}

    def multiquotes(self, symbols):
        out = []
        for item in symbols:
            name = item["symbol"]
            if name in self.unquoted:
                out.append({"symbol": name, "data": {"ltp": 20.0, "bid": 0.0, "ask": 0.0, "quote_suspect": True}})
            else:
                out.append({"symbol": name, "data": {"ltp": 20.0, "bid": 19.9, "ask": 20.1}})
        return {"status": "success", "results": list(reversed(out))}


class Sim:
    def __init__(self, m, name, times, broker, folder):
        self.m, self.name, self.times, self.b, self.folder = m, name, times, broker, folder
        self.signal = "none"
        self.prev_rsi = 45.0
        self.tg = []
        self.when = dt.datetime(2026, 11, 2, 9, 0)
        sim = self

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                # Time moves a little on every read, so a poll loop's deadline passes.
                sim.when += dt.timedelta(milliseconds=2)
                return m.IST.localize(sim.when) if tz is not None else sim.when

        m.datetime = Clock
        m.append_trade_log = lambda *a, **k: None
        m._calendar_closed = lambda year: set()
        for fn in ("notify_trade_closed", "push_leg_error", "ack_pending_action", "ack_force_exit_complete",
                   "report_pnl_to_platform"):
            setattr(m, fn, lambda *a, **k: None)
        m.check_pending_action = lambda *a, **k: None
        self.force_exit = False
        m.check_force_exit = lambda *a, **k: sim.force_exit
        m.notify_telegram_error = lambda env, msg, **k: sim.tg.append(msg)
        c = m.config
        c.fill_poll_interval, c.fill_poll_timeout, c.place_order_retry_delay = 0.001, 0.01, 0.0
        c.reprice_max_attempts = 1
        c.main_strike_retry_window_sec, c.main_strike_retry_interval_sec = 0.0, 0.0
        if name == "RSI":
            m._get_rsi_signal = self._rsi
        else:
            m._get_hamacd_signal = self._macd
        self.boot()

    def boot(self):
        m = self.m
        env = m.Environment()
        env.api_key, env.strategy_tag = "K", "SIM"
        store = m.StateStore(env)
        store.path = Path(self.folder) / "state.json"
        store.load()
        # A strategy that has run before: a fresh install skips its first candle.
        store.state.last_candle_key = store.state.last_candle_key or "2026-11-09 15:15:00"
        ps = MagicMock()
        ps.get_ltp.side_effect = lambda sym, *a: SPOT if sym == "NIFTY" else 20.0
        self.eng = m.StrategyEngine(self.b, store, env, ps, execution_id=1, ltp_client=self.b)
        self.eng.reconcile_pending_orders()
        self.idle()

    def _key(self):
        return self.when.strftime("%Y-%m-%d %H:%M")

    def _rsi(self, client, require_fresh_by=None):
        cur = {"bull": 60.0, "bear": 25.0}.get(self.signal, 45.0)
        prev, self.prev_rsi = self.prev_rsi, cur
        return cur, prev, self._key()

    def _macd(self, client, require_fresh_by=None):
        if self.signal == "none":
            return None, None, None, None
        bull = self.signal == "bull"
        return bull, 1.0 if bull else -1.0, 0.0, self._key()

    def idle(self):
        e = self.eng
        deadline = real_time.monotonic() + 10
        while real_time.monotonic() < deadline:
            for ex in (e._rsi_executor, e._fill_executor, e._bg_executor):
                ex.submit(lambda: None).result(timeout=10)
            if not e._pending_fills and not e._rsi_fetch_pending:
                for ex in (e._rsi_executor, e._fill_executor):
                    ex.submit(lambda: None).result(timeout=10)
                if not e._pending_fills and not e._rsi_fetch_pending:
                    return
            real_time.sleep(0.002)
        raise AssertionError(f"engine did not go idle: {e._pending_fills}")

    def tick(self, day, hm, signal=None):
        if signal is not None:
            self.signal = signal
        h, mn = map(int, hm.split(":"))
        self.when = dt.datetime(*day, h, mn, 30)
        if self.eng._next_leftover_try is not None:
            self.eng._next_leftover_try = None
        self.eng.run_cycle()
        self.idle()
        self.eng.run_cycle()        # a roll can hold the guard over the candle check
        self.idle()

    def decide(self, day, signal=None):
        """09:17 (must do nothing new), then the day's first decision."""
        self.tick(day, "09:17")
        self.tick(day, self.times[0], signal)

    def stop(self):
        e = self.eng
        for ex in (e._rsi_executor, e._fill_executor, e._bg_executor):
            ex.shutdown(wait=True)

    @property
    def pos(self):
        return self.eng.state.position


RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((bool(cond), name, detail))


def flat_at_broker(b):
    return all(v == 0 for v in b.net.values())


def scenario(m, name, times, fn):
    b = Broker()
    with tempfile.TemporaryDirectory() as folder:
        sim = Sim(m, name, times, b, folder)
        try:
            fn(sim, b)
        except Exception as exc:
            check(f"{name}: {fn.__name__} ran", False, f"{type(exc).__name__}: {exc}")
        finally:
            sim.stop()
    check(f"{name}: {fn.__name__}: never short without a hedge", not b.violations, b.violations)


# ---------------------------------------------------------------- scenarios
def full_life_cycle(s, b):
    n = s.name
    s.decide((2026, 11, 10), "bull")
    check(f"{n}: entry buys the hedge, then sells the main leg",
          b.orders == [("NIFTY24NOV2623500PE", "BUY"), ("NIFTY29DEC2624000PE", "SELL")], b.orders)
    check(f"{n}: entry fully open", s.pos.entry_filled and s.pos.hedge_entry_filled)
    s.tick((2026, 11, 11), "09:17")
    check(f"{n}: no order at 09:17", len(b.orders) == 2, b.orders)

    s.decide((2026, 11, 18))
    check(f"{n}: roll buys the new hedge, then sells the old",
          b.orders[2:] == [("NIFTY29DEC2623500PE", "BUY"), ("NIFTY24NOV2623500PE", "SELL")], b.orders[2:])
    check(f"{n}: position now on the Dec hedge", s.pos.hedge_symbol == "NIFTY29DEC2623500PE", s.pos.hedge_symbol)
    s.decide((2026, 11, 19))
    check(f"{n}: roll happens once", len(b.orders) == 4, b.orders)

    s.decide((2026, 11, 23), "bear")
    check(f"{n}: reversal closes short, then hedge, then hedge-first into CE",
          b.orders[4:] == [("NIFTY29DEC2624000PE", "BUY"), ("NIFTY29DEC2623500PE", "SELL"),
                           ("NIFTY29DEC2627500CE", "BUY"), ("NIFTY30MAR2727000CE", "SELL")], b.orders[4:])

    s.force_exit = True
    s.tick((2026, 11, 24), "10:30")
    s.tick((2026, 11, 24), "10:31")
    check(f"{n}: Force Exit leaves the broker flat", flat_at_broker(b), b.net)
    check(f"{n}: Force Exit closes the short before its hedge",
          b.orders[-2:] == [("NIFTY30MAR2727000CE", "BUY"), ("NIFTY29DEC2627500CE", "SELL")], b.orders[-2:])


def hedge_rejected(s, b):
    b.rules[("23500PE", "BUY")] = "reject"
    for _ in range(3):                       # place() retries a clean rejection
        pass
    b.rules = {("23500PE", "BUY"): "reject"}
    calls = {"n": 0}
    real = b._rule

    def always_reject_first_entry(symbol, action):
        if symbol.endswith("23500PE") and action == "BUY" and calls["n"] < 3:
            calls["n"] += 1
            return "reject"
        return None if not b.rules else real(symbol, action)

    b.rules = {}
    b._rule = always_reject_first_entry
    s.decide((2026, 11, 10), "bull")
    check(f"{s.name}: hedge rejected -> no order reaches the broker", b.orders == [], b.orders)
    check(f"{s.name}: hedge rejected -> strategy flat", not s.pos.side)
    s.tick((2026, 11, 10), s.times[1])
    check(f"{s.name}: next candle enters normally, hedge first",
          b.orders == [("NIFTY24NOV2623500PE", "BUY"), ("NIFTY29DEC2624000PE", "SELL")], b.orders)


def main_rejected(s, b):
    calls = {"n": 0}

    def reject_main(symbol, action):
        if symbol.endswith("24000PE") and action == "SELL" and calls["n"] < 3:
            calls["n"] += 1
            return "reject"
        return None

    b._rule = reject_main
    s.decide((2026, 11, 10), "bull")
    check(f"{s.name}: main sell rejected -> hedge sold back, broker flat",
          b.orders == [("NIFTY24NOV2623500PE", "BUY"), ("NIFTY24NOV2623500PE", "SELL")]
          and flat_at_broker(b), b.orders)
    check(f"{s.name}: main sell rejected -> strategy flat, nothing left to sell",
          not s.pos.side and not s.eng.state.leftover_hedges)
    s.tick((2026, 11, 10), s.times[1])
    check(f"{s.name}: next candle enters normally",
          b.orders[2:] == [("NIFTY24NOV2623500PE", "BUY"), ("NIFTY29DEC2624000PE", "SELL")], b.orders)


def target_not_quoted(s, b):
    b.unquoted = {"NIFTY24NOV2623500PE"}
    s.decide((2026, 11, 10), "bull")
    check(f"{s.name}: unquoted target -> 100 further out",
          b.orders == [("NIFTY24NOV2623400PE", "BUY"), ("NIFTY29DEC2624000PE", "SELL")], b.orders)


def no_hedge_quoted(s, b):
    b.unquoted = {f"NIFTY24NOV26{k}PE" for k in (23400, 23500, 23600)}
    s.decide((2026, 11, 10), "bull")
    check(f"{s.name}: no hedge quoted -> no order at all", b.orders == [] and not s.pos.side, b.orders)
    b.unquoted = set()
    s.tick((2026, 11, 10), s.times[1])
    check(f"{s.name}: quotes back -> enters at the next candle",
          b.orders == [("NIFTY24NOV2623500PE", "BUY"), ("NIFTY29DEC2624000PE", "SELL")], b.orders)


def unclear_main_then_cancel(s, b):
    calls = {"n": 0}

    def fail(symbol, action):
        if symbol.endswith("24000PE") and action == "SELL" and not calls["n"]:
            calls["n"] = 1
            return "reject_unclear"
        return None

    def placeorder(**kw):
        if fail(kw["symbol"], kw["action"]):
            raise ConnectionError("connection dropped before sending")
        return Broker.placeorder(b, **kw)

    b.placeorder = placeorder
    s.decide((2026, 11, 10), "bull")
    check(f"{s.name}: unclear main sell -> hedge KEPT, trader decides",
          b.orders == [("NIFTY24NOV2623500PE", "BUY")] and s.pos.error_state == "entry_failed",
          (b.orders, s.pos.error_state))
    s.eng._resolve_leg_error({"action": "cancel"})
    s.tick((2026, 11, 10), "12:20", "none")       # no signal, so no new entry on this candle
    check(f"{s.name}: Cancel -> hedge sold, broker flat", flat_at_broker(b) and not s.pos.side, b.net)


def restart_after_hedge_fill(s, b):
    def placeorder(**kw):
        if kw["action"] == "SELL" and kw["symbol"].endswith("24000PE") and not getattr(b, "crashed", False):
            b.crashed = True
            raise ConnectionError("process lost the broker here")
        return Broker.placeorder(b, **kw)

    b.placeorder = placeorder
    s.decide((2026, 11, 10), "bull")
    s.stop()
    s.boot()                                  # a fresh process reading the saved state
    check(f"{s.name}: restart keeps the hedge and asks the trader",
          s.pos.hedge_entry_filled and s.pos.error_state == "entry_failed", s.pos.error_state)
    check(f"{s.name}: restart sends nothing by itself", b.orders == [("NIFTY24NOV2623500PE", "BUY")], b.orders)
    s.eng._resolve_leg_error({"action": "retry"})
    s.idle()
    check(f"{s.name}: Retry sells the main leg exactly once",
          b.orders == [("NIFTY24NOV2623500PE", "BUY"), ("NIFTY29DEC2624000PE", "SELL")]
          and s.pos.entry_filled and not s.pos.error_state, (b.orders, s.pos.error_state))


def roll_buy_rejected(s, b):
    s.decide((2026, 11, 10), "bull")
    calls = {"n": 0}

    def reject(symbol, action):
        if symbol == "NIFTY29DEC2623500PE" and action == "BUY" and calls["n"] < 3:
            calls["n"] += 1
            return "reject"
        return None

    b._rule = lambda symbol, action: reject(symbol, action)
    s.decide((2026, 11, 18))
    check(f"{s.name}: roll BUY rejected -> old hedge NOT sold",
          ("NIFTY24NOV2623500PE", "SELL") not in b.orders and s.pos.hedge_symbol == "NIFTY24NOV2623500PE",
          b.orders)


def old_hedge_sell_unclear(s, b):
    s.decide((2026, 11, 10), "bull")
    b.rules[("NIFTY24NOV2623500PE", "SELL")] = "unclear"
    s.decide((2026, 11, 18))
    for hm in ("12:00", "12:05", "12:10"):
        s.tick((2026, 11, 18), hm)
    sells = [o for o in b.orders if o == ("NIFTY24NOV2623500PE", "SELL")]
    check(f"{s.name}: unclear old-hedge SELL is never sent twice", len(sells) == 1, sells)
    check(f"{s.name}: unclear old-hedge SELL alerts the trader", any("NOT send it again" in t for t in s.tg), s.tg)
    check(f"{s.name}: new hedge stays in place", s.pos.hedge_symbol == "NIFTY29DEC2623500PE", s.pos.hedge_symbol)


SCENARIOS = (full_life_cycle, hedge_rejected, main_rejected, target_not_quoted, no_hedge_quoted,
             unclear_main_then_cancel, restart_after_hedge_fill, roll_buy_rejected, old_hedge_sell_unclear)


def main():
    logging.disable(logging.CRITICAL)
    try:
        for name, (path, times) in SCRIPTS.items():
            m = load(path, f"leaps_sim_{name.lower()}")
            for fn in SCENARIOS:
                scenario(m, name, times, fn)
    finally:
        logging.disable(logging.NOTSET)
    ok = sum(1 for p, _, _ in RESULTS if p)
    for passed, label, detail in RESULTS:
        print(f"  {'PASS' if passed else 'FAIL'}  {label}" + ("" if passed else f"  -> {detail}"))
    print(f"{ok}/{len(RESULTS)} passed")
    return 0 if ok == len(RESULTS) else 1


def test_leaps_hedge_first_simulation():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
