# Assistant 502 diagnostic audit

2026-10-28, Europe/Madrid. HEAD `522ddcfb84351fbbfb470d154110a38f885f42d5`;
previous runtime baseline `8d0a8f87d636417d0179b07728b3034f0a0fc0f9`.
Only this report was added. No runtime/config/test edits, production access, SSH,
restart, deploy, production DB operations or external provider/network calls.
Tests used disposable synthetic DBs and mocks; no private corpus was read.

## 1. Executive conclusion — updated after origin access-log correlation

**LIKELY APPLICATION**. Confidence HIGH that the origin emitted HTTP 502 under
its request handling, assuming the supplied correlated access records/runtime;
confidence LOW in the exact internal branch, and MODERATE in invalid provider/model
selection or relevance output as the leading branch family.

Operator supplied matching qinndy-api access 502 at 11:48:32.731819 and
11:49:20.399933 UTC, the latter matching DevTools, on stable PID 690036 with
NRestarts=0. API/tunnel units remained active; no matching tunnel/OOM evidence was
reported; current listener/local/public health were healthy. This supersedes the
prior LIKELY PROXY/TUNNEL hypothesis. The earlier 1.51s HTML 502/CF-Ray remains a
response-provenance discrepancy, but cannot override origin access status evidence.
No new production request or command was executed for this update.

The code has one central expense HTTP 502 mapping: INVALID_MODEL_OUTPUT. This is
shared by interpretation exceptions/schema validation, plan/source-binding guards,
and item ValueError/TypeError (including relevance validation). The API does NOT
log which one fired. ProviderFailure/timeouts/read bounds normally give 503.
200/200/200/502/502 without restart is compatible with varying provider selections
or different query/history contexts; it is NOT proof of stochastic behavior for
identical input. Internal attribution still needs evidence; no blind fix is justified.

Relation to 522ddcf remains **NO EVIDENCE OF RELATION** after comparing exact-query
intermediate text/period/rest/payload, not just provider-call count. See sections
9-11 for the exhaustive branch inventory, reproduction and CURRENT two-window
journal command. Earlier sections 3 and 6-8 retain historical audit context;
old broad-window commands are superseded and are not the next recommended step.

## 2. Exact request path

### Ingress, auth, admission

1. api_app.py registers api_expense_assistant.router and existing CORS middleware.
   api_ingress.IngressLimits checks media type and buffers bounded JSON (64 KiB).
   An ingress http.disconnect returns without invoking the app. No explicit
   body-receive wall-clock deadline is implemented here.
2. api_product_assistant.BoundedRoute (reused by expense route) applies an additional
   32768-byte body bound, 413 on excess, safe 422 on RequestValidationError. It has
   no generic application-exception handler or explicit streamed-body timer.
3. ExpenseAssistantRequest: message <=4096 code points AND UTF-8 bytes; optional
   history <=8 user/assistant turns, <=4096 code points/bytes each, <=16384 total
   content bytes; strict keys. FastAPI dependencies/body validation all precede
   the endpoint worker; do not assume a strict auth-before-body-parse sequence.
4. api_auth.get_current_user_id -> resolve_api_token -> db.get_api_session_user_id:
   parse Bearer, hash token, read scoped session/expiry. Invalid session ->401.
   require_account_currency -> db.get_user_by_id + validate_currency: missing
   selection ->403, account settings failure ->503. No provider is called here.
5. api_evidence_context.get_evidence_reader constructs a scoped EvidenceReader from
   authenticated user/db.DB_PATH/storage root; get_expense_calculations wraps it.
   Reader construction does not read item rows.
6. api_expense_assistant.expense_assistant -> api_admission.admit_assistant BEFORE
   its fail_after. Default 2 actual worker slots; busy/quota ->429; admission DB
   failure ->503 detail. Quota admission writes counters, not expenses/items.

### Worker, intent, evidence, calculation, response

7. anyio.fail_after(50) encloses to_thread.run_sync(lease.run(...),
   abandon_on_cancel=True). AssistantLease owns its slot until its real worker
   exits; HTTP cancellation does not kill the thread or release an active slot.
   cancel_pending only releases a reservation not yet running. No unbounded queue.
8. ExpenseAssistant.ask -> input/security/measurement/unsupported checks ->
   conversation.resolve. Only previous user messages reconstruct intent; assistant
   prose is not financial/semantic authority.
9. If no deterministic payload: LazyProvider.interpret -> create_provider ->
   OpenAIIntentProvider.interpret. The exact observed question
   `а сколько я потратил на молоко в прошлом месяце?` has simple_selection=None
   on BOTH audited commits: leading `а` is outside this complete-question grammar.
   History may affect interpretation, but this standalone question already needed
   an intent provider before 522ddcf.
10. Selection Pydantic validation, whitelist, source binding, monetary/measurement
    rules and map_period. Optional merchant resolution uses scoped persisted
    merchant_candidates. Actual production Selection is unknown from 502 alone.
11. ITEM_SPEND -> EvidenceReader.item_calculation_snapshot -> read-only transaction:
    <=5000 expenses before filter, <=200 after merchant filter, <=200 items/receipt,
    <=2000 total items. Internal pages shrink 50->25->12->6->3->1 only for exact
    output_limit_exceeded. Public 96 KiB output guard remains unchanged. Other
    read errors propagate. Pagination is bounded by progress/caps, not an API retry.
12. item_assistant.select_items: pinned public identity/product grammar/lexical
    matching first; unresolved actual labels are preflighted into <=2 disjoint
    relevance batches, <=100 labels each, <=200 unresolved total, <=16000 UTF-8
    prompt bytes each. All batches pass preflight before any call. SAME provider
    instance/deadline is used. Invalid indexes/schema or any failed batch aborts
    the whole selection; no partial totals or invented candidates.
13. calculate_items -> render_items: local deterministic calculations over eligible
    persisted evidence; no LLM arithmetic. Missing dimensions/currency do not
    authorize provider invention. Missing assistant_receipt_items gives unavailable
    empty pages; this reader path has no direct ITEMS_ENABLED/IDENTITY_ENABLED
    env flag check or migration execution. Actual persistence coverage is separate.
14. Non-item operations: ExpenseToolDispatcher.execute -> ExpenseCalculations ->
    scoped reader snapshots -> local render. Tool failures project to TOOL_ERROR.
15. Endpoint validates ExpenseAssistantResponse AFTER the worker, checks <=98304
    encoded bytes and returns JSONResponse: PROVIDER_UNAVAILABLE/TOOL_ERROR ->503;
    INVALID_MODEL_OUTPUT ->502; INVALID_INPUT ->422; ordinary result ->200.

### IO, timeouts, blocking and loops

* intent_provider.py uses stdlib urllib.request.urlopen to
  https://api.openai.com/v1/responses; TLS defaults, no application retries, no SDK
  agent loop. Default model gpt-5.4-mini, override QINNDY_ASSISTANT_MODEL; actual
  production value/key availability were NOT inspected. store=False, strict schema,
  max_output_tokens=1200; HTTP response cap=131072 bytes, interpretation text cap=8192.
* Monotonic provider budget starts on FIRST interpret and is shared: 45 seconds,
  then remaining time for each relevance call. At most 1 intent + 2 relevance calls
  here, NOT three independent 45s budgets. urlopen(timeout=remaining) is a socket/
  transport timeout, not a hard end-to-end bound over every DNS/read/CPU phase.
* Route 50s cancellation covers its awaited worker region, NOT ingress/body,
  dependencies, admission or final projection. An abandoned worker can outlive it.
  Web Assistant AbortSignal is 55s (overrides ordinary apiFetch default 15s).
* EvidenceReader._snapshot: SQLite mode=ro, query_only=ON, BEGIN, timeout=1 second;
  progress handler every 1000 VM instructions aborts after >1000 callbacks (about
  1 million instructions/connection). It is not a wall-clock bound on Python
  provenance/JSON/hash work. Snapshot closes BEFORE relevance provider calls.
* db.get_connection uses sqlite3 default busy timeout (5s), WAL, foreign keys.
  Session/account reads use this helper. Admission calls db.allow_auth_attempt for
  up to 4 scopes: BEGIN IMMEDIATE, DELETE old auth_attempts, SELECT count, INSERT.
  This is NOT literally a write-free API: it writes rate counters. admit_assistant
  does synchronous DB work in the async endpoint before its timer; lock waits can
  temporarily block the event loop. Normal calculation/provider work is threaded.
* No request-path subprocess, model-generated SQL, arbitrary tool loop or network
  retry loop was found. Bounded expensive work includes SQL scans/joins, item DTO
  reconstruction, provenance checks/public identity loading, prompt batching and IO.

## 3. Failure candidates and observability

| Candidate / code evidence | Fits delayed 502? | Confidence |
| --- | --- | --- |
| Invalid Selection/source binding/intent-tool mismatch in ExpenseAssistant.ask | Normal typed JSON 502, potentially after provider wait; alone does not explain current generic fetch-error UI | High mapping confidence; incident attribution unknown |
| Unexpected intent factory/interpret exception, broad except Exception | Normal typed 502; original exception swallowed | High mapping confidence, no production exception evidence |
| select_items invalid indexes/schema -> ValueError/TypeError | Typed 502 after relevance; no partial results | High mapping confidence; production stage unknown |
| Provider HTTP/timeout/transport/decode/refusal/incomplete -> ProviderFailure | Normally typed 503, NOT 502; external 502 may coexist only with additional evidence | High mapping confidence; duration alone insufficient |
| 50s route deadline | Normally 503; worker continues and retains slot, later calls can get 429 | High mapping confidence; measured incident duration absent |
| SQLite/read/output/candidate caps -> EvidenceReadError | Normally 503 TOOL_ERROR, not 502 | High mapping confidence; no corruption evidence |
| Account/admission DB lock/error | Mapped 503; unhandled auth DB exception may escape as 500 | Plausible, no host evidence |
| Unexpected exception outside handled regions: conversation, item RuntimeError, final DTO/JSON projection | Can escape to ASGI. Normally before response-start ->500; after-start failure/process termination may close connection and become proxy 502. Not proof it occurred | Possible; needs exception and response-phase evidence |
| Origin restart/crash/OOM/tunnel disconnect | Compatible with a long request interrupted while later health works | Possible; no host evidence |
| Proxy error/CORS-hidden response/browser abort | Compatible with generic fetch error and 502 visible in Network | Possible; generating layer unproved |

No logger/logging calls found in expense route, ExpenseAssistant, intent_provider,
item_assistant or evidence_reader. Response request_id exists but is not a correlated
stage log. ProviderFailure safe codes (HTTP/TRANSPORT/DEADLINE/etc.), EvidenceReadError
and caught exceptions are projected WITHOUT logging their reason or duration.

The shipped Uvicorn command has no custom log configuration. Normal access logs can
show path/status; unhandled ASGI exceptions can produce stderr/journal tracebacks.
Handled JSONResponse/HTTPException is a normal response, not an automatic traceback.
No request logging of prompts/credentials is added by this path. Actual installed
log configuration remains a production question.

Readable typed 502/503 distinguish broad application outcomes, but provider timeout
vs HTTP error/refusal/decoding failure cannot be recovered from the common
PROVIDER_UNAVAILABLE response. TOOL_ERROR may narrow a stage, not the exact read
error. Current logs do not reliably distinguish client disconnect, proxy disconnect
or a completed response hidden by CORS. Journal correlation helps; it cannot
recover swallowed exception reasons that were never logged.

### Confirmed from repository vs requires production verification

deployment/linux/qinndy-api.service: one Uvicorn worker, 127.0.0.1:8000, trusted
proxy headers only from loopback, graceful shutdown 60s, TimeoutStopSec=75,
Restart=on-failure, RestartSec=3. No custom per-request Uvicorn timeout is shown.
Runtime /opt/qinndy, data /var/lib/qinndy, one /etc/qinndy/.env (not read).
deployment/linux/README.md describes public HTTPS -> Cloudflare Tunnel -> loopback
Uvicorn. No concrete cloudflared settings or nginx/proxy_read_timeout was found in
this audited path. Historical CURRENT_STATE/README status is NOT current host proof.

Requires production verification: installed and loaded runtime, process/version,
actual proxy/tunnel topology/timeouts, actual model/config presence, failed-response
body shape/content type/CORS/timing, restarts/OOM, DB availability at the incident.
Do not dump env, keys, auth headers or token-bearing tunnel ExecStart/configuration.

## 4. Relation to commit 522ddcf

**NO EVIDENCE OF RELATION**.

Runtime delta against 8d0a8f8 is only this expression/comment in expense_language.py:

```diff
- rest = (t[:a]+t[b:]).strip()
+ # Normalize only the join left by removing the validated period span.
+ rest = (t[:a].rstrip() + ' ' + t[b:].lstrip()).strip()
```

It operates on bounded strings after one recognized span is found. It adds no loop,
query, tool invocation, provider call, timeout/retry mechanism or dependency.
Original source and provider prompts are not rewritten. No new exception/deadlock
mechanism was found for valid input strings. It can move some requests from provider
fallback to a deterministic path (often FEWER calls), so universal behavioral identity
is not claimed. The incident's exact leading-`а` query returns simple_selection=None
on BOTH committed versions, verified in memory without checkout. This hotfix did
not introduce its intent provider call. An operational interruption or installed
runtime mismatch is a separate hypothesis, not proof against the code expression.

## 5. Local reproduction and tests

Exact question on synthetic current-HEAD data, without history:

| Mocked behavior | ExpenseAssistant result | Route HTTP mapping |
| --- | --- | --- |
| Valid ITEM_SPEND / молоко / LAST_MONTH | ANSWERED | 200 |
| ProviderFailure(TRANSPORT) | PROVIDER_UNAVAILABLE | 503 |
| Invalid Selection object | INVALID_MODEL_OUTPUT | 502 |
| RuntimeError during intent interpretation | INVALID_MODEL_OUTPUT | 502 |

The manual synthetic fixture needed intent only: it had no unresolved labels
requiring relevance. This says nothing about production candidate counts/latency.
Existing batch tests cover 126 unresolved labels, all-or-nothing failure and shared
deadline using mocks. No production data/query was copied.

Executed with socket.connect/socket.getaddrinfo-denying audit hook, no pytest cache:

```text
tests/test_expense_assistant_mvp.py
tests/test_stage9_2_assistant.py
tests/test_preprod_security.py
tests/test_api_admission.py
tests/test_item_selection_batches.py
170 passed, 2 existing deprecation warnings
```

Existing relevant cases: test_http_provider_failure_and_body_cap,
test_provider_configuration_failure (safe expense 503); test_provider_and_tool_failure;
test_unexpected_provider_exception_safe_to_client (RuntimeError ->502, secret excluded);
test_provider_transport_no_tools_or_secrets; test_provider_failure_discards_all_batches;
test_shared_provider_deadline_is_not_reset_by_batching (mocked timeouts 45/35/25).
test_timeout_keeps_actual_worker_slot_until_release exercises a shortened deadline
on /assistant/product, NOT a blocked expense/item call; that distinction matters.

No new test added. Later minimal tests: locally shorten expense fail_after via a
test-only wrapper, block mocked provider/read with an Event, assert prompt safe 503
and correct worker-slot retention/release. Inject unexpected item-stage exception
and final-response validation error to establish safe 500 behavior instead of an
unhandled exception. Browser checks should distinguish typed 502, non-JSON 502,
CORS/unreadable failure and fetch abort. Do not alter runtime deadlines for tests.

## 6. Earlier generic evidence plan — superseded by the exact-window block below

Run only later by the operator in an existing terminal. No new Assistant/provider/
login calls; no restart/rollback. Use the exact incident window, including timezone.

### Process/code metadata

```bash
systemctl show qinndy-api -p ActiveState -p SubState -p MainPID -p NRestarts \
  -p Result -p ExecMainStatus -p ExecMainStartTimestamp -p ActiveEnterTimestamp \
  -p MemoryCurrent -p TasksCurrent
sha256sum /opt/qinndy/assistant_foundation/expense_language.py \
  /opt/qinndy/assistant_foundation/conversation.py \
  /opt/qinndy/assistant_foundation/expense_assistant.py \
  /opt/qinndy/assistant_foundation/intent_provider.py
```

Expected expense_language SHA:
`32789b3e916c0c1c2de697f2eb2545a43b8ea21e38b6b30025b768159d4a9598`.
File hashes alone do not prove an earlier process loaded them; correlate start/deploy
timestamps. Do not print Environment or tunnel ExecStart (may contain secrets).

### API journal reduced to safe metadata

```bash
read -r -p 'Incident start (include timezone): ' INCIDENT_FROM
read -r -p 'Incident end (include timezone): ' INCIDENT_TO
journalctl -u qinndy-api --since "$INCIDENT_FROM" --until "$INCIDENT_TO" \
  --no-pager -o json | /opt/qinndy/.venv/bin/python -c '
import sys,json,re
for line in sys.stdin:
    try: row=json.loads(line)
    except ValueError: continue
    msg=str(row.get("MESSAGE","")); stamp=row.get("__REALTIME_TIMESTAMP")
    hit=re.search(r"\"POST /assistant/expenses HTTP/[^\"]+\" ([0-9]{3})",msg)
    if hit: print(json.dumps({"timestamp_us":stamp,"route":"/assistant/expenses","http":int(hit[1])}))
    classes=[name for name in ("TimeoutError","OperationalError","ValidationError","RuntimeError","Traceback","Main process exited","Failed with result","Started","Stopped") if name in msg]
    if classes: print(json.dumps({"timestamp_us":stamp,"event_classes":classes}))
'
```

No raw exception message, client IP, prompt, evidence or arbitrary log body is
printed. Classes are clues, not causal attribution. Access-log absence alone does
not prove the app never received a request. Default access logs lack duration;
obtain it from the existing browser capture. Swallowed errors will remain invisible.

### Health and SQLite (no rows/response bodies)

```bash
curl --silent --show-error --max-time 15 --output /dev/null \
  --write-out 'LOCAL_HTTP=%{http_code} TYPE=%{content_type} SECONDS=%{time_total}\n' \
  http://127.0.0.1:8000/health
curl --silent --show-error --max-time 15 --output /dev/null \
  --write-out 'PUBLIC_HTTP=%{http_code} TYPE=%{content_type} SECONDS=%{time_total}\n' \
  https://api.qinndy.com/health
runuser -u qinndy -- /opt/qinndy/.venv/bin/python -B - <<'PY'
import sqlite3,time
start=time.monotonic()
try:
    with sqlite3.connect('file:/var/lib/qinndy/database.db?mode=ro',uri=True,timeout=1) as c:
        c.execute('PRAGMA query_only=ON')
        ok=c.execute('PRAGMA quick_check').fetchall()==[('ok',)]
    print('SQLITE_QUICK_CHECK_OK' if ok else 'SQLITE_QUICK_CHECK_FAILED')
except sqlite3.Error as exc:
    print('SQLITE_ERROR_CODE',getattr(exc,'sqlite_errorname','UNAVAILABLE'))
print('ELAPSED_SECONDS',round(time.monotonic()-start,3))
PY
df -h /opt/qinndy /var/lib/qinndy
```

quick_check is read-only but can be expensive: run once in a quiet period. Success
does not rule out an earlier writer lock. Public curl 403 may be an edge client
policy rather than origin failure; do not bypass it/change Cloudflare policy.

### Tunnel and crash/OOM metadata

```bash
systemctl list-units --all --type=service --no-pager 'cloudflared*'
read -r -p 'Actual tunnel unit from listing: ' TUNNEL_UNIT
systemctl show "$TUNNEL_UNIT" -p ActiveState -p SubState -p MainPID -p NRestarts \
  -p Result -p ExecMainStatus -p ExecMainStartTimestamp
journalctl -u "$TUNNEL_UNIT" --since "$INCIDENT_FROM" --until "$INCIDENT_TO" \
  --no-pager -o json | /opt/qinndy/.venv/bin/python -c '
import sys,json
for line in sys.stdin:
    try: row=json.loads(line)
    except ValueError: continue
    msg=str(row.get("MESSAGE","")).lower()
    codes=[x for x in ("unable to reach the origin","connection refused","timeout","deadline exceeded","context canceled","connection reset","eof","registered tunnel connection") if x in msg]
    if codes: print(json.dumps({"timestamp_us":row.get("__REALTIME_TIMESTAMP"),"event_classes":codes}))
'
journalctl -k --since "$INCIDENT_FROM" --until "$INCIDENT_TO" --no-pager -o json | \
  /opt/qinndy/.venv/bin/python -c '
import sys,json
for line in sys.stdin:
    try: row=json.loads(line)
    except ValueError: continue
    msg=str(row.get("MESSAGE","")).lower()
    if any(x in msg for x in ("out of memory","oom-kill","killed process")):
        print(json.dumps({"timestamp_us":row.get("__REALTIME_TIMESTAMP"),"oom_event":True}))
'
```

No raw tunnel errors/config/tokens/private paths are emitted. Another unit/proxy
must be identified from actual operator knowledge; topology is not assumed from
old docs. No provider reachability probe is proposed. These commands cannot by
themselves separate swallowed provider HTTP/timeout/decode failures.

## 7. Previous diagnostic window — HISTORICAL, superseded by section 11

Use this single read-only block in the existing production operator terminal,
preferably with root read privileges for journal/process visibility. It creates no
files, reads no env/credentials/config/DB, and performs no service mutation. No
Assistant/provider/login request. Health GETs only, each <=15s with no retries.

Window: **2026-10-28 11:47:30 UTC through 11:51:00 UTC**. The Python orchestrator
finds units by cloudflared/Cloudflare service listing, current cloudflared process
unit and historical _COMM=cloudflared journal entries. No hardcoded tunnel service
name or token-bearing ExecStart dump. If none is found, NOT_DISCOVERED is explicit:
it is not proof no tunnel exists (container/external host or permissions may differ).

Only timestamps/PIDs, exact Assistant status and fixed event categories are emitted.
This includes all matched lines but not arbitrary MESSAGE bodies/traceback values,
which could contain private data. Error flags identify a stage, not root cause.
COMMAND_RC/COMMAND_TIMEOUT means missing diagnostic evidence, not healthy state.
A no-match summary can reflect retention/permissions/logging gaps. A systemd event
count alone is not an API restart: correlate unit, PID and timestamp. SYSTEMD rows
may have no _SYSTEMD_UNIT because PID 1 belongs to init.scope.

```bash
/opt/qinndy/.venv/bin/python -B - <<'PY'
import subprocess, json, re
from datetime import datetime, timezone
START = '2026-10-28 11:47:30 UTC'
END = '2026-10-28 11:51:00 UTC'
print('WINDOW_UTC', START, '->', END)
def run(args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=30)
        if p.returncode: print('COMMAND_RC', args[0], p.returncode)
        return p.stdout
    except subprocess.TimeoutExpired:
        print('COMMAND_TIMEOUT', args[0]); return ''
def journal(*filters):
    output = run(['journalctl', '--since', START, '--until', END,
                  '--no-pager', '-o', 'json', *filters])
    rows = []
    for line in output.splitlines():
        try: rows.append(json.loads(line))
        except ValueError: pass
    return rows
tunnel_units = set()
for cmd in (['systemctl', 'list-units', '--all', '--type=service', '--no-legend', '--plain'],
            ['systemctl', 'list-unit-files', '--type=service', '--no-legend', '--plain']):
    for line in run(cmd).splitlines():
        if re.search(r'cloudflared|cloudflare', line, re.I):
            tunnel_units.update(x for x in line.split() if x.endswith('.service'))
for unit in run(['ps', '-C', 'cloudflared', '-o', 'unit=']).split():
    if unit.endswith('.service'): tunnel_units.add(unit)
comm_rows = journal('_COMM=cloudflared')
tunnel_units.update(r['_SYSTEMD_UNIT'] for r in comm_rows if r.get('_SYSTEMD_UNIT'))
print('TUNNEL_UNITS', sorted(tunnel_units) or 'NOT_DISCOVERED')
properties = ['ActiveState', 'SubState', 'MainPID', 'NRestarts', 'Result',
              'ExecMainStatus', 'ExecMainStartTimestamp', 'ExecMainExitTimestamp', 'ActiveEnterTimestamp']
for unit in ['qinndy-api.service', *sorted(tunnel_units)]:
    print('CURRENT_UNIT', unit)
    print(run(['systemctl', 'show', unit, *['--property='+p for p in properties]]).strip())
patterns = {
 'connection_refused': r'connection refused', 'connection_reset': r'connection reset|reset by peer',
 'context_canceled': r'context cancel', 'origin_unavailable': r'unable to reach|origin.*(?:unavailable|error|fail)|dial tcp',
 'timeout': r'timeout|timed out|deadline exceeded', 'tunnel_reconnect': r'reconnect|registered tunnel|unregistered tunnel|connection.*closed',
 'quic_network': r'quic|network.*(?:error|unreachable)|no route|broken pipe|unexpected eof',
 'localhost_8000': r'localhost|127\.0\.0\.1|\b8000\b', 'http_502': r'\b502\b',
 'traceback_exception': r'traceback|exception|error in asgi|runtimeerror|validationerror',
 'db_error': r'sqlite|operationalerror|database is locked|database.*(?:error|corrupt)',
 'process_lifecycle': r'started|starting|stopped|stopping|restart|main process exited|failed with result|segfault|core.dump',
 'oom_kill': r'out of memory|oom.kill|killed process', 'error': r'\berror\b|\bfatal\b|\bfailed\b'
}
seen = set()
def emit(label, rows):
    matches = 0
    for row in rows:
        msg = str(row.get('MESSAGE', ''))
        flags = [k for k, pattern in patterns.items() if re.search(pattern, msg, re.I)]
        http = re.search(r'"POST /assistant/expenses HTTP/[^\"]+" ([0-9]{3})', msg)
        if not flags and not http: continue
        identity = row.get('__CURSOR') or (row.get('__REALTIME_TIMESTAMP'), row.get('_PID'), msg)
        if identity in seen: continue
        seen.add(identity); matches += 1
        ts = row.get('__REALTIME_TIMESTAMP')
        try: ts = datetime.fromtimestamp(int(ts)/1e6, timezone.utc).isoformat()
        except (ValueError, TypeError): pass
        out = {'source': label, 'utc': ts, 'unit': row.get('UNIT') or row.get('_SYSTEMD_UNIT'),
               'pid': row.get('_PID'), 'events': flags}
        if http: out['assistant_http_status'] = int(http[1])
        print(json.dumps(out, ensure_ascii=False))
    print('MATCHED_EVENTS', label, matches)
emit('API', journal('-u', 'qinndy-api.service'))
for unit in sorted(tunnel_units): emit('TUNNEL', journal('-u', unit))
emit('TUNNEL_COMM', comm_rows)
emit('SYSTEMD', journal('_PID=1'))
emit('KERNEL', journal('-k'))
print('CURRENT_LISTENER_8000')
print(run(['ss', '-ltnp', 'sport = :8000']).strip())
for name, url in [('LOCAL', 'http://127.0.0.1:8000/health'),
                  ('PUBLIC', 'https://api.qinndy.com/health')]:
    print(name, run(['curl', '--silent', '--show-error', '--max-time', '15',
                    '--output', '/dev/null', '--write-out',
                    'HTTP=%{http_code} TYPE=%{content_type} SECONDS=%{time_total}\n', url]).strip())
print('READ_ONLY_COMPLETE: no Assistant/provider request, no DB/config/service mutation')
PY
```

Interpret the output:
* API access 502 at the matching timestamp means the origin emitted/logged a 502;
  compare its response provenance with the captured HTML. It does not automatically
  prove a normal ExpenseAssistant envelope reached the browser.
* Tunnel connection_refused + localhost_8000 with no matching completed API request
  strongly suggests the local origin was not accepting connections at that moment.
* connection_reset/eof/context_canceled require correlation with API exceptions,
  service stop/start, client abort and tunnel events. Cancellation alone does not
  prove an origin bug.
* QUIC/reconnect/network events without API process failure support tunnel transport
  interruption. Logs may mention unrelated tunnel connections: time proximity alone
  is not a request-level correlation. CF-Ray is not logged by this code, so exact
  cross-layer request linkage is limited.
* API lifecycle/exit events or kernel oom_kill support transient process unavailability;
  current NRestarts alone cannot establish historical state across resets/units.
* Listener absent/local health failure NOW supports ongoing origin trouble; local
  health success but public failure NOW shifts attention outward. Both 200 only
  prove current recovery, not absence of the earlier transient incident.

## 8. Previous relation assessment — HISTORICAL; current analysis in section 10

**NO EVIDENCE OF RELATION**, unchanged. The new short HTML 502 strengthens the
case for transport/origin availability rather than a direct effect of the bounded
whitespace join. It does not exclude an independently evidenced deploy-time service
interruption; correlate process/tunnel events before attributing it. No restart,
rollback, code/config change or repeated tests are justified by these headers alone.

## 9. Application 502 branch inventory (current HEAD)

New operator evidence supersedes the earlier proxy/tunnel hypothesis. API access
logs from the same PID 690036 show 200 at 11:47:34.609966, 11:48:05.081620,
11:48:10.537137 UTC and 502 at 11:48:32.731819 and 11:49:20.399933 UTC.
The last timestamp matches the browser capture. Operator reports both tunnel units
active with NRestarts=0, API active/NRestarts=0, no matching tunnel events or OOM,
listener present, current local/public health 200. These are supplied facts, not
checks performed by this audit. Origin access status establishes application-side
502 emission; it does not establish successful delivery of the complete JSON body.
The earlier HTML/content-type observation remains unexplained (possible downstream
error-page handling/response provenance issue); it no longer justifies selecting
proxy/tunnel as the primary cause of the origin's status.

### Single HTTP mapping, multiple domain branches

api_expense_assistant.expense_assistant:97 is the ONLY production expense-route
502 mapping found: output.status == INVALID_MODEL_OUTPUT -> JSONResponse(...,502).
No direct expense HTTPException(502), extra middleware 502 mapping or global
exception-to-502 handler was found. api_product_assistant.project also maps a
product status to 502, but is NOT invoked by /assistant/expenses; only BoundedRoute
is shared. Bound body/RequestValidationError ->413/422, not 502.

All branches below are in assistant_foundation/expense_assistant.py,
ExpenseAssistant.ask. All produce the SAME status INVALID_MODEL_OUTPUT and HTTP
502, ok=false, tool=null, tool_calls=0, data=null, warnings=[], a new 32-hex request_id,
schema_version=expense-assistant-v1, reference_date. There is NO per-branch error
code field. Most guard branches have answer=null. The interpretation catch has
safe generic prose; the item catch has different safe generic prose.

| Source line / branch | Event needed / exact condition | Envelope distinction |
| --- | --- | --- |
| 381-401 interpretation block generic except Exception | Any exception here except the earlier MissingAntecedent or ProviderFailure/TimeoutError/ConnectionError handlers. Includes payload JSON serialization failure, >8192 encoded bytes, Selection Pydantic schema failure, validation after applying slot_changes, unexpected factory/interpret/schema/instruction construction exception. | answer='Не удалось безопасно обработать вопрос. Уточните запрос.' |
| 406 tool/intent agreement | intent is None OR tool != OPS[intent] after supported selection | answer=null |
| 408 item field agreement | tool==receipt_items differs from item_phrase is not None | answer=null |
| 409 forbidden item controls | item mode with non-null category/group_by/limit/offset | answer=null |
| 416 period arity | COMPARE status of intent differs from second_period is not None | answer=null |
| 417-418 phrase binding | Any merchant/category/item phrase not bound to source_text via _bound | answer=null |
| 419 category pairing | category nullness differs from category_phrase nullness | answer=null |
| 420 unsupported category | category not None and not in CANONICAL_CATEGORIES | answer=null |
| 421 filter collision | normalized category_phrase == merchant_phrase when both set | answer=null |
| 422 illegal pagination | SPEND/COUNT/COMPARE with non-null limit or offset | answer=null |
| 423 illegal grouping | intent outside GROUP/MOST with non-null group_by | answer=null |
| 431 period phrase binding | Non-default period phrase is not source-bound | answer=null |
| 432-434 unvalidated LAST_MONTH short phrase | phrase='в прошлом' and not backend-resolved first-period ellipsis, and not exact supported comparison construction | answer=null |
| 451-467 item block ValueError/TypeError catch | Any ValueError/TypeError from snapshot/select_items/calculate_items/render_items/answer length encoding inside the block, after the preceding provider/read exception catches. Includes JSON serialization/>4096 payload, CandidateSelection schema, duplicate indexes, out-of-range indexes. Covers more than relevance alone. | answer='Не удалось безопасно сопоставить товары. Уточните запрос.' |

Relevant item implementation: item_assistant.select_items:101 provider call,
105-109 payload/schema/index checks; CandidateSelection at 23-24 uses strict ints,
<=100 selected entries, strict object fields; indexes are local to each batch.
EvidenceReadError is handled BEFORE the generic item ValueError catch, so record/
prompt/read bounds do not become this 502 just because of an inheritance relationship.

### Paths that do NOT generate application 502

* intent_provider.decode_response rejects malformed outer response, incomplete/refusal,
  missing/non-single output, invalid JSON, duplicate JSON keys or parse constants
  with ProviderFailure. OpenAIIntentProvider.interpret catches transport/HTTP/decode
  classes and maps them to ProviderFailure. Normally these become 503, not 502.
  Distinguish invalid JSON transport text from syntactically valid JSON that fails
  the downstream Selection/CandidateSelection schema (502).
* Unexpected exceptions NOT normalized by the transport can reach interpretation's
  generic catch ->502. In item stage the catch is narrower: ValueError/TypeError
  ->502, but arbitrary RuntimeError is NOT caught there (normally unhandled 500).
* ProviderFailure/TimeoutError/ConnectionError in intent or item stage ->503.
  50s route timeout ->503. MissingAntecedent/PeriodError ->200 clarification.
* EvidenceReadError, record/output/prompt limits ->503 TOOL_ERROR. No bounded
  provider retry exists to exhaust. Batches are not retries. Adaptive evidence
  pagination retries exact size failures only; terminal errors remain 503.
* ExpenseToolDispatcher.execute tool/result serialization/validation exceptions
  normally become a failed tool result ->503. Non-item render unexpected exception
  can escape as 500, not an explicit 502 mapping.
* Final ExpenseAssistantResponse.model_validate_json/json.dumps/JSONResponse in
  api_expense_assistant:94-98 has NO catch converting failures to 502. Projection
  failures normally escape as 500; oversized valid encoded response is rewritten
  to TOOL_ERROR/503. Do not confuse internal payload serialization in the two
  catches above (502) with final API projection outside those catches.
* Auth/account/admission errors have 401/403/429/503 mappings, or can escape as
  unhandled errors; no implemented auth-to-502 mapping. api_app's global
  RequestValidationError handler is 422. CORS/Ingress do not generate 502.

## 10. Exact query, intermittency and hotfix comparison

Exact text: `а сколько я потратил на молоко в прошлом месяце?`.

In-memory tracing of both committed expense_language.simple_selection functions:

```text
8d0a8f8 AND 522ddcf:
t = 'а сколько я потратил на молоко в прошлом месяце'
hits = [(31,47,{'kind':'LAST_MONTH','phrase':'в прошлом месяце'})]
rest = 'а сколько я потратил на молоко'
base = SUPPORTED/SPEND/spend_summary, language=ru,
       first_period=LAST_MONTH/'в прошлом месяце', all optional filters/controls=null
return = None
```

The intermediate SPEND base is NOT the returned intent; leading 'а' prevents a
complete grammar match. Thus comparison is not merely counting provider calls:
normalized text, period match offsets/phrase, joined rest, intermediate base and
returned payload all match. No item phrase is deterministically extracted in either
version. With no history, resolve returns payload=None, source_text=original query,
user_context=[], slot_changes={}; intent provider receives the original question.
Actual production history was not supplied in full. Hotfix effects on reconstruction
of OTHER historical wordings cannot be universally excluded without that payload.
There is no evidence that this caused these two failures.

Expected valid provider output: ITEM_SPEND, receipt_items, item_phrase='молоко',
first_period LAST_MONTH/'в прошлом месяце', other controls null. Then schema/binding
checks, map_period -> [2026-09-01,2026-10-01) for the incident date, optional merchant
resolution, scoped item snapshot, local matching and 0..2 relevance calls for actual
unresolved labels, deterministic calculation and local renderer.

Merchant-only queries may avoid provider with deterministic grammar and do not run
item snapshots/relevance. Item queries can fail additionally at CandidateSelection
schema/index validation, per-batch serialization and item calculation/render types.
The model does NOT compute financial totals or invent matching evidence.

Most plausible intermittent family: valid JSON with a varying invalid selection/
source-binding/plan or item relevance indexes/schema, rather than provider timeout.
Unexpected interpretation exceptions are also possible. Confidence in a particular
stage is LOW: no branch metadata or original JSON envelope has been captured.
The 200 requests need not have identical messages, histories or evidence scopes;
three 200 then two 502 alone does NOT prove stochastic behavior for identical input.
All guard branches are deterministic for fixed inputs/payload; provider variation,
history differences, changing data or different queries can change which guard fires.
A reproducible same-input/data/type error would instead suggest a deterministic bug.
Normal budget exhaustion, rate limiting and evidence bounds do not fit a 502 mapping.

Relation to 522ddcf: **NO EVIDENCE OF RELATION**. The exact query's intermediate
values match both versions; no extra loop, changed limits or extra relevance behavior
was introduced. No rollback or source fix is justified without internal attribution.

### Safe local API probes (no source/test edits)

Current-head FastAPI TestClient with synthetic DB and mocked providers, socket
connect/getaddrinfo denied. No full suite or repeated targeted suite run:

| Injected valid-JSON outcome | Actual local HTTP / domain status |
| --- | --- |
| valid ITEM_SPEND selection | 200 ANSWERED |
| schema-invalid selection object | 502 INVALID_MODEL_OUTPUT, interpretation prose |
| item_phrase='milk' not bound to RU query | 502 INVALID_MODEL_OUTPUT, answer=null |
| unvalidated LAST_MONTH/'в прошлом' selection | 502 INVALID_MODEL_OUTPUT, answer=null |
| ProviderFailure('TRANSPORT') | 503 PROVIDER_UNAVAILABLE |
| unexpected RuntimeError in intent | 502 INVALID_MODEL_OUTPUT, interpretation prose |

These establish possible branches, NOT the actual model content or production cause.

## 11. Existing logging and the next two-window journal step

No branch/stage/error reason logging is implemented in the expense route, interpreter,
item selector or evidence reader. The central 502 conversion and each finish() return
have NO logger call. Handled failures are normal JSONResponse objects, so Uvicorn
normally writes only an access line; no automatic exception traceback is expected.
request_id is generated for the RESPONSE but is not added to the access log. No
internal branch-specific code exists in the envelope. The three answer shapes can
narrow a branch family if the actual API JSON is available, but HTML is insufficient.

Therefore **current logging is insufficient for retrospective internal branch
identification** in the usual handled 502 case. The command below can only find
already-existing diagnostics/tracebacks or establish their absence. It cannot
recover swallowed exceptions, model content or request_id that was never logged.
An unhandled traceback may instead belong to another request: adjacent timestamps
are not a substitute for correlation ID. No promise of definitive branch extraction.

Use only this narrow read-only block next, in the existing production terminal.
No broad dump, API/provider calls, health probes, DB/config reads, file creation or
service mutation. It scans only qinndy-api at the two exact UTC windows and outputs
fixed known code/exception/stage mentions and request_id if already present, never
raw MESSAGE/Authorization/body/model/financial data. A mention is evidence to review,
not guaranteed structured metadata. Zero diagnostics may reflect missing logs or
permissions/retention; JOURNAL_RC/TIMEOUT is explicitly reported.

```bash
/opt/qinndy/.venv/bin/python -B - <<'PY'
import subprocess, json, re
from datetime import datetime, timezone
windows = [('2026-10-28 11:48:25 UTC', '2026-10-28 11:48:40 UTC'),
           ('2026-10-28 11:49:13 UTC', '2026-10-28 11:49:27 UTC')]
codes = ('INVALID_MODEL_OUTPUT', 'PROVIDER_UNAVAILABLE', 'TOOL_ERROR',
         'INVALID_RESPONSE', 'INVALID_JSON', 'INVALID_ARGUMENTS',
         'invalid_item_selection', 'output_limit_exceeded',
         'calculation_record_limit_exceeded', 'UNAVAILABLE', 'TRANSPORT', 'DEADLINE')
exceptions = ('ValidationError', 'RuntimeError', 'TypeError', 'ValueError',
              'TimeoutError', 'OperationalError', 'Traceback')
for start, end in windows:
    print('WINDOW', start, '->', end)
    try:
        p = subprocess.run(['journalctl', '-u', 'qinndy-api.service',
                            '--since', start, '--until', end, '--no-pager', '-o', 'json'],
                           capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        print('JOURNAL_TIMEOUT'); continue
    if p.returncode:
        print('JOURNAL_RC', p.returncode)
    count = diagnostics = 0
    for line in p.stdout.splitlines():
        try: row = json.loads(line)
        except ValueError: continue
        msg = str(row.get('MESSAGE', ''))
        access = re.search(r'"POST /assistant/expenses HTTP/[^\"]+" ([0-9]{3})', msg)
        known = [c for c in codes if re.search(r'(?<!\w)'+re.escape(c)+r'(?!\w)', msg)]
        kinds = [c for c in exceptions if c in msg]
        rid = re.search(r'\brequest_id["\s:=]+([a-f0-9]{32})\b', msg)
        stage = re.search(r'\bstage["\s:=]+(intent|relevance|snapshot|calculation|render|response_validation)\b', msg)
        error = row.get('PRIORITY') in ('0', '1', '2', '3')
        if not (access or known or kinds or rid or stage or error): continue
        ts = row.get('__REALTIME_TIMESTAMP')
        try: ts = datetime.fromtimestamp(int(ts)/1e6, timezone.utc).isoformat()
        except (ValueError, TypeError): pass
        out = {'utc': ts, 'pid': row.get('_PID'), 'priority': row.get('PRIORITY')}
        if access: out['assistant_http_status'] = int(access[1])
        if known: out['code_mentions'] = known
        if kinds: out['exception_classes'] = kinds
        if rid: out['request_id'] = rid[1]
        if stage: out['stage_mention'] = stage[1]
        print(json.dumps(out))
        count += 1
        diagnostics += int(bool(known or kinds or rid or stage))
    print('MATCHED_RECORDS', count, 'DIAGNOSTIC_MENTIONS', diagnostics)
    if not diagnostics:
        print('NO_INTERNAL_BRANCH_METADATA_FOUND; access status alone cannot identify branch')
print('READ_ONLY_DONE; no API/provider/DB/config/service mutation')
PY
```

If only access 502 remains, the next useful action is a separately scoped, reviewed
safe observability proposal (stage/reason enum/request_id/timing, no prompt/evidence),
not another production Assistant call or a blind runtime fix. No such change is
authorized or implemented by this audit.
