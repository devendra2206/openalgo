"""Both LEAPS strategies: hedge strike by calculation, hedge bought first.

Author 2026-11-23. The hedge is the sold strike +/-2% rounded to 100 (an exact
tie goes further from the sold strike), then 100 further out, then 100 closer
in, quoted directly with multiquotes. At entry the hedge is bought and filled
before the main leg is sold.

Imports each real deployed script, builds a real StrategyEngine and stubs only
the broker boundary, asserting on the contracts quoted, the ORDER SEQUENCE and
the state left behind.

Run: .venv/Scripts/python.exe -I test/test_leaps_hedge_direct.py
"""
import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

DEPLOYED = Path(__file__).resolve().parent.parent / "strategies" / "deployed"
SCRIPTS = {
    "RSI": DEPLOYED / "Nifty_LEAPS_OptionsSell_1_20260823190000.py",
    "HAMACD": DEPLOYED / "Nifty_LEAPS_HAMACD_2h_1.py",
}
MAIN, HEDGE = "NIFTY30MAR2727000CE", "NIFTY29DEC2627500CE"


def load(path, name):
    spc = types.ModuleType("_strategy_platform_client")
    spc.notify_trade_closed = lambda *a, **k: None
    spc.notify_telegram_error = lambda *a, **k: None
    spc.filter_known_fields = lambda cls, raw: dict(raw or {})
    sys.modules["_strategy_platform_client"] = spc
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Quotes:
    """multiquotes: results deliberately reversed, as the live API reorders them."""

    def __init__(self, good=(), suspect=(), unlisted=()):
        self.good, self.suspect, self.unlisted = set(good), set(suspect), set(unlisted)
        self.requests = []

    def multiquotes(self, symbols):
        names = [x["symbol"] for x in symbols]
        self.requests.append(names)
        rows = []
        for n in reversed(names):
            k = float(n[len("NIFTY29DEC26"):-2])
            if k in self.unlisted:
                rows.append({"symbol": n, "exchange": "NFO", "error": "Symbol not found"})
            elif k in self.suspect:
                rows.append({"symbol": n, "data": {"ltp": 33.0, "bid": 0.0, "ask": 0.0, "quote_suspect": True}})
            elif k in self.good:
                rows.append({"symbol": n, "data": {"ltp": 33.0, "bid": 32.6, "ask": 33.0}})
            else:
                rows.append({"symbol": n, "data": {"ltp": 5.0, "bid": 0.0, "ask": 4.0}})
        return {"status": "success", "results": rows}


class Broker:
    def __init__(self, m, fills=None, place_fail=(), place_raise=()):
        self.m = m
        self.orders = []
        self.fills = fills or {}
        self.place_fail = set(place_fail)
        self.place_raise = set(place_raise)

    def place(self, client, strategy, symbol, exchange, action, quantity):
        if (symbol, action) in self.place_fail:
            raise self.m.OrderRejected("Rejected: no margin")
        if (symbol, action) in self.place_raise:
            raise ConnectionError("connection dropped, outcome unknown")
        oid = f"O{len(self.orders) + 1}"
        self.orders.append((symbol, action, oid))
        return oid

    def poll_fill(self, client, order_id, strategy, symbol, exchange, action, quantity):
        out = self.fills.get((symbol, action), ("complete", 10.0))
        if out[0] == "complete":
            return {"order_status": "complete", "average_price": out[1]}
        if out[0] == "rejected":
            raise self.m.OrderRejected(f"Order {order_id} ended in status 'rejected'")
        raise self.m.OrderNeedsAttention(order_id, "resting at broker")


def build(m, b):
    m.place, m.poll_fill = b.place, b.poll_fill
    m.append_trade_log = lambda *a, **k: None
    m.push_leg_error = lambda *a, **k: None
    m.ack_pending_action = lambda *a, **k: None
    m.resolve_hedge_monthly_expiry = lambda client, day: ("29DEC26", "29-Dec-26")
    m.select_main_strike = lambda client, spot, side, exp: {"strike": 27000.0, "premium": 432.0}
    m.select_hedge_strike = lambda client, exp, side, strike: {"strike": 27500.0, "ltp": 33.0}
    m.config.main_strike_retry_window_sec = 0
    env = m.Environment()
    env.strategy_tag = "TEST"
    store = m.StateStore(env)
    store.save = lambda: None
    ps = MagicMock()
    ps.get_ltp.return_value = 25366.0
    eng = m.StrategyEngine(MagicMock(), store, env, ps, execution_id=1, ltp_client=MagicMock())
    eng.get_leaps_expiry = lambda: ("30MAR27", m.date(2027, 3, 30))
    eng.tg = []
    eng._notify_telegram_error_bg = eng.tg.append
    eng._push_leg_error_bg = lambda *a, **k: None
    return eng


def enter(eng):
    eng._pending_fills.add("position")
    eng._enter_position_worker("CE")


def seq(b):
    return [(s, a) for s, a, _ in b.orders]


def stop(eng):
    for ex in (eng._fill_executor, eng._bg_executor, eng._rsi_executor):
        ex.shutdown(wait=True)


RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((bool(cond), name, detail))


def main():
    for name, path in SCRIPTS.items():
        m = load(path, f"leaps_direct_{name.lower()}")
        real_select = m.select_hedge_strike

        # ---- strike arithmetic
        for side, sold, want in (
            ("CE", 27000.0, [27500.0, 27600.0, 27400.0]),
            ("PE", 23000.0, [22500.0, 22400.0, 22600.0]),
            ("CE", 22500.0, [23000.0, 23100.0, 22900.0]),   # 22950: tie goes further out
            ("PE", 22500.0, [22000.0, 21900.0, 22100.0]),   # 22050: tie goes further out
            ("CE", 27500.0, [28100.0, 28200.0, 28000.0]),   # 28050: tie goes further out
        ):
            got = m.hedge_strike_candidates(side, sold)
            check(f"{name}: {side} {sold:.0f} tries {want}", got == want, got)

        # ---- selection
        q = Quotes(good=[27500.0, 27600.0, 27400.0])
        got = real_select(q, "29DEC26", "CE", 27000.0)
        check(f"{name}: picks 27500 for sold 27000 CE", got and got["strike"] == 27500.0, got)
        check(f"{name}: one quote call for exactly three contracts, no chain",
              len(q.requests) == 1 and q.requests[0] == [HEDGE, "NIFTY29DEC2627600CE", "NIFTY29DEC2627400CE"],
              q.requests)
        got = real_select(Quotes(good=[27600.0, 27400.0], suspect=[27500.0]), "29DEC26", "CE", 27000.0)
        check(f"{name}: suspect target -> 100 further out", got and got["strike"] == 27600.0, got)
        got = real_select(Quotes(good=[27400.0], unlisted=[27500.0, 27600.0]), "29DEC26", "CE", 27000.0)
        check(f"{name}: then 100 closer in", got and got["strike"] == 27400.0, got)
        got = real_select(Quotes(good=[27300.0, 27700.0]), "29DEC26", "CE", 27000.0)
        check(f"{name}: nothing beyond +/-100 of the target is used", got is None, got)
        bad = MagicMock()
        bad.multiquotes.return_value = {"status": "error", "message": "x"}
        check(f"{name}: failed quote call means no hedge", real_select(bad, "29DEC26", "CE", 27000.0) is None)

        # ---- entry order
        b = Broker(m, fills={(HEDGE, "BUY"): ("complete", 33.0), (MAIN, "SELL"): ("complete", 432.0)})
        eng = build(m, b)
        enter(eng)
        p = eng.state.position
        check(f"{name}: entry BUYS the hedge, then SELLS the main leg",
              seq(b) == [(HEDGE, "BUY"), (MAIN, "SELL")], seq(b))
        check(f"{name}: both legs recorded", p.entry_filled and p.hedge_entry_filled
              and p.entry_px == 432.0 and p.hedge_entry_px == 33.0, p)
        check(f"{name}: hedge stamped so today cannot roll it", p.last_hedge_roll_date != "")
        check(f"{name}: guard released", "position" not in eng._pending_fills)
        stop(eng)

        b = Broker(m, fills={(HEDGE, "BUY"): ("rejected", 0)})
        eng = build(m, b)
        enter(eng)
        check(f"{name}: hedge rejected -> main leg NEVER sold, flat",
              seq(b) == [(HEDGE, "BUY")] and not eng.state.position.side, seq(b))
        stop(eng)

        b = Broker(m, fills={(HEDGE, "BUY"): ("resting", 0)})
        eng = build(m, b)
        enter(eng)
        p = eng.state.position
        check(f"{name}: hedge resting -> main not sold, needs a decision",
              seq(b) == [(HEDGE, "BUY")] and p.error_state == "hedge_entry_failed", (seq(b), p.error_state))
        eng._resolve_leg_error({"action": "manual", "fill_price": 33.0})
        eng._fill_executor.submit(lambda: None).result(timeout=5)
        check(f"{name}: Manually Completed hedge -> entry continues to the main sell",
              seq(b) == [(HEDGE, "BUY"), (MAIN, "SELL")] and eng.state.position.entry_filled, seq(b))
        stop(eng)

        b = Broker(m, fills={(HEDGE, "BUY"): ("complete", 33.0), (HEDGE, "SELL"): ("complete", 32.0)},
                   place_fail={(MAIN, "SELL")})
        eng = build(m, b)
        enter(eng)
        check(f"{name}: main sell rejected -> hedge sold back, flat",
              seq(b) == [(HEDGE, "BUY"), (HEDGE, "SELL")] and not eng.state.position.side
              and not eng.state.leftover_hedges and abs(eng.state.today_realized_pnl + 65.0) < 0.01,
              (seq(b), eng.state.today_realized_pnl))
        check(f"{name}: main sell rejected -> Telegram alert", len(eng.tg) == 1, eng.tg)
        stop(eng)

        b = Broker(m, fills={(HEDGE, "BUY"): ("complete", 33.0)}, place_raise={(MAIN, "SELL")})
        eng = build(m, b)
        enter(eng)
        check(f"{name}: unclear main sell -> hedge KEPT, trader decides",
              seq(b) == [(HEDGE, "BUY")] and eng.state.position.error_state == "entry_failed"
              and eng.state.position.hedge_symbol == HEDGE, (seq(b), eng.state.position.error_state))
        eng._resolve_leg_error({"action": "cancel"})
        check(f"{name}: Cancel of that -> flat, hedge queued to sell",
              not eng.state.position.side and [h["symbol"] for h in eng.state.leftover_hedges] == [HEDGE],
              eng.state.leftover_hedges)
        stop(eng)

        b = Broker(m, fills={(HEDGE, "BUY"): ("complete", 33.0), (HEDGE, "SELL"): ("complete", 32.0)})
        eng = build(m, b)
        orig = eng._record_hedge_entry

        def force_exit_then_record(*a):
            orig(*a)
            eng._force_exit_pending = True

        eng._record_hedge_entry = force_exit_then_record
        enter(eng)
        check(f"{name}: Force Exit after the hedge fill -> main not sold, hedge sold back",
              seq(b) == [(HEDGE, "BUY"), (HEDGE, "SELL")] and not eng.state.position.side, seq(b))
        stop(eng)

        # ---- restart recovery
        b = Broker(m)
        eng = build(m, b)
        p = eng.state.position
        p.side, p.short_symbol, p.hedge_symbol, p.quantity = "CE", MAIN, HEDGE, 65
        p.hedge_entry_order_id = "H1"
        eng.client.orderstatus.return_value = {"data": {"order_status": "complete", "average_price": 33.0}}
        eng.reconcile_pending_orders()
        p = eng.state.position
        check(f"{name}: restart with hedge filled, main unsold -> flagged, nothing sold",
              p.error_state == "entry_failed" and p.hedge_entry_filled and b.orders == [], p.error_state)
        stop(eng)

        b = Broker(m)
        eng = build(m, b)
        p = eng.state.position
        p.side, p.short_symbol, p.hedge_symbol, p.quantity = "CE", MAIN, HEDGE, 65
        p.hedge_entry_order_id = "H1"
        eng.client.orderstatus.return_value = {"data": {"order_status": "rejected"}}
        eng.reconcile_pending_orders()
        check(f"{name}: restart with hedge rejected -> flat", not eng.state.position.side)
        stop(eng)

        b = Broker(m)
        eng = build(m, b)
        p = eng.state.position
        p.side, p.short_symbol, p.hedge_symbol, p.quantity = "CE", MAIN, HEDGE, 65
        eng.reconcile_pending_orders()
        check(f"{name}: restart before any order id -> the hedge is the leg in doubt",
              eng.state.position.error_state == "hedge_entry_failed", eng.state.position.error_state)
        stop(eng)

        # ---- a position from before this change keeps its old recovery
        b = Broker(m)
        eng = build(m, b)
        p = eng.state.position
        p.side, p.short_symbol, p.hedge_symbol, p.quantity = "CE", MAIN, HEDGE, 65
        p.entry_order_id, p.entry_filled, p.entry_px = "S1", True, 400.0
        p.hedge_entry_order_id = "H1"
        p.error_state, p.error_kind = "hedge_entry_failed", "terminal"
        eng._resolve_leg_error({"action": "cancel"})
        p = eng.state.position
        check(f"{name}: open short with a failed hedge is not discarded by Cancel",
              p.side == "CE" and p.entry_filled and p.hedge_symbol == "", (p.side, p.hedge_symbol))
        stop(eng)

    ok = sum(1 for p, _, _ in RESULTS if p)
    for passed, label, detail in RESULTS:
        print(f"  {'PASS' if passed else 'FAIL'}  {label}" + ("" if passed else f"  -> {detail}"))
    print(f"{ok}/{len(RESULTS)} passed")
    return 0 if ok == len(RESULTS) else 1


def test_leaps_hedge_direct():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
