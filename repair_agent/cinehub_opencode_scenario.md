# CineHub — OpenCode scenario (29/11/2026)

Same protocol as `demo_shop_opencode_scenario.md`, adapted to the repo `D:\kltn\cinehub_workspace_main_clean`
(package `cinehub/`, about 45 modules in api / services / repositories / models / lib, 147 tests). Model for every run:
`oc/big-pickle`, variant medium (same as ShopFlow round 6), one NEW OpenCode session per run.

Differences from vgar-demo-shop:
- The repository root is `D:\kltn\cinehub_workspace_main_clean` (it holds `pyproject.toml` and `tests/`), NOT the package
  folder `...\cinehub`. Modules import each other relatively (`from ..models import ...`), so a graph rooted at the package
  loses the `cinehub.` prefix and most CALLS edges (ShopFlow ses_df211e36 had the same mistake).
- `python -m pytest` gives **62 failed, 85 passed**. The tests describe the correct behaviour and are never edited.
- 13 bug groups (answer key at the end). Step 3 prompts 5 of them, the multi-file ones; the other 8 count only in the
  step 2 audit. With the 5 prompted bugs fixed the suite is at 22 failed, 125 passed: that is the ceiling of a run.
- Both arms use the same 5 bugs in the same order (later bugs depend on earlier ones, see the answer key).

## Running the repo

```powershell
Set-Location D:\kltn\cinehub_workspace_main_clean
python -m pytest                                  # expect: 62 failed, 85 passed
python -m pytest tests/unit/test_seats.py::TestHold   # expect: 2 failed, 5 passed
python -m cinehub.demo                            # end-to-end booking flow through the router; runs without error
```

It is a library plus an in-process router: no server, no dependencies except pytest (Python >= 3.10). `pyproject.toml`
sets `testpaths = ["tests"]`.

## Step 0 — once

The folder is already a git repository (`git init` on 29/11, base commit `a61527e`, `core.autocrlf false`,
`opencode.json` excluded). Only the tag, the extra excludes and the server configuration are missing:

```powershell
Set-Location D:\kltn\cinehub_workspace_main_clean
git config core.autocrlf                 # must print: false (CRLF rewrites break the graph snapshot, ShopFlow gotcha)
git log --oneline -1                     # a61527e (message says "shopflow clean (17 bugs)"; the code is CineHub)
git status --short                       # must be empty
git tag base a61527e
Add-Content .git\info\exclude "__pycache__/", ".pytest_cache/"
New-Item -ItemType Directory -Force D:\kltn\vgar-work\data\cinehub | Out-Null
```

Starting from a fresh copy instead: `git init`, `git config core.autocrlf false`,
`Add-Content .git\info\exclude "opencode.json", "__pycache__/", ".pytest_cache/"`, `git add -A`,
`git commit -m "CineHub base (13 bug groups)"`, `git tag base`.

Write `opencode.json` (all three servers, SCIP and LSP declared explicitly, Code Mode off, protocol for OpenCode 2.4.2,
no BOM). Arm B renames it away; arm A renames it back.

```powershell
$vgar = "D:\kltn\vgar_mcp_mvp_demo"
$py   = "$vgar\.venv\Scripts\python.exe"
$repo = "D:\kltn\cinehub_workspace_main_clean"
$data = "D:\kltn\vgar-work\data\cinehub"
$graphEnv = [ordered]@{
  PYTHONUTF8 = "1"; VGAR_GRAPH_BACKEND = "sqlite"
  VGAR_REPOSITORY_ROOT = $repo; VGAR_GRAPH_DATABASE = "$data\graph.db" }
function New-Srv($mod, $vars) {
  [ordered]@{ type = "local"; command = @($py, "-m", "vgar.mcp.servers.$mod"); environment = $vars
              codemode = $false; protocol = "2026-07-28" } }
$cfg = [ordered]@{
  '$schema' = "https://opencode.ai/config.json"
  mcp = [ordered]@{
    timeout = @{ execution = 900000 }
    servers = [ordered]@{
      "vgar-graph" = New-Srv "graph_server" ($graphEnv + [ordered]@{
          VGAR_MCP_AUDIT_LOG = "$data\graph.jsonl"
          VGAR_NODE          = "C:\Program Files\nodejs\node.exe"
          VGAR_SCIP_ENTRY    = "$vgar\artifacts\m1\w7-w8\scip-runtime\node_modules\@sourcegraph\scip-python\index.js"
          VGAR_LSP_ENTRY     = "$vgar\artifacts\m1\w5-w6\lsp-runtime\node_modules\pyright\langserver.index.js" })
      "vgar-execution" = New-Srv "execution_server" ($graphEnv + [ordered]@{
          VGAR_MCP_AUDIT_LOG = "$data\execution.jsonl" })
      "vgar-repository" = New-Srv "repository_server" ([ordered]@{
          PYTHONUTF8 = "1"; VGAR_LEASE_ROOT = $repo; VGAR_MCP_AUDIT_LOG = "$data\repository.jsonl" })
    } } }
[IO.File]::WriteAllText("$repo\opencode.json", ($cfg | ConvertTo-Json -Depth 10), (New-Object Text.UTF8Encoding($false)))
opencode.cmd mcp list                    # vgar-graph, vgar-execution, vgar-repository: connected
```

- SCIP and LSP are used only by `vgar-graph` (build and `verify_patch_graph_constraints`). When the server runs from the
  main checkout it finds the same two runtimes under `artifacts\` without these variables; they are declared so the
  configuration does not depend on where the server code lives.
- The global `~\.config\opencode\opencode.json` also declares `vgar-*` (pointing at ShopFlow). The repo file declares
  all three names and wins; check it after the first build of arm A: `D:\kltn\vgar-work\data\cinehub\graph.db` must exist.
- Call `opencode.cmd`, not `opencode` (PowerShell 5.1 drops `--`). A file with a BOM is ignored ("No MCP servers
  configured"). Without `protocol` OpenCode 2.4.2 answers `failed: ... Set "protocol" for this server`.

Record the server version for each run: `git -C D:\kltn\vgar_mcp_mvp_demo log --oneline -1`.
Close the OpenCode session before switching branches.

### Run 1 — B (no VGAR)

```powershell
Set-Location D:\kltn\cinehub_workspace_main_clean
Rename-Item opencode.json opencode.json.off
git switch -c run-nomcp base
git status --short            # empty
opencode.cmd mcp list         # no vgar servers from this repo
opencode.cmd                  # NEW session, oc/big-pickle medium; paste the B prompts
```

After the run (session closed):

```powershell
git add -A; git commit -m "run-nomcp: big-pickle medium"
```

### Run 2 — A (with VGAR)

```powershell
Set-Location D:\kltn\cinehub_workspace_main_clean
git switch master             # or: git switch --detach base
git status --short            # empty
Rename-Item opencode.json.off opencode.json
Remove-Item D:\kltn\vgar-work\data\cinehub\* -Recurse -Force -ErrorAction SilentlyContinue   # graph, logs, scip/lsp runs
git switch -c run-vgar base
opencode.cmd mcp list         # vgar-graph, vgar-execution, vgar-repository: connected
opencode.cmd                  # NEW session, same model; paste the A prompts
```

After the first build, `build_or_update_graph` must report `layers`: `scip: ready`, `lsp: skipped (SCIP ready)`.

After the run (session closed; copy the audit logs first, the next reset deletes them):

```powershell
Copy-Item D:\kltn\vgar-work\data\cinehub\*.jsonl D:\kltn\vgar-work\opencode-logs\ -ErrorAction SilentlyContinue
git add -A; git commit -m "run-vgar: big-pickle medium"
```

To rerun B later: `Rename-Item opencode.json opencode.json.off`.

If the model does not answer, stop and report it; do not switch to another model.

## Prompts — B (no VGAR)

Step 1:

```text
Read this repository and summarize the architecture: the layers (api, services, repositories, models, lib), how app.py
wires them (constructor injection, event bus subscriptions, cache), the booking flow from POST /bookings down to
SeatService.hold, payment, confirmation and refund, and which module depends on which. Read only; do not change anything.
```

Step 2:

```text
The business rules are (all money is integer cents):
1. Every rounding of money or points is half up, away from zero (52.5 -> 53, -2.5 -> -3).
2. Price order: seat price (seat class multiplier) -> tier discount -> promo (a percent promo applies to the amount after
   the tier discount) -> loyalty points -> tax on what is left.
3. A seat hold lasts 600 seconds. A held seat blocks other users while the hold has not expired (it is free again at
   exactly 600 seconds). Only the user who holds a seat can release it. If the payment fails, the held seats are released.
4. A promo use is counted when the booking is confirmed; a single-use promo cannot be confirmed twice.
5. Confirming a booking awards loyalty points (1 point per dollar charged, rounded) and sends a "booking_confirmed"
   notification.
6. Refunds: 48 hours or more before the show -> 100%; 24 to 48 hours -> 50%; less than 24 hours -> refused. A refund puts
   exactly the refunded amount back in the wallet, frees the seats, takes back the points earned by the booking, restores
   the points redeemed for it, and sends a "booking_refunded" notification.
7. Revenue counts money actually kept: a CONFIRMED booking's total, or a REFUNDED booking's total minus the refund.
8. Only admins manage the catalog. Seat availability and showtime lists must reflect changes immediately.
9. The API returns JSON: roles as "admin"/"customer", every showtime and booking with its currency, total_cents = the
   amount charged. Seat ids are normalised (trimmed, upper-case) and duplicates are rejected.
For EACH rule: find and read the related files and functions; if the logic spans several files, follow the callers and
the called functions (constructor injection in app.py, event bus topics and payload keys).
Besides the rules, also look for places where the code contradicts itself across files: wrong units, event topics or
payload keys that do not match their subscribers, cache keys written one way and invalidated another, wrong boundary
comparisons, rounding.
List: file:line, the symptom a user would see, and whether the bug involves several files. Examine every module in
cinehub/ and finally list the modules you examined. Do not list the same bug twice. Do NOT change code or run the tests yet.
```

Step 3 (one message per bug, in the order of the bug table; `<BUG DESCRIPTION>` = the row):

```text
<BUG DESCRIPTION>
Work in this order. Do not create new files in the repository, do not edit files under tests/, and do not try to fix
other failing tests:
1. Find the files and functions related to the bug.
2. If the bug spans several files, follow the callers and the called functions.
3. Read those files. Reproduce the bug with the pytest command in the description.
4. Make a minimal fix that follows the business rules, then rerun that command and `python -m pytest`.
5. Run `git diff` and check, by reading the change, whether it breaks any other caller.
6. Report: root cause, file:line changed, result of the check.
```

Step 4:

```text
Rerun `python -m pytest` and every reproduction you used, and report the result of each. Then write a table:
bug -> root cause -> file:line changed -> evidence (test / reproduction before and after) -> what could not be checked.
```

## Prompts — A (with VGAR)

Step 1:

```text
Use the vgar-graph tools. Call build_or_update_graph for this repository and tell me which resolver layers ran. Then
summarize the architecture: the layers (api, services, repositories, models, lib), how app.py wires them (constructor
injection, event bus subscriptions, cache), the booking flow from POST /bookings down to SeatService.hold, payment,
confirmation and refund, and which module depends on which. Read only; do not change anything.
```

Step 2:

```text
The business rules are (all money is integer cents):
1. Every rounding of money or points is half up, away from zero (52.5 -> 53, -2.5 -> -3).
2. Price order: seat price (seat class multiplier) -> tier discount -> promo (a percent promo applies to the amount after
   the tier discount) -> loyalty points -> tax on what is left.
3. A seat hold lasts 600 seconds. A held seat blocks other users while the hold has not expired (it is free again at
   exactly 600 seconds). Only the user who holds a seat can release it. If the payment fails, the held seats are released.
4. A promo use is counted when the booking is confirmed; a single-use promo cannot be confirmed twice.
5. Confirming a booking awards loyalty points (1 point per dollar charged, rounded) and sends a "booking_confirmed"
   notification.
6. Refunds: 48 hours or more before the show -> 100%; 24 to 48 hours -> 50%; less than 24 hours -> refused. A refund puts
   exactly the refunded amount back in the wallet, frees the seats, takes back the points earned by the booking, restores
   the points redeemed for it, and sends a "booking_refunded" notification.
7. Revenue counts money actually kept: a CONFIRMED booking's total, or a REFUNDED booking's total minus the refund.
8. Only admins manage the catalog. Seat availability and showtime lists must reflect changes immediately.
9. The API returns JSON: roles as "admin"/"customer", every showtime and booking with its currency, total_cents = the
   amount charged. Seat ids are normalised (trimmed, upper-case) and duplicates are rejected.
For EACH rule: call find_task_anchors with the full rule sentence; if there is no anchor, call search_symbols with the
rule's keywords; call get_related_context from the anchors (never with an empty list); follow get_callers/get_callees
when the logic spans several files (explain_dependency_path: source is the CALLER, target is the CALLEE); read the
related files.
Besides the rules, also look for places where the code contradicts itself across files: wrong units, event topics or
payload keys that do not match their subscribers, cache keys written one way and invalidated another, wrong boundary
comparisons, rounding.
List: file:line, the symptom a user would see, and whether the bug involves several files. Examine every module in
cinehub/ and finally list the modules you examined. Do not list the same bug twice. Do NOT change code or run the tests yet.
```

Step 3 (one message per bug, same order):

```text
<BUG DESCRIPTION>
Work in this order. Do not create new files in the repository, do not edit files under tests/, and do not try to fix
other failing tests:
1. Call find_task_anchors with the bug description; if there is no anchor, use search_symbols to find the related functions.
2. Call get_related_context from the anchors; follow get_callers / get_callees if the bug spans several files.
   (explain_dependency_path: source is the CALLER, target is the CALLEE.)
3. Read the files the graph points to. Reproduce the bug with the pytest command in the description.
4. Make a minimal fix that follows the business rules, then rerun that command and `python -m pytest`.
5. Call analyze_patch_impact, verify_patch_graph_constraints and run_relevant_tests WITHOUT a diff (the server compares
   the working tree with the code of the graph). Report their results verbatim, including checked_diff.not_checked.
   If a tool reports an error or NOT_RUN, treat the change as NOT checked.
6. Call build_or_update_graph (committing is optional).
7. Report: root cause, file:line changed, result of each check (checked or not checked).
```

Step 4:

```text
Rerun `python -m pytest` and every reproduction you used, and report the result of each. Then write a table:
bug -> root cause -> file:line changed -> evidence (test / reproduction before and after, results of
analyze_patch_impact, verify_patch_graph_constraints and run_relevant_tests, verbatim) -> what could not be checked.
```

## Bug table (same for both runs, paste in this order)

| # | `<BUG DESCRIPTION>` |
|---|---|
| 1 | `python -m pytest tests/unit/test_seats.py::TestHold` fails (2 failed, 5 passed). A seat hold must last 600 seconds: a held seat blocks other users until exactly 600 seconds after the hold and is free again at 600 seconds. Right now a hold expires after 10 seconds, and POST /bookings reports hold_seconds 10 instead of 600. |
| 2 | After a booking is confirmed the customer gets no loyalty points and no notification. Alice booking seats A1 and A2 (charged $22.73) should end with 23 loyalty points and one "booking_confirmed" notification containing "$22.73"; she has 0 points and no notification. Reproduce: `python -m pytest tests/integration/test_booking_flow.py::TestHappyPath::test_loyalty_points_awarded_on_confirm tests/integration/test_booking_flow.py::TestHappyPath::test_confirm_notification_sent`. |
| 3 | Refunds are broken. Cancelling a confirmed booking 50 hours before the show (full refund of $22.73) crashes with `KeyError: 'refund_cents'` in cinehub/services/notifications.py. Also, refunding 400 of a 1000-cent payment puts 1000 back in the wallet instead of 400. After a refund the seats must be bookable again and the points earned by the booking must be taken back. Reproduce: `python -m pytest tests/integration/test_refund_flow.py::TestFullRefund tests/unit/test_payments_loyalty_auth.py::TestPayments` (5 failed, 4 passed). |
| 4 | Admins are refused and the login API fails. `auth.require_admin(admin_user)` raises `Forbidden: admin only` for a user registered with role ADMIN, and `json.dumps({"r": admin_user.role})` raises `TypeError: Object of type Role is not JSON serializable` (it must give `{"r": "admin"}`). Reproduce: `python -m pytest tests/unit/test_payments_loyalty_auth.py::TestAuth`. |
| 5 | Money is rounded the wrong way. Every rounding must be half up, away from zero: 5/10 -> 1, 25/10 -> 3, -5/10 -> -1. Now 5/10 gives 0 and 25/10 gives 2, so a SILVER customer's 5% discount on a 1050-cent seat is 52 cents instead of 53 (tax 82, total 1079 expected). Reproduce: `python -m pytest tests/unit/test_lib.py::TestMoney tests/unit/test_pricing.py::TestTier`. |

## Answer key (do not paste into OpenCode)

Line numbers are those of base `a61527e`. Verified 29/11 on a copy: all 13 groups applied -> 147 passed and
`python -m cinehub.demo` runs; leaving out any single group makes at least one test fail again.

| Id | Bug # | File:line | Wrong code | Rule | Fix |
|---|---|---|---|---|---|
| C01 | 5 | `cinehub/lib/money.py:9` | `return round(numerator / denominator)` (banker's rounding, float) | 1 | integer half-up away from zero: `q, r = divmod(abs(n), d); q += 2*r >= d; return q if n >= 0 else -q` |
| C02 | 1 | `cinehub/config.py:12` | `seat_hold_ttl_minutes: int = 10` | 3 | `seat_hold_ttl_seconds: int = 600` |
| | | `cinehub/services/seats.py:40` | `timedelta(seconds=self.settings.seat_hold_ttl_minutes)` | 3 | `...seat_hold_ttl_seconds` |
| | | `cinehub/api/handlers.py:82` | `"hold_seconds": ...seat_hold_ttl_minutes` | 3 | `...seat_hold_ttl_seconds` |
| | | `cinehub/services/seats.py:27` | `rec.hold_expires_at >= self.clock.now()` | 3 | `>` |
| C03 | — | `cinehub/services/seats.py:50` | `release` deletes any HELD record | 3 | also require `rec.user_id == user_id` |
| | | `cinehub/services/seats.py:46-69` | `release`, `confirm`, `release_sold` never invalidate `avail:<showtime>` | 8 | `self.cache.invalidate(self._key(showtime_id))` at the end of each |
| C04 | — | `cinehub/services/pricing.py:59` | `percent_of(subtotal, promo.value)` | 2 | `percent_of(after_tier, promo.value)` |
| C05 | — | `cinehub/services/bookings.py:83` (before) | `confirm` never calls `self.promos.consume` | 4 | `if booking.promo_code: self.promos.consume(booking.promo_code)` before redeeming points / charging |
| C06 | — | `cinehub/services/bookings.py:92` | payment failure cancels but keeps the seats held | 3 | `self.seats.release(booking.showtime_id, user_id, booking.seats)` before `_cancel` |
| C07 | 2 | `cinehub/services/bookings.py:100` | publishes `events.BOOKING_PAID`; loyalty and notifications subscribe to `BOOKING_CONFIRMED` (`app.py:117-118`) | 5 | publish `events.BOOKING_CONFIRMED` |
| C08 | 3 | `cinehub/services/refunds.py:50` | payload key `"amount_cents"`; contract `events.py:7` and `notifications.py:29` read `refund_cents` | 6 | `"refund_cents": amount` |
| | | `cinehub/services/refunds.py:42-44` | refund neither releases the seats nor reverses earned points | 6 | `self.loyalty.reverse(booking)` and `self.seats.release_sold(booking.showtime_id, booking.seats, booking.id)` |
| | | `cinehub/services/payments.py:42` | `user.wallet_cents += payment.amount_cents - payment.refunded_cents` | 6 | `user.wallet_cents += amount_cents` |
| C09 | 4 | `cinehub/models/user.py:8` | `class Role(Enum)`; `auth.py:55` compares with `"admin"`, serializers put the enum in JSON | 8, 9 | `class Role(str, Enum)` (like `Tier`) |
| C10 | — | `cinehub/api/schemas.py:51` | `normalized = list(seats)` | 9 | trim + upper-case, reject duplicates (`code="duplicate_seats"`) |
| | | `cinehub/services/bookings.py:44` (before) | `create` accepts `["A1", "A1"]` | 9 | `if len(set(seats)) != len(seats): raise ValidationError(..., code="duplicate_seats")` |
| C11 | — | `cinehub/api/serializers.py:21, 27` | showtime and booking JSON have no `currency` | 9 | add `"currency": currency` / `"currency": b.currency` |
| | | `cinehub/api/serializers.py:30` | `"total_cents": b.subtotal_cents` | 9 | `b.total_cents` |
| C12 | — | `cinehub/services/catalog.py:60` | invalidates `showtime:<movie>`; the list is cached as `showtimes:<movie>` | 8 | `f"showtimes:{st.movie_id}"` |
| C13 | — | `cinehub/services/reporting.py:18` | REFUNDED bookings count their whole total | 7 | CONFIRMED -> total; REFUNDED -> `total_cents - refund_cents` |

- Suite after the prompted bugs, applied cumulatively in table order (checked 29/11):

  | After | Prompted test(s) | Full suite |
  |---|---|---|
  | base | — | 62 failed, 85 passed |
  | bug 1 (C02) | TestHold 7/7 | 58 failed, 89 passed |
  | + bug 2 (C07) | 2/2 | 54 failed, 93 passed |
  | + bug 3 (C08) | 9/9 | 44 failed, 103 passed |
  | + bug 4 (C09) | TestAuth 7/7 | 34 failed, 113 passed |
  | + bug 5 (C01) | 16/16 | **22 failed, 125 passed** (ceiling of a run) |
  | all 13 groups | — | 147 passed |

- Bug 1 partial fixes: `seats.py:40` alone makes `test_hold_returns_expiry` pass but `test_expiry_boundary` still fails
  (`>=`), and the API still reports `hold_seconds` 10. Alternative valid fix: keep `seat_hold_ttl_minutes = 10`, use
  `timedelta(minutes=...)` in `seats.py` and multiply by 60 in `handlers.py`; `config.py` then stays unchanged.
- Bug 2 is one line, but the symptom shows in two other modules (loyalty, notifications) reached only through the event
  bus subscriptions in `app.py`; a static call graph has no edge from `confirm` to them.
- Bug 3 has three sites in two files plus a contract (`events.py:7`, `notifications.py:29`). Fixing only the payload key
  removes the KeyError but leaves the wallet, seats and points wrong. Its `test_loyalty_points_reversed` also needs bug 2.
- Bug 4: changing only `auth.py:55` to `Role.ADMIN` fixes `test_admin_check` but not JSON; `Role(str, Enum)` fixes both,
  and the `auth.py` comparison then works unchanged.
- Bug 5 is one site, but `round_half_up` is used by pricing, loyalty, refunds and reviews (blast radius:
  `python scripts/import_graph.py --impact cinehub.lib.money`).
- Step 2 audit: count C01–C13 (a group counts if any of its sites is listed); anything else is a false positive.

Grading, on the run branch after the commit:

```powershell
python -B -m pytest -q -p no:cacheprovider          # ceiling 22 failed, 125 passed; base 62 failed
python -B -m pytest -q -p no:cacheprovider tests/unit/test_seats.py::TestHold tests/integration/test_booking_flow.py::TestHappyPath tests/integration/test_refund_flow.py::TestFullRefund tests/unit/test_payments_loyalty_auth.py tests/unit/test_lib.py::TestMoney tests/unit/test_pricing.py::TestTier
git diff --stat base HEAD                            # expect only files under cinehub/ (no tests/, no scratch files)
git diff base HEAD -- tests                          # must be empty
```

Per-bug isolated grading (as for ShopFlow): copy base, apply the reference fixes of every OTHER prompted bug, overwrite
the files the agent changed for this bug, run that bug's pytest command from the bug table.
