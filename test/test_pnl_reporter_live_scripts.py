"""P&L push of the four live strategy scripts: a self-paced loop, one attempt.

Author 2026-11-26. The scripts pushed P&L to the /python page from a 0.8s
APScheduler interval job, and every tick that found the previous push still
running logged "Execution of job report_pnl_tick ... skipped". During a stall
of the reporting process one push could hold for 3s + 9s (timeout, then a
retry at three times it). Now:

  * PnlReporter pushes, waits pnl_tick_interval after the push finishes, and
    pushes again, so two pushes never overlap;
  * the P&L push makes one attempt with pnl_push_timeout (2s) and no retry,
    while every other local call keeps its retry;
  * a run of failed pushes logs one warning and one recovery line.

The last test is a simulation of a real stall: a local HTTP server stands in
for the reporting process, answers, stops answering for a while, then answers
again, and the real script code pushes to it through its real HTTP client.

Run: .venv/Scripts/python.exe -m pytest -p no:xdist -o addopts="" test/test_pnl_reporter_live_scripts.py -v
"""
import http.server
import importlib.util
import inspect
import io
import socket
import sys
import threading
import time
import types
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

DEPLOYED = Path(__file__).resolve().parent.parent / "strategies" / "deployed"
SCRIPTS = {
    "leaps_rsi": "Nifty_LEAPS_OptionsSell_1_20260823190000.py",
    "leaps_hamacd": "Nifty_LEAPS_HAMACD_2h_1.py",
    "oi_positional": "Nifty_OI_Positional_MonthlySell_1_20260821180000.py",
    "magical_line": "Nifty_MagicalLine_NextWeek_Hedged_Intraday_1_20261108120000.py",
}
_LOADED = {}


def _load(key):
    if key in _LOADED:
        return _LOADED[key]
    spc = types.ModuleType("_strategy_platform_client")
    spc.notify_trade_closed = lambda *a, **k: None
    spc.notify_telegram_error = lambda *a, **k: None
    spc.filter_known_fields = lambda cls, raw: {k: v for k, v in dict(raw or {}).items()
                                                if k in cls.__dataclass_fields__}
    sys.modules["_strategy_platform_client"] = spc
    name = f"pnl_live_{key}"
    spec = importlib.util.spec_from_file_location(name, DEPLOYED / SCRIPTS[key])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    _LOADED[key] = mod
    return mod


@pytest.fixture(params=list(SCRIPTS))
def m(request, monkeypatch):
    mod = _load(request.param)
    mod._PNL_PUSH_HEALTH.failures = 0
    mod._PNL_PUSH_HEALTH.since = None
    logs = {"warning": [], "info": [], "exception": []}
    for level in logs:
        monkeypatch.setattr(mod.Log, level, staticmethod(lambda msg, _l=logs[level]: _l.append(msg)))
    mod.test_logs = logs
    return mod


def _env():
    return SimpleNamespace(api_key="K", strategy_tag="SIM")


class _Ok:
    def close(self):
        pass


def test_config_values(m):
    assert m.config.pnl_tick_interval == 1.0
    assert m.config.pnl_push_timeout == 2.0


def test_pnl_push_is_one_attempt_with_its_own_timeout(m, monkeypatch):
    seen = []

    def failing(req, timeout):
        seen.append(timeout)
        raise TimeoutError("timed out")

    monkeypatch.setattr(m.urllib.request, "urlopen", failing)
    assert m.report_pnl_to_platform(_env(), 0.0, []) is False
    assert seen == [2.0], "one attempt at pnl_push_timeout, no retry"


def test_other_local_calls_keep_their_retry(m, monkeypatch):
    seen = []

    def failing(req, timeout):
        seen.append(timeout)
        raise TimeoutError("timed out")

    monkeypatch.setattr(m.urllib.request, "urlopen", failing)
    with pytest.raises(TimeoutError):
        m._post_json_local(_env(), "/python/api/strategy/SIM/errors", b"{}")
    assert seen == [3.0, 9.0]
    assert len(m.test_logs["warning"]) == 2, "default calls still log every failed attempt"


def test_a_run_of_failures_logs_once_and_recovery_once(m, monkeypatch):
    mode = {"fail": True}

    def urlopen(req, timeout):
        if mode["fail"]:
            raise TimeoutError("timed out")
        return _Ok()

    monkeypatch.setattr(m.urllib.request, "urlopen", urlopen)
    for _ in range(5):
        assert m.report_pnl_to_platform(_env(), 0.0, []) is False
    assert len(m.test_logs["warning"]) == 1
    assert "Trading is not affected" in m.test_logs["warning"][0]
    mode["fail"] = False
    assert m.report_pnl_to_platform(_env(), 0.0, []) is True
    assert m.report_pnl_to_platform(_env(), 0.0, []) is True
    assert len(m.test_logs["info"]) == 1 and "5 missed" in m.test_logs["info"][0]
    assert len(m.test_logs["warning"]) == 1


def test_http_error_reason_is_kept(m, monkeypatch):
    def urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "NOT FOUND", {},
                                     io.BytesIO(b'{"message": "Strategy not found"}'))

    monkeypatch.setattr(m.urllib.request, "urlopen", urlopen)
    assert m.report_pnl_to_platform(_env(), 0.0, []) is False
    msg = m.test_logs["warning"][0]
    assert "404" in msg
    if "except urllib.error.HTTPError" in inspect.getsource(m._post_json_local):
        assert "Strategy not found" in msg, "the server's own message must reach the log"


def test_payload_is_unchanged(m, monkeypatch):
    sent = []

    def urlopen(req, timeout):
        sent.append((req.full_url, req.data))
        return _Ok()

    monkeypatch.setattr(m.urllib.request, "urlopen", urlopen)
    positions = [{"symbol": "X", "pnl": 12.5}, {"symbol": "Y", "pnl": -2.5}]
    assert m.report_pnl_to_platform(_env(), 100.0, positions) is True
    url, data = sent[0]
    assert url.endswith("/python/api/strategy/SIM/pnl")
    import json
    body = json.loads(data)
    assert body == {"apikey": "K", "realized_pnl": 100.0, "unrealized_pnl": 10.0, "open_positions": positions}


def test_report_pnl_tick_builds_and_pushes(m, monkeypatch):
    calls = []
    monkeypatch.setattr(m, "report_pnl_to_platform", lambda env, r, o: calls.append((r, o)) or True)
    me = SimpleNamespace(env=_env(), state=SimpleNamespace(today_realized_pnl=-50.0),
                         _open_positions_for_pnl=lambda: [{"pnl": 1.0}])
    assert m.StrategyEngine.report_pnl_tick(me) is True
    assert calls == [(-50.0, [{"pnl": 1.0}])]

    def broken():
        raise KeyError("leg")

    me._open_positions_for_pnl = broken
    assert m.StrategyEngine.report_pnl_tick(me) is False
    assert m.test_logs["exception"], "a programming error building the list keeps its traceback"


def test_reporter_never_overlaps_and_paces_after_each_push(m):
    active, peak, starts, ends = [0], [0], [], []
    lock = threading.Lock()

    def push():
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        starts.append(time.monotonic())
        time.sleep(0.15)                    # longer than the interval, as in a slow push
        ends.append(time.monotonic())
        with lock:
            active[0] -= 1
        return True

    r = m.PnlReporter(push, 0.05)
    r.start()
    time.sleep(1.0)
    r.stop(timeout=1.0)
    assert not r._thread.is_alive()
    assert peak[0] == 1
    assert len(starts) >= 4
    gaps = [s - e for e, s in zip(ends, starts[1:])]
    assert min(gaps) >= 0.045, f"next push must wait the interval after the last ended: {gaps}"


def test_reporter_survives_an_exception(m):
    n = [0]

    def push():
        n[0] += 1
        raise RuntimeError("boom")

    r = m.PnlReporter(push, 0.02)
    r.start()
    time.sleep(0.3)
    r.stop(timeout=1.0)
    assert n[0] >= 3 and m.test_logs["exception"]


def test_main_wiring(m):
    src = inspect.getsource(m.main)
    import re
    assert not re.search(r"add_job\(\s*engine\.report_pnl_tick", src) and 'id="report_pnl_tick"' not in src
    assert "PnlReporter(engine.report_pnl_tick, config.pnl_tick_interval)" in src
    assert src.index("pnl_reporter.start()") < src.index("scheduler.start()")
    assert src.count("pnl_reporter.stop()") == src.count("price_stream.stop()") >= 1
    assert 'id="strategy_cycle"' in src, "the trading cycle job is untouched"


# ------------------------------------------------------------- simulation ---
class _ReportingServer:
    """Stands in for strategy_reporting on 127.0.0.1. While `stalled` is set a
    request is held for `hold` seconds without an answer, as in the 12:48 and
    13:39 stalls of 26-Nov."""

    def __init__(self):
        self.stalled = threading.Event()
        self.hold = 5.0
        self.ok_pushes, self.concurrent, self.peak = 0, 0, 0
        self.lock = threading.Lock()
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                with outer.lock:
                    outer.concurrent += 1
                    outer.peak = max(outer.peak, outer.concurrent)
                try:
                    if outer.stalled.is_set():
                        time.sleep(outer.hold)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"status": "success"}')
                    if not outer.stalled.is_set():
                        with outer.lock:
                            outer.ok_pushes += 1
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, socket.error):
                    pass
                finally:
                    with outer.lock:
                        outer.concurrent -= 1

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_simulated_stall_of_the_reporting_process(m, monkeypatch):
    srv = _ReportingServer()
    monkeypatch.setenv("STRATEGY_REPORTING_PORT", str(srv.port))
    monkeypatch.setattr(m.config, "pnl_push_timeout", 0.4)
    durations, active, peak = [], [0], [0]

    def push():
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        t0 = time.monotonic()
        ok = m.report_pnl_to_platform(_env(), 10.0, [{"symbol": "S", "pnl": 1.0}])
        durations.append((time.monotonic() - t0, ok))
        active[0] -= 1
        return ok

    r = m.PnlReporter(push, 0.1)
    try:
        r.start()
        time.sleep(0.8)                                   # normal
        before = srv.ok_pushes
        srv.stalled.set()
        time.sleep(2.0)                                   # stall
        srv.stalled.clear()
        time.sleep(1.0)                                   # recovered
    finally:
        r.stop(timeout=2.0)
        srv.close()

    failed = [d for d, ok in durations if not ok]
    assert before >= 3, "pushes landed before the stall"
    assert failed, "the stall was seen"
    assert max(failed) < 0.4 + 0.3, f"a stalled push gave up at its own timeout: {failed}"
    assert srv.ok_pushes > before, "pushes landed again after the stall"
    assert durations[-1][1] is True
    # The client never has two pushes in flight. (The server's own count can briefly show
    # 2: a request it is still holding after the client gave up, plus the next one.)
    assert peak[0] == 1
    assert len(m.test_logs["warning"]) == 1, m.test_logs["warning"]
    assert len(m.test_logs["info"]) == 1 and "working again" in m.test_logs["info"][0]
    assert not m.test_logs["exception"]
