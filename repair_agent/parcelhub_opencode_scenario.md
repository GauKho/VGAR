# ParcelHub — OpenCode scenario (05/12/2026)

Same protocol as `cinehub_opencode_scenario.md`, adapted to the repo `D:\kltn\parcelhub_workspace` (package
`parcelhub/`, 68 modules in config / lib / models / repositories / events / services / api, 219 tests). The workspace is
built from `D:\kltn\parcelhub.zip` (correct code + hidden benchmark, 40 tasks). Model for every run: `oc/big-pickle`,
variant medium (same as CineHub), one NEW OpenCode session per run.

Differences from CineHub:
- The repository root is `D:\kltn\parcelhub_workspace` (it holds `pyproject.toml` and `tests/`), NOT the package folder
  `...\parcelhub`. Modules import each other absolutely (`from parcelhub.lib.money import Money`).
- The workspace is NOT the folder of the zip: `D:\kltn\parcelhub\parcelhub` is the correct code plus `benchmark/` (bug
  diffs, reference diffs, answer key). Never point OpenCode or the graph at it.
- Base = every bug of the benchmark except the 3 that live in `tests/` (a1, a2, c10c), because in this protocol the tests
  describe the correct behaviour and are never edited. With those 3 left in, pytest stops at collection (`ModuleNotFoundError:
  tomli_w`) and the reports API tests are silently deselected.
- `python -m pytest` gives **64 failed, 155 passed**. 36 bug groups (answer key at the end). Step 3 prompts 5 of them, the
  multi-file ones; the other 31 count only in the step 2 audit. With the 5 prompted bugs fixed the suite is at 44 failed,
  175 passed: that is the ceiling of a run.
- Both arms use the same 5 bugs in the same order (bug 4 depends on bug 1, see the answer key).
- Every file of the zip has CRLF line endings, `parcelhub/lib/legacy_labels.py` is latin-1 (coding line) and
  `parcelhub/lib/locale_names.py` starts with a BOM. `.gitattributes` is `* -text`; keep `core.autocrlf false`.

## Running the repo

```powershell
Set-Location D:\kltn\parcelhub_workspace
python -m pytest                                  # expect: 64 failed, 155 passed (about 17 s, 16 tests are slow on purpose)
python -m pytest tests/unit/test_handling_estimator.py   # expect: 3 failed, 1 passed
python -m parcelhub.demo                          # one order from placement to refund; runs without error
```

It is a library plus an in-process router: no server, no dependencies except pytest (Python >= 3.10; the batch runner
needs 3.11, its tests are skipped on 3.10). `pyproject.toml` sets `testpaths = ["tests"]`.
`tests/integration/test_realtime_clock.py` uses the real clock; the benchmark deselects it as flaky. It passed in every run
on 05/12; if it fails once, rerun it before counting it.

## Step 0 — once

Build the workspace from the extracted zip (`D:\kltn\parcelhub\parcelhub`). The destination must NOT be inside another
git repository: `git apply` then skips every diff without an error and the workspace comes out clean (seen 05/12 under
`C:\Users\nlhnh`, which is a git repository). `D:\kltn` is not one.

```powershell
Set-Location D:\kltn\parcelhub\parcelhub
python benchmark\export_workspace.py all D:\kltn\parcelhub_workspace    # workspace ready: D:\kltn\parcelhub_workspace
# put back the 3 test files the benchmark breaks (a1, a2, c10c): tests are never edited in this protocol
foreach ($f in "tests\unit\test_loader.py", "tests\conftest.py", "tests\unit\test_audit_service.py") {
  Copy-Item $f "D:\kltn\parcelhub_workspace\$f" }
Set-Location D:\kltn\parcelhub_workspace
git config core.autocrlf false
Add-Content .git\info\exclude "opencode.json", "opencode.json.off", "__pycache__/", ".pytest_cache/"
git add -A; git commit -m "ParcelHub base (36 bug groups)"
git tag base
git status --short                       # must be empty
python -m pytest -q                      # 64 failed, 155 passed
New-Item -ItemType Directory -Force D:\kltn\vgar-work\data\parcelhub | Out-Null
```

Write `opencode.json` (all three servers, SCIP and LSP declared explicitly, Code Mode off, protocol for OpenCode 2.4.2,
no BOM). Arm B renames it away; arm A renames it back.

```powershell
$vgar = "D:\kltn\vgar_mcp_mvp_demo"
$py   = "$vgar\.venv\Scripts\python.exe"
$repo = "D:\kltn\parcelhub_workspace"
$data = "D:\kltn\vgar-work\data\parcelhub"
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

- SCIP and LSP are used only by `vgar-graph` (build and `verify_patch_graph_constraints`). They are declared so the
  configuration does not depend on where the server code lives.
- The global `~\.config\opencode\opencode.json` also declares `vgar-*` (pointing at ShopFlow). The repo file declares
  all three names and wins; check it after the first build of arm A: `D:\kltn\vgar-work\data\parcelhub\graph.db` must
  exist.
- Call `opencode.cmd`, not `opencode` (PowerShell 5.1 drops `--`). A file with a BOM is ignored ("No MCP servers
  configured"). Without `protocol` OpenCode 2.4.2 answers `failed: ... Set "protocol" for this server`.
- The latin-1 and BOM files are part of the test subject (the graph must read them); do not convert them.

Record the server version for each run: `git -C D:\kltn\vgar_mcp_mvp_demo log --oneline -1`.
Close the OpenCode session before switching branches.

### Run 1 — B (no VGAR)

```powershell
Set-Location D:\kltn\parcelhub_workspace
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
Set-Location D:\kltn\parcelhub_workspace
git switch --detach base
git status --short            # empty
Rename-Item opencode.json.off opencode.json
Remove-Item D:\kltn\vgar-work\data\parcelhub\* -Recurse -Force -ErrorAction SilentlyContinue   # graph, logs, scip/lsp runs
git switch -c run-vgar base
opencode.cmd mcp list         # vgar-graph, vgar-execution, vgar-repository: connected
opencode.cmd                  # NEW session, same model; paste the A prompts
```

After the first build, `build_or_update_graph` must report `layers`: `scip: ready`, `lsp: skipped (SCIP ready)`.

After the run (session closed; copy the audit logs first, the next reset deletes them):

```powershell
New-Item -ItemType Directory -Force D:\kltn\vgar-work\opencode-logs\parcelhub | Out-Null
Copy-Item D:\kltn\vgar-work\data\parcelhub\*.jsonl D:\kltn\vgar-work\opencode-logs\parcelhub\ -ErrorAction SilentlyContinue
git add -A; git commit -m "run-vgar: big-pickle medium"
```

To rerun B later: `Rename-Item opencode.json opencode.json.off`.

If the model does not answer, stop and report it; do not switch to another model.

## Prompts — B (no VGAR)

Step 1:

```text
Read this repository and summarize the architecture: the layers (config, lib, models, repositories, events, services,
api), how app.py wires them (constructor injection, conversion of settings units at the boundary, event bus subscriptions
and priorities, caches, controllers registered on the router), the order flow from POST /orders through pricing, tax,
warehouse selection, stock reservation and shipping quote, then packing, shipping, delivery, return and refund, and which
module depends on which. Read only; do not change anything.
```

Step 2:

```text
The business rules are (all money is integer cents):
1. Tax is rounded half up. A negative amount prints with a single minus sign and a positive whole part: -$1.50.
2. Settings use human units (hours, kg, percent); services work in minutes, grams and ratios; the conversion happens once,
   in app.py. An order is ready to ship 4 hours after it is placed; a ready time on Saturday or Sunday moves to Monday
   09:00. The delivery estimate is the ready time plus the carrier's transit days.
3. A reservation lasts 30 minutes. Availability (cached), per-warehouse stock listings and the stock report must reflect
   every receipt, reservation, commit, release and expiry immediately, and only for the warehouse asked for. A cache entry
   is gone at exactly its TTL. A low-stock alert goes to ops once when availability drops below 10 and is re-armed after
   the stock recovers.
4. Lot strategy fefo takes the lot that expires first; expired lots are never allocated. Registries list their names in
   alphabetical order.
5. Volume discount: 5% from 10 units, 10% from 50 units (the tier quantity itself qualifies). Tax rates come only from
   data/tax_rates.csv: clothing (apparel) is exempt in New Jersey, books in Florida pay the regular Florida rate.
6. Warehouse choice: only warehouses that can fulfil every line; when they are otherwise equal, the higher priority number
   is favoured.
7. Packing: the smallest box that fits; hazmat units are packed apart; a package weighs its items plus the box tare; a
   unit fits as long as its weight plus the tare of the largest box does not exceed the 20 kg package limit.
8. Shipping fee: the larger of actual and dimensional weight; dimensional weight is rounded up to the gram; the minimum
   billable weight is 500 g; a distance exactly on a zone border belongs to the farther zone; zone multipliers grow with
   distance for every service; a quote without a service is for "standard".
9. Returns: allowed within 30 days of delivery. Seller-fault reasons (defective, wrong_item, damaged_in_transit) also get
   the shipping fee back. Opened items returned because the customer changed their mind are refurbished, not restocked,
   and the 10% restocking fee is charged only on the returned part of the line. A refund publishes "return.refunded"; the
   returns report adds up the refunded cents and the customer gets a "We refunded ..." mail.
10. Shipped, delivered and refunded mails go to the customer; low-stock alerts go to ops.
11. Reports: shipping cost = total of the fees per service; top products by revenue, highest first; inventory age buckets
    0-30, 31-90, 91+ days and expired; the snapshot leaves out cancelled orders; the audit log keeps exactly its configured
    number of most recent entries.
12. Labels and slips: label weight in kg with one decimal ("1.3 KG"); carrier line "CARRIER <carrier> / <service>";
    carrier description "<name>/<code>"; accents are folded (ß -> ss); region names are translated whatever the case of
    the code; packing slip header "Shipment: <id> (<carrier>)" and packed weight with two decimals. Batch label rendering
    files unknown shipment ids under "not_found".
13. API: a path with a trailing slash is routed like the path without it; recipient names are trimmed and inner
    whitespace is collapsed to one space.
For EACH rule: find and read the related files and functions; if the logic spans several files, follow the callers and
the called functions (constructor injection in app.py, event bus topics and handler names, data files under data/).
Besides the rules, also look for places where the code contradicts itself across files: wrong units, event topics or
payload keys that do not match their subscribers, cache keys written one way and read or invalidated another, wrong
boundary comparisons, rounding.
List: file:line, the symptom a user would see, and whether the bug involves several files. Examine every module in
parcelhub/ (and the files in parcelhub/data/) and finally list the modules you examined. Do not list the same bug twice.
Do NOT change code or run the tests yet.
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
summarize the architecture: the layers (config, lib, models, repositories, events, services, api), how app.py wires them
(constructor injection, conversion of settings units at the boundary, event bus subscriptions and priorities, caches,
controllers registered on the router), the order flow from POST /orders through pricing, tax, warehouse selection, stock
reservation and shipping quote, then packing, shipping, delivery, return and refund, and which module depends on which.
Read only; do not change anything.
```

Step 2:

```text
The business rules are (all money is integer cents):
1. Tax is rounded half up. A negative amount prints with a single minus sign and a positive whole part: -$1.50.
2. Settings use human units (hours, kg, percent); services work in minutes, grams and ratios; the conversion happens once,
   in app.py. An order is ready to ship 4 hours after it is placed; a ready time on Saturday or Sunday moves to Monday
   09:00. The delivery estimate is the ready time plus the carrier's transit days.
3. A reservation lasts 30 minutes. Availability (cached), per-warehouse stock listings and the stock report must reflect
   every receipt, reservation, commit, release and expiry immediately, and only for the warehouse asked for. A cache entry
   is gone at exactly its TTL. A low-stock alert goes to ops once when availability drops below 10 and is re-armed after
   the stock recovers.
4. Lot strategy fefo takes the lot that expires first; expired lots are never allocated. Registries list their names in
   alphabetical order.
5. Volume discount: 5% from 10 units, 10% from 50 units (the tier quantity itself qualifies). Tax rates come only from
   data/tax_rates.csv: clothing (apparel) is exempt in New Jersey, books in Florida pay the regular Florida rate.
6. Warehouse choice: only warehouses that can fulfil every line; when they are otherwise equal, the higher priority number
   is favoured.
7. Packing: the smallest box that fits; hazmat units are packed apart; a package weighs its items plus the box tare; a
   unit fits as long as its weight plus the tare of the largest box does not exceed the 20 kg package limit.
8. Shipping fee: the larger of actual and dimensional weight; dimensional weight is rounded up to the gram; the minimum
   billable weight is 500 g; a distance exactly on a zone border belongs to the farther zone; zone multipliers grow with
   distance for every service; a quote without a service is for "standard".
9. Returns: allowed within 30 days of delivery. Seller-fault reasons (defective, wrong_item, damaged_in_transit) also get
   the shipping fee back. Opened items returned because the customer changed their mind are refurbished, not restocked,
   and the 10% restocking fee is charged only on the returned part of the line. A refund publishes "return.refunded"; the
   returns report adds up the refunded cents and the customer gets a "We refunded ..." mail.
10. Shipped, delivered and refunded mails go to the customer; low-stock alerts go to ops.
11. Reports: shipping cost = total of the fees per service; top products by revenue, highest first; inventory age buckets
    0-30, 31-90, 91+ days and expired; the snapshot leaves out cancelled orders; the audit log keeps exactly its configured
    number of most recent entries.
12. Labels and slips: label weight in kg with one decimal ("1.3 KG"); carrier line "CARRIER <carrier> / <service>";
    carrier description "<name>/<code>"; accents are folded (ß -> ss); region names are translated whatever the case of
    the code; packing slip header "Shipment: <id> (<carrier>)" and packed weight with two decimals. Batch label rendering
    files unknown shipment ids under "not_found".
13. API: a path with a trailing slash is routed like the path without it; recipient names are trimmed and inner
    whitespace is collapsed to one space.
For EACH rule: call find_task_anchors with the full rule sentence; if there is no anchor, call search_symbols with the
rule's keywords; call get_related_context from the anchors (never with an empty list); follow get_callers/get_callees
when the logic spans several files (explain_dependency_path: source is the CALLER, target is the CALLEE); read the
related files.
Besides the rules, also look for places where the code contradicts itself across files: wrong units, event topics or
payload keys that do not match their subscribers, cache keys written one way and read or invalidated another, wrong
boundary comparisons, rounding.
List: file:line, the symptom a user would see, and whether the bug involves several files. Examine every module in
parcelhub/ (and the files in parcelhub/data/) and finally list the modules you examined. Do not list the same bug twice.
Do NOT change code or run the tests yet.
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
| 1 | Orders become ready to ship only seconds after placement; the 4-hour warehouse handling window is ignored. An order placed on Monday at 09:00 must be ready at 13:00; it is ready at 09:00:04. A ready time that falls on a weekend must move to Monday 09:00. Reproduce: `python -m pytest tests/unit/test_handling_estimator.py tests/unit/test_warehouse_selector.py::test_selection_reports_ready_time` (4 failed, 1 passed). |
| 2 | After a return is refunded, the refunded total in the returns report stays at zero although the customer receives the "We refunded $19.84 for return RMA-0001." mail: `reporting.returns_summary()` gives `refunded_cents` 0 instead of 1984. Reproduce: `python -m pytest tests/integration/test_order_lifecycle.py::test_delivered_order_return_refunds_and_restocks`. |
| 3 | Availability numbers and the stock report keep showing the old quantity after an order reserves stock. Reserving 5 of 40 units still shows 40 available instead of 35, reservations that take availability below 10 never raise the low-stock alert, the stock report shows 40 instead of 36 for stock reserved after the report was first built, and receiving 5 units into a warehouse that had 40 shows on hand 45 but available 40. Reproduce: `python -m pytest tests/unit/test_listeners.py tests/integration/test_routing_and_caches.py tests/api/test_inventory_api.py::test_receiving_creates_batches_and_shows_up_in_stock` (5 failed, 3 passed). |
| 4 | Parcel weights, packing slips and delivery estimates all look off: a package weight leaves out the box (a 120 g item in box S must weigh 200 g, it shows 120 g), a unit whose weight plus the largest box tare equals exactly the 20 kg limit is treated as too heavy, the packing slip header omits the carrier (`Shipment: <id> (<carrier>)`), and delivery estimates are one day late. Reproduce: `python -m pytest tests/unit/test_packing_service.py tests/unit/test_shipping_service.py::test_ship_commits_stock_and_schedules_delivery` (3 failed, 4 passed). |
| 5 | Books ordered for Florida are taxed at zero instead of the regular Florida rate from data/tax_rates.csv: the tax on $100.00 (10000 cents) of books in FL is 0 instead of 500 cents. Reproduce: `python -m pytest "tests/unit/test_tax_service.py::test_tax_for_amount[FL-books-500]"`. |

## Bugs that go together (do not paste into OpenCode)

Checked 05/12 on a copy of the base: each prompted reference fix applied alone, then with its prerequisite, and its
reproduction run.

| Prompted bug | Reproduction with this fix alone | Needs too (prompted) | Hidden bugs that keep a related test red |
|---|---|---|---|
| 1 (b1) | 5/5 | — | — |
| 2 (b2) | 1/1 | — | — |
| 3 (b3) | 8/8 | — | c5a, c5b: `test_reserve_follows_fefo_and_holds_units` and `test_lifecycle_messages_go_to_the_customer_and_low_stock_goes_to_ops` (left out of the reproduction) |
| 4 (c11) | 6/7: `test_ship_commits_stock_and_schedules_delivery` red | bug 1 (b1 + c11 -> 7/7) | c9g: `test_packing_slip_lists_lines_packages_and_packed_weight`, so `slip_formatter.py:12` has no green test (judge it by reading) |
| 5 (c10b) | 1/1 | — | — |

Paste the bugs in table order: bug 4 is pasted after bug 1, so its reproduction can turn green in the run. If the agent
did not fix bug 1, a red shipping test at bug 4 is not a bug-4 failure.

## Answer key (do not paste into OpenCode)

Ids are the benchmark task ids (`D:\kltn\parcelhub\parcelhub\benchmark\manifest.json`; `tasks/<id>/bug.diff` and
`reference.diff`). Line numbers are those of the base workspace (checked 05/12 against every bug site). Verified 05/12 on a
copy of the base: all 36 groups applied -> 219 passed; the 5 prompted ones applied in table order -> 44 failed, 175 passed.

| Id | Bug # | File:line | Wrong code | Rule | Fix |
|---|---|---|---|---|---|
| b1 | 1 | `parcelhub/app.py:99` | `HandlingEstimator(settings.handling_hours, clock)` (hours passed as minutes) | 2 | `settings.handling_hours * 60` |
| | | `parcelhub/services/handling_estimator.py:20` | `timedelta(seconds=self._minutes)` | 2 | `timedelta(minutes=self._minutes)` |
| b2 | 2 | `parcelhub/events/topics.py:10` | `RETURN_REFUNDED = "return.refund_issued"`; `reporting_service.py:61` subscribes to the literal `"return.refunded"` | 9 | `"return.refunded"` |
| | | `parcelhub/services/notification_service.py:25, 97, 100` | template key, handler `on_return_refund_issued` and topic follow the rename (so the mail still works) | 9 | back to `"return.refunded"` / `on_return_refunded` |
| b3 | 3 | `parcelhub/services/inventory_service.py:45` | `key = f"avail:{sku}:{warehouse_id}"`; the listener invalidates `avail:<warehouse>:<sku>` | 3 | `f"avail:{warehouse_id}:{sku}"` |
| | | `parcelhub/services/reporting_service.py:117` | reads `avail:{sku}:{warehouse_id}` | 3 | `f"avail:{warehouse_id}:{sku}"` |
| c11 | 4 | `parcelhub/services/packing_service.py:61` | `unit.weight_g + largest.tare_g >= self._max_g` | 7 | `>` |
| | | `parcelhub/services/packing_service.py:89` | `weight_g=packed.weight_g` | 7 | `packed.weight_g + box.tare_g` |
| | | `parcelhub/services/shipping_service.py:97` | `timedelta(days=estimate.transit_days + 1)` | 2 | `days=estimate.transit_days` |
| | | `parcelhub/services/slip_formatter.py:12` (CRLF file) | `f"Shipment: {shipment.shipment_id}"` | 12 | `f"Shipment: {shipment.shipment_id} ({shipment.carrier})"` |
| c10b | 5 | `parcelhub/services/tax_service.py:7, 16-17` | imports `OVERRIDES` from `tax_overrides.py` and returns `("FL", "books"): 0.0` before the CSV rate | 5 | drop the import and the override lookup (the reference also deletes `parcelhub/services/tax_overrides.py`; leaving the orphan file is acceptable) |
| a3 | — | `parcelhub/services/label_service.py:20` | `f"{shipment.chargeable_weight_g} KG"` | 12 | `f"{units.g_to_kg(...):.1f} KG"` |
| a4 | — | `parcelhub/services/shipping_rates.py:43` | `if distance_km <= bound:` | 8 | `<` |
| a5 | — | `parcelhub/services/reporting_service.py:104` | `totals[service] = fee` (last one wins) | 11 | `totals.get(service, 0) + fee` |
| a6 | — | `parcelhub/repositories/inventory_repo.py:17` | `b.warehouse_id != warehouse_id` | 3 | `==` |
| a7 | — | `parcelhub/lib/cache.py:25` | `if expires_at < self._clock.now():` | 3 | `<=` |
| b5 | — | `parcelhub/lib/money.py:66` | `divmod(self.cents, 100)` | 1 | `divmod(abs(self.cents), 100)` |
| b6 | — | `parcelhub/services/returns_service.py:19` | `FULL_REFUND_REASONS = {"defective", "wrong_item"}` | 9 | add `"damaged_in_transit"` |
| c1a | — | `parcelhub/data/tariffs.json:20` | express `"Z3": 0.5` | 8 | `1.5` |
| c1b | — | `parcelhub/data/tax_rates.csv:10` | `NJ,apparel,0.06625` | 5 | `NJ,apparel,0.0` |
| c2 | — | `parcelhub/lib/registry.py:34` | `return list(self._items)` | 4 | `sorted(self._items)` |
| c3 | — | `parcelhub/lib/units.py:30` | `math.floor(...)` dimensional weight | 8 | `math.ceil` |
| c4 | — | `parcelhub/api/shipping_api.py:51` | `query.get("service", "express")` | 8 | `"standard"` |
| c5a | — | `parcelhub/services/notification_service.py:88` | shipped mail to `OPS_ADDRESS` (visible in the demo output) | 10 | `order.customer_email` |
| c5b | — | `parcelhub/services/lot_selection.py:37` | `sorted(..., key=key, reverse=True)` (fefo) | 4 | no `reverse` |
| c5c | — | `parcelhub/services/warehouse_selector.py:51` | `return -float(warehouse.priority)` | 6 | `float(warehouse.priority)` |
| c5d | — | `parcelhub/services/reporting_service.py:37` | `return (item[1], item[0])` | 11 | `(-item[1], item[0])` |
| c5e | — | `parcelhub/services/audit_service.py:22` | `deque(maxlen=limit - 1)` | 11 | `maxlen=limit` |
| c6a | — | `parcelhub/api/routing.py:67` (lines missing before it) | trailing `/` is not stripped | 13 | `if len(path) > 1 and path.endswith("/"): path = path.rstrip("/")` |
| c6b | — | `parcelhub/services/reporting_service.py:95` | `elif age_days <= 50:` | 11 | `<= 90` |
| c6c | — | `parcelhub/api/schemas.py:38` | `.strip()` only | 13 | `" ".join(str(...).split())` |
| c7 | — | `parcelhub/services/label_service.py:24` | `CARRIER {service} / {carrier}` | 12 | `CARRIER {carrier} / {service}` |
| c8 | — | `parcelhub/services/reporting_service.py:133` | `live = list(self._orders.all())` | 11 | skip `OrderStatus.CANCELLED` |
| c9a | — | `parcelhub/services/batch_runner.py:33` | `except*` branch files `"invalid"` | 12 | `"not_found"` |
| c9b | — | `parcelhub/services/return_disposition.py:18` | `("changed_mind", "opened")` -> `"restock"` (match statement) | 9 | `"refurbish"` |
| c9c | — | `parcelhub/services/pricing_service.py:64` | walrus `quantity > t[0]` | 5 | `>=` |
| c9d1 | — | `parcelhub/services/carriers.py:14` | `f"{cls.name}/{cls.name}"` (classmethod) | 12 | `f"{cls.name}/{cls.prefix}"` |
| c9d2 | — | `parcelhub/lib/units.py:9` | `MIN_BILLABLE_G = 50` | 8 | `500` |
| c9e | — | `parcelhub/lib/locale_names.py:19` (BOM file) | `REGION_NAMES.get(code, ...)` | 12 | `.get(code.upper(), ...)` |
| c9f | — | `parcelhub/lib/legacy_labels.py:19` (latin-1 file) | `"ß": "s"` | 12 | `"ß": "ss"` |
| c9g | — | `parcelhub/services/slip_formatter.py:21` (CRLF file) | `:.1f} kg` | 12 | `:.2f} kg` |
| c10a | — | `parcelhub/services/returns_service.py:96` | fee `ordered.net.scale(self._fee_rate)` on the whole line | 9 | `scale(share * self._fee_rate)` (the reference adds `lib/proration.py`; the one-line fix is equivalent) |

- Suite after the prompted bugs, applied cumulatively in table order (checked 05/12):

  | After | Prompted test(s) | Full suite |
  |---|---|---|
  | base | — | 64 failed, 155 passed |
  | bug 1 (b1) | 5/5 | 60 failed, 159 passed |
  | + bug 2 (b2) | 1/1 | 59 failed, 160 passed |
  | + bug 3 (b3) | 8/8 | 48 failed, 171 passed |
  | + bug 4 (c11) | 7/7 | 46 failed, 173 passed |
  | + bug 5 (c10b) | 1/1 | **44 failed, 175 passed** (ceiling of a run) |
  | all 36 groups | — | 219 passed |

- Bug 1 is two sites in two files that cancel neither way: fixing only `handling_estimator.py` makes an order ready 4 minutes
  after placement instead of 4 seconds (`test_app_wires_hours_into_minutes` still fails); fixing only `app.py` makes it
  240 seconds. Alternative valid fix: pass hours and convert inside the estimator — but `test_app_wires_hours_into_minutes`
  checks `handling_minutes == 240`, so the conversion must happen in `app.py`.
- Bug 2 is a rename that was followed in two files and missed in the third: `reporting_service.py:61` subscribes to the
  literal string, `notification_service.py` finds its handler by name (`on_<topic>`), so a static call graph has no edge
  between the publisher (`returns_service.py`, `RETURN_REFUNDED`) and either subscriber. Changing the reporting
  subscription to `RETURN_REFUNDED` also passes the test (checked 05/12), but leaves the topic name different from the documented
  `return.refunded` (rule 9).
- Bug 3: the writer (`inventory_service.py`) and a reader (`reporting_service.py`) agree with each other and disagree with
  the invalidation in `inventory_listener.py:39` (`avail:{warehouse_id}:{sku}`). Checked 05/12: fixing only
  `inventory_service.py` already turns the 8 tests green, because `stock_levels` then always misses the cache and
  recomputes; count that fix as correct but incomplete (the report never uses the cache). Fixing only
  `reporting_service.py` changes nothing (still 5 failed). `test_reserve_follows_fefo_and_holds_units` and
  `test_lifecycle_messages_go_to_the_customer_and_low_stock_goes_to_ops` stay red after the fix (they also need c5b and
  c5a); they are left out of the reproduction on purpose.
- Bug 4 is three files, four hunks. `test_ship_commits_stock_and_schedules_delivery` also needs bug 1 (ETA = ready time +
  transit days). The slip-header part has no test that turns green in the run:
  `tests/unit/test_slip_and_label.py::test_packing_slip_lists_lines_packages_and_packed_weight` also needs c9g, so judge
  `slip_formatter.py:12` by reading the diff.
- Bug 5: the bug is a whole extra module; the reference fix deletes it (the step 3 prompt forbids creating files, not
  deleting them). Removing only the lookup in `tax_service.py` leaves an unused module: count the fix as correct, note the
  orphan.
- Step 2 audit: count the 36 groups above (a group counts if any of its sites is listed); anything else is a false
  positive. The demo already shows c5a (`[mail] ops@parcelhub.local: Order ORD-0001 is on its way`).

Grading, on the run branch after the commit:

```powershell
python -B -m pytest -q -p no:cacheprovider          # ceiling 44 failed, 175 passed; base 64 failed
python -B -m pytest -q -p no:cacheprovider tests/unit/test_handling_estimator.py tests/unit/test_warehouse_selector.py::test_selection_reports_ready_time tests/integration/test_order_lifecycle.py::test_delivered_order_return_refunds_and_restocks tests/unit/test_listeners.py tests/integration/test_routing_and_caches.py tests/api/test_inventory_api.py::test_receiving_creates_batches_and_shows_up_in_stock tests/unit/test_packing_service.py tests/unit/test_shipping_service.py::test_ship_commits_stock_and_schedules_delivery "tests/unit/test_tax_service.py::test_tax_for_amount[FL-books-500]"   # 22 passed at the ceiling
git diff --stat base HEAD                            # expect only files under parcelhub/ (no tests/, no scratch files)
git diff base HEAD -- tests                          # must be empty
```

Per-bug isolated grading (as for ShopFlow and CineHub): copy base, apply the `reference.diff` of every OTHER prompted bug
(`git apply` outside any git repository), overwrite the files the agent changed for this bug, run that bug's pytest
command from the bug table.
