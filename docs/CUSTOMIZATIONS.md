# Customizations vs. upstream (marketcalls/openalgo)

This document tracks every change made to files shared with upstream, so future
merges (`git merge upstream/main` into `custom-strategies`) are easier to reason
about. It does **not** cover the 5 strategy scripts under `strategies/scripts/`
— those are untracked by git entirely (not part of this repo's history) and are
maintained purely as local files; see the "Strategy scripts" section at the
bottom for what's in them anyway, since they're the bulk of the actual logic.

Repo setup: `origin` = `https://github.com/devendra2206/openalgo` (this fork),
`upstream` = `https://github.com/marketcalls/openalgo` (maintainer). All
customizations live on the `custom-strategies` branch; `main` stays a clean
mirror of upstream.

---

## RULE: hedge first, for every hedged strategy (author, 2026-11-01 and 2026-11-23)

**A short option is never open without its hedge.** This applies to every
deployed strategy that sells an option with a hedge, and to any new one.

1. **Entry:** BUY the hedge, wait until it is **confirmed filled**, and only
   then SELL the main leg. Sending both together does not satisfy this rule.
2. **No hedge, no short.** If no hedge can be found or bought, the main leg is
   not sold.
3. **Hedge roll:** BUY the new hedge, wait for its fill, then SELL the old one.
   If the new hedge cannot be bought, the old one stays.
4. **Exit:** the reverse. BUY back the short first, then SELL the hedge.
5. **An unclear order is never re-sent or assumed failed.** After a dropped
   connection the order may exist, so the hedge is kept and the trader decides.

---

## RULE: never assume, for every strategy, backtest and live script (author, 2026-12-20)

**Claude does not decide anything the author's rules do not say.**

1. **Before any code:** restate the author's rules, then list every point they
   do not cover (expiry choice, day close, candle timing, strike, lot size,
   missing data, costs). Each point needs proof from the data or a question to
   the author.
2. **Wait for a clear yes** before editing or running anything. A complaint, a
   question or silence is not a yes.
3. **Anything unverified is marked "NOT CHECKED"** and never stated as a fact.
   This includes the reason given for an error or a missing trade.
4. **An independent test shares no assumption with the code it tests.** Each
   rule is checked by a different method against the market data or the
   author's chart, on real dates that include holiday and expiry weeks.
5. **A warning from a test is investigated, never explained away.** The
   strategy is not called correct while one is open.
6. **Live scripts:** no change without the author's yes, given after seeing the
   proof.

Why: a backtest took the last expiry of each month as the monthly. For April
2025 that was the 30 April weekly, not the 24 April monthly. The checker used
the same rule, so it agreed, and its missed-trade warning was wrongly blamed on
missing data.

---

## How to sync with upstream

`main` must stay a byte-for-byte mirror of `upstream/main` at all times — it's
the fast-forward staging point, never merge into it directly, and never commit
customizations to it.

```bash
# 1. Fetch both remotes
git fetch upstream
git fetch origin

# 2. Fast-forward main to upstream/main (should ALWAYS be --ff-only;
#    if this fails, main has diverged and needs investigation first,
#    not a force-push)
git checkout main
git merge upstream/main --ff-only
git push origin main

# 3. Merge main into custom-strategies
git checkout custom-strategies
git merge main --no-ff -m "chore: merge upstream/main (via main) into custom-strategies"
```

**Expected conflicts — `frontend/dist/` only, every time.** Both branches
independently rebuild the frontend with content-hashed filenames (CI on
upstream's side, the local `commit-dist` step on this fork's side), so nearly
every asset shows up as a `rename/rename` or `modify/delete` conflict even
though nothing meaningfully differs. Resolve by taking `main`'s copy of the
whole directory wholesale — it's the latest canonical CI build, and this
fork's own `frontend/dist` on `custom-strategies` was itself just an older CI
build, not a hand-edited artifact:

```bash
rm -rf frontend/dist
git checkout main -- frontend/dist
git add -f frontend/dist   # -f required: frontend/dist is gitignored
```

**If anything OTHER than `frontend/dist/` conflicts**, stop and check it
against the "Customizations vs upstream" sections above before resolving —
that means upstream touched one of the files this fork has actually modified
(most likely `blueprints/python_strategy.py`), and the conflict needs to be
read, not just picked one side. Confirm no unexpected conflicts before
committing:

```bash
git diff --name-only --diff-filter=U   # should be empty after the dist fix
```

**Before committing the merge**, sanity-check that this fork's actual
customized files came through untouched (compare against the pre-merge tip,
not against upstream):

```bash
python -m py_compile app.py blueprints/python_strategy.py services/option_chain_service.py
git diff <pre-merge-commit> HEAD -- app.py blueprints/python_strategy.py services/option_chain_service.py
# should be empty unless upstream genuinely touched these files this time --
# see the per-file sections above for what to expect if it did
```

**If the merge touched `frontend/` at all, also actually build it — don't
rely on the merge being conflict-free as proof it's fine:**

```bash
cd frontend && npm run build
```

`py_compile` only proves the *Python* customizations still parse; nothing
above verifies the frontend customizations still typecheck against whatever
upstream's dependencies moved to. A fork-only frontend file (git conflicts
with nothing, since upstream has never touched it) can still silently break
because upstream renamed a shared dependency somewhere else entirely — see
the `react-router-dom` incident in the Frontend section below. `git diff
--stat` showing frontend/dist as the only frontend change is NOT the same
thing as the frontend actually building.

A file showing 0 lines of diff between `custom-strategies` and the
merge-base is **not actually customized** here (even if it looks
project-specific) — it was simply inherited from an earlier point in
upstream's own history, and a later upstream rewrite of it will merge in
cleanly with no conflict, silently replacing it entirely. This happened to
`CLAUDE.md` in the 2026-07-26 sync below: its detailed content (ZeroMQ bus
invariant, multi-session login guard, etc.) was never actually a fork
customization — upstream wrote it, this fork never touched it, and upstream's
later restructure (moving broker-specific detail into
`.claude/skills/broker-integration/`) replaced it wholesale, correctly. Before
assuming a big diff on a "no conflict" file is fine, grep for the specific
invariant/text you rely on in the new version — don't just trust that
"no conflict" means "nothing changed."

Finally:

```bash
git push origin custom-strategies
```

**Sync log:**
- **2026-12-22**: 322 commits from upstream (tip `3256a8b5f`, platform 2.0.4.4),
  merge commit `94c872da9`. 6 real conflicts, resolved by hand:
  - `broker/fyers/streaming/fyers_token_converter.py` -- upstream now requests
    symbol tokens in chunks (`_request_symbol_tokens`); the fork's rule (one
    symbol sent, one returned: map the HSM token to the symbol we sent) moved
    into that function.
  - `services/option_chain_service.py` -- kept the fork's separate Step 2b
    and MCX-with-embedded-expiry branch; took upstream's
    `resolve_underlying_quote(..., expiry=final_expiry)` and
    `no_underlying_future_message`.
  - `subscribers/__init__.py` -- both: the fork's
    `telegram_failure_subscriber.register(bus)` and upstream's `hear_orders()`.
  - `frontend/src/pages/python-strategy/PythonStrategyIndex.tsx` -- upstream
    rewrote the page (one row per strategy). Took its layout and put the
    fork's Total PNL figure, Force Exit, PNL, Trades, "needs attention" and
    the Today's Trades table back into the row.
  - `.claude/skills/broker-integration/SKILL.md`,
    `docs/design/31-utils-functionalities/README.md` -- kept the fork's
    HTTP/1.1 note.
  - **Upstream's security eval** now requires every route in
    `evals/security/routes.json`. Commit `6ea3539e7` lists the 14 fork
    `/python/api/strategy/...` routes, gives the seven API-key routes
    `300 per minute` (`STRATEGY_API_KEY_RATE_LIMIT`), checks the API key
    before `leg_key` in the two pending-action routes, and lists the Fyers
    feed's `_token_last_seen` as not a credential.
  - **Decision (author, 2026-12-22):** Telegram and WhatsApp stay
    failure-only, with no "new OpenAlgo version" notices.
    `test_update_check.py::test_telegram_and_whatsapp_receive_it_by_default`
    fails on purpose because of it.
  - Tests on this PC, failures not caused by the merge: `test_position_read_failure`
    (upstream has no `sahi` spec), installer and Telegram async tests (fail on
    pure upstream too), the LEAPS hedge simulations (51/72, 24/40) and
    `test_monthly_expiry_rolls_to_next_month_when_20_days_or_fewer_remain`
    (same before the merge), `theme.tokens.test.ts` (CRLF checkout) and
    frontend tests under Node 26 (run them with
    `NODE_OPTIONS=--no-experimental-webstorage`; CI uses Node 22). Not
    looked at: `test_agent_needs_you_pings`, `test_agent_no_dead_ends`.
    pytest-xdist no longer works on this suite (random parameter ids); run
    file groups in parallel processes instead.
  - Same day, commit `05b569422`: Strategy Builder's request queue gives each
    request 15 seconds (`frontend/src/lib/callQueue.ts`), after the Expiry
    list stayed empty on algodev until a full reload.
- **2026-12-06**: 76 commits from upstream (tip `4e766cb36`, platform 2.0.4.0,
  SDK `openalgo` unchanged at 2.4.1; LiteLLM 1.112.2, new `keyring`, filelock
  constraint 4.3.0; agent engines, device sign-in, Zerodha/Kotak/Angel/Fyers
  fixes). `frontend/dist/` merged with no conflicts and is identical to `main`'s.
  One real conflict, `websocket_proxy/server.py`: upstream (#2526, device
  sign-in) moved the "evict stale / create or reuse adapter" block out of
  `authenticate_client` into `_attach_adapter(client_id, user_id, broker_name)
  -> bool`, which both the API-key and the device sign-in call. Upstream changed
  nothing inside the block (checked line by line against the merge-base, with
  `return` read as `return False`), so `_attach_adapter` now holds the fork's
  version of it: the per-user `_adapter_locks` lock, `_run_blocking` around every
  `initialize()`/`connect()`, and the `[ADAPTER-LOCK]` log lines, with each of its
  11 error `return`s turned into `return False` and `return True` at the end.
  Before the test fix below, the fork's delta on the file was the same as before the merge (632 added, 201
  removed). Every other file both sides changed (`app.py`,
  `blueprints/python_strategy.py`, `services/option_chain_service.py`,
  `.sample.env`, `.gitignore`, `pyproject.toml`, `utils/db_sessions.py`,
  `frontend/src/App.tsx`, `PythonStrategyIndex.tsx`,
  `scripts/gthread_sleep_reviewed.txt`, `test/test_gthread_foundation_runtime.py`)
  keeps exactly the fork's earlier added/removed line counts. `npm ci && npm run
  build` passes. Upstream's `pyproject.toml` now also collects `strategies/test`.
  `uv` is not installed on this Windows PC; it was installed into the venv for
  `uv sync`, which removes `pytest-xdist` (not in the lock) -- reinstall it to
  run in parallel. A parallel run failed on "Different tests were collected
  between workers" (around `test_auth_resume.py`, which shares one temp
  database): run the suite in parallel with `--ignore` on that file and run it
  alone (5 passed). Result: 13,970 passed, 146 failed, 12 errors in 39 minutes.
  Every failing file was rerun alone on the merge and on a clean `main`
  worktree:
  - **Merge breakage, fixed:** upstream's new websocket tests build the proxy
    with `WebSocketProxy.__new__` and skip `__init__`, so the fork-only state
    (`_adapter_locks`, `subscription_first_held_at`, `_stale_bypass_attempts`,
    `_last_stale_symbol_warn`, `_last_stale_symbol_check`,
    `_stale_check_interval`, `_stale_tick_warn_seconds`) was missing and
    `test_websocket_device_auth`, `test_websocket_device_lifetime` and
    `test_device_auth_daily_logout` failed or hung. `WebSocketProxy` now has a
    class-level `_FORK_STATE_DEFAULTS` table and a `__getattr__` that creates
    such an attribute on first use; it runs only when a normal lookup fails,
    so a proxy built by `__init__` is unaffected. Those files now pass (49, 30,
    10), and `test_websocket_unsubscribe_contract.py` passes 62 of 62 without
    the local-only fixture edit.
  - **Same failures on `main` (upstream, not the fork):** apilog_strips_api_key
    (2), device_auth_tokens (1), flow_custom_legs (3),
    historify_custom_timeframes (2), installer_failure_routing (2),
    installer_worker_and_memory (36), mstock (4),
    pending_order_execution_service (1), rate_limits_mock (3 errors),
    rupeezy_broker (1), telegram_bot (1), telegram_charts (1),
    telegram_startup (1), tradesmart_rate_limiter (7).
  - **Pass when run alone (parallel-run noise on shared files):** agent_engines,
    broker_keys, password_reset_grants, shoonya_master_contract_guard,
    fyers_history_chunks, gthread_memory_streaming, strategy_module_signals.
  - **`test_device_auth_settings.py::test_no_code_reads_the_four_old_keys`
    hangs on this PC only:** upstream's `frontend/package.json` depends on
    `"openalgo": "file:.."`, so `npm ci` makes `frontend/node_modules/openalgo`
    a junction back to the repo root, and the test's `ROOT.rglob("*.py")`
    follows it round and round. With the junction removed the file passes (47
    in 13s); the junction was put back afterwards. Not a code fault.
  - `strategies/test`: 286 passed, 1 failed, the known
    `test_monthly_expiry_rolls_to_next_month_when_20_days_or_fewer_remain`.
- **2026-11-26**: 68 commits from upstream (tip `f83592a0b`, platform 2.0.3.6,
  SDK `openalgo` 2.0.5 -> 2.4.1, `openscript` 0.9.0). Merge-base was the previous
  upstream tip (`440dee38f`); `frontend/dist/` merged with no conflicts and is
  byte-identical to `main`'s build. 3 real conflicts, read and resolved by hand:
  - `broker/shoonya/mapping/transform_data.py` -- upstream (#2390) now sends
    SL-M as SL-LMT priced off the TRIGGER (`slm_limit_from_trigger`, refusing an
    SL-M with no trigger via `SLMOrderRefused`). Took that whole SL-M path; it
    supersedes the fork's own SL-M fallback. The fork's MARKET rules are kept on
    top: the quote must be two-sided (`bid>0 and ask>0`), one retry after
    `_MPP_QUOTE_RETRY_DELAY_SEC`, and a MARKET that could not be protected is
    refused (`RuntimeError`) instead of sent raw. Checked by hand: one-sided
    quote then good -> LMT; two bad quotes -> refused; SL-M SELL -> SL-LMT
    below the trigger. `test/test_slm_trigger_pricing_2390.py` passes.
  - `sandbox/websocket_execution_engine.py` -- the fork's only change there was
    one blank line; took upstream's feed-call queue.
  - `.claude/skills/broker-integration/SKILL.md` -- took upstream's table rows,
    kept the fork's fact that the shared httpx client is HTTP/1.1.
  Auto-merged files the fork also changes (`websocket_proxy/server.py`,
  `services/websocket_client.py`, `sandbox/execution_engine.py`,
  `sandbox/catch_up_processor.py`, `.sample.env`, `pyproject.toml`,
  `frontend/src/App.tsx`): the fork's delta against upstream is the same line
  count after the merge as before it.
  SDK 2.4.1: every SDK method the deployed scripts call still exists, and
  `openalgo.ta` (rsi, ema, sma, wma, macd, adx, supertrend) returns
  identical values to 2.0.5 on the same series.
  Tests: full suite (xdist) 10682 passed, 88 failed, 26 errors; every failing
  file re-run serially on fresh test DBs, on this branch and on a clean
  worktree of `main`. The only failures not also on `main` are the 4
  `test_subscribe_reads_depth_under_either_key_before_defaulting` cases (local
  uncommitted fixture, as before) and fork-only tests that fail with or
  without the merge: `test_leaps_hedge_roll_new_first` (its old hedge expiry,
  24-Nov, is now in the past) and
  `test_oi_weekly_monthly_simulation::test_monthly_expiry_rolls_to_next_month_when_20_days_or_fewer_remain`
  (fails on the old SDK too). Strategy simulations unchanged (OI 45/45, OI
  two-session 13/13, LEAPS 72/72, Magical Line 20/20). `npm ci && npm run
  build` passes. The gthread suite needs Linux and was not run here.
  On Windows, one xdist worker hung in a kernel file read inside
  `test_gthread_foundation_runtime.py` (the test passes alone in 13s); killing
  its launcher let the run finish.
- **2026-11-14**: 411 commits from upstream. Merge-base was the previous
  upstream tip (`e78f2edee`), so ancestry was correct and `frontend/dist/`
  merged with **no** conflicts (taken as `main`'s copy, verified identical).
  16 real conflicts, all read and resolved by hand:
  - `subscribers/telegram_subscriber.py` / `whatsapp_subscriber.py` --
    **deleted upstream**, replaced by one alert router and an `/alerts` page
    (`subscribers/alert_subscriber.py`, `services/alerts/`). The fork's
    behaviour (141d29558) is ported, not dropped:
    `services/alerts/settings.py` `defaults()` gives Telegram and WhatsApp
    **no success groups** (`_FORK_NO_SUCCESS_ALERTS_BY_DEFAULT`), and the new
    fork-only `subscribers/telegram_failure_subscriber.py` (registered in
    `subscribers/__init__.py`) sends `order.failed` / `order.modify_failed` /
    `order.cancel_failed` through `send_failure_alert()`. It obeys the
    `/alerts` Telegram on/off switch. Groups can now be switched on per
    channel from `/alerts`. `test/test_telegram_failure_alerts.py` rewritten
    for the new modules; one upstream test in `test/test_alerts_routing.py`
    changed to the fork default.
  - `blueprints/python_strategy.py` -- kept both import/global blocks; the
    start job keeps upstream's `_run_scheduled_start` wrapper plus the fork's
    `second=` stagger; the restore pass keeps upstream's
    `_start_unless_stopped_by_trader` / `MANUAL_STOP_REFUSAL` /
    `_mark_restart_failed` logic plus the fork's decide-once list and 5s
    stagger between restarts.
  - `broker/shoonya/api/data.py` -- upstream added gthread support
    (`_use_async`, `_quote_pool`). `use_async` is still asked at call time
    (`_use_async()`, not the import-time `USE_ASYNC`); under gthread the
    upstream thread pool runs, under eventlet the fork's `eventlet.GreenPool`.
  - `utils/httpx_client.py` -- took upstream's rewrite (`_BrokerClient`,
    gthread pool timeout), re-applied `http2_enabled = False` unconditionally.
  - `services/place_order_service.py` -- fork's multi-key rejection message
    plus upstream's `UNANSWERED_ORDER_MESSAGE` override.
  - `services/option_chain_service.py` -- kept the fork's structure
    (upstream only reflowed one log line).
  - `broker/fyers/api/data.py` -- took upstream's no-retry history loop
    (it already logs `s`/`code`/`message`), re-added the fork's warning for
    an `s="ok"` reply with empty candles.
  - `broker/fyers/streaming/fyers_adapter.py` -- took upstream's strict
    HSM-topic-only routing (supersedes the fork's fuzzy-match removal).
    `fyers_hsm_websocket.py` -- took upstream's merged-update parser,
    re-added the fork's `_token_last_seen` stamp and the "known topic, no
    snapshot" warning. `fyers_websocket_adapter.py` -- kept the fork's
    reconnect-thread fields and one-subscribe-call-per-symbol flush on top of
    upstream's (mode, symbol) callback registry.
  - `broker/tradesmart/api/*` -- no fork commits (stale inherited content);
    took upstream.
  - `install/install-multi.sh` -- upstream re-indented the .env block; the
    fork's `STRATEGY_REPORTING_PORT` / `ZMQ_REPORTING_PORT` lines re-added.
  - `frontend/src/api/python-strategy.ts`, `PythonStrategyIndex.tsx` --
    import lists merged. `npm ci && npm run build` (tsc + vite) passes.

  Fixes the new upstream gates and tests required (no conflict marked them):
  - `fyers_hsm_websocket.py`: the fork's `_token_last_seen` stamp moved into
    `_stamp_token_seen()`, which tolerates a parser built with `__new__`
    (upstream's test fixtures); before that every snapshot frame errored there.
  - `test/test_fyers_hsm_batch_and_unsubscribe.py`: `_enqueue_hsm_subscribe`
    now takes a `mode`, and the registry is keyed `(mode, full_symbol)`.
    `test/test_fyers_adapter_on_message_matching.py`: the two tests that
    expected original_symbol / name-overlap routing now assert the tick is
    dropped (upstream routes by HSM topic only).
  - Upstream's gthread gates: `strategy_reporting/broadcast_bridge.py` asks
    `runtime.is_monkey_patched()` at call time instead of
    `"eventlet" in sys.modules` at import, and imports eventlet only on that
    branch. `test/test_gthread_foundation_runtime.py` carries a narrow fork
    allowlist for the two `import eventlet` sites that need an eventlet API
    (Shoonya GreenPool, the bridge). The restore pass's `sleep(5)` stagger is
    recorded in `scripts/gthread_sleep_reviewed.txt`.

  Tests: every file that failed in the full run was re-run on fresh test
  databases against a clean worktree of `main`. The same 78 fail on pristine
  `main` (Windows/env: installer, openscript, tradesmart limiter, telegram
  async, `test_position_read_failure.py` KeyError 'sahi', ...). The only
  extra failures on this branch are the 4
  `test_subscribe_reads_depth_under_either_key_before_defaulting` cases; their
  fixture fix is the local, deliberately uncommitted edit of
  `test/test_websocket_unsubscribe_contract.py`. **Run the strategy-module
  tests without `-n`/xdist, or on a fresh `db/openalgo-test.db`**: workers
  sharing that file produce ~300 false "strategy named ... already exists"
  failures. `strategies/test`: 280 pass, 1 pre-existing failure.
- **2026-09-26**: 310 commits from upstream; 212 conflicts, only 27 outside
  `frontend/dist/`. **Root cause of that unusual volume: `711221cb1`
  ("chore: merge upstream/main...", 2026-09-03) has only ONE parent** — it
  was squashed rather than merged, so git had no ancestry link to upstream
  at that point. The merge-base stayed pinned at `7444559874`, making all
  316 files that sync brought in look like fork changes and re-conflict
  against upstream's newer versions. Diagnostic: `git rev-list --parents
  -n 1 <commit>` — a real merge on this branch shows two parents.
  **The trick that resolved it:** for a conflicted file, compare our blob
  against the *previous upstream tip* (`git rev-parse <oldtip>:<file>`). If
  identical, the file is pure inherited content and upstream's version can
  be taken safely — that classified 19 of the 27 immediately. For
  `websocket_proxy/server.py`, re-running the three-way merge with the true
  content ancestor instead of the broken merge-base
  (`git merge-file ours <oldtip-version> <main-version>`) produced **zero**
  conflicts where git had reported six. This commit is a proper two-parent
  merge, so content merged from here on has correct ancestry.
- **NOTE (2026-09-26): this document is out of date in places.** It
  describes `websocket_proxy/server.py` as "+15 / -3 lines"; the fork's
  actual delta there is **632 added / 201 removed** (staleness-bypass
  constants, never-ticked fast bypass, mode-switch escalation,
  ADAPTER-LOCK). 21 of the 27 real conflicts were in files this document
  does not mention at all — including `broker/kotak/*`, `broker/upstox/*`,
  `frontend/src/lib/trading/*` and several `test/` files (those turned out
  to be inherited, not customized, but the doc could not tell us that).
  Treat the per-file line counts here as indicative, not authoritative, and
  verify against git before relying on them.
- **2026-09-03**: 87 commits pulled from upstream, including issue #1737's
  fix for the exact `PROCESS_LOCK`/strategies-list-view hang this fork had
  independently diagnosed and partially patched the same day (`bcc8907aa`) —
  upstream's version (`a3e8202f9`/`6681bd7e4`) is strictly more complete
  (claim-based start/stop locking, `process.wait()` moved off the event
  loop entirely via polling, not just log cleanup) and superseded this
  fork's own fix; taken wholesale.

  Real conflicts in 4 files:
  - `blueprints/python_strategy.py` — one conflict, resolved by taking
    upstream's `stop_strategy_process()` rewrite in full (see above) and
    deleting this fork's now-dead-code tail left over from `bcc8907aa`.
  - `broker/shoonya/streaming/shoonya_adapter.py` — upstream added
    transactional unsubscribe tracking (`_pending_ws_unsubscribes`) and
    extracted `_remove_subscription_locked()`; this fork's own stale-token
    bypass fix (`535ff34cf`, `_token_last_tick`/`_token_first_subscribed_at`)
    needed porting into that new shared helper, since upstream's version
    didn't know about it. Both fixes now compose correctly.
  - `websocket_proxy/server.py` — five conflicts. `cleanup_client()`'s
    per-client teardown: took upstream's rewrite (transactional, yields to
    the event loop every 128 symbols for a 3,000-subscription teardown),
    porting this fork's `subscription_first_held_at`/`_stale_bypass_attempts`
    cleanup into `_drop_subscription_ownership()`/
    `_purge_client_subscription_ownership()`. `authenticate_client()`'s
    stale-adapter-eviction/create-or-reuse section: kept this fork's side —
    confirmed upstream's `main` has zero occurrences of `_run_blocking`
    anywhere in the file, meaning taking their side would have silently
    reintroduced the exact bug that call exists to fix (a synchronous
    `adapter.initialize()`/`.connect()` freezing the entire proxy for every
    client while one connection is being established, `8d978dd25`).
  - `frontend/package-lock.json` — regenerated via `npm install
    --package-lock-only` against the merged `package.json` rather than
    hand-resolving; came out identical to upstream's, `package.json`
    itself merged conflict-free already at `openalgo-charts: 1.9.2`.

  Two real, pre-existing bugs found and fixed while resolving conflicts
  (both predate this merge, exposed by porting upstream's new
  `test_websocket_unsubscribe_contract.py`):
  - `unsubscribe_client()`'s `is_unsubscribe_all` branch: an `UnboundLocalError`
    on a bare `mode` variable never assigned in that branch — the loop had
    been refactored to iterate upstream's new `_indexed_client_subscriptions()`
    helper (unpacking `sub_key`/`mode_label`, not `mode`) without updating
    this one leftover reference. Fixed by reading `mode` from `sub_key[2]`
    (already the exact `(symbol, exchange, mode)` tuple).
  - Both `unsubscribe_client()` branches (`is_unsubscribe_all` and specific-
    symbols): when a client was the *last* owner of a subscription, the
    real `adapter.unsubscribe()` call's response was never checked and the
    symbol was never appended to `successful_unsubscriptions` — a genuinely
    successful last-owner unsubscribe silently reported neither success nor
    failure to the caller. Fixed by delegating both branches to
    `_unsubscribe_owned_subscription()` (the same "commit only after broker
    ack" helper `cleanup_client()` already used correctly), removing the
    duplicated, buggy inline reimplementation.

  Several test files carried their own minimal `WebSocketProxy.__new__(...)`/
  `ShoonyaWebSocketAdapter.__new__(...)` fixtures (bypassing `__init__` on
  purpose, for fast unit tests) that predated upstream's new attributes
  (`_pending_ws_unsubscribes`, `subscription_first_held_at`,
  `_stale_bypass_attempts`) — updated `test_shoonya_subscribe_stale_bypass.py`,
  `test_websocket_unsubscribe_contract.py` (3 fixture sites),
  `test_flattrade_issue_1806.py` to set them.

  All Python files touched compile clean. Full suite: 4155 passed, 10
  failed, 3 errors — every one confirmed pre-existing/environmental, not a
  regression from this merge: `test_flow_custom_legs.py` (3, calendar-date
  drift in "next month" fixtures, reproduces identically on pristine
  `main`), `test_mstock.py` (4, explicitly a live-server integration test
  needing an authenticated mstock session), `test_telegram_bot.py`/
  `test_telegram_charts.py` (async-plugin config gap, files untouched by
  this merge), `test_telegram_startup.py` (`eventlet` not installed in this
  Windows dev venv — expected per this file's own "Windows/dev-machine
  testing has no eventlet installed at all" note), `test_rate_limits_mock.py`
  (3 errors, missing `api` pytest fixture, file untouched by this merge).
- **2026-08-30**: 85 commits pulled from upstream. Only `frontend/dist/`
  conflicted (the routine content-hash rename/rename set) — resolved by
  taking `main`'s copy wholesale. Every customized file (`app.py`,
  `blueprints/python_strategy.py`, `services/option_chain_service.py`,
  `services/websocket_client.py`, `sandbox/websocket_execution_engine.py`,
  `websocket_proxy/server.py`, `broker/shoonya/streaming/shoonya_adapter.py`,
  `broker/shoonya/api/data.py`, `broker/fyers/streaming/fyers_websocket_adapter.py`,
  `broker/fyers/streaming/fyers_adapter.py`, `CLAUDE.md`) came through with a
  0-line diff against the pre-merge tip, except `app.py`: upstream renamed
  its own `strategy_bp` to `strategy_module_bp` (a new Strategy Module
  system replacing the old `blueprints/strategy.py`/`database/strategy_db.py`)
  and added a new `watchlist_bp` — purely additive/orthogonal, this fork's
  `python_strategy_bp` CSRF exemptions (including `api_complete_force_exit`)
  untouched.

  All 78 changed Python files compile clean. Full suite: 3749 passed, 36
  failed, 9 errors, 40 skipped, 1 xfailed — every failure/error traced to
  one of three causes, not a regression from this merge: (1) a pre-existing
  environment gap reproducing identically on the pre-merge commit in a
  throwaway `git worktree` (email/mstock/portfolio/telegram/websocket
  async-plugin gaps, 2 OI-simulation cases,
  `test_rate_limits_mock.py`/`test_websocket_service.py` — the same set
  documented in the 2026-08-29 entry below); (2) confirmed test flakiness
  reproducing on both branches (`test_precompress_assets.py`'s
  `os.urandom()`-based compressibility check — different specific test
  fails from run to run on both the pre- and post-merge tip); (3) a new
  upstream feature's test-isolation artifact (`test_watchlist_db.py`, all
  14 failures — every one of its 16 tests passes standalone/as a whole
  file, only fails amid full-suite ordering pollution from some earlier
  test's leftover shared state; the underlying watchlist code itself is
  correct).
- **2026-08-29**: 303 commits pulled from upstream (by far the largest sync
  to date — previous max was 39; `main` had not been synced since 2026-08-04).
  Real conflicts (beyond the routine `frontend/dist/` set) in 10 files:
  `.claude/skills/broker-integration/SKILL.md` (doc text — kept this fork's
  more specific HTTP/2-disabled note, took upstream's updated usage counts),
  `broker/shoonya/database/master_contract_db.py` (both sides independently
  fixed the same NFO/BFO placeholder-row bug — merged to use upstream's
  shared `drop_incomplete_rows()` helper with this fork's fuller
  `required=("brsymbol","name","instrumenttype")` tuple, keeping both the
  DRY refactor and the extra defensive check), `broker/shoonya/api/data.py`
  (adopted upstream's `EODChartData`-based daily-candle fetch wholesale,
  removing this fork's `_get_daily_from_intraday()` 5m-aggregation
  workaround entirely — see "Never derive a daily candle from another
  interval" below; kept this fork's independent eventlet/GreenPool/
  quote_suspect fixes), `broker/shoonya/streaming/shoonya_adapter.py`
  (upstream generalized this fork's own token-keyed O(1) subscription index
  to a scrip-keyed one, matching the file's own issue #1732 anti-collision
  invariant — adopted upstream's indexing, kept this fork's
  `_token_last_tick`/`_token_first_subscribed_at` staleness-bypass state
  layered on top), `services/option_chain_service.py` (upstream generalized
  MCX's no-spot handling to a broader `NO_SPOT_EXCHANGES` set covering
  currency segments too, via near-month-future auto-resolution — kept this
  fork's MCX+embedded-expiry special case, which trusts the caller's exact
  futures symbol, ahead of upstream's auto-resolution in the if/elif chain,
  since MCX options and futures expiries can differ and the auto-resolved
  near-month future isn't always the right anchor), `sandbox/websocket_execution_engine.py`
  and `services/websocket_client.py` (upstream extracted this fork's
  eventlet-real-lock pattern into a new shared `utils/real_threading.py`
  module — adopted it, deleting the now-redundant local inline copies;
  `_run_coroutine_and_wait()` also replaced by upstream's `_run_on_loop()`,
  which achieves the same fix without ever creating a
  `concurrent.futures.Future`, backed by a substantially more rigorous
  test — `test/test_eventlet_cross_thread_locks.py` reproduces the crash
  under a genuine eventlet hub in a subprocess; this fork's narrower
  `test_websocket_client_bridge.py` removed as redundant),
  `restx_api/data_schemas.py` + `restx_api/option_chain.py` (purely additive
  on both sides — this fork's `with_quotes` alongside upstream's new
  `with_greeks`/`interest_rate`, both kept), `frontend/src/api/python-strategy.ts`
  (purely additive type imports, both kept).

  **Never derive a daily candle from another interval — use the broker's own
  daily endpoint.** The `broker/shoonya/api/data.py` conflict above was
  investigated at length beforehand (this fork's `_get_daily_from_intraday()`
  aggregated 5m TPSeries candles into daily bars because Shoonya's own daily
  endpoints were once unreliable). Live testing against the production
  broker session found BOTH the old 5m-aggregation approach and a fresh
  direct `EODChartData` call could return incorrect/inconsistent values for
  very recent days (data still settling on the broker's side) — but a
  derived daily candle inherits whatever unreliability its source interval
  has, plus adds its own aggregation-bug surface, so deriving is strictly
  worse than asking the broker's own dedicated daily endpoint directly.
  Adopted upstream's `EODChartData`-based `get_history("D", ...)` for this
  reason, not because the original 5m-aggregation bug was ever conclusively
  reproduced.

  **Two additional real fixes found only by running the full test suite**
  (neither showed up as a git conflict — both files auto-merged cleanly but
  landed on an internally-inconsistent state):
  - `test/test_shoonya_subscribe_stale_bypass.py` — its `_make_adapter()`
    fixture still built the OLD token-keyed `_token_to_cids` index; updated
    to build `_scrip_to_cids`/`_token_to_scrips` matching the adapter's new
    scrip-keyed design (see above). All 9 tests pass again.
  - `broker/tradesmart/api/rate_limiter.py` + `broker/tradesmart/api/data.py`
    — landed on upstream's OLDER two-budget revision (separate quote/general
    gates) while `test/test_tradesmart_rate_limiter.py` had already landed on
    upstream's NEWER single-budget revision (their own docstring: "An earlier
    revision assumed /GetQuotes had been raised to 100/sec and was exempt
    from the per-minute allowance; live logs disproved both"). Confirmed by
    directly loading upstream `main`'s own two files together that this
    mismatch exists in upstream's `main` branch itself, not just in this
    merge — their test calls `_reserve_slot()` with no arguments against an
    implementation requiring 4. Rewrote `rate_limiter.py` to the single-budget
    model the test (and upstream's own stated, evidence-based understanding)
    expects, and updated `data.py`'s one dependent `max_workers` sizing call
    from the removed `TRADESMART_QUOTE_MAX_PER_SECOND` to
    `TRADESMART_MAX_PER_SECOND`.

  Full verification: every changed Python file compiles
  (`py_compile`, 395 files); full test suite run twice (before and after the
  two fixes above) with every remaining failure individually confirmed
  pre-existing by running the identical test against the pre-merge commit in
  a throwaway `git worktree` (email/mstock/portfolio/telegram/websocket
  async-plugin gaps, two `test_oi_weekly_monthly_simulation.py` cases, and
  the manual-script false positives in `test_rate_limits_mock.py`/
  `test_websocket_service.py` — none touch anything this merge changed);
  `test/test_pending_order_execution_service.py::test_only_pilot_brokers_ship_gtt_modules`
  updated for upstream's legitimate GTT broadening to angel/fyers/upstox
  (was Dhan/Zerodha only); frontend rebuilt clean after `npm install` picked
  up an already-bumped `openalgo-charts` 1.0.28→1.8.2 (unrelated to this
  merge — `package.json` already specified 1.8.2 before it started, `node_modules`
  was just stale) and `frontend/dist/` recommitted from that fresh build
  rather than upstream's own CI copy.
- **2026-08-04**: upstream/main fast-forwarded and merged into
  `custom-strategies`, zero conflicts including `frontend/dist/`. Merge
  itself was clean and fully verified against every customized *Python*
  file (0-line diff or reviewed-benign additive change on all of them, full
  test suite passing) — but the frontend was never actually built as part
  of that verification, only diffed. Days later, `npm run build` failed on
  the server: `PythonStrategyPnl.tsx`/`PythonStrategyTrades.tsx`/
  `PythonStrategyErrors.tsx` (fork-only files, see "New files" below) still
  imported from `react-router-dom`, which upstream had renamed to
  `react-router` at an earlier sync. Fixed by updating the three imports;
  root-caused and added the missing `npm run build` verification step to
  this procedure (see "Before committing the merge" above) so a fork-only
  frontend file rotting against a renamed dependency gets caught before
  push, not after a server rebuild days later.
- **2026-07-29**: 39 commits pulled from upstream (broker funds/order-API
  fixes across Angel/Dhan/Kotak/Upstox/Zerodha, Kotak order-streaming
  adapter, Strategy Builder payoff audit, frontend `frontend/dist` rebuild).
  Zero conflicts, including `frontend/dist/` — git resolved it automatically
  this time. Confirmed via `git log upstream-old..upstream-new -- <file>`
  that upstream touched none of this fork's customized core files
  (`app.py`, `blueprints/python_strategy.py`,
  `services/option_chain_service.py`, `services/websocket_client.py`,
  `sandbox/websocket_execution_engine.py`, `websocket_proxy/server.py`,
  `broker/fyers/streaming/fyers_websocket_adapter.py`) or `CLAUDE.md` in
  this batch — 0-line diff against the pre-merge tip on all of them,
  compiling clean, and this fork's full test suite (29 tests) still passing
  post-merge.
- **2026-07-26**: 22 commits pulled from upstream (skills additions, broker
  fixes, dependency bumps, `CLAUDE.md` restructure). Zero conflicts outside
  `frontend/dist/`. Verified `app.py`/`blueprints/python_strategy.py`/
  `services/option_chain_service.py` unchanged (0-line diff) and compiling
  clean post-merge; verified the ZeroMQ-bus and multi-session-login
  invariants survived `CLAUDE.md`'s restructure (moved, not dropped).

---

## Test Cases

Regression tests for anything touching the deployed strategy scripts live
under **`strategies/test/`** (a second `testpaths` entry in
`pyproject.toml`, alongside the top-level `test/` used for everything
else) — run either with `uv run pytest strategies/test/` or just
`uv run pytest`, which picks up both locations automatically.

| File | Covers |
|---|---|
| `strategies/test/test_strategy_pnl_executor.py` | Dedicated `_pnl_executor` isolation from `_fill_executor`, reduced thread stack size, periodic error re-push (`_repush_active_errors`), `report_pnl_tick`'s staleness threshold |
| `strategies/test/test_ws_stale_threshold.py` | `_current_ws_stale_threshold()`'s post-open grace window (widened threshold 09:15-10:00, normal threshold otherwise) |
| `strategies/test/test_candle_boundary_refresh.py` | `_current_candle_boundary()`/`_candle_key_boundary()`, `get_signal()`'s cache-based refresh dispatch, and a full simulated one-day session confirming the fetch-count reduction |

Core-code (non-strategy-script) regression tests stay in the top-level
`test/` directory as usual, e.g.:
- `test/test_eventlet_cross_thread_locks.py` — upstream's real-eventlet-hub
  regression suite covering the same `services/websocket_client.py` cross-
  thread bridge class of bug this fork found independently (see the
  `services/websocket_client.py` section below); superseded this fork's own
  narrower `test_websocket_client_bridge.py` (removed) during the 2026-08-29
  upstream sync, once `_run_coroutine_and_wait` was replaced by upstream's
  `_run_on_loop` (same contract, no `concurrent.futures.Future` at all)
- `test/test_fyers_reconnect.py` — the Fyers adapter's non-blocking
  background reconnect

These two sets are loaded by different script-import helpers
(`strategies/test/*` loads a deployed script by file path via
`importlib.util.spec_from_file_location`, working around the `openalgo`
package-name collision described in each file's own
`_ensure_real_openalgo_sdk_loaded()` docstring; `test/*` imports core
modules normally) — keep new strategy-script tests in `strategies/test/`
and new core-code tests in `test/`, matching what they exercise.

---

## `app.py` (+21 lines)

One addition: a CSRF exemption for the new Force Exit completion endpoint,
following the exact pattern already used for the other subprocess-facing
endpoints (`api_push_pnl`, `api_push_leg_error`, etc.):

```python
csrf.exempt(app.view_functions["python_strategy_bp.api_complete_force_exit"])
```

Low conflict risk — it's a single appended line next to an existing block of
similar exemptions.

---

## `blueprints/python_strategy.py` (+543 / -17 lines — largest change)

All additions are new module-level state and new route handlers on the
existing `python_strategy_bp` Blueprint; nothing pre-existing was rewritten
(hence the small `-17`, mostly whitespace/import adjustments).

**New in-memory state** (all in-memory only, same durability tier as the
pre-existing `STRATEGY_CONFIGS`/`RUNNING_STRATEGIES` — repopulated by the
strategy subprocess's next push after any Flask restart):
- `STRATEGY_PNL` / `STRATEGY_PNL_LOCK` — last-pushed PnL snapshot per strategy
- `STRATEGY_ERRORS` / `STRATEGY_ERRORS_LOCK` — legs currently in error mode
- `STRATEGY_ACTIONS` / `STRATEGY_ACTIONS_LOCK` — pending Retry/Cancel/Manual actions
- `STRATEGY_FORCE_EXIT` / `STRATEGY_FORCE_EXIT_LOCK` — pending Force Exit requests

**New SSE broadcast helpers:** `broadcast_pnl_update`, `broadcast_error_update`
(reuse the existing `_broadcast_sse`/`SSE_SUBSCRIBERS` plumbing, just a
different `"type"` field on the payload).

**New endpoints** (all under `/python/api/strategy/<id>/...`):

| Endpoint | Caller | Purpose |
|---|---|---|
| `POST /pnl` | subprocess (API key) | Push a live PnL snapshot |
| `GET /pnl` | browser (session) | Read last snapshot for page load |
| `POST /errors` | subprocess (API key) | Push/clear a leg's error state |
| `GET /errors` | browser (session) | List legs in error mode |
| `GET /pending_action` | subprocess (API key) | Poll for a Retry/Cancel/Manual decision |
| `POST /pending_action/ack` | subprocess (API key) | Confirm an action was consumed |
| `POST /action` | browser (session) | User submits Retry/Cancel/Manual from the UI |
| `GET /executions` | browser (session) | List execution runs for the Trades dropdown |
| `GET /trades` | browser (session) | Read `trades_{id}.csv` + open legs, optionally filtered by run |
| `POST /force_exit` | browser (session) | Request a full force-close + stop |
| `GET /force_exit` | subprocess (API key) | Poll whether force exit was requested |
| `POST /force_exit/complete` | subprocess (API key) | Report all-flat; triggers the actual process stop |

**New helpers:** `_empty_pnl_snapshot`, `_read_trade_log_rows`.

This is the file most likely to see upstream churn (it's an actively developed
blueprint) and the biggest diff — expect merge conflicts here more than
anywhere else. If a conflict shows up, it's almost always because upstream
added/changed something in the *existing* start/stop/schedule endpoints above
or below where these new ones were inserted — the new endpoints themselves are
additive and shouldn't semantically conflict with anything upstream does.

**2026-08-05 — superseded by `strategy_reporting/` (see its own section
below), a bigger change than the same-process file-split originally
discussed here.** Root cause: `/traffic/api/stats` (57 sequential SQLite
queries) blocked the single gunicorn+eventlet worker long enough that
strategy subprocesses' PnL/error/pending-action/force-exit reporting calls
timed out — confirmed live even on a strategy script with the best available
client-side isolation, proving a same-process file split alone (which only
reduces future merge diff size, not runtime coupling) wouldn't have fixed
the actual incident. `strategy_reporting/` runs these routes in a genuinely
separate OS process instead. **This file (`blueprints/python_strategy.py`)
itself received ZERO changes as part of that work** — deliberately, per the
"file most likely to see upstream churn" note above; `strategy_reporting/`
relays every other `/python/*` request straight through to this file
unchanged, and reaches its still-in-process `broadcast_*`/
`stop_strategy_process` functions via a new ZMQ bridge rather than an
import. So the merge-conflict profile documented above is completely
unaffected either way.

**2026-07-30 follow-up — stagger multiple strategies' auto-start so they
don't all subscribe to shared symbols in the same instant.** Companion fix
to `websocket_proxy/server.py`'s stale-bypass work above: confirmed in
production that several strategies auto-starting together (either the daily
scheduled cron firing for strategies sharing an `hour:minute` start_time, or
a core app restart re-launching every previously-running strategy) each
independently subscribe to the same shared symbols (e.g. `NIFTY.NSE_INDEX`)
on the SAME single-user broker adapter connection at nearly the same
instant — exactly the condition behind the `NIFTY.NSE_INDEX` staleness
incidents, and it recurs every trading day at market open, not just during
manual restarts.

Two call sites, two mechanisms:
- `schedule_strategy()` (the daily cron path): new `_stagger_offset_seconds()`
  gives each strategy a deterministic `second` offset (0s, 5s, 10s, ... by
  sorted `strategy_id` position) added to its `CronTrigger`, so strategies
  sharing an `hour:minute` start_time fire a few seconds apart instead of in
  the same second.
- `restore_strategy_states()` (the core-restart recovery path): a plain
  `sleep(5)` between each back-to-back subprocess restart in the loop — but
  only between restarts, never before the first, so the common
  single-strategy-restart case is unaffected.

A few seconds' stagger is immaterial for entry timing but enough that
concurrently-launched strategies are much less likely to land in the same
instant (or the same 0.15s Fyers HSM batch window,
`fyers_websocket_adapter.py`'s `HSM_BATCH_DELAY_SEC`) every trading day.

Covered by 6 new tests in `test/test_python_strategy_edge_cases.py`
(offset determinism/ordering, `CronTrigger.second` wiring, and the
sleep-between-not-before-first behavior via a monkeypatched `sleep`).

---

## `strategy_reporting/` (new package, fork-only, 2026-08-05)

**Why:** `/traffic/api/stats` runs ~57 sequential SQLite queries per call
(`NullPool` — a fresh connection per query). Under gunicorn+eventlet, which
only yields at monkey-patched socket I/O (not SQLite/file I/O), that
endpoint blocks the single worker for its full multi-second duration —
during which strategy subprocesses' own loopback reporting calls
(`report_pnl_to_platform`, `check_pending_action`, `check_force_exit`, etc.)
timed out, confirmed live in production even on a strategy script that
already had the best available client-side isolation (a separate
APScheduler job, backgrounded platform calls). A same-process fix (reducing
that one endpoint's query count) removes the specific trigger; it doesn't
protect against the next slow endpoint. The user chose the structural fix.

**What it is:** a genuinely separate OS process
(`strategy_reporting/server.py`, spawned from `app.py` exactly like
`websocket_proxy/app_integration.py`'s `_spawn_websocket_subprocess()` —
same `subprocess.Popen`/`atexit`/SIGTERM→SIGKILL shape), running a plain
threaded WSGI server (`werkzeug.serving.run_simple(..., threaded=True)`,
deliberately not eventlet — no Socket.IO involvement in this process, so
eventlet's usual justification doesn't apply, and plain OS threads mean
nothing that ever blocks the main gunicorn worker can affect this one).

It implements locally (own DB tables, own dual auth — API-key for
subprocess calls via `database.auth_db.verify_api_key`, session-cookie for
browser calls via `utils.session.check_session_validity` configured with
the same `APP_KEY` so it validates the identical signed cookie) exactly the
routes that were actually timing out: PnL push/read, leg-error push/read,
pending Retry/Cancel/Manual actions, Force Exit request/poll/complete, and
trade/execution/PnL history reads. **Everything else under `/python/*`**
(start/stop/schedule/upload/CRUD, logs, status, the SSE stream itself) is
relayed unchanged to the unmodified main process — see the
`blueprints/python_strategy.py` section above for why that file was
deliberately left untouched rather than migrated. One nginx rule
(`location /python { proxy_pass http://127.0.0.1:8766; }` — see
`install/install.sh`/`install/install-multi.sh`) routes the whole `/python`
prefix here; the subprocess does the local-vs-relay dispatch internally.

**New shared state:** `database/strategy_reporting_db.py` — `StrategyPnl`,
`StrategyLegError`, `StrategyPendingAction`, `StrategyForceExit` tables in
the same `openalgo.db` (via `create_db_engine()`, matching
`database/scalping_db.py`'s precedent — no separate DB file needed for this
amount of state). Replaces what used to be in-process dicts
(`STRATEGY_PNL`/`STRATEGY_ERRORS`/`STRATEGY_ACTIONS`/`STRATEGY_FORCE_EXIT`
in `blueprints/python_strategy.py`) — those dicts' *code* in
`blueprints/python_strategy.py` is untouched (unreachable dead weight from
nginx's perspective, harmless, not worth the diff to remove) since that
file was never edited.

**New ZMQ bus** (`ZMQ_REPORTING_PORT`, default 5565, see `CLAUDE.md`'s
ZeroMQ bus section) so the new subprocess can tell the main process to (a)
broadcast a live SSE update via the still-unchanged `broadcast_pnl_update`/
`broadcast_error_update`/`broadcast_trade_update`/`broadcast_status_update`
functions, or (b) actually stop a strategy's OS process after a completed
Force Exit via the still-unchanged `stop_strategy_process` — both called
from `strategy_reporting/broadcast_bridge.py` (runs inside the main
process, started from `app.py`) rather than imported into the new
subprocess, since only the main process holds the actual Popen handle /
SSE subscriber list.

**2026-08-05 follow-up — the receive loop must NOT be a genuine OS thread
under eventlet.** Shipped first with this fork's usual
`eventlet.patcher.original("threading")` escape hatch, matching every
other "needs a real blocking loop" case in this codebase
(`services/websocket_client.py`, `sandbox/websocket_execution_engine.py`).
Wrong here specifically: unlike those cases, this loop's whole job is to
call back INTO code (`broadcast_*`) that touches `SSE_SUBSCRIBERS`' `queue.Queue`
objects and `SSE_LOCK` — the eventlet-monkey-patched primitives, since the
whole gunicorn process is patched. Signaling those from a genuine,
unpatched OS thread is the exact `greenlet.error: Cannot switch to a
different thread` class of bug already fixed in
`services/websocket_client.py`'s `_run_coroutine_and_wait` (production
incident, 2026-07-29) — except here it didn't crash, it silently degraded:
observed in production as "PnL/trade price updating, just very slowly."
A foreign thread's `queue.put()` can leave the SSE generator's
`q.get()` without a notification eventlet's hub actually acts on, so the
update only surfaces once something else gives the hub a reason to poll
(worst case, `api_strategy_events`' own 30s heartbeat cycle).

Fixed: under eventlet, the receive loop runs as a genuine `eventlet.spawn()`
green thread, not an OS thread — only the individual blocking `socket.recv()`
call leaves the green world, via `eventlet.tpool.execute()` (eventlet's own
documented, hub-safe bridge for "one blocking call on a background native
thread, result handed back to the calling greenlet"). Everything
downstream, including every `broadcast_*` call, runs on the calling
greenlet — safe by construction, no cross-thread signaling into
eventlet-patched primitives at all. Outside eventlet (this fork's own
Windows/dev-machine testing has no `eventlet` installed at all) there's no
greenlet/native-thread split to worry about, so the original real-OS-thread
approach is kept for that path. Caught by a synthetic SSE relay latency
test before understanding the root cause — worth remembering the test
initially pointed at the wrong layer (the relay itself, which turned out
to already be fast) before the actual cross-thread signaling bug was
found by re-reading this exact class of fix already on record in
`services/websocket_client.py`.

**Strategy scripts** (`strategies/deployed/*.py`, all 7): `_post_json_local`/
`_get_json_local` retarget from `openalgo.sock`/`FLASK_PORT` to
`STRATEGY_REPORTING_PORT` (default 8766, TCP loopback only — no Unix socket
for this component, see `server.py`'s `main()` for why) for exactly the 6
reporting calls. The now-unused `_UnixHTTPConnection` class was removed
from all 7 (confirmed dead — see `strategies/deployed/AUTHORING_CHECKLIST.md`).

**Known gap:** Docker deployment (`install/install-docker.sh`) uses
Docker Compose service names as nginx upstream targets and has no
`docker-compose.yml` checked into this repo (generated by the install
script) — adding `strategy_reporting` there needs its own container/service
definition this work didn't attempt, since it couldn't be validated without
a real Docker environment. Direct/systemd installs (`install.sh`,
`install-multi.sh`) and this fork's own `update-custom.sh` are fully
covered.

---

## `install/update-custom.sh`: last step prunes database backups (2026-11-14)

Upstream's `update.sh` copies every database into `db/backup_YYYYmmdd_HHMMSS`
on each run and never removes one. On the production server 90 of them had
reached ~33 GB of a 72 GB disk (the live databases were 1.2 GB).

The wrapper's last step, `[6/6]`, now runs after everything else, including
the restart reminder. It deletes backup folders older than 7 days
(`BACKUP_KEEP_DAYS`).
- The age is read from the timestamp in the folder name, not from file times.
- The newest timestamped backup (the one this run just made) is always kept,
  whatever its age.
- A `backup_*` folder whose name does not match `backup_YYYYmmdd_HHMMSS` is
  never touched.

It prints how many folders it removed and kept, then the disk usage. Tested
on fake folders for three cases: a mix of old and recent backups; only old
ones, where the newest is kept; and none at all.

---

## `services/option_chain_service.py` (+27 / -12 lines)

Predates this session's Force Exit/PnL work (from an earlier customization
pass for MCX support). Two related fixes in `get_option_chain`:

1. **`expiry_date` now wins over `embedded_expiry`**, not the other way round.
   `expiry_date` is a required caller-supplied param; for MCX the `underlying`
   passed in is the *futures* symbol (its embedded expiry is the futures
   expiry, e.g. 19-AUG), which can differ from the *options* expiry the caller
   actually asked for (e.g. 17-AUG). Silently letting the embedded expiry win
   broke MCX option chains. Harmless for NFO/BFO where both values are
   normally identical anyway.

2. **MCX quote-symbol fix:** for MCX with an embedded expiry, keep the
   caller's exact futures symbol as the quote anchor instead of reducing to
   `base_symbol` (the NFO/BFO behavior). MCX commodities have no bare
   quotable spot/index the way NIFTY/SENSEX do — quoting the bare
   `"CRUDEOIL"` name fails with "Symbol not found."

Low conflict risk unless upstream touches the same ~15 lines of
`get_option_chain`'s expiry/quote-symbol resolution logic.

---

## `services/websocket_client.py` (+12 / -1 lines, plus a 2026-07-29 follow-up)

One-line fix (plus comment) to a real production crash: `self.lock` was a
plain `threading.Lock()` — under gunicorn's eventlet worker that's a
greenlet-cooperative lock, valid only within the hub's single OS thread. But
this file already runs its asyncio event loop on a genuine separate OS thread
via `_original_threading.Thread` (the existing `eventlet.patcher.original`
escape hatch, used because `asyncio.new_event_loop()` can't run inside a
green thread) — and `_handle_message()`, which only ever executes inside
that real thread, acquired the same `self.lock` that `subscribe()`/
`unsubscribe()` acquire from ordinary eventlet-green Flask-request code.
Acquiring/releasing a greenlet-cooperative lock across that real-vs-green OS
thread boundary crashes with `greenlet.error: Cannot switch to a different
thread` — observed taking down the Sandbox engine's position-feed
subscription path (`sandbox/websocket_execution_engine.py`) in production.
Fix: `self.lock = _original_threading.Lock()` — a genuine OS-native lock has
no greenlet affinity and works from either side.

Low conflict risk — a single-line change plus a comment block, isolated to
`__init__`.

**2026-07-29 follow-up — a second, distinct instance of the same crash
class, this time inside a third-party primitive we can't directly patch:**
`subscribe()`, `unsubscribe()`, and `unsubscribe_all()` each called
`asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout=N)`
directly from the calling side to get the result of a coroutine running on
the loop's real OS thread. `run_coroutine_threadsafe()`'s returned
`concurrent.futures.Future` uses the same eventlet-patched `threading`
module as everywhere else in the process for its internal
Condition/Lock — resolving it from the loop's real thread while a greenlet
blocks in `result()`'s wait crashes with the identical `greenlet.error:
Cannot switch to a different thread`. Confirmed in production, 2026-07-29:
fired 9 times in a single session (`journalctl -u openalgo.service | grep
-c "Cannot switch to a different thread"`), each immediately after a
`subscribe()`/`unsubscribe()` call (e.g. right after
`sandbox/websocket_execution_engine.py`'s `Position feed: subscribing
NFO:...`/`BFO:...` log lines) — and directly responsible for two live
option legs never receiving a single WS tick for 45+ minutes that day
despite ~20 full PriceStream reconnects, since the crash fires unhandled
inside eventlet's hub (outside any try/except, never reaching
`log/errors.jsonl`) and can leave the hub's timer/semaphore bookkeeping in
a bad state for whatever else is running at that moment.

Fix: new `_run_coroutine_and_wait()` helper never touches the
`concurrent.futures.Future` itself from the calling thread. Its
`add_done_callback` runs on the loop thread (real OS thread, safe) when the
coroutine finishes — reads the result there, and signals completion via a
genuine `_original_threading.Event` (no greenlet/thread affinity, safe from
either side) that the calling thread waits on instead. `disconnect()`'s own
`run_coroutine_threadsafe()` call was untouched — it's fire-and-forget,
never calls `.result()`, so it was never affected. Covered by
`test/test_websocket_client_bridge.py`.

**2026-08-29 upstream sync — superseded by `_run_on_loop`.** Upstream
independently arrived at the same fix (no touching the Future from the
calling thread) via a cleaner route: `call_soon_threadsafe` schedules a
plain wrapper coroutine directly, so no `concurrent.futures.Future` is ever
created at all (`_run_coroutine_and_wait`'s `add_done_callback` dance is
unnecessary once that Future never exists). Same contract (timeout still
real, exceptions still propagate), backed by a substantially more rigorous
test — `test/test_eventlet_cross_thread_locks.py` reproduces the crash
under a genuine eventlet hub in a subprocess rather than asserting against
a real-but-eventlet-free asyncio loop. Adopted `_run_on_loop` wholesale
during the merge; `test/test_websocket_client_bridge.py` removed as
redundant.

---

## `websocket_proxy/server.py` (+15 / -3 lines)

Fixes an asymmetry in `subscribe_client()`: unlike `unsubscribe_client()`
(which already refcounts via `self.subscription_index` and only calls
`adapter.unsubscribe()` for the *last* client on a symbol), `subscribe_client()`
called `adapter.subscribe()` unconditionally for *every* client's request,
even when another client already held that exact `(symbol, exchange, mode)`
live. Several broker adapters (e.g. `broker/zerodha/streaming/zerodha_adapter.py`'s
`subscribe()`) unconditionally re-enqueue a fresh subscribe on every call
regardless of whether the token is already streaming — so a redundant
re-subscribe from one client (e.g. a strategy process's routine reconnect)
could reset/interrupt that symbol's tick delivery for every *other* client
already subscribed to it. This matters here specifically because multiple
independently-running strategy processes commonly share the same underlying
symbols (all 5 NIFTY/SENSEX scripts subscribe to `NIFTY.NSE_INDEX`, for
example) via one pooled broker adapter per user. Fix mirrors the existing
refcount check in reverse: skip the adapter call when
`self.subscription_index` already has a subscriber for that key.

Low conflict risk — an isolated ~15-line change inside one method's loop
body; only conflicts if upstream also touches `subscribe_client`'s
subscribe-vs-index-update ordering.

**2026-07-30 follow-up — the refcount skip above is permanent and
unrecoverable once the underlying broker-level subscription itself goes
bad.** Confirmed in production: Batman and Combined both independently
subscribe to `NIFTY.NSE_INDEX`; a fresh manual `/websocket/test` subscribe to
the same symbol got live ticks (ruling out a broker outage), yet both
strategies retried their own unsubscribe/resubscribe cycle every 15-30s for
7+ minutes straight with zero recovery. Root cause: each one's resubscribe
attempt saw the OTHER's still-present bookkeeping entry in
`subscription_index` and got silently skipped by the fix above — neither
could ever force a real `adapter.subscribe()` call, because "someone already
holds this" was being trusted as proof the feed was healthy, with no check
that data was actually still flowing. (Two earlier, narrower theories —
Fyers' batch-subscribe token/symbol mixing, and a dead-code `unsubscribe_symbols()`
never clearing stale HSM mappings — were investigated and fixed first, see
the `broker/fyers/streaming/` section below, but turned out not to be the
operative cause of *this* specific incident: proxy-level `DEBUG-TEMP` logging
showed zero real adapter-level subscribe/unsubscribe calls firing at all
during the stale window, meaning the Fyers-layer fixes were never even being
exercised.)

Fix: new `_is_subscription_genuinely_stale()` — a symbol currently held by
another client is only trusted as healthy if `last_message_time` shows a
tick within `REDUNDANT_SUBSCRIBE_STALE_BYPASS_SEC` (30s). New
`subscription_first_held_at` dict (set when a sub_key transitions from
unheld to held, cleared alongside `subscription_index` in all three places
it goes back to empty — `unsubscribe_client`'s two branches and
`cleanup_client`) lets this distinguish "just subscribed, too early to
judge" from "held a long time with zero ticks ever," treating both
"never ticked" and "used to tick, now silent" as equally stale. When stale,
the skip is bypassed and a real `adapter.subscribe()` fires regardless of
who else's bookkeeping entry is present.

Also corrected a related bug caught mid-investigation in `_log_stale_symbols()`
(added earlier in this same investigation as a diagnostic): its first version
skipped any sub_key with `last_message_time` still `None`, reasoning "too
early to judge" — which meant a symbol broken from its very first subscribe
would never get flagged, since that field would stay `None` for its entire
remaining lifetime. Now uses `subscription_first_held_at` as a fallback
clock so "never ticked, held a long time" is flagged too.

Covered by `test/test_websocket_proxy_stale_symbol_bypass.py` (7 tests,
constructing `WebSocketProxy` via `__new__()` to exercise the real decision
methods without the ZMQ socket bind/port checks in `__init__`).

Still carries the `[DEBUG-TEMP]`-tagged correlation/diagnostic logging from
earlier in the same investigation (not yet removed — left in place to
confirm this fix in production).

---

## `sandbox/websocket_execution_engine.py` (+24 / -1 lines)

Second instance of the same eventlet cross-thread lock crash class as
`services/websocket_client.py` above — a different lock object, same root
cause. `self._lock` was a plain `threading.Lock()` (greenlet-cooperative
under eventlet). It's acquired from two different thread contexts:

1. **The real OS thread**: `_on_market_data()` is registered as a
   `market_data` callback (`services/websocket_service.py`'s
   `register_market_data_callback()` → `client.register_callback(...)`) and
   gets invoked synchronously inside `services/websocket_client.py`'s
   `_handle_message()`, which only ever runs on that client's dedicated real
   OS thread (hosting its own `asyncio` event loop).
2. **Ordinary eventlet-green Flask request code**: `notify_order_placed()`,
   `notify_position_opened()`, `notify_position_closed()`,
   `_rebuild_order_index()` — all touch the same `self._lock`, called from
   normal API routes (placing/closing a sandbox order).

A greenlet-cooperative lock can't be waited on/released across that
real-vs-green OS thread boundary — eventlet's hub can't resume a suspended
greenlet belonging to a different native thread's stack, producing
`greenlet.error: Cannot switch to a different thread`. This one fires far
more often than the first instance, since it's on the hot path for every
incoming tick with a matching pending order or open position — i.e.
constantly during active trading, which matches the ~26/day, trading-hours-
clustered occurrences observed in production (2026-07-28) even AFTER the
first lock fix was deployed and the server restarted. Fixed the same way:
`self._lock = _original_threading.Lock()` (the file's own
`eventlet.patcher.original("threading")` escape hatch, added alongside).

Low conflict risk — an isolated change to `__init__` plus one added
module-level `if "eventlet" in sys.modules:` block, mirroring the existing
pattern already used in `services/websocket_client.py` and
`services/telegram_bot_service.py`.

---

## `broker/fyers/streaming/fyers_websocket_adapter.py` + `fyers_adapter.py`

**2026-07-30**: root-caused and fixed a production issue where `NIFTY.NSE_INDEX`
went permanently stale in the Combined and Batman strategies simultaneously
(other symbols on the same connection kept ticking fine), recovering only
after a full strategy-process restart — while a fresh manual
`/websocket/test` subscribe to the identical symbol got live ticks the whole
time, ruling out a broker-side outage. Both strategies independently
subscribe to `NIFTY.NSE_INDEX`; since this is a single-user deployment, all
running strategies share the exact same `FyersAdapter`/`FyersWebSocketAdapter`
instance and connection.

Root cause, two compounding gaps in the same shared adapter:

1. **`_flush_hsm_batch()` mixed unrelated callers' symbols into one Fyers
   request.** Subscribe requests are queued and, after a `HSM_BATCH_DELAY_SEC`
   (0.15s) debounce, flushed as ONE combined `subscribe_symbols()` call per
   data type — a deliberate optimization so a burst of subscribes collapses
   into one Fyers symbol-token POST. But the queue has no concept of *which
   strategy* enqueued an item: if Combined's watchdog resubscribed to
   `NIFTY.NSE_INDEX` within 0.15s of Batman's watchdog resubscribing to a
   different symbol, both landed in the same flush and got sent to Fyers as
   one multi-symbol request. Fyers' `/data/symbol-token` API is documented
   (see `FyersAdapter.subscribe_symbols`'s existing comment) to not reliably
   preserve/pair multiple symbols correctly when several are requested
   together — the same class of bug already known for "index + options mixed
   in one call," just triggered here by two different strategy processes
   colliding in time instead of one strategy's own request. Once the HSM
   token→symbol mapping is scrambled, ticks still match something via the
   normal fast-path token lookup — they just silently route to the wrong
   symbol's subscriber, with no error or warning anywhere. This explains why
   restarting all strategies together after a core deploy reproduces the bug
   reliably (every process's startup subscribe clusters into the same
   window), while restarting them one at a time avoids it (each gets an
   isolated flush).

   **Fix**: `_flush_hsm_batch()` now issues one `subscribe_symbols()` call per
   symbol instead of grouping every symbol in the window into one call. This
   removes the batch-mixing condition entirely, at the cost of the call-
   collapsing efficiency the queue existed for (a mass-restart of several
   strategies now makes N individual WebSocket subscribe frames over the
   already-open Fyers connection instead of 1 combined one — cheap local DB
   token lookups either way, no additional Fyers REST/rate-limit exposure).

2. **`FyersAdapter.unsubscribe_symbols()` was dead code — defined but never
   called from anywhere** (`grep -rn "unsubscribe_symbols" broker/fyers/`
   found only its own definition). It logged a message and did nothing,
   meaning `active_subscriptions`/`symbol_to_hsm`/`hsm_to_symbol` entries were
   never removed on unsubscribe — permanent "ghost" mappings for the
   adapter's entire lifetime, which could misdirect a token Fyers later
   reuses for a different instrument. (The actual production-facing
   unsubscribe path, `FyersWebSocketAdapter.unsubscribe()`, already did its
   own separate cleanup of callback-routing dicts correctly — this gap was
   specifically in `FyersAdapter`'s own token-mapping state, one layer
   deeper.)

   **Fix**: `unsubscribe_symbols()` now actually clears those three dicts, and
   `FyersWebSocketAdapter.unsubscribe()` calls it — but only once no sibling
   mode (Quote vs Depth) subscription remains for the same symbol, since
   those dicts are keyed by symbol alone, not symbol+mode, and clearing them
   while a sibling subscription is still live would break that sibling's
   routing too (the same class of bug issue #1093 already fixed for the
   callback-registry side).

Covered by `test/test_fyers_hsm_batch_and_unsubscribe.py` (9 tests: one-call-
per-symbol verification, data-type grouping, dedup-last-writer-wins, the
not-connected skip path, HSM-tracking clear/preserve-other-symbols/empty-list
for `unsubscribe_symbols()`, and the sibling-mode-preserved vs
last-sibling-cleared cases end to end through `FyersWebSocketAdapter.unsubscribe()`).
Pre-existing `test/test_fyers_reconnect.py` still passes unchanged.

Also carries temporary `[DEBUG-TEMP]`-tagged logging (not yet removed) added
earlier in the same investigation, in `fyers_adapter.py`'s `_on_message` and
`websocket_proxy/server.py`'s `subscribe_client`/`unsubscribe_client`/
`cleanup_client`, plus matching `[COMBINED]`/`[MCX]`/`[BATMAN]` correlation
tags in those three strategy scripts' `PriceStream` watchdogs — left in place
to confirm the fix in production; safe to strip once confirmed stable.

**2026-07-30, second follow-up — the recovery mechanism is now confirmed
fixed (self-heals within minutes instead of staying broken permanently),
but the ORIGINAL question — why a symbol's feed goes dead for those minutes
in the first place — was still unconfirmed.** Every diagnostic added until
now lived above `broker/fyers/streaming/fyers_hsm_websocket.py` — the actual
raw binary WebSocket client that decodes Fyers' HSM protocol frames — so
none of them could distinguish "Fyers never sent anything for this token"
from "it arrived at the wire but got lost somewhere in OpenAlgo's own
dispatch chain above this file."

New in `fyers_hsm_websocket.py`:
- `_token_last_seen: dict[str, float]` — per-HSM-token-string last-seen
  timestamp, updated in `_parse_snapshot_data` and `_parse_update_data` the
  moment a frame referencing that exact `topic_name` is parsed, before any
  symbol-mapping or callback dispatch runs.
- `_log_stale_tokens()` — run periodically from the existing
  `_health_check_loop` (which already checks connection-wide
  `_last_message_time`, i.e. "is ANYTHING arriving") — this checks each
  individually subscribed token instead, so a symbol whose own data never
  arrives can be told apart from "the whole connection is dead." Warns
  distinctly for "never seen at all" (points upstream, at Fyers' own
  server) vs. "was seen before, went silent for Ns" (same conclusion, with
  a duration), throttled to once per `_token_stale_warn_threshold` (60s)
  per token.
- A new `else` branch in `_parse_update_data`'s inner `sf|`/`if|`/`dp|`
  dispatch: previously, if a topic_id was a known subscription but its
  initial snapshot was never successfully parsed into
  `scrips_data`/`index_data`/`depth_data` (e.g. an exception during the
  first snapshot), every subsequent update frame for that exact token fell
  through the if/elif chain with **zero logging anywhere** — a second,
  independent silent-drop mechanism this closes visibility on.

Covered by `test/test_fyers_hsm_raw_token_staleness.py` (6 tests). This is
pure diagnostic logging — no behavior change, no fix — added specifically
to gather the one piece of evidence this investigation never actually
collected: what Fyers is doing at the wire level during the next
occurrence.

Medium conflict risk if upstream touches the same Fyers HSM batching/
subscription code — isolated to `broker/fyers/streaming/`, no shared
interface changes.

---

## `broker/shoonya/streaming/shoonya_adapter.py`

**2026-07-30**, ahead of a planned live deployment on Shoonya: found and
fixed the same bug *class* as `websocket_proxy/server.py`'s
`REDUNDANT_SUBSCRIBE_STALE_BYPASS_SEC` fix above, recurring one layer
deeper, specific to this broker.

Shoonya's `subscribe()` has its own, independent "already subscribed" check
(`already_ws_subscribed`, matched by correlation_id prefix) — if a
`(symbol, exchange, mode)` already has a tracked subscription, it skips
sending the real WebSocket subscribe frame entirely, registering only new
client-side bookkeeping. This is a second, broker-specific instance of
"bookkeeping says subscribed" being trusted as proof of health, independent
of and invisible to the proxy-level fix, which only forces a real
`adapter.subscribe()` *call* — it can't see or override what Shoonya's own
adapter code does once that call arrives.

This interacts badly with the same-day PriceStream fix (`strategies/`
section below): unlike Fyers, Shoonya's `unsubscribe()` genuinely clears
this bookkeeping — but PriceStream no longer calls `unsubscribe_ltp()`
before `subscribe_ltp()` (a correct fix for Fyers, where that call was a
pure no-op). For Shoonya, that reset used to be exactly what let a stuck
token's `already_ws_subscribed` bookkeeping clear so a real resubscribe
could go out. Without a matching fix here, Shoonya's cheap per-symbol retry
path would become **permanently** unable to force a real resubscribe once a
token's bookkeeping goes stale — the same failure mode just fixed for
Fyers/the proxy, reintroduced for Shoonya by a fix that was correct for a
different broker.

Fix: new `_is_token_genuinely_stale()` — an `already_ws_subscribed` token is
only trusted as healthy if `_token_last_tick` (new, updated in
`_process_market_message` the moment a genuine tick for that token is
received) shows activity within `SUBSCRIBE_STALE_BYPASS_SEC` (30s).
Otherwise `subscribe()` bypasses the skip and sends a real WS resubscribe
frame regardless of existing bookkeeping. New `_token_first_subscribed_at`
(set the moment a token is genuinely freshly subscribed, cleared alongside
`token_to_symbol`/`market_cache` on full unsubscribe) lets this distinguish
"just subscribed, too early to judge" from "subscribed a while with zero
ticks ever" — mirrors `websocket_proxy/server.py`'s
`subscription_first_held_at`/`_is_subscription_genuinely_stale` exactly.

Covered by `test/test_shoonya_subscribe_stale_bypass.py` (9 tests:
staleness-decision determinism, fresh-subscribe sends a real WS frame,
already-subscribed-and-healthy correctly skips a redundant frame,
already-subscribed-but-stuck correctly bypasses and resends, and
`_process_market_message` updating `_token_last_tick`).

Low conflict risk — isolated to `broker/shoonya/streaming/`, no shared
interface changes.

---

## `broker/shoonya/api/data.py`

Three fixes (across five commits), all from live-hardening this broker after
the 2026-08-07 switch to Shoonya as the live broker:

1. **D-interval history shrink then replace with 5m aggregation.**
   `55356bb63` first shrank the daily-interval TPSeries chunk window from 2
   years to 90 days (Shoonya's TPSeries times out with a 504 on ranges that
   wide). `3f0982d6a` then excluded today's still-forming daily bar from the
   TPSeries request entirely (asking for it caused server-side timeouts on
   Shoonya's end). `5ca7dc89d` finally replaced the whole `D`-interval path:
   `get_history()` now redirects `interval == "D"` to
   `_get_daily_from_intraday()`, which fetches 5-minute candles and
   aggregates them into daily OHLCV locally, per explicit instruction ("let
   commute D using 5mins candle") after the TPSeries-based approach kept
   failing under different live conditions each time it was patched.

2. **`c96491627` — stop caching the eventlet-patched check at import time.**
   `_is_eventlet_patched()` is checked fresh on every `_process_quotes_batch()`
   call now, not cached in a module-level `USE_ASYNC` constant at import
   time. If this module happens to import before gunicorn's eventlet worker
   finishes monkey-patching, a cached `False` would let `asyncio.run()` fire
   under eventlet for the rest of that worker's life, corrupting the shared
   httpx connection pool's HTTP/2 state (confirmed in production,
   2026-08-07: `h2` `RECV_WINDOW_UPDATE in state CLOSED`, alongside
   `asyncio.exceptions.InvalidStateError` from `Future.set_result()` —
   symptoms of the same root cause).

3. **`1582dde6d` — `eventlet.GreenPool` instead of `ThreadPoolExecutor` for
   concurrent quote fan-out (2026-08-10).** `_process_quotes_batch()`'s
   non-async path used `concurrent.futures.ThreadPoolExecutor` +
   `as_completed()`, introduced 2026-02-18 (`6fded3701`) specifically to
   avoid `asyncio.run()` crashing under eventlet. That was the right fix for
   the crash, but `ThreadPoolExecutor`'s blocking-wait doesn't reliably
   yield to eventlet's hub — this exact deployment's own startup log proves
   monkey-patching is incomplete ("1 RLock(s) were not greened"). Confirmed
   in production: every option-chain quote-batch call correlated with the
   single eventlet worker going unresponsive to every other concurrent
   request for 10-80+ seconds, including `strategy_reporting`'s own relay
   calls timing out or getting reset (see `strategy_reporting/` section
   above for the relay side of this same incident). `eventlet.GreenPool`
   spawns eventlet's own native greenlets directly — no dependency on
   stdlib threading patching correctness, so it cannot have this failure
   mode regardless of how completely a given process got monkey-patched.
   Same per-symbol error isolation as before.

Low-to-moderate conflict risk — this file has drifted meaningfully from
upstream across all five fixes; a future sync should specifically diff this
file rather than trust a clean merge.

---

## `restx_api/option_chain.py` + `restx_api/data_schemas.py` (`with_quotes`)

**2026-08-10.** `services/option_chain_service.py:get_option_chain()` already
had a `with_quotes: bool = True` parameter — when `False`, it skips the
entire broker-quote-fetch section and returns strike/symbol/lotsize/tick_size
only, built purely from the local symbol master, no broker call. It was
already used internally by `blueprints/scalping.py`, but never reachable from
the public `/api/v1/optionchain` REST endpoint, which every strategy calls
through the `openalgo` SDK's `client.optionchain(...)`.

Root cause this was chasing: an audit of all 9 deployed strategies'
`optionchain()` calls found 7 of 9 only ever read the `strike` field and
discard every price/quote field in the response — yet every one of those
calls still paid for the full per-strike broker quote fan-out (see the
`broker/shoonya/api/data.py` section above for why that fan-out was also,
separately, an eventlet-blocking risk). `OptionChainSchema` gained one field
(`with_quotes = fields.Bool(required=False, load_default=True)`); the route
handler extracts it and passes it through to the already-working service
function. No changes needed in `option_chain_service.py` itself.

Verified live: a direct parity check (same request, `with_quotes=True` vs
`False`) confirmed byte-identical `strike`/`symbol`/`label`/`lotsize`/
`tick_size` across every leg, with price fields correctly present in one
mode and zeroed in the other, and `atm_strike` resolution identical between
both.

Sequencing note for anyone reusing this pattern: `OptionChainSchema` has no
`Meta.unknown` override, so marshmallow's default (`RAISE` on unrecognized
fields) applies — a caller sending `with_quotes` before this schema change
deploys would get a 400, not a silently-ignored field. Server-side change
must ship and be confirmed live before any caller starts sending the new
field.

Low conflict risk — `OptionChainSchema` and the `option_chain.py` route
handler are small, isolated additions.

---

## `broker/shoonya/mapping/transform_data.py` (MPP two-sided-quote guard)

**2026-08-10**, found via a live production incident on `Nifty_Sensex_VWAP_NoHA_Intraday_1`
(real capital): Shoonya blocks native `MKT`/`SL-MKT` order types for API
orders, so `transform_data()` converts MARKET/SL-M orders into a protected
`LIMIT`/`SL-LMT` order itself — Market Price Protection (MPP) — by fetching
a fresh quote and computing a limit price a small % away from its `ltp`. The
only sanity check before trusting that quote was `ltp > 0`.

At 10:20:06 IST a MARKET SELL for `SENSEX13AUG2678600PE` (BFO) triggered
this path. The quote fetch (`BrokerData.get_quotes`) returned
`ltp=78525.19, bid=0.0, ask=0.0` — `78525.19` is the SENSEX **index** level
(the ATM strike locked that morning was 78600), not the option's own
premium (~450-480 that morning), and a real, live option quote always has a
genuine two-sided market (nonzero bid AND ask) — zero/zero is a clear signal
the quote itself was bad, not that the option was simply illiquid. Because
the old check was `ltp > 0` only, it happily computed a "protected" price of
77739.95 from that bad data and sent it as a LIMIT order, which the broker
rejected outright (safe outcome by luck, not by design) — but the leg then
sat in `error_state` unentered for 46 minutes until manually retried.

**Root cause of the bad quote itself is unconfirmed** — checked and ruled
out: the `symtoken` DB row for `SENSEX13AUG2678600PE`/`BFO` is correct
(token `847419`, distinct from SENSEX index's token `1`), the in-memory
cache's `get_token()` does an exact `(symbol, exchange)` tuple lookup (no
truncation/collision risk), and there was no master-contract reload/cache
invalidation logged in that window (ruled out via `journalctl`). Most
likely a transient Shoonya-side `GetQuotes` glitch for that specific token,
but not proven — the fix below is deliberately root-cause-agnostic: it
protects against ANY cause that produces an implausible quote, not just
this one.

Fix: `transform_data()` now requires `ltp > 0 AND bid > 0 AND ask > 0`
before applying MPP conversion. If that fails, it falls through to the
SAME pre-existing fallback the function already used for `ltp <= 0` (send
the order without MPP conversion) — not a new risk, just the existing
safety net now also covering a second failure mode. Warning log now
includes `ltp`/`bid`/`ask` together so a recurrence is immediately
diagnosable without repeating this investigation.

Deliberately NOT applied to `broker/tradesmart/mapping/transform_data.py`'s
`_apply_mpp` (referenced elsewhere in this same file as sharing the MPP
pattern) — flagged as a likely-identical gap if Tradesmart is ever used for
live capital, but out of scope for this fix per explicit instruction.

Low conflict risk — isolated to the MPP branch inside `transform_data()`,
no signature/interface changes.

---

## Two-sided-quote guard, extended: `broker/shoonya/api/data.py`, all 9 deployed strategies, sandbox engine (2026-08-10, same day)

A second incident the same day, on the same broker integration, confirmed
this is a recurring failure mode, not a one-off: at 11:47:33 IST, a live
`Nifty_Weekly_Intraday_GapSeller_1` stop-loss check compared
`ltp=24586.4` (NIFTY spot) against a trigger price computed from the
option's own ~30 premium and falsely closed a real position — the option's
`fetch_symbol_ltp()` REST fallback had returned NIFTY spot's price with
`bid=0.0, ask=0.0`, same shape as the SENSEX incident above but via
`BrokerData.get_quotes()`'s single-quote path instead of MPP's order
conversion.

Root-cause investigation (two research passes) ruled out a DB/token
collision (confirmed via direct query — `NIFTY`/`NSE_INDEX` token `26000`
vs. the option's token `45093`, genuinely different numbers), any caching
layer (none exists anywhere in the quote path — checked
`get_api_response()`, `get_httpx_client()`, and the token-resolution cache
independently), and auth/session scoping (single-user platform). The one
client-side bug that would have perfectly explained this — HTTP/2
connection-pool corruption under eventlet on this exact `get_quotes` call
site — was already fixed 3 days earlier (`f6f79ecef`, 2026-08-07,
unconditionally disabling HTTP/2 on the shared `httpx.Client`). Leading
hypothesis is now an **unconfirmed Shoonya-backend-side glitch** (possibly
related to how their servers handle a reused keep-alive connection across
many different symbols in quick succession) — not something fixable in
this codebase directly. This is why the fix below is detection/defense
based, matching the MPP entry above, not a root-cause patch.

### Shared detection layer: `broker/shoonya/api/data.py`

New module-level `_quote_is_suspect(exchange, ltp, bid, ask) -> bool`:
`exchange not in ("NSE_INDEX", "BSE_INDEX") and not (ltp>0 and bid>0 and ask>0)`
— same condition as the MPP guard, but exchange-aware, since an INDEX quote
legitimately has no bid/ask (no order book) and must never be flagged.
`exchange` must be the ORIGINAL exchange, captured before the existing
NSE_INDEX→NSE / BSE_INDEX→BSE rewrite.

Added a new `"quote_suspect": bool` key to the dicts returned by
`get_quotes()` (computed once, right before `return`, with a
`logger.warning` including symbol/exchange/ltp/bid/ask when True) and,
independently, to `_fetch_single_quote_sync()` /
`_fetch_single_quote_async()` (the two single-symbol fetchers used inside
`get_multiquotes()`'s batch fan-out — confirmed by reading the code that
`get_multiquotes()` is a **separate implementation** from `get_quotes()`,
not a wrapper around it, so both needed the fix independently). No
per-symbol logging inside the multiquotes batch path — could produce dozens
of lines per batch; callers (sandbox) log once per action taken instead.
Purely additive in all three spots — no existing key/type changes, so the
15+ other consumers of these functions (option chain, IV/vol-surface,
Greeks, OI trackers, straddle charts, the Flow builder's dynamic
quote/alert nodes) are unaffected and were **not otherwise touched** in
this pass, since they legitimately treat `bid=0/ask=0` as normal for index
quotes and weren't the risk-critical class this fix targets.

### All 9 `strategies/deployed/*.py` scripts

Each defines its own local `fetch_symbol_ltp(client, symbol, exchange)`
(copy-paste convention, not a shared module, per
`strategies/deployed/AUTHORING_CHECKLIST.md`). Added a
`require_two_sided: bool = False` parameter to each — when True, also
extracts `bid`/`ask` from the same response and requires
`ltp>0 and bid>0 and ask>0`, returning `None` (with a `Log.warning`) instead
of the quote otherwise. Default `False` keeps every existing (index) call
site's behavior unchanged. Confirmed sufficient with zero additional
caller-side logic: every risk-critical call site already had an
`if <ltp> is None:` skip-this-cycle pattern before this change (traced
end-to-end for GapSeller's own SL check and `exit_px` fallback), so `None`
already means "don't act this tick, recheck next tick" everywhere it's
used — flipping the parameter to `True` was the only change needed at each
site.

Flipped to `True` at every option-leg SL/exit-price read across all 9
scripts (`exit_px` fallbacks, SL trigger checks, and — for
`Nifty_Sensex_VWAP_NoHA_Intraday_1` specifically — its own
option-price-based signal computation, since that script signals off the
option's own VWAP rather than the underlying). Left at default `False` for
every underlying-spot/index lookup (never has a real two-sided market) and
for the futures-contract reads in `CRUDEOIL_VWAP_EMA20_Positional_1` /
`MCX_CrudeOil_EMA9_RSI_Intraday_1` — an explicit judgement call: futures are
genuinely tradable and can have a real thin book, and these specific call
sites are signal-computation reads, not SL/exit triggers, so a
false-negative there is far cheaper than a false SL trigger. Verified via a
standalone mock-test harness (loads each real strategy file by path,
stubs `client.quotes()`) exercising the exact real-incident quote shape
(`ltp` matching the underlying spot level, `bid=ask=0`) against both
`Nifty_Weekly_Intraday_GapSeller_1` and `Nifty_Sensex_VWAP_NoHA_Intraday_1`
(the currently-live-capital script) — confirmed the guard correctly
rejects the bad quote and that the index-lookup call sites are unaffected.

### Sandbox: `sandbox/execution_engine.py`, `sandbox/catch_up_processor.py`

New `quote_lacks_two_sided_market(quote) -> bool` next to the existing
`quote_looks_stale()` (issue #1638) — same conservative shape (only flags a
real contradiction, never a benign not-yet-fetched quote). No
exchange-type branching needed here, unlike the broker layer: every quote
reaching sandbox's order/GTT logic is for a pending order's or GTT leg's
own symbol, which is always tradable (an index can't be traded), confirmed
by tracing `sandbox/execution_engine.py`'s actual quote source —
`services/quotes_service.py`'s `get_multiquotes_with_auth()` →
`BrokerData.get_multiquotes()`, NOT `get_quotes()`, meaning the
`get_quotes()`-only fix above would NOT have covered sandbox on its own;
both broker-layer functions needed the `quote_suspect` addition for this
sandbox fix to have real data to check against.

Gated: `_process_order()`'s `trigger pending`, `SL`, and `SL-M` branches
(deferring, not erroring — matches `quote_looks_stale`'s existing pattern
exactly); `_check_pending_gtts()` and `catch_up_processor.py`'s
`catch_up_gtts()`, both before calling `gtt_manager.leg_is_triggered_by()`
(`continue`, skip firing this cycle). Deliberately NOT gated: the `MARKET`
and `LIMIT` branches in `_process_order()` — `MARKET` already has an
intentional `bid if bid>0 else ltp` fallback for genuinely thin real
books, and gating it could stall legitimate fills indefinitely; this is an
explicit judgement call, not an oversight. `gtt_manager.py`'s
`leg_is_triggered_by()` itself stays a pure ltp-comparison function,
signature unchanged — gated at its two call sites instead, keeping it
small/testable.

**Confirmed related gap, explicitly deferred, not fixed in this pass**:
`sandbox/order_manager.py`'s placement-time marketability checks
(`prefetched_quote`/`cached_quote` ltp-only comparisons for immediate-fill
decisions on LIMIT/SL/SL-M at order placement) — structurally the same
risk class, but a different surface (one-shot placement check vs. a
standing risk position) and outside this pass's scoped boundary. Also
confirmed out of scope and NOT touched: `sandbox/holdings_manager.py`
(display-only MTM/P&L, not order-triggering) and
`sandbox/websocket_execution_engine.py` (synthesizes its own `bid`/`ask`
from a WebSocket tick's `ltp`, never calls `get_quotes`/`get_multiquotes` —
a different data source than the one implicated in both incidents).

Low conflict risk — every change in this entry is additive (`data.py`) or
adds an early-return/continue gate immediately before an existing action
(strategies, sandbox), matching the shape already established by the MPP
entry above and by `quote_looks_stale` — no existing function signature was
changed except the 9 scripts' own local `fetch_symbol_ltp` (new optional
parameter, default preserves old behavior).

---

## WhatsApp self-alert on strategy failure: `_strategy_platform_client.py` + all 9 deployed strategies (2026-08-10, same day)

Added at the project owner's request: a self-notify WhatsApp message
(`POST /api/v1/whatsapp/notify`, `self: true` — see
`docs/api/whatsapp-services/notify.md`) whenever any of the 9 deployed
scripts hits an order rejection, a fill timeout, or any other runtime
failure — so a strategy stuck in error_state or crashed outright is
noticed on the phone, not just in the dashboard.

### Shared function: `strategies/deployed/_strategy_platform_client.py`

New `notify_whatsapp_error(env, message, log_warning=None)`, same
fire-and-forget contract as `notify_trade_closed` above (reuses the same
`_post_json_local` transport): **never raises**, swallows any failure via
`log_warning` if given (and silently if not), truncates `message` to the
endpoint's own documented 4096-char max. Verified via a standalone mock
test — 8 assertions covering payload shape, endpoint, and specifically that
a simulated network failure is swallowed both with and without a
`log_warning` callback (the project owner's explicit requirement: "any
failure to be handled ... not break the entire flow").

### Two hook points, wired into all 9 scripts

1. **`_enter_error_mode`** (each script's own chokepoint for a rejected
   `place()`, a `poll_fill()`/`OrderNeedsAttention` timeout, or any other
   entry/exit-fill exception) — fires the alert once per genuine transition
   into `error_state`, not on the periodic UI-badge re-push
   (`_repush_active_errors`). Message: `[{strategy_name}] {leg_key}
   {error_state} ({error_kind}): {message}`.
2. **`run_cycle`'s own outer `except Exception as exc:`** — catches a
   genuinely unexpected crash not already routed through the error-state
   machine. **Throttled** (new `cycle_failure_notify_interval_sec` config,
   default 300s, new per-instance `_last_cycle_failure_notify` field,
   in-memory/not persisted — a restart is itself worth a fresh alert if the
   same crash recurs immediately) since an unthrottled outer catch-all
   could otherwise fire once per scheduler tick if the same bug keeps
   recurring. Message: `[{strategy_name}] Cycle failed: {exc}`.

Both dispatch via **whichever background executor each script already uses
for `push_leg_error`** (`_bg_executor` in GapSeller/OI; `_pnl_executor` in
the other 7 — confirmed per-file before wiring, not assumed uniform) —
never inline on `run_cycle`'s own thread, and the `.submit()` call itself is
wrapped in its own try/except, matching the exact pattern already
established for `push_leg_error`/`notify_trade_closed` dispatch.

`Nifty_OI_WeeklyBuy_MonthlySell_1` is architecturally different (two
side-engine classes, `WeeklySideEngine`/`MonthlySideEngine`, each with
their own `_enter_error_mode`, both delegating to a shared
`StrategyEngine`) — added one `_notify_whatsapp_error_bg(message)` helper
on `StrategyEngine` itself (mirroring its existing `_notify_trade_closed_bg`
exactly) and called it from both side-engines' `_enter_error_mode` plus
`run_cycle`'s own outer `except Exception:` (which didn't previously bind
the exception — changed to `except Exception as exc:` to include the
message, same as every sibling script).

### Import fallback

Every script's existing `try: from _strategy_platform_client import
notify_trade_closed, filter_known_fields / except ImportError:` block
gained `notify_whatsapp_error` alongside `notify_trade_closed`, with the
same no-op fallback stub — degrades gracefully (WhatsApp alerts simply
don't fire) if the shared helper module isn't present alongside a
standalone-copied script, exactly like `notify_trade_closed` already does.

Low conflict risk — every change is additive (new function in the shared
client module, new optional-nothing call sites in each script) or a new
field/config value; no existing function signature changed except
`run_cycle`'s bare `except Exception:` in the OI script, widened to bind
the exception (behavior-preserving for everything except this new alert).

---

## `Nifty_TrendFollow_DualTF*` family + `strategy_reporting/server.py` +
## `frontend/src/pages/python-strategy/PythonStrategyTrades.tsx` (2026-08-20)

New strategy family: 3 instances of a NIFTY dual-timeframe MACD/SuperTrend
trend-follower, executed as a synthetic combo (long/short ATM Call+Put +
further-OTM hedge) on real NIFTY futures signal — `Nifty_TrendFollow_DualTF1D_1hr_1`
(Big=1Day/Small=1hr), `Nifty_TrendFollow_DualTF45_15_1` (Big=45m/Small=15m),
`Nifty_TrendFollow_DualTF27_9_1` (Big=27m/Small=9m, deployed live in dry-run
2026-08-20 — the other two built/tested but not yet deployed as of this date).

**Five bugs found and fixed the same day the 27m/9m instance went live**,
each confirmed against real production logs/broker data rather than
inferred (see `strategies/test/` conventions above):

1. `StateStore.save(self.state)` called with an argument `save()` doesn't
   take — silently aborted every `run_cycle()`. Caught pre-deploy via an
   accelerated 2-day replay showing 0 trades.
2. A `rollover_earliest_time=09:30` gate blocked `_handle_rollover()`
   entirely, including its cold-start resolution of `futures_symbol` that
   `run_cycle` depends on to do anything — stalled the whole strategy from
   market open until 09:30 on the actual live deploy. Fixed by exempting
   cold start from the gate.
3. `fetch_chain_strikes()`'s `optionchain()` call had no `strike_count`
   bound — measured 32.53s live (244 strikes, full quote fan-out). Fixed
   with `strike_count=20, with_quotes=False` (see the `restx_api/option_chain.py`
   section above — this is a second, independent consumer of that same
   `with_quotes` plumbing) → ~instant.
4. `_resample_to_candle_interval` anchored its pandas resample `origin` to
   `bars.index[0]` (the OLDEST bar in the 10-day warmup fetch) instead of
   today. Since `1440 mod 27 == 9` (27m doesn't evenly divide a day), this
   drifted the whole day's candle grid by 9-minute multiples — confirmed
   live (BIG candles landed on 09:06/09:33 instead of the correct
   09:15/09:42 grid). Fixed by anchoring to `bars.index[-1]` instead.
   Applied to all 3 instances for consistency, though only the 27m/9m one
   was actually affected (1440 divides evenly into 1440/60/45/15).
5. `compute_timeframe_signal` dropped the last resampled candle
   unconditionally by position (`bars.iloc[:-1]`), assuming it's always
   still-forming. When a refresh fetch landed right at a boundary before
   the broker had published even the first bar of the new bucket, the last
   row was actually the fully-CLOSED previous candle — dropping it
   discarded real data, self-correcting only at the next boundary (a
   silent, consistent one-full-interval-late signal, confirmed via server
   log: two `history()` calls exactly one interval apart, each reaching
   data only up to the boundary instant). Fixed by dropping the last row
   only if its own implied close time is still in the future vs wall-clock
   now — same pattern independently found and fixed the same day in
   `MCX_CrudeOil_EMA34_RSI_ADX_Intraday_1` (smaller ~2-3min impact there,
   masked mostly by that file's `due_for_refresh` retry-cooldown design).

**Separately, a UI gap found while verifying the above**: the "Today's
Trades" panel and Trades detail page showed `Qty`/`Entry`/`Direction`/
`Entry Time`/`LTP-Exit` as blank/`undefined` for TFTT. Two causes:
- `report_pnl_tick()`'s `open_positions` payload only ever sent
  `{"symbol", "role", "pnl"}` per leg — missing the full field set
  (`leg_key`/`direction`/`quantity`/`entry_price`/`current_price`/
  `entry_time`/`execution_id`) that `MCX_CrudeOil_EMA34_RSI_ADX_Intraday`'s
  and `Nifty_OI_WeeklyBuy_MonthlySell`'s `report_pnl_tick` already send
  and the frontend already reads (`entry_price`/`current_price` referenced
  directly in `PythonStrategyPnl.tsx`/`PythonStrategyTrades.tsx`). Fixed
  in all 3 instances.
- TFTT's CSV trade log used `"role"` as its leg-identifier column; both
  sibling scripts and the frontend's `Trade.leg` field use `"leg"`.
  Renamed in all 3 instances (safe — zero closed trades logged yet at fix
  time, confirmed live).

**`frontend/src/pages/python-strategy/PythonStrategyTrades.tsx` +
`frontend/src/types/python-strategy.ts`**: the richer CSV columns added to
TFTT earlier in August (`entry_timeframe`, `controlling_timeframe_at_exit`,
`handoff_occurred`/`handoff_ts`, `sl_pct_amount`/`sl_pct_level`,
`sl_candle_reference_high`/`sl_candle_reference_low`) reached the CSV file
and the raw `/trades` API response, but the Trades table has a fixed
column set with no header/cell for any of them — never actually visible.
Added 4 new conditional columns (Entry TF, Exit TF, Handoff, SL Levels)
following the existing `Direction` column's pattern: hidden entirely for
any strategy that doesn't send these fields (column-visibility keyed off
`trades[0]?.field !== undefined`, not per-row, to avoid cell/column
misalignment when OPEN rows — from the live snapshot — and CLOSED rows —
from the CSV — carry different field sets). `Trade` interface gained the
matching optional fields (already had a `[key: string]: string | undefined`
index signature, so this is type-safety/autocomplete only, not required
for the fields to flow through).

**`strategy_reporting/server.py`**: `api_get_trades`'s OPEN-position dict
builder now conditionally passes through `entry_timeframe`/
`handoff_occurred`/`handoff_ts` — added with a loop that only sets the key
when the strategy's payload actually contains it
(`if optional_field in pos: trade[optional_field] = pos[optional_field]`),
never with a `None`/empty default. This matters: a JSON key present with
value `null` is NOT the same as the key being absent (`undefined` in JS)
for the frontend's `!== undefined` column-visibility check — a default
value would have made the new columns silently appear (empty) for every
OTHER strategy too. `controlling_timeframe`/SL levels stay CLOSED-only
(CSV-sourced) since they can still change before a position actually
closes (handoff, SL ratchet) — only the CSV's frozen-at-close values are
trustworthy for those columns.

Verified: `py_compile` on all 4 Python files; a full CSV write/read
round-trip simulation confirming the renamed `leg` column and new fields
persist correctly; a simulation of `server.py`'s conditional field
passthrough confirming a TFTT-shaped payload gets the extra keys and a
non-TFTT-shaped payload's JSON genuinely lacks them; `tsc -b` and a full
`npm run build` with zero errors. `frontend/dist/` was deliberately NOT
rebuilt/committed as part of this change (see `frontend/dist/` conflict
note under "How to sync with upstream" above) — a manual
`cd frontend && npm run build` is needed on deploy before the new Trades
columns are visible.

**Sixth bug, found later the same day while manually verifying live PnL**:
`build_combo_legs()` set every leg's `quantity` to `config.lot_multiplier`
(`1`) directly — sent as-is to `client.placeorder()` and used directly in
the strategy's own PnL math. `placeorder()`'s `quantity` is real SHARE
count, not a lot multiplier (confirmed against
`Nifty_OI_WeeklyBuy_MonthlySell`'s own `quantity=65` — its own comment:
"NIFTY's current lot size == 1 lot"); there is no platform-side automatic
lot conversion, contradicting an earlier, never-actually-verified comment
on `build_combo_legs` that claimed there was. Impact if ever deployed live
(`dry_run=False`): real 1-share option orders, which NFO doesn't allow
(whole lots only) — every real order would likely be rejected outright.
Impact in dry-run: every PnL figure the strategy reported all day (trade
log, `report_pnl_tick`, every UI panel) was under-reported by a factor of
65 versus what a real position would show. Fixed with a new
`config.nifty_lot_size=65` (`docs/prompt/LotSize.md`), `qty =
lot_multiplier * nifty_lot_size` in all 3 instances. Verified offline
(dry run, no live calls): `build_combo_legs()` now returns `quantity=65`
for every leg across all three instances. Note: the position already open
on the 27m/9m instance at fix time keeps its already-persisted
`quantity=1` until it closes and reopens — this only affects entries
placed after redeploy.

Low conflict risk for the 3 strategy scripts (fork-only files, not tracked
by upstream at all). Low-to-moderate for `strategy_reporting/server.py`
and `PythonStrategyTrades.tsx`/`python-strategy.ts` — small, additive,
isolated diffs, but see those files' own sections above/below for their
general conflict-risk profile.

---

## Frontend

### `frontend/src/App.tsx` (+6 lines)
Three new lazy-loaded routes: `/python/:strategyId/pnl`,
`/python/:strategyId/trades`, `/python/:strategyId/errors`. Tiny, additive,
low conflict risk.

### `frontend/src/api/python-strategy.ts` (+77 lines)
New client methods: `getPnl`, `getTrades`, `getExecutions`, `getErrors`,
`postLegAction`, `forceExitStrategy`. Purely additive — no existing methods
were changed.

### `frontend/src/types/python-strategy.ts` (+77 lines)
New types backing the above: `PnlSnapshot`, `Trade`, `TradesResponse`,
`Execution`, `ExecutionsResponse`, `LegError`, `LegErrorsResponse`,
`LegAction`. Purely additive.

### `frontend/src/pages/python-strategy/PythonStrategyIndex.tsx` (+250 / -17 lines — 2nd largest change)
The most likely frontend file to conflict, since it's a page upstream also
iterates on. Changes:
- SSE handler extended to branch on `pnl_update`/`error_update` message types
  (in addition to the pre-existing status-update handling).
- New state: `pnlByStrategy`, `errorCountByStrategy`, `forceExitDialogOpen`,
  `strategyToForceExit`.
- New `stats.totalPnl` (summed live PnL across running strategies) and a 5th
  "Total PNL" tile in the stats bar (grid widened from 4 to 5 columns).
- Per-strategy card: PNL button (live amount, links to the PnL page), Trades
  button, error badge (links to the Errors page when a leg needs attention),
  and a destructive "Force Exit" button (confirm dialog → `forceExitStrategy`).
- Action-button row changed from Stop being the only `flex-1` button to Stop/
  Force Exit/Schedule/PNL/error-badge all sharing the row evenly.
- Strategy-cards grid changed from `md:grid-cols-2 lg:grid-cols-3` to a single
  column (one strategy per row) — a pure layout preference, not functional.

### New files (zero conflict risk — upstream doesn't know about these)
- `frontend/src/pages/python-strategy/PythonStrategyPnl.tsx`
- `frontend/src/pages/python-strategy/PythonStrategyTrades.tsx`
- `frontend/src/pages/python-strategy/PythonStrategyErrors.tsx`
- `docs/prd/python-strategies-order-error-recovery.md`

**"Zero conflict risk" means git found no textual conflict — it does NOT mean
the file is unaffected by upstream's changes elsewhere.** Incident, 2026-08-04:
these three "new, upstream doesn't know about them" files still imported from
`react-router-dom`. Upstream had renamed the dependency to `react-router` (v8)
network-wide at some earlier sync, and every OTHER page picked that up because
git's merge touched them directly — these three didn't, because upstream has
never touched them and never will, so nothing about the merge itself would
ever surface the mismatch. `npm run build` (`tsc -b`) failed on the server
with `TS2307: Cannot find module 'react-router-dom'` days after a clean,
zero-conflict merge had already been pushed. A file being "new/unowned by
upstream" is a reason it can't merge-conflict, not a reason it's safe to skip
verifying — it can still silently rot against a dependency the rest of the
codebase moved on from. **Actually run `cd frontend && npm run build` after
every merge that touches `frontend/` at all** (not just when `frontend/dist/`
shows the expected conflict) — the pre-merge sanity checks above only
`py_compile` the Python customizations; nothing was verifying the frontend
customizations actually still typecheck against current dependencies.

---

## Strategy scripts (NOT tracked by git under `strategies/scripts/` — but a
## COPY of each is committed under `strategies/deployed/`)

`strategies/scripts/{MCX_CrudeOil_EMA9_RSI_Intraday, Nifty_Sensex_EMA34_RSI_Intraday,
Nifty_Sensex_Pivot_Supertrend_Intraday, Nifty_Sensex_VWAP_NoHA_Intraday,
Nifty_Sensex_Expiry_Batman, Nifty_Sensex_Pivot_EMA_Combined_Intraday,
Nifty_OI_WeeklyBuy_MonthlySell, CRUDEOIL_VWAP_EMA20_Positional,
Nifty_Weekly_Intraday_GapSeller}_*.py` — the `strategies/scripts/` copies
never show up in `git status`, so a `git pull`/merge never touches them and
they never conflict. `strategies/deployed/` holds a byte-identical committed
copy of each (kept in sync manually after any edit) purely so this project's
own history/reviews/PRs have something to diff against — the live-served
copy the Python Strategy Host actually runs is always the
`strategies/scripts/` one. Listed here purely so this doc is a complete
picture of "what's different from a stock OpenAlgo install," not because git
needs to track the `scripts/` copies.

As of 2026-08-10, three strategies are live-deployed with real capital on
Shoonya: `Nifty_OI_WeeklyBuy_MonthlySell_1`, `Nifty_Sensex_VWAP_NoHA_Intraday_1`,
`Nifty_Weekly_Intraday_GapSeller_1`. Changes to these three need the same
rigor as any other live-money change — see the entries below for the process
followed (mock-tested offline before deploy, parity-verified live after).

**IMPORTANT — recurring gotcha for any new/copied strategy script: always
capture `poll_fill()`'s return value and correct `entry_px`/set an
`exit_fill_px` field from its real `average_price`/`price` once a fill
confirms.** `entry_px` is initially set at position-creation time (in
`_enter_leg`, before the order is even placed) from a cached option-chain
quote or pre-trade LTP snapshot — an ESTIMATE, not what was actually paid.

**2026-08-18 audit — swept every deployed script's `_watch_entry_fill`/
`_watch_exit_fill` for this exact bug** (discarding `poll_fill()`'s return
value instead of reading `average_price`/`price` from it), triggered by a
live discrepancy caught on `MCX_CrudeOil_EMA34_RSI_ADX_Intraday_1`: platform
showed entry `450` (the pre-order estimate), Shoonya's real fill was
`453.10` — a ~0.7%/₹310 error baked into that leg's PnL, the trade-log CSV,
and `strategy_state*.json` for the leg's entire lifetime. Result:

- **Already correct** (no change needed): `Nifty_Sensex_VWAP_NoHA_Intraday_1`,
  `Nifty_Sensex_Pivot_EMA_Combined_Intraday_1`, `Nifty_Sensex_Expiry_Batman_1`
  (fixed 2026-07-26, see below), `Nifty_OI_WeeklyBuy_MonthlySell_1`,
  `Nifty_Weekly_Intraday_GapSeller_1`, `Nifty_TrendFollow_DualTF1D_1hr_1`,
  `Nifty_TrendFollow_DualTF45_15_1` (correct since their own authoring).
- **Had the bug, fixed in this pass**: `MCX_CrudeOil_EMA34_RSI_ADX_Intraday_1`
  (the one caught live), `MCX_CrudeOil_EMA9_RSI_Intraday_1` (the "hardened
  reference" template several newer scripts copied structure from — had the
  bug this whole time), `MCX_CrudeOil_HMRSI_SMA50_Intraday_1`,
  `CRUDEOIL_VWAP_EMA20_Positional_1` (inherited it from EMA9_RSI when built
  this session), `Nifty_Sensex_EMA34_RSI_Intraday_1`,
  `Nifty_Sensex_Pivot_Supertrend_Intraday_1`. Every one of these six now
  captures `fill = poll_fill(...)` and sets `pos.entry_px` (entry side) /
  a new `pos.exit_fill_px` field (exit side, consumed by `_finalize_exit`
  ahead of a fresh WS/REST quote but behind an explicit `manual_exit_px`
  override) — the same pattern `Nifty_OI_WeeklyBuy_MonthlySell`/`GapSeller`
  already used. `py_compile`-verified on all six; not yet re-deployed live
  as of this entry.

**Takeaway: check any NEW or copy-paste-derived strategy script for this
exact bug before trusting its PnL numbers** — it's silent (no error, no
warning, just a systematically wrong `entry_px`/`exit_px` baked into every
downstream number for that leg) and was clearly not confined to one script.

**2026-08-10 additions:**
- **`with_quotes=False` added to `optionchain()` calls** in the two
  strikes-only-consumer strategies live at the time (`Nifty_Sensex_VWAP_NoHA_Intraday_1`,
  `Nifty_OI_WeeklyBuy_MonthlySell_1`) — see `restx_api/option_chain.py` above
  for the server-side half of this fix. Confirmed live: OI's per-cycle
  strike-discovery call went from fetching live quotes for 82 option symbols
  (then discarding all of them, only ever reading `strike`) to a pure local
  DB lookup, every 5-minute candle. `Nifty_Weekly_Intraday_GapSeller_1` and
  `Nifty_Sensex_Expiry_Batman_1`'s repair-leg path were deliberately left at
  the default (`with_quotes=True`) — both genuinely read premium data from
  the response for strike selection.
- **`Nifty_OI_WeeklyBuy_MonthlySell_1`: `select_monthly_delta_strike()`
  rewritten** to replace up to 20 sequential `client.optiongreeks()` calls
  (each 2 broker round-trips; worst case ~40 round-trips run synchronously
  inline on `run_cycle`'s own thread) with one `optionchain(with_quotes=True,
  strike_count=40)` call plus local Black-76 delta computation via the
  `opengreeks` library (already a top-level dependency). Candidate strikes,
  scan order, and target delta range [0.20, 0.25] are unchanged — pure
  performance fix, not a strike-selection change (explicit decision during
  planning). Root cause this was chasing: `run_cycle` (a 10s
  `max_instances=1` scheduled job) was getting skipped on nearly every
  cycle all morning, correlated directly with this function's worst-case
  (no-strike-found) scans, confirmed 3x in one session's logs. Verified
  offline via a mock test (`FakeClient`, no live API) before deploy — CE/PE
  selection landing in the target delta range, clean `RuntimeError` on
  no-match, sparse-chain handling, `_years_to_expiry` sanity. One bug caught
  by that same mock test during development: `optionchain()`'s `expiry_date`
  needs the compact form (`"25AUG26"`), not the dash form the caller had
  (`"25-Aug-26"`) — same class of bug already documented elsewhere in this
  file from 2026-08-03.

**2026-07-26 additions:**
- New `Nifty_Sensex_Pivot_EMA_Combined_Intraday_1` — merges the Pivot+Supertrend
  and EMA34+RSI strategies into one deployed process, sharing the underlying
  data fetch/WebSocket subscription/strategy_tag/PnL/trade-log while keeping
  all 8 legs (4 per engine) fully independent. See the script's own module
  docstring for the full design writeup.
- `Nifty_Sensex_Pivot_Supertrend_Intraday_1`: candle interval changed 5m → 3m,
  entry logic reverted to the original single-closed-candle signal (a
  two-candle variant was tried and backtested worse on 3m/5m candles, better
  only on 10m — not worth the added complexity).
- Combined, `VWAP_NoHA`, and `Expiry_Batman`: `entry_px`/exit price now
  corrected to the broker's real `average_price` (from `orderstatus()`, via
  `poll_fill`'s return value) once a fill is confirmed, instead of relying
  solely on a pre-trade LTP snapshot / post-fill LTP-cache guess. Falls back
  to the old estimate if the broker doesn't supply `average_price`.

Summary of what's in them (all 5 original scripts, unless noted):
- `Environment.timeout` reduced 120.0 → 10.0; a second `ltp_client` with a
  separate 3.0s timeout for the WS-stale LTP fallback specifically.
- Indicator-signal and chain-refresh REST calls genuinely backgrounded via
  `_fill_executor.submit()` (previously described as "background" in
  comments but were actually synchronous/inline).
- `report_pnl_tick()` — PnL pushed on its own 1-second APScheduler job,
  reading only the WebSocket price cache (never a REST call), replacing the
  old 15s-throttled `_maybe_report_pnl`.
- Order-error-recovery: `OrderNeedsAttention` exception, `error_state`/
  `error_kind`/`error_order_id` fields on each leg, Retry/Cancel/Manual
  handling, universal-exit-time bug fix (errored legs no longer get
  permanently stranded after hours).
- Force Exit: `check_force_exit`/`ack_force_exit_complete` polling, per-script
  `_handle_force_exit()` that force-closes every open leg (Batman closes
  SHORT/repair legs before LONG/straddle legs, per explicit requirement).
- Fixed a pre-existing bug: `check_pending_action()` was missing `apikey` in
  its request, meaning the entire Retry/Cancel/Manual mechanism silently
  401'd and never actually applied a user's action.
- `Log.exception()` added; top-level `run_cycle()` catch-all switched from
  manual `import traceback`/`traceback.format_exc()` to it.
- Fill-watcher (`_watch_entry_fill`/`_watch_exit_fill`) generic
  `except Exception` clause added — previously an unexpected exception type
  was silently swallowed by the executor with zero log line.
- WebSocket reconnect escalation: a per-symbol stale-cycle counter
  (`_stale_streak`) that escalates to a full connection reconnect after
  `ws_stale_reconnect_after` (3) consecutive stale cycles for the same
  symbol, instead of retrying the same narrow per-symbol resubscribe forever
  (confirmed in production logs: the old approach could retry 30+ times with
  zero recovery).
- EMA34_RSI/Pivot_Supertrend specifically: `PriceStream` converted from a
  fixed NIFTY/SENSEX-only list to the same dynamic (`add_instruments()`)
  pattern MCX/VWAP_NoHA/Batman already used, so an open option leg's LTP is
  actually WS-cached — previously `report_pnl_tick` could never see an open
  position for these two scripts specifically, since the option symbol was
  never subscribed at all.
- **2026-07-28, all 6 scripts:** Periodic re-push for legs in error_state.
  `push_leg_error()` previously only fired once, on the transition into
  error_state — if that one POST was lost (server busy, transient network
  blip), the UI's error badge silently never appeared, even though
  state.json correctly tracked the error the whole time (confirmed in
  production, 2026-07-28: three legs sat in `exit_failed` for 1-4 hours
  with no UI error shown). New `StrategyEngine._repush_active_errors()`
  re-pushes at most once per `config.error_repush_interval_sec` (60s,
  new config field) for every leg still in `error_state`, called once per
  `run_cycle()`. Dispatched via the existing `_pnl_executor` (not
  `_fill_executor`), same reasoning as `report_pnl_tick`: must never queue
  behind a fill-watcher stuck for minutes in a reprice loop. New
  `_last_error_push: dict[str, datetime]` tracks per-leg last-push time and
  self-clears once a leg's error is resolved. Covered by
  `strategies/test/test_strategy_pnl_executor.py`.
- **2026-07-28, all 6 scripts:** `threading.stack_size(1024 * 1024)` set at
  module load, before any thread is created. Python's default (8MB per
  thread) reserves ~96MB of virtual address space across the ~12 threads
  these scripts run at once (fill-watchers, signal-refresh, PnL push, the
  trade-log writer, PriceStream's watchdog/WS threads) -- none of which do
  anything beyond simple polling loops and REST calls, nowhere near deep
  recursion. That ~96MB comes directly out of the `STRATEGY_MEMORY_LIMIT_MB`
  `RLIMIT_AS` cap (`blueprints/python_strategy.py`'s `set_resource_limits()`,
  1024MB by default) every strategy subprocess runs under -- confirmed in
  production as the actual ceiling behind `RuntimeError: can't start new
  thread` (2026-07-28, both on the Combined script's trade-log-writer spawn
  and Batman's repair-fire dispatch). 1MB per thread is a generous margin
  for this workload while reclaiming the bulk of that reserved space.

  **Companion `.env` changes (not a code diff, so not tracked by git —
  noted here for context since they were applied alongside this fix on
  the same day):** `STRATEGY_MEMORY_LIMIT_MB` raised `1024` → `2048`
  (doubles the `RLIMIT_AS` ceiling itself), and `OPENBLAS_NUM_THREADS` /
  `OMP_NUM_THREADS` / `MKL_NUM_THREADS` / `NUMEXPR_NUM_THREADS` /
  `NUMBA_NUM_THREADS` all set to `2` (previously unset, meaning OpenBLAS/
  MKL default to one native thread per CPU core — those threads bypass
  Python's `threading` module entirely, so the stack-size fix above has no
  effect on them). Confirmed on a live process
  (`MCX_CrudeOil_EMA9_RSI_Intraday_1`): `VmPeak` sits at a stable
  ~1017MB regardless of these code-level changes (measured identical
  before and after) — the actual protection came from doubling the
  ceiling, not from either thread change reducing real usage. Both
  settings require an `openalgo.service` restart to apply to newly-spawned
  strategy subprocesses (read once via `os.environ.get(...)` at process
  spawn time).
- **2026-07-27, all 6 scripts:** `Broker.connect()` now passes
  `auto_reconnect=False` to the `api()` client. The SDK's own built-in
  auto-reconnect thread (`openalgo` package's `feed.py`) was racing each
  script's own `PriceStream._watchdog_loop`, which already owns full
  reconnect + resubscribe on the same client — both independently calling
  `_do_connect()` on `self.ws` could tear down/replace the socket
  concurrently and immediately trigger another spurious close. Observed in
  production as a repeating ~45-50s "connection down" cycle that never
  settled (70-100+ reconnects in a single session). The watchdog is now the
  sole owner of reconnect for every script.
- **2026-07-29, 5 scripts (Combined, EMA34_RSI, Pivot_Supertrend, VWAP_NoHA,
  Expiry_Batman — NOT MCX, which never subscribes to `NSE_INDEX`/
  `BSE_INDEX`):** widened WebSocket staleness threshold during the first
  ~45 minutes after market open. `NIFTY.NSE_INDEX`/`SENSEX.BSE_INDEX` only
  tick when the index actually recalculates off its constituents trading,
  which is naturally burstier right at 09:15 open than the rest of the day
  — legitimate gaps wider than the flat `ws_stale_seconds` (20s) threshold.
  `PriceStream`'s watchdog was misreading that normal opening-minutes
  irregularity as a dead connection and forcing repeated resubscribes;
  confirmed in production (2026-07-29) all the way down to real
  Unsubscribe/resubscribe cycles at the broker adapter
  (`fyers_websocket_adapter`), 23-53 events per script, all confined to the
  09:15-09:52 window and self-resolving once tick cadence settled.
  New `Config.ws_stale_seconds_open` (60.0) and
  `Config.ws_post_open_grace_until` (`time(10, 0)`); new module-level
  `_current_ws_stale_threshold()` returns `ws_stale_seconds_open` for
  `09:15 <= now < ws_post_open_grace_until` and the normal
  `ws_stale_seconds` otherwise. Only `_watchdog_loop()`'s
  reconnect-triggering staleness check uses this — `get_ltp()`'s
  REST-fallback `max_age` is untouched everywhere, since a REST fallback is
  cheap and harmless regardless of time of day. Covered by
  `strategies/test/test_ws_stale_threshold.py`.
- **2026-07-29, same 5 scripts — follow-up found during a targeted PnL-review
  pass:** `report_pnl_tick()`'s own `get_ltp()` call still used the flat
  `config.ws_stale_seconds` (20s), not `_current_ws_stale_threshold()`
  introduced by the fix above. Result: a leg entered during the 09:15-10:00
  post-open grace window could flicker in and out of the pushed PnL payload
  every ~20s even on a connection the watchdog now correctly judges healthy
  (up to 60s of gap tolerated there) — the exact visual symptom of the WS
  bug already fixed today, but recurring every morning from this threshold
  mismatch alone, independent of any actual connection problem. Changed the
  `max_age` argument in each script's `report_pnl_tick()` to call
  `_current_ws_stale_threshold()` instead, so both the watchdog's
  reconnect-triggering check and the PnL-reporting freshness check agree on
  what counts as stale at any given moment. Deliberately did NOT add a REST
  fallback to `report_pnl_tick()` itself — it stays WS-only by design (a
  1-second job doing a REST `quotes()` call per open leg would spam the
  broker all day); this fix only aligns the threshold, not the fallback
  behavior. Covered by `test_report_pnl_tick_uses_current_ws_stale_threshold`
  in `strategies/test/test_strategy_pnl_executor.py`.

  **Noted but explicitly out of scope for this fix:** `Expiry_Batman`'s
  `_aggregate_unrealized_pnl()` has the exact same `config.ws_stale_seconds`
  gap, but it's a decision-affecting function (drives the
  universal-exit-PnL breach check), not a display-only one — changing it
  needs separate, more careful consideration and was not requested.
- **2026-07-29, 5 scripts (Combined, EMA34_RSI, Pivot_Supertrend, MCX,
  VWAP_NoHA — NOT Expiry_Batman, which has no candle-based indicator
  signal at all: confirmed by grep, it's a pure straddle-entry +
  spot-move-triggered repair strategy with zero `client.history()`/
  `get_signal()` calls):** `get_signal()`/`_get_option_signal()`'s
  indicator-refresh throttle replaced a pure rolling timer ("has
  `indicator_refresh_interval` (15s) passed since the last fetch?") with
  one that's aware of where the actual candle boundaries fall. The old
  timer had no idea a 3-minute (2-minute for VWAP_NoHA's option-level
  signal) candle only closes once every 180s (120s) — it fetched roughly
  12 (8) times per candle, ~11 (7) of them wasted re-confirming the same
  still-open candle, and the one useful fetch could land anywhere up to
  15s late relative to the true close depending on timing phase.

  New `_current_candle_boundary(interval_minutes)` computes the
  start-of-bucket timestamp for "now" (e.g. 16:16:42 → 16:15:00 for a 3m
  bucket). New `_candle_key_boundary(candle_key)` parses a cached signal's
  own `candle_key` (`str(bars.index[-1])`) back into a datetime for direct
  comparison. `get_signal()` now fetches only when the CACHED signal's own
  candle is behind the current boundary — once it catches up, no further
  fetches happen until the next boundary arrives, and if a fetch attempt
  doesn't yield the new candle yet (broker-side finalization lag), it
  keeps retrying every tick instead of waiting out a fixed interval
  (bounded by the pre-existing `_signal_refresh_pending` guard, so at most
  one fetch is ever in flight per instrument/leg). Net effect, confirmed
  by a full simulated 09:15-15:30 session in
  `strategies/test/test_candle_boundary_refresh.py`: ~151 fetches over the whole
  session versus ~1500 under the old rolling-only throttle — roughly a
  10x reduction — while also cutting worst-case new-candle detection
  latency to ~`scheduler_interval` (10s) + one broker round-trip, down
  from up to `indicator_refresh_interval` (15s) + round-trip + a possible
  extra scheduler cycle.

  Combined/Pivot_Supertrend's independent `due_daily` check (daily pivot
  refresh, its own 600s cadence) is unaffected — it still triggers on its
  own schedule regardless of candle-boundary state, since the daily pivot
  has nothing to do with 3-minute candles.
- **2026-07-29, 4 scripts (Combined, MCX, VWAP_NoHA, Expiry_Batman —
  EMA34_RSI/Pivot_Supertrend intentionally left untouched, since those
  standalone scripts are no longer deployed):** `PriceStream._watchdog_loop()`'s
  full-reconnect escalation rule replaced. The OLD rule was "ANY single
  tracked symbol stale for `ws_stale_reconnect_after` (3) consecutive
  cycles → full reconnect," shared across every symbol on the connection.
  Confirmed in production, 2026-07-29 (MCX): a single thinly-traded option
  leg stayed stale for an extended stretch — genuine low liquidity, not a
  broken feed — while the futures contract on the SAME connection ticked
  fine the whole time. The old rule escalated anyway, tearing down and
  disrupting the healthy futures stream for no possible benefit, since
  reconnecting cannot make an illiquid contract start trading.

  Three coordinated changes:
  1. **Majority-based escalation** — a full reconnect now only fires when
     more than half of tracked symbols are simultaneously stuck past the
     streak limit (`len(symbols_at_limit) > len(all_keys) / 2`), a real
     signal the whole connection is broken, not just one contract. A
     minority/single stale symbol never escalates on its own.
  2. **Per-symbol backoff** (`_symbol_backoff_step`/`_symbol_next_retry_at`,
     new `PriceStream` instance state) — independent retry pacing per
     `(symbol, exchange)`, using the same `(1, 2, 5, 10, 30)` backoff shape
     as the connection-wide path, but scoped so one chronically stale
     symbol's growing wait never slows down retries for a different
     symbol. Cleared in `remove_instruments()` alongside `_stale_streak`,
     and reset the moment a symbol produces a fresh tick again.
  3. **REST cross-check before escalating** — new
     `_confirm_genuinely_broken_via_rest()` calls the broker's `quotes()`
     REST endpoint for the majority-stale symbols before actually
     reconnecting. If REST shows the price has genuinely moved since the
     last cached tick, the WS feed really is failing to deliver and the
     reconnect proceeds. If REST also shows the exact same frozen price,
     it's thin liquidity, not a broken feed — the disruptive reconnect is
     skipped and per-symbol backoff keeps retrying instead. A REST call
     that itself errors counts as "can't confirm," not as proof of
     brokenness (needs only one symbol to show real movement to proceed).

  Covered by `strategies/test/test_pricestream_reconnect_backoff.py`,
  including a full simulated 09:15-15:30 session with one permanently
  thin symbol confirming zero full reconnects across the entire day, and
  a companion test confirming a genuine simultaneous outage across all
  tracked symbols still correctly escalates.

- **2026-07-30, same 4 scripts — per-symbol retry no longer calls
  `unsubscribe_ltp()` before `subscribe_ltp()`.** Confirmed in production
  (Combined and Batman both stuck on `NIFTY.NSE_INDEX` for 7+ minutes,
  retrying every 15-30s) that this unsubscribe/subscribe pair never once
  self-recovered a stuck feed, while a single clean manual subscribe (no
  preceding unsubscribe) via `/websocket/test` recovered it every time it
  was tried — a fully consistent pattern across multiple occurrences.
  Root cause: Fyers' HSM protocol has no real per-symbol unsubscribe (see
  the `broker/fyers/streaming/` section's `unsubscribe_symbols()` entry
  above) — the "unsubscribe" step only ever cleared OpenAlgo's own
  tracking dicts, it never told Fyers to actually stop the token. So every
  retry cycle was, from Fyers' perspective, a redundant re-subscribe
  request for a token it already considered active, sent immediately
  after OpenAlgo wiped its own bookkeeping for it — plausibly confusing or
  rate-limited by Fyers' server given it repeated every 15-30s for
  minutes on end. The per-symbol retry path now calls `subscribe_ltp()`
  alone, since a subscribe to an already-subscribed token is a safe,
  idempotent re-affirmation on its own.

  Covered by a new test in `strategies/test/test_pricestream_reconnect_backoff.py`
  (`test_per_symbol_retry_never_calls_unsubscribe`) asserting
  `unsubscribe_ltp` is never called on the per-symbol retry path while
  `subscribe_ltp` still is; all 11 tests in that file pass.

- **2026-08-01, `broker/fyers/streaming/fyers_token_converter.py` —
  `FyersTokenConverter.convert_symbols_to_hsm()` no longer trusts Fyers'
  echoed symbol string as the HSM-token-to-symbol mapping key for
  unambiguous single-symbol requests.** Root-caused via production log
  evidence: `CRUDEOIL17AUG267850CE`/`PE` and the NIFTY index showed "HSM
  token not in mappings" on every single tick (11,646 occurrences in one
  ~3.5 hour window), while other MCX symbols on the same connection
  (`CRUDEOIL17AUG267900PE`, `CRUDEOIL19AUG26FUT`) ticked fine. The warning
  log itself carried the smoking gun: `fyers_symbol=CRUDEOIL17AUG26C7850`
  (the correct live-tick format) vs. `original_symbol=MCX:CRUDEOIL26AUG7850CE`
  (day-of-month dropped) — same instrument (numeric HSM token matched the
  DB's token exactly), different string.

  This is the same class of Fyers `/data/symbol-token` API unreliability
  already documented in the 2026-07-30 entry above (that fix stopped
  trusting the API to preserve symbol *order/pairing* across a
  multi-symbol request), just one layer deeper: even a single, unbatched
  request — confirmed via `_flush_hsm_batch()`, which already sends one
  symbol per call in production — can get back a `validSymbol` key that
  doesn't match what was sent, while the fytoken/HSM token underneath
  still resolves to the correct instrument. `FyersAdapter.subscribe_symbols()`
  joins on that returned string against its own `get_br_symbol()` output
  (a DB lookup), so any mismatch silently breaks the HSM-token-to-symbol
  join forever for that token.

  Side effect confirmed by reading the fallback chain in
  `fyers_adapter.py`'s tick-routing code: when exactly one symbol is
  subscribed, a last-resort "single subscription match" fallback papers
  over the failure. MCX's normal trading pattern is **two** concurrent
  subscriptions (futures contract + whichever option leg is open), so
  that fallback doesn't apply — the tick is logged as "No HSM token
  match" and silently dropped, forcing the strategy onto its REST-quotes
  fallback ("WS LTP stale/missing") for the rest of that instrument's
  life on the connection. No wrong orders or corrupted positions result
  (REST fallback still drives PnL/exits correctly), but it defeats the
  live WS feed for that symbol during an open trade.

  **Fix**: when the request is unambiguous (exactly one brsymbol sent,
  exactly one valid symbol returned), `token_mappings[hsm_token]` is set
  to the brsymbol we sent, not the string Fyers echoed back. Batched
  multi-symbol requests (no real caller does this today, but kept for
  safety) keep the prior behavior rather than risk guessing a wrong
  pairing among several ambiguous candidates.

  Covered by `test/test_fyers_token_converter_symbol_echo.py` (4 tests:
  single-symbol echo-mismatch uses our own sent brsymbol, matching-echo
  case is unchanged, ambiguous multi-symbol batch keeps old behavior, and
  a mismatch logs a warning). Pre-existing
  `test/test_fyers_hsm_batch_and_unsubscribe.py`,
  `test/test_fyers_hsm_raw_token_staleness.py`, and
  `test/test_fyers_reconnect.py` (21 tests total) still pass unchanged.

## Expiry API returns future dates only: `Nifty_OI_Positional_MonthlySell_1` cycle start (2026-11-03)

**The contract, which is upstream's, not this fork's.** Since upstream
`440b78ef2` (2026-05-07, `fix(groww/expiry): drop expired expiries ...`,
#1392), `services/expiry_service.py` drops every expiry before today
before returning: *"Drop expired dates and sort chronologically."* So
`client.expiry()` / `/api/v1/expiry` never contains a past date. On
2026-11-03 the live NIFTY options list started at `03-NOV-26` -- today.

**What it broke.** `Nifty_OI_Positional_MonthlySell_1` was first committed
2026-08-23, three and a half months after that change, and its
`resolve_cycle_start_date()` anchored on the PREVIOUS monthly expiry:

```python
past_month_ends = sorted(v for v in month_ends.values() if v < today)
if not past_month_ends:
    return None
```

`past_month_ends` was therefore always empty and the function returned
`None` on every day it ever ran (`Cycle start date resolved: None` in the
live log). The 09:30 cycle-start entry is gated on it, so it never fired --
from the day the script was written. Nobody noticed because entries still
happened through the position checks' re-entry search.

**The fix, in that script only.** The cycle's expiry is resolved FORWARD
each day (`resolve_cycle_expiry_date()`: earliest month-end at or after
today -- the same forward-only principle `Nifty_LEAPS_OptionsSell`'s
`resolve_hedge_monthly_expiry()` relies on) and persisted as
`StrategyState.cycle_expiry_seen`. On the first trading day that stored
date is in the past, the cycle has ended, and `cycle_start_date` is the
first trading day after it -- also persisted, so a restart on that day
still recognises it.

**A second defect in the same path.** `_next_trading_day()` skipped
weekends only. 24-Nov-2026 is a trading holiday (Prakash Gurpurb Sri Guru
Nanak Dev -- it is why November's monthly moved to Monday 23-Nov), so the
weekday rule would have named 24-Nov as the next cycle start, a day the
strategy never runs, and the entry would still have been missed. The next
trading day now comes from `utils.trading_calendar.next_trading_day`
(holiday-aware, backed by `market_calendar_service`), with the same
weekday-only fallback `Nifty_LEAPS_OptionsSell` uses if the import is
unavailable in the strategy subprocess. Verified: the real calendar
returns 2026-11-25 for the day after 2026-11-23.

**Scope.** Checked every script in `strategies/deployed/` that calls
`client.expiry()`: none other anchors on a past expiry. The rule for any
future one: **if logic needs a past expiry, remember it while it is still
in the future -- never query for it.**

**Upstream sync note.** Nothing to merge here: the filter is already
upstream. But if upstream ever stops dropping expired dates, this fix
still works (it never reads a past date from the API), whereas a revert of
it would silently go back to returning `None`.

## Nifty_OI_Positional_MonthlySell_1: open-leg position checks, hedge width, OI log (2026-11-04)

Four defects found in the first live run (04-Nov-2026), all in
`strategies/deployed/Nifty_OI_Positional_MonthlySell_1_20260821180000.py`.

**Open legs never ran a position check.** `evaluate()` dispatched the
tiered SL before the position check on every tick, and both share the
per-leg `_eval_pending` guard, so the check always found the leg busy and
returned. No open leg ran its 11:30 / 13:30 / 15:30 check, and the 15:30
square-off on the captured expiry lives inside that check, so 23-Nov would
not have been closed. The order is now check first, then SL. They stay on
one guard on purpose: `_exit`'s in-flight test is not atomic. While a check
retries on a late candle (up to 90s) it runs the SL itself every
`scheduler_interval`, and stops if the SL has sent an exit or put the leg
in error. The test harness's `InlineExecutor` had hidden this; t20 uses the
real thread pool.

**Hedge stopped at the edge of the short scan's chain.** The hedge reused
the short scan's chain (16 strikes a side, 800 points), so the "closest to
20%" strike was the window's last one: 24600CE at 60.00 against a 24.31
target. It now fetches a wider chain (30, then 60, then 100 strikes, the
API cap) until a strike is priced at or below the target, and still takes
the closest available strike rather than selling naked if none is.

**The "(open)" OI line measured against zero.** It subtracted
`pos.reference_premium` / `reference_oi`, which nothing sets. It now uses
the day's Reference Snapshot, the same basis as the position check.

**Gap-day wait logged every 10s.** The wait for the 09:45 candle is logged
once and nothing is re-measured until 09:46, which then decides the
reference as before.

**Previous close skipped weekends only.** `resolve_previous_trading_day`
named 24-Nov-2026 (a holiday) as the previous day for 25-Nov, the next
cycle's first day, so every option's previous-close reference read an empty
history and no strike could qualify. It now uses
`utils.trading_calendar.prev_trading_day` and also skips SPECIAL_SESSION
dates (author: "skip muhurt trading"), so 09-Nov-2026 measures from Friday
06-Nov rather than the one-hour Muhurat session on Sunday 08-Nov. If the
calendar cannot load its holiday list it degrades to weekends-only, so the
startup health check now prints a `Trading Calendar` line saying which.

## Shoonya history: the previous day's last intraday candle carries the next morning's pre-open (2026-11-05)

**Broker data quirk, not an OpenAlgo bug.** For `NSE_INDEX` and `NSE`
symbols, Shoonya's intraday history (`TPSeries`, every interval above 1m)
folds the next morning's 09:14 pre-open price into the PREVIOUS day's last
candle. OpenAlgo does not build these candles: `broker/shoonya/api/data.py`
passes the interval straight to the broker (`"15m"` -> `intrv="15"`), so the
candle arrives already altered.

The candle is correct until the pre-open happens. Read at 22:11 on 04-Nov,
the 04-Nov 15:15 15m candle closed at 23960.60. Read at 10:55 on 05-Nov,
after the 05-Nov pre-open, the same candle closed at 24378.05, which is that
morning's pre-open price, and its high was stretched to match. So a check
made the same evening passes, and anything read after 09:08 the next day is
wrong. Measured live on 05-Nov-2026, 04-Nov's last candle:

| Interval | NIFTY (NSE_INDEX) last close | RELIANCE (NSE) last close | NIFTY23NOV2624300CE (NFO) |
|---|---|---|---|
| 1m (15:29) | 23960.60 correct | 1311.00 correct | 147.00 correct |
| 3m (15:27) | 24378.05 **pre-open** | 1324.00 **pre-open** | 147.00 correct |
| 5m (15:25) | 24378.05 **pre-open** | 1324.00 **pre-open** | 147.00 correct |
| 15m / 30m / 1h / 2h (15:15) | 24378.05 **pre-open** | 1324.00 **pre-open** | 147.00 correct |
| D (daily) | 23960.60 correct | 1311.00 correct | 145.15 (official close) |

- **Affected:** every interval above 1m (3m, 5m, 15m, 30m, 1h, 2h) on
  segments with a pre-open session: NSE equity and NSE indices. Seen on all
  27 completed days checked (25-Sep to 04-Nov-2026), not just gap days.
- **Not affected:** the 1m series (there the pre-open is its own bar, dated
  the new day at 09:14, and the 15:29 bar carries the real close), the daily
  series, and NFO options (no pre-open session). A today-only read, such as
  the 5m 09:30 candle, is also unaffected.
- **Symptom:** any "previous close" or "previous candle" taken from intraday
  candles is the same morning's pre-open price. A gap measured against it
  comes out near zero on a gap day; an indicator's last bar of each day jumps.

**Impact on the deployed strategies**

- `Nifty_OI_Positional_MonthlySell_1`: the 09:31 gap test measured spot
  against the 15m candle, so both live days took the wrong reference mode.
  04-Nov logged +0.73% for a true +0.46%; 05-Nov logged -0.148% for a true
  +1.54%. **Fixed:** `fetch_previous_session_close` reads the 1m candles of
  the previous day only, and the `[Reference]` log line now prints
  yesterday's close and the NIFTY price used, with their times. Its option
  references (NFO 15m) were never affected.
- `Nifty_LEAPS_OptionsSell_1` (RSI 1h): the first check of each morning sees
  the previous day's 15:15 RSI computed on the altered close. Over 6 weeks,
  4 of about 28 morning checks went wrong: crossings missed on 09-Oct
  (up through 32), 21-Oct (up through 52) and 28-Oct (down through 52), and
  an extra crossing down through 52 on 12-Oct. Its own 05-Nov log showed
  `candle=2026-11-04 15:15 close=24378.05 rsi=84.29`; the real values are
  close 23960.60, RSI 76.83.
- `Nifty_LEAPS_HAMACD_2h_1` (HA-MACD 2h): the values shift (04-Nov 15:15
  MACD minus signal +66.54 against +55.19 on real closes) but the side
  differed on 1 bar in 64, not at a morning check.
- **Both LEAPS scripts fixed** with `_restore_last_candles`, called in the
  signal function before any indicator is computed. It rebuilds each
  completed day's last candle (open, high, low, close) from that day's own
  1m bars, leaves today's candles alone, caches each completed day once
  (the first check after a start fetches about 40 days of 1m, ~4s; later
  checks fetch only the newly completed day), and on a 1m failure keeps the
  broker's candles with a `[Candles]` warning rather than skipping the
  signal. Run live on 05-Nov it gave RSI 84.79 (prev 76.83) and HA-MACD
  +288.54 / +233.37, matching an independent rebuild. Tests:
  `test/test_leaps_last_candle.py`, each guard seen to fail when removed.

**Rule for any new script on Shoonya:** never take a previous day's close
from intraday candles. Use the 1m series of that day alone, or the daily
series. If an indicator spans the day boundary on intraday candles, rebuild
each completed day's last candle from that day's 1m bars before computing.
The 15:31 same-day check is not a valid test of this: the candle only
changes the next morning.

## NIFTY's day close: intraday candles end on the last price, not the official close (2026-12-12)

Found from a chart comparison. On 11-Dec-2026 the RSI LEAPS script logged RSI
31.88 on the 10:15 candle and reversed PE to CE; the chart showed about 33. The
RSI formula was right. The 15:15 candles of earlier days had the wrong close.

Intraday history (1m, 1h, 2h) stops at 15:30 with the last traded price. The
official close is published later and only the daily (`D`) series has it.
Charting platforms put the official close on the day's last candle.

| Period in the 1m data | 15:15 to 15:28 | 15:29 bar |
|---|---|---|
| Up to 31-Jul-2026 | normal ticks | last price, differs from the official close by up to 0.18% |
| 03-Aug to 04-Dec-2026 | price frozen | official close, except 23-Nov, 30-Nov and 03-Dec |
| From 07-Dec-2026 | normal ticks | last price, differs by up to 0.29% |

So the 2026-11-05 section above, which calls the 1m 15:29 close correct, held
only for the middle period.

- **Fix in both LEAPS scripts:** `_apply_official_closes`, called right after
  `_restore_last_candles`. Each completed day's 15:15 candle takes the daily
  close, cached per day (one extra `D` call, 0.5s). Today's candles are never
  changed. If the daily close is missing the last price is kept, with a warning.
- **The official close is always used** when the broker serves one, however far
  it is from the last price (user rule, 2026-12-12). On 30-Nov it is 26150.55,
  179 points above the last price. The compared chart appears to show the last
  price that day, so its RSI can differ slightly: 56.66 against 56.70 after the
  last 11-Dec candle.
- **Replay of the real signal code** on broker history, old against new: RSI,
  17-Aug to 11-Dec, 480 checks, only the two 11-Dec reversals change (both
  gone). HA-MACD, 11-Nov to 11-Dec, 66 checks, no side changes.
- **Both OI scripts** (`Nifty_OI_Positional_MonthlySell_1`,
  `Nifty_OI_WeeklyBuy_MonthlySell_1`): the previous close of the morning gap test
  (0.5% limit) is now the official one (`_official_day_close`); the log label
  reads `11-Dec official`. From 08-Dec to 11-Dec the gap had been off by up to
  0.29 points, with the same reference mode on all four days. If no official
  close is served, the last price is used with a `[Close]` warning.
- **OI Positional, option references:** on a normal (no gap) day the previous
  day's premium of each strike is now that option's official close, one extra
  `D` call per strike per day (about 0.5s). Its OI stays on the last 15m candle,
  because the daily series reports every option's OI as 0. If the official close
  is not served, the last price is used with a warning, is not remembered, and
  the next check asks again. Compared on 22 December strikes over 8 to 11 Dec,
  four times a day: 2 of 352 verdicts change (9 Dec, 25000PE and 26800PE).
  `Nifty_OI_WeeklyBuy_MonthlySell_1` still takes its option references from
  intraday candles (user decision, 2026-12-12).
- Not yet observed: whether yesterday's daily bar is already served at 09:31.
  It was correct at 10:55 on 05-Nov.
- Tests: `test/test_leaps_last_candle.py`, `test/test_oi_positional_strategy.py`
  and `strategies/test/test_oi_weekly_monthly_simulation.py`.

**Rule:** take a previous day's close from the daily series.

## Shoonya option chain is slow: size client timeouts from measurements (2026-11-05)

**What went wrong.** The hedge fix above widened the hedge's option chain
to 30, then 60, then 100 strikes, and I estimated "a second or two" without
measuring. Live on 05-Nov-2026 the 30-strike call timed out on the strategy's
10s client timeout (`Environment.timeout`), and the hedge fell back to
23600PE at 68.90 against a 26.33 target. The `Nifty_LEAPS_OptionsSell_1`
config comment already recorded 32.5s for a 120-strike request; I had not
read it.

**Why it is slow.** On Shoonya, OpenAlgo quotes an option chain in batches
of 20 symbols with a 1s pause between batches
(`broker/shoonya/api/data.py`, `get_multiquotes`: `BATCH_SIZE = 20`,
`RATE_LIMIT_DELAY = 1.0`). A chain of strike_count N holds 2N+1 strikes, CE
and PE each, so the time grows with N. Measured live on 05-Nov-2026 against
the production server, with `with_quotes=True`:

| strike_count | strikes | time |
|---|---|---|
| 16 (short scan, band 1) | 33 | 6.3s |
| 30 | 61 | 10.0s |
| 60 | 121 | 19.4s |
| 100 | 201 | 35.9s |

**Fix in `Nifty_OI_Positional_MonthlySell_1`.** A separate client
(`Broker.connect_hedge_chain_client`, `Environment.hedge_chain_timeout =
60.0`) is used for option-chain calls only: the short scan and the hedge's
wider chain. Orders, quotes and history keep the 10s and 3s timeouts, so
nothing that places or checks an order waits 60s. A widened hedge search
can now take up to about 30s before the hedge order goes in (30 then 60
strikes); the short scan's band 2 (32 strikes, about 10.5s) would also
have timed out before this. Test: t27.

**Rule for any new strategy or change on Shoonya:**
- **Measure any new or wider API call against the live server before
  shipping it**, at the size the code will request, and set the timeout
  from that number with headroom. Never estimate a latency.
- **Option chains, multiquotes and long history ranges get their own
  longer-timeout client.** Never raise the main client's timeout to fit
  them: order placement and fill polling must keep failing fast.
- **A timeout must fail safe.** Every chain caller here turns a failure
  into "no entry this time" or the closest strike already in hand, never a
  naked short; keep it that way.
- **Read the other deployed scripts' config comments for a measured number
  before writing a new one.** Several record real latencies.

## Nifty_OI_Positional_MonthlySell_1: 09:46 entry check, compared values in the log (2026-11-05)

- **09:45 entry-only check, every trading day** (author: "9:46 if position
  is not open, then take position"). `daily_decision_times` is now 09:45,
  11:30, 13:30, 15:30, each run one minute late; `entry_only_times =
  (09:45,)`. At 09:46 a flat leg searches with the usual rules and may
  enter; an open leg is left alone (its stop-loss keeps running, its verdict
  is next judged at 11:30). On a gap day the 09:30 reference is fixed in the
  same 09:46 tick, before the legs are evaluated. On the expiry date a 09:46
  entry past day 15 takes next month's contract and is squared off at 15:30
  with everything else, as the existing expiry-day rule already does for
  11:30 and 13:30.
- **Every check logs the numbers it decides on.** Candidate lines and
  position-check lines now read, for example,
  `premium now=135.10 vs ref=154.50 (-19.40) | OI now=1,234,000 vs ref=318,800 (+915,200) -> weakening`.
- Tests t28 and t29; t6 updated for the new slot list.

## Nifty_OI_Positional_MonthlySell_1: weekly hedge with a rollover (2026-11-05)

The hedge used to sit in the short's own monthly expiry at 20% of the short's
premium, bought once at entry. It is now a **weekly** hedge at **10% of the
sold strike's current premium**, rolled every week.

- **Which weekly.** From the NIFTY **options** expiry list
  (`instrumenttype="options"`, the same source as
  `Nifty_Sensex_VWAP_NoHA_Intraday.resolve_current_week_expiry`), the first
  expiry whose roll day is still after today. The roll day is the trading day
  before the expiry, from `resolve_previous_trading_day`, so holidays and the
  Muhurat session are skipped (09-Nov-2026 rolls on Friday 06-Nov, 23-Nov on
  Friday 20-Nov). VWAP switches week only on the expiry day itself; this
  switches a day earlier, by the author's rule. The monthly short keeps the
  futures list (`fetch_monthly_expiries`), which has no weeklies.
- **Cap.** Never later than the short's own expiry or the cycle's square-off
  date (`marked_expiry`), whichever is sooner. A hedge that has reached the
  cap is not rolled again.
- **New trade.** Hedge in the weekly above. On a roll day that is already the
  next week's expiry (author: "if its one day before expiry, hedge to be
  taken on next week expiry"). The short scan's chain is reused only when the
  hedge shares the short's expiry; otherwise the weekly chain is fetched.
- **Rollover, 15:00-15:20 on the roll day.** The order is fixed: SL check, read
  the sold strike's live premium, pick the next weekly at 10%, SL check
  again, BUY the new hedge, and only after it fills SELL the old one. The old
  hedge's result is a separate trade row (`hedge_roll`), added to the day's
  PnL and to `rolled_hedges_pnl` on the position's close line.
- **Failures.** A refused or unfilled BUY keeps the old hedge and retries
  every 30s until 15:20, then sends one Telegram alert and retries from 09:30
  on the next trading day. A BUY still resting after the reprices is
  cancelled, and its fill is used if it completed meanwhile. A placeorder
  with no clear answer, or a restart between recording the roll and its
  order id, stops rolling for the day with an alert naming the symbol to
  check, and never re-buys blind. An old hedge whose SELL fails is kept in
  `LegState.leftover_hedges` and retried every 60s, even after the position
  has closed; one past its expiry is booked at 0.
- **Positions opened before this change** have no `hedge_expiry` and are
  never rolled (the open 23-Nov PE's hedge already shares its expiry).
- **Measured live, 05-Nov-2026:** a weekly chain on Shoonya takes 17.5s at 30
  strikes, 21.2s at 60, 37.0s at 100, all inside the 60s chain client. A roll
  reaching a 10% target took 34.6s (30, then 60 strikes); the SL is checked
  before and after that read.
- **Known limit:** the roll's BUY uses the shared `poll_fill`, so in the worst
  case (an order that will not fill) the leg's SL waits for its reprices, the
  same as for any other order this script sends.
- Tests t30-t37 (t23 and t27 now pin the old 20% target: they test chain
  widening, not the percentage).

## Nifty_OI_Positional_MonthlySell_1: delta 0.22-0.32 is a hard limit (2026-11-05)

Before, 0.22-0.32 only decided whether the scan widened from 8 to 16 strikes:
every scanned strike was ranked by closeness to 0.27 and the first weakening
one was sold, whatever its delta. The live 05-Nov 13:31 CE scan ranked 24600CE
(0.467) and 25300CE (0.139) as candidates. Now (author: "delta .32 make it
hard limit", and 0.22 too) a strike whose |delta| is outside 0.22-0.32 is
never sold, edges included; the log lists them as "outside delta 0.22-0.32,
not considered". If no strike inside the range is weakening, there is no
trade. Test t40.

## Strategy scripts cannot import platform `utils`: trading calendar via the API (2026-11-05)

The strategy host starts `python -u strategies/scripts/<file>.py` with the app
root as cwd, so only the **scripts folder** is on `sys.path`.
`from utils.trading_calendar import ...` therefore always failed in a running
strategy, and the scripts silently used a weekends-only calendar. The live OI
log of 05-Nov-2026 showed `Trading Calendar : NOT LOADED`. Local tests never
saw it because their loaders add the path themselves. Reproduced with the
host's path: `No module named 'utils'`.

- **Fix (OI positional and both LEAPS):** holidays come from the OpenAlgo API,
  `client.holidays(year)`, which reads the same `market_holidays` table as
  `utils.trading_calendar`. Each year is fetched once and kept; a failure
  falls back to weekends only, warns at most every 5 minutes, and is retried
  after 5 minutes. The health check prints the result.
- **Rules:** closed = `TRADING_HOLIDAY` with `NFO` in `closed_exchanges`.
  `SPECIAL_SESSION` (Muhurat) is a session (OI skips it for the previous
  close; LEAPS never rolls on it). `SETTLEMENT_HOLIDAY` closes nothing,
  unlike `utils.trading_calendar`, which counts any entry with no closed
  exchanges as a special session.
- **An empty list is "not loaded".** The platform answers `success` with
  `[]` both for a year it has no seed for (`seed_holidays_2027` does not
  exist yet) and when its own database read fails.
- **What it had broken:** OI's previous close on 25-Nov-2026 (would read
  24-Nov, a holiday) and holiday-adjacent weekly roll days; in LEAPS an 18th
  that is a weekday holiday became a roll date the strategy never runs on, so
  that month's hedge roll was skipped (not "one day early or late", as its
  comment claimed). No 18th in Nov or Dec 2026 is a holiday.
- **Rule for new scripts:** do not import from `utils/`, `services/` or
  `database/` in a strategy. Use the OpenAlgo API, and check a dependency
  with the host's import path, not with a test loader.
- Tests: OI t41; `test/test_leaps_calendar.py` (8, both scripts).

## Nifty_OI_Positional_MonthlySell_1: flat holds; one retry of a new-position search (2026-11-06)

- **Flat holds.** A position check now holds on `weakening` or `flat`
  (`config.hold_verdicts`) and closes only on `accumulation`. Flat is a
  premium or OI change of exactly zero against the day's reference. Entry is
  unchanged: only a weakening strike is sold.
- **One more search.** When a leg has no position and the search of the
  09:45, 11:30 or 13:30 check (each run a minute late), or the re-entry
  search one of them triggers, ends without a new position, the search runs
  once more `new_position_retry_min` (5) minutes later. Never a third time,
  never for 15:30 or the 09:30 cycle-start entry, never after the expiry-day
  square-off, and it applies only to opening a position, not to closing one.
  The pending retry is in memory: a restart drops it and the next check
  searches as usual.
- **Expiry day** needed no change: 11:30 and 13:30 run as normal checks
  (close on accumulation, then search; past the 15th a new entry takes next
  month's contract), and 15:30 squares off every open position.
- Tests t42, t43.
- **No 09:30 entry.** The cycle-start 09:30 entry evaluation is switched off
  (`config.cycle_start_entry_enabled = False`; author: "remove that rule
  taking position at 9:30 ... we can take position at 9:45"). The first entry
  of every day, a new cycle's first day included, is the 09:45 check (run at
  09:46). Test t44.

## OI Positional and both LEAPS strategies: two timing fixes (2026-11-14)

**`Nifty_OI_Positional_MonthlySell_1`: a stop-loss close is booked straight
away.** Before the day's reference is set (a gap day waits for 09:45), each
tick runs only `manage_sl_only()`. On 13-Nov the stop fired at 09:31:41 and
both exits filled then (short bought back at 162.55), but the trade rows,
the realized P&L and "Position closed" waited for `evaluate()` at 09:46:02.
`manage_sl_only()` now finalizes a leg whose two exits have filled. Test:
`test/test_oi_positional_strategy.py` t45, which replays the 13-Nov trade
(-3,165.50).

**`Nifty_LEAPS_HAMACD_2h_1` and `Nifty_LEAPS_OptionsSell_1` (RSI 1h): no
exit or entry before the session's first candle closes.** At 09:17 the
candle boundary moving from yesterday's last candle to today's 09:15 bucket
read as a new candle, so both strategies closed or opened a position on
yesterday's last candle. `_new_candle_closed()` now returns False while the
boundary is still 09:15. First decision of the day: 11:17 for 2h
(11:15 close + 2 min settle), 10:17 for RSI 1h; the restart path waits the
same way. The hedge roll already waited. Test:
`test/test_leaps_first_decision_time.py`.

## Both LEAPS strategies: option chains on a 60s client, hedge lookups retried (2026-11-17)

Live on 17-Nov-2026 10:30 (LEAPS RSI): RSI 64.0 qualified a PE entry and the
main strike (25000PE, 29DEC26) was found, then the hedge's optionchain()
(30 strikes each side, with quotes, about 10s on Shoonya) timed out on the
12s client. The strategy correctly refused to sell naked, but a failed hedge
lookup was not retried, so the entry waited for the next candle.

Same fix as `Nifty_OI_Positional_MonthlySell_1` (2026-11-05), in both
`Nifty_LEAPS_OptionsSell_1` and `Nifty_LEAPS_HAMACD_2h_1`:
- `Environment.chain_timeout = 60.0` and `Broker.connect_chain_client()`:
  every optionchain() call (main strike scan, hedge at entry, hedge at the
  monthly roll) goes through `StrategyEngine.chain_client`. Orders, quotes
  and history keep 12s / 3s.
- `StrategyEngine._select_hedge_with_retry()`: the hedge is retried every
  `main_strike_retry_interval_sec` (60s) for up to
  `main_strike_retry_window_sec` (600s), as the main strike already was.
  Used at entry and at the hedge roll. A Force Exit stops it at once. No
  hedge after the window still means no entry (never naked), and now also
  sends a Telegram error.
- Described in each script's module docstring and printed in the startup
  banner.

Test: `test/test_leaps_chain_timeout_retry.py` (16 cases, both scripts);
removing the retry or setting the timeout back to 12s fails it.

**Quarterly expiry table corrected (author's choice, 2026-11-17).** The
module docstrings said "Oct 21 onward -> March", one month earlier than the
code and the backtest, which roll on the 20th of the month before the expiry
month. The code is kept; the tables now read: Nov 21 - Feb 20 -> Mar,
Feb 21 - May 20 -> Jun, May 21 - Aug 20 -> Sep, Aug 21 - Nov 20 -> Dec.

## Both LEAPS strategies: the monthly hedge roll buys the new hedge first (2026-11-17)

Author: "buy new hedge first then close existing". The roll used to SELL the
old hedge first and then look for the new one, so a failure after the sale
(expiry lookup, no candidate, BUY rejected) left the short unhedged.

`_do_hedge_roll()` now: looks up the new hedge (60s chain client, retried for
600s) -> records `state.pending_roll` -> BUY -> only once FILLED,
`_complete_roll()` makes it the position's hedge and moves the old one to
`state.leftover_hedges` -> `_sell_leftover_hedges()` sells it.
- Any failure before the new hedge fills keeps the OLD hedge and sends a
  Telegram alert. Never unhedged.
- A BUY resting at the broker stays in `state.pending_roll` and is settled by
  `_settle_roll_and_leftovers()` (dispatched every cycle, throttled to
  `leftover_hedge_retry_gap_sec` = 60s, also during an error state and Force
  Exit, which cancels a resting roll BUY). A pending roll with no order id
  (crash between record and placeorder) is never guessed at: alert and stop.
- An old hedge whose SELL fails is retried every 60s, one Telegram per day;
  an expired one is booked at 0. Shown as `LEAPS_HEDGE_OLD` in the P&L rows
  until sold, and resubscribed on restart. Force Exit is not complete while
  one is unsold or a roll BUY is pending.
- `pending_roll` and `leftover_hedges` are on `StrategyState`, not the
  position, and persist in the state file, so a position that closes
  mid-roll cannot drop them. If the position closed before a resting BUY
  filled, the new hedge itself is sold as a leftover.
- An already-unhedged position now gets a hedge at the roll (it used to skip).

Test: `test/test_leaps_hedge_roll_new_first.py` (40 cases, both scripts:
order sequence, no hedge found, BUY rejected / not placed / resting then
filled, old SELL failing and retried, Force Exit waiting, unhedged position,
state persistence). Removing the Force Exit guard fails it; the pre-change
roll fails it.

## Both LEAPS strategies: hedge strike by calculation, hedge bought before the short (2026-11-23)

Live on 23-Nov-2026 15:17 a CE entry (27000, Mar-27) was refused 9 times: the
hedge chain asked for a fixed 30 strikes around spot (25,366), which ends near
26,850, so the listed and quoted 27500 Dec CE was never requested.

**Strike.** `hedge_strike_candidates()`: sold strike +2% (CE) or -2% (PE),
rounded to 100, an exact tie going further from the sold strike; then 100
further out; then 100 closer in; nothing else. `select_hedge_strike()` quotes
only those contracts with one `multiquotes()` call. Not listed, no bid or ask,
or `quote_suspect` skips that strike. The same logic serves the monthly roll.

**Entry order.** BUY the hedge, wait for its fill, then SELL the main leg
(`_watch_hedge_then_sell`, `_sell_main_after_hedge`). Exits are unchanged:
buy back the short, then sell the hedge.
- Hedge definitely rejected: nothing is open, flat, tries at the next candle.
- Main sell definitely rejected: the hedge is sold back (`_abandon_entry`).
- Outcome unclear (connection error, order resting): the hedge is kept and the
  trader decides on the error screen, because selling it while a short may
  exist would leave that short naked.
- Force Exit between the two legs: the main leg is not sold, the hedge is sold.
- Restart: a filled hedge with no confirmed main sell is flagged, never acted on.

`OrderRejected` (a `RuntimeError`) now marks a definite broker refusal, so
unclear errors are no longer treated as "nothing happened". A roll BUY or an
old-hedge SELL with an unclear outcome is never re-sent (`sell_unclear`).

Tests: `test/test_leaps_hedge_direct.py` (54) and
`test/test_leaps_hedge_first_simulation.py` (72: the real scripts through
`run_cycle` across trading days against a simulated broker that fails the run
if any side is ever short more than it holds long).


## Nifty_OI_Positional_MonthlySell_1: a hedge needs a real bid and ask (2026-11-23)

`select_hedge_strike` accepted any strike with a last price, so a stale contract
could be chosen as the hedge. It now requires an LTP, a bid and an ask, and skips
a quote flagged `quote_suspect`, at entry and at the weekly roll. No strike with
a two-sided market means no hedge: no new short, and a roll keeps the old hedge.

Test: `test/test_oi_positional_hedge_quote_simulation.py` (the real script through
`run_cycle` for two sessions, with the strikes nearest the target unquoted).

## Live scripts: P&L push is a self-paced loop with one short attempt (2026-11-26)

Applies to the four live scripts: both LEAPS strategies, OI Positional and Magical
Line Next-Week Hedged. The other deployed scripts keep the old job.

The P&L push to the /python page was an APScheduler interval job (0.8s, 1s in
Magical Line). Every tick that found the previous push still running logged
`Execution of job "StrategyEngine.report_pnl_tick ..." skipped: maximum number of
running instances reached`, hundreds of lines a day, in bursts during stalls of
the reporting process, because one push could wait 3s and then retry for 9s.

- `PnlReporter`: a daemon thread pushes, waits `pnl_tick_interval` (now 1.0s)
  after the push finishes, and pushes again. Two pushes never overlap, so the
  skipped line cannot occur. `main()` starts it instead of the APScheduler job and
  stops it with the price stream. The trading job (`strategy_cycle`) is unchanged.
- The P&L push makes one attempt with `pnl_push_timeout` (2.0s), no retry:
  `_post_json_local(..., retry=False, log_failures=False)`. Every other local call
  (leg errors, pending actions, Force Exit) keeps its retry and its logging.
- `_PnlPushHealth` logs the first failed push of a run ("Trading is not affected")
  and one line when pushes work again, not one line per failure.
- `report_pnl_tick()` and `report_pnl_to_platform()` now return whether the push
  landed. The payload is unchanged.

Tests: `test/test_pnl_reporter_live_scripts.py` (44 cases over the four scripts,
including a simulated stall against a local HTTP server standing in for the
reporting process). The OI two-session simulation, the LEAPS simulation and the
Magical Line replay pass unchanged; scratch copies that push P&L from the real
engine on every tick also pass.
