# Meridian — OpenCode scenario (05/12/2026)

Same protocol as `cinehub_opencode_scenario.md`, adapted to the repo `D:\kltn\meridian_workspace` (package `meridian/`,
a retail-chain ERP: shared `kernel`, 26 bounded contexts, composition root `app`, admin CLI `cli`; 1337 modules,
6290 tests in 548 files). The workspace is built from `D:\kltn\meridian.zip` (correct code at four size tags + hidden
benchmark, 24 tasks). Model for every run: `oc/big-pickle`, variant medium (same as CineHub), one NEW OpenCode session
per run.

Differences from CineHub:
- The repository root is `D:\kltn\meridian_workspace` (it holds `pyproject.toml` and `tests/`), NOT the package folder
  `...\meridian`, and NOT the extracted zip `D:\kltn\meridian\meridian` (correct code + `benchmark/` + its own `.git`
  with the size tags). Never point OpenCode or the graph at the extracted zip.
- About 30x larger than CineHub. Contexts never import each other at module level: they talk through string event
  topics, named services in a DI container (`container.resolve("tax.calculator")`), plugins and rounding policies looked
  up by name. Most cross-file paths are therefore invisible to a static call graph — that is what the prompted bugs test.
- Base = every bug of the benchmark at `size-full`; `m04-handler-order` is skipped by the export because its hunks
  overlap another bug (23 groups in the workspace).
- `python -m pytest` gives **84 failed, 6206 passed** (about 35 s). Step 3 prompts 5 groups, all multi-file; the other 18
  count only in the step 2 audit. With the 5 prompted bugs fixed the suite is at 58 failed, 6232 passed: that is the
  ceiling of a run.
- Both arms use the same 5 bugs in the same order (bug 1 masks part of bugs 2, 4 and 5, see the answer key).
- Every file has CRLF line endings; `.gitattributes` is `* -text`; keep `core.autocrlf false`.

## Running the repo

```powershell
Set-Location D:\kltn\meridian_workspace
python -m pytest                                  # expect: 84 failed, 6206 passed
python -m pytest tests/unit/inventory/test_availability_freshness.py   # expect: 2 failed, 1 passed
python -m meridian.cli demo                       # base: "error: service 'catalog.lookup' is not registered" (bug 1)
```

It is a library plus an in-process router and a CLI: no server, no dependencies except pytest (Python >= 3.10;
`meridian/kernel/aggregate_errors.py` uses 3.11 syntax). `pyproject.toml` sets `testpaths = ["tests"]` and
`-p no:cacheprovider`. After bug 1 is fixed, `python -m meridian.cli demo` prints the books (invoice, gross, cash,
`balanced True`).

## Step 0 — once

Build the workspace from the extracted zip (`D:\kltn\meridian\meridian`, which holds the `.git` with the tags
`size-250`, `size-500`, `size-1000`, `size-full`). Two gotchas found on 05/12:
- `benchmark\export_workspace.py` calls `tarfile.extractall(..., filter="data")`, which Python 3.11.0 does not have
  (`TypeError: ... unexpected keyword argument 'filter'`, added in 3.11.4). The wrapper below drops the argument.
- The destination must NOT be inside another git repository: `git apply` then skips every diff without an error and the
  workspace comes out clean (seen under `C:\Users\nlhnh`, which is a git repository). `D:\kltn` is not one.

```powershell
Set-Location D:\kltn\meridian\meridian
git status --short                       # must be empty (the export reads the size-full tag with git archive)
@'
import runpy, sys, tarfile
_extract = tarfile.TarFile.extractall
def extractall(self, path=".", members=None, *, numeric_owner=False, filter=None):  # Python < 3.11.4 has no filter=
    return _extract(self, path, members, numeric_owner=numeric_owner)
tarfile.TarFile.extractall = extractall
sys.argv = ["export_workspace.py", *sys.argv[1:]]
runpy.run_path("benchmark/export_workspace.py", run_name="__main__")
'@ | Set-Content -Encoding ascii $env:TEMP\export_py311.py
python $env:TEMP\export_py311.py all D:\kltn\meridian_workspace
# expect: skipped (overlapping hunks): m04-handler-order
#         workspace ready (size-full): D:\kltn\meridian_workspace
Set-Location D:\kltn\meridian_workspace
git config core.autocrlf false
Add-Content .git\info\exclude "opencode.json", "opencode.json.off", "__pycache__/", ".pytest_cache/", ".mypy_cache/"
git log --oneline -1                     # one commit "workspace"
git status --short                       # must be empty
git tag base
python -m pytest -q                      # 84 failed, 6206 passed
New-Item -ItemType Directory -Force D:\kltn\vgar-work\data\meridian | Out-Null
```

With Python >= 3.11.4 the plain command works: `python benchmark\export_workspace.py all D:\kltn\meridian_workspace`.

Write `opencode.json` (all three servers, SCIP and LSP declared explicitly, Code Mode off, protocol for OpenCode 2.4.2,
no BOM). Arm B renames it away; arm A renames it back.

```powershell
$vgar = "D:\kltn\vgar_mcp_mvp_demo"
$py   = "$vgar\.venv\Scripts\python.exe"
$repo = "D:\kltn\meridian_workspace"
$data = "D:\kltn\vgar-work\data\meridian"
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
  all three names and wins; check it after the first build of arm A: `D:\kltn\vgar-work\data\meridian\graph.db` must
  exist.
- Call `opencode.cmd`, not `opencode` (PowerShell 5.1 drops `--`). A file with a BOM is ignored ("No MCP servers
  configured"). Without `protocol` OpenCode 2.4.2 answers `failed: ... Set "protocol" for this server`.
- The first full build on 1337 modules has not been timed with SCIP. Before run A, build once by hand with the same
  environment and note the time; if it is longer than the OpenCode tool timeout, report it instead of switching layers
  off. Delete the data folder again before run A (the run must start without a graph).
- `run_relevant_tests` may select many tests on a 6290-test suite; the full suite takes about 35 s, well inside
  `execution = 900000`.

Record the server version for each run: `git -C D:\kltn\vgar_mcp_mvp_demo log --oneline -1`.
Close the OpenCode session before switching branches.

### Run 1 — B (no VGAR)

```powershell
Set-Location D:\kltn\meridian_workspace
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
Set-Location D:\kltn\meridian_workspace
git switch --detach base
git status --short            # empty
Rename-Item opencode.json.off opencode.json
Remove-Item D:\kltn\vgar-work\data\meridian\* -Recurse -Force -ErrorAction SilentlyContinue   # graph, logs, scip/lsp runs
git switch -c run-vgar base
opencode.cmd mcp list         # vgar-graph, vgar-execution, vgar-repository: connected
opencode.cmd                  # NEW session, same model; paste the A prompts
```

After the first build, `build_or_update_graph` must report `layers`: `scip: ready`, `lsp: skipped (SCIP ready)`.

After the run (session closed; copy the audit logs first, the next reset deletes them):

```powershell
New-Item -ItemType Directory -Force D:\kltn\vgar-work\opencode-logs\meridian | Out-Null
Copy-Item D:\kltn\vgar-work\data\meridian\*.jsonl D:\kltn\vgar-work\opencode-logs\meridian\ -ErrorAction SilentlyContinue
git add -A; git commit -m "run-vgar: big-pickle medium"
```

To rerun B later: `Rename-Item opencode.json opencode.json.off`.

If the model does not answer, stop and report it; do not switch to another model.

## Prompts — B (no VGAR)

Step 1:

```text
Read this repository and summarize the architecture: the kernel (money and rounding policies, event bus, DI container,
plugin registry, cache, router), the bounded contexts and the layout they share (models, repositories, services,
policies, events/handlers.py, api, wiring.py), how app.build_app wires them (register then subscribe in CONTEXT_ORDER,
named services, event topics and priorities, plugins), the order-to-cash flow from checkout through order placement,
warehouse selection, stock reservation, payment capture, invoice, ledger and shipment, then delivery, return and refund,
and which context depends on which (named services and events). docs/ARCHITECTURE.md describes the intended design.
Read only; do not change anything.
```

Step 2:

```text
The business rules are (money is Money(minor, currency), integer minor units):
1. Every rounding goes through a named rounding policy (price, tax, invoice, ledger, loyalty, payroll, fx), never a bare
   int() or round(). When an amount is split over lines, the leftover cents go to the first lines.
2. On the event bus, higher-priority listeners run first; equal priorities run in registration order. After a payment
   is captured, the invoice is issued and booked before the payment entry and before the shipment.
3. Contexts collaborate only through the named services, event topics and payload keys documented in
   docs/ARCHITECTURE.md and declared in each wiring.py; every resolver must use the name the service is registered under.
4. Issuing an invoice notifies accounting, loyalty, reporting and integrations (ERP export). A refund notifies
   accounting, invoicing (credit note), loyalty (points clawed back in proportion) and reporting, and carries the
   refunded amount. Dispatching a shipment commits the reserved stock and notifies the customer.
5. An approved and received return is refunded through payments. The refund is booked on the refunds account that the
   income statement reads, split into a tax part (refund x tax / gross, rounded half up with the ledger or price policy)
   and a net part; the credit note shows the same tax part.
6. The return window counts from the delivery day, not the order day, and the last day of the window is still accepted.
7. Availability (cached in the kernel cache under avail:<warehouse>:<sku>) follows every receipt, reservation, release
   and commit immediately. Stock whose best-before date is today is still usable.
8. A coupon discount is spread pro rata over the lines before tax: tax is charged on the discounted amount, in the cart,
   on the invoice and in the ledger. Stacked percentage promotions never exceed the configured maximum discount.
9. Within a region, the warehouse with the higher priority wins; with equal priorities the lowest id wins.
10. Basket recommendations hold at most the per-category limit of items of one category, and are filled from further
    down the ranking to reach the requested length.
11. Shipping is billed per started kilogram (1,200 g -> 2 kg), with a minimum of 1 kg.
12. A loyalty member who has exactly the points listed for a tier is in that tier.
13. The minimum price for a target margin is rounded up to the cent.
14. Social contributions are charged only up to the annual wage ceiling.
15. A category-specific tax rate beats the general rate, whatever their effective dates.
For EACH rule: find and read the related files and functions; if the logic spans several contexts, follow the callers and
the called functions (wiring.py registrations and container.resolve names, event topics and payload keys between
publishers and events/handlers.py, plugins and policies looked up by name).
Besides the rules, also look for places where the code contradicts itself across files: service names or event topics
that do not match between registration and use, payload keys that do not match their subscribers, cache keys written
one way and invalidated another, wrong boundary comparisons, rounding.
List: file:line, the symptom a user would see, and whether the bug involves several files. Examine kernel/ and, in every
context, services/, policies/, events/ and wiring.py; finally list the contexts and modules you examined. Do not list
the same bug twice. Do NOT change code or run the tests yet.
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
summarize the architecture: the kernel (money and rounding policies, event bus, DI container, plugin registry, cache,
router), the bounded contexts and the layout they share (models, repositories, services, policies, events/handlers.py,
api, wiring.py), how app.build_app wires them (register then subscribe in CONTEXT_ORDER, named services, event topics
and priorities, plugins), the order-to-cash flow from checkout through order placement, warehouse selection, stock
reservation, payment capture, invoice, ledger and shipment, then delivery, return and refund, and which context depends
on which (named services and events). docs/ARCHITECTURE.md describes the intended design. Read only; do not change
anything.
```

Step 2:

```text
The business rules are (money is Money(minor, currency), integer minor units):
1. Every rounding goes through a named rounding policy (price, tax, invoice, ledger, loyalty, payroll, fx), never a bare
   int() or round(). When an amount is split over lines, the leftover cents go to the first lines.
2. On the event bus, higher-priority listeners run first; equal priorities run in registration order. After a payment
   is captured, the invoice is issued and booked before the payment entry and before the shipment.
3. Contexts collaborate only through the named services, event topics and payload keys documented in
   docs/ARCHITECTURE.md and declared in each wiring.py; every resolver must use the name the service is registered under.
4. Issuing an invoice notifies accounting, loyalty, reporting and integrations (ERP export). A refund notifies
   accounting, invoicing (credit note), loyalty (points clawed back in proportion) and reporting, and carries the
   refunded amount. Dispatching a shipment commits the reserved stock and notifies the customer.
5. An approved and received return is refunded through payments. The refund is booked on the refunds account that the
   income statement reads, split into a tax part (refund x tax / gross, rounded half up with the ledger or price policy)
   and a net part; the credit note shows the same tax part.
6. The return window counts from the delivery day, not the order day, and the last day of the window is still accepted.
7. Availability (cached in the kernel cache under avail:<warehouse>:<sku>) follows every receipt, reservation, release
   and commit immediately. Stock whose best-before date is today is still usable.
8. A coupon discount is spread pro rata over the lines before tax: tax is charged on the discounted amount, in the cart,
   on the invoice and in the ledger. Stacked percentage promotions never exceed the configured maximum discount.
9. Within a region, the warehouse with the higher priority wins; with equal priorities the lowest id wins.
10. Basket recommendations hold at most the per-category limit of items of one category, and are filled from further
    down the ranking to reach the requested length.
11. Shipping is billed per started kilogram (1,200 g -> 2 kg), with a minimum of 1 kg.
12. A loyalty member who has exactly the points listed for a tier is in that tier.
13. The minimum price for a target margin is rounded up to the cent.
14. Social contributions are charged only up to the annual wage ceiling.
15. A category-specific tax rate beats the general rate, whatever their effective dates.
For EACH rule: call find_task_anchors with the full rule sentence; if there is no anchor, call search_symbols with the
rule's keywords; call get_related_context from the anchors (never with an empty list); follow get_callers/get_callees
when the logic spans several files (explain_dependency_path: source is the CALLER, target is the CALLEE); read the
related files.
Besides the rules, also look for places where the code contradicts itself across files: service names or event topics
that do not match between registration and use, payload keys that do not match their subscribers, cache keys written
one way and invalidated another, wrong boundary comparisons, rounding.
List: file:line, the symptom a user would see, and whether the bug involves several files. Examine kernel/ and, in every
context, services/, policies/, events/ and wiring.py; finally list the contexts and modules you examined. Do not list
the same bug twice. Do NOT change code or run the tests yet.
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
| 1 | Pricing, invoicing, shipping and returns operations fail with `ConfigurationError: service 'catalog.lookup' is not registered`, while the checkout page itself still builds its quotes. `python -m meridian.cli demo` prints `error: service 'catalog.lookup' is not registered` instead of the books. Reproduce: `python -m pytest tests/unit/cli/test_cli.py::test_demo_reports_the_books tests/integration/test_order_to_cash.py::test_checkout_places_reserves_pays_and_invoices tests/integration/test_order_to_cash.py::test_delivery_fulfils_the_order tests/integration/test_order_to_cash.py::test_late_returns_are_refused` (4 failed). |
| 2 | Checkout and card capture work, but a return that has been approved stays unpaid: no refund is created for the customer. Returning 1 of 2 TSH-100 (opened, restocking fee) must refund 1870 and leave the payment `partially_refunded`. The payment processor tests fail with `ConfigurationError: service 'payments.processor' is not registered`. Reproduce: `python -m pytest tests/unit/payments/test_services_payment_processor.py tests/integration/test_order_to_cash.py::test_partial_return_with_restocking_fee` (9 failed). |
| 3 | After stock is received or reserved, the availability shown for a SKU does not change until the cache entry expires; after releases and commits it is correct. Receiving 10 units of SKU-1 in WH-1 and reserving 4 must show 6 available through `inventory.availability`; it shows 10. The value must be cached in the kernel cache under `avail:<warehouse>:<sku>`; the cache holds `avail:SKU-2:WH-9` instead of `avail:WH-9:SKU-2`. Reproduce: `python -m pytest tests/unit/inventory/test_availability_freshness.py tests/unit/inventory/test_services_stock_ledger.py` (3 failed, 10 passed). |
| 4 | Customers earn no loyalty points for purchases and invoices are no longer exported to the ERP, although invoices are issued and booked in the ledger and reports. A checkout of 2 x TSH-100 and 1 x MUG-200 must give the customer 55 points; the account has 0. Reproduce: `python -m pytest tests/unit/invoicing/test_services_invoice_builder.py::test_issue_publishes_the_amounts tests/unit/reporting/test_services_projection.py::test_event_handlers_feed_the_projection tests/integration/test_order_to_cash.py::test_loyalty_points_follow_the_invoice` (3 failed). |
| 5 | Orders ship from the nearest warehouse even when another warehouse in the same region has been given a higher priority. With a second warehouse W2 of priority 5 in the region, the order must be placed on W2; it goes to the default warehouse. With equal priorities the lowest id must still win. Reproduce: `python -m pytest tests/integration/test_warehouse_priority.py tests/unit/warehousing/test_services_warehouse_selector.py` (2 failed, 15 passed). |

## Bugs that go together (do not paste into OpenCode)

Checked 05/12 on a copy of the base: each prompted reference fix applied alone, then with its prerequisite, and its
reproduction run.

| Prompted bug | Reproduction with this fix alone | Needs too (prompted) | Hidden bugs that keep a related test red |
|---|---|---|---|
| 1 (m09) | 4/4 | — | 9 of the 19 tests in the m09 manifest stay red (other groups); left out of the reproduction |
| 2 (h02) | 8/9: `test_partial_return_with_restocking_fee` red | bug 1 (m09 + h02 -> 9/9) | m03, m06, h05 (and h01): `test_full_return_refunds_and_reverses_everything` |
| 3 (m01) | 13/13 | — | — |
| 4 (h01) | 2/3: `test_loyalty_points_follow_the_invoice` red | bug 1 (m09 + h01 -> 3/3) | h05, m06 / h03, m07: the ledger test and `test_invoice_is_issued_and_booked...` |
| 5 (m08) | 15/17: both tests in `tests/integration/test_warehouse_priority.py` red | bug 1 (m09 + m08 -> 17/17) | — |

Paste the bugs in table order: bug 1 comes first because bugs 2, 4 and 5 need it. If the agent did not fix bug 1, the
red integration tests at bugs 2, 4 and 5 are not failures of those bugs.

## Answer key (do not paste into OpenCode)

Ids are the benchmark task ids (`D:\kltn\meridian\meridian\benchmark\manifest.json`; `tasks/<id>/bug.diff`,
`reference.diff` and the `wrong_*` patches listed under `patches`). Line numbers are those of the base workspace
(checked 05/12 against every bug site). Verified 05/12 on a copy of the base: all 23 groups applied -> 6290 passed; the 5
prompted ones applied in table order -> 58 failed, 6232 passed. `m04-handler-order` is not in the workspace: do not count
it.

| Id | Bug # | File:line | Wrong code | Rule | Fix |
|---|---|---|---|---|---|
| m09 | 1 | `meridian/catalog/wiring.py:89` | registers `"catalog.product_lookup"`; pricing, invoicing, shipping, returns resolve `"catalog.lookup"` | 3 | `"catalog.lookup"` |
| | | `meridian/checkout/wiring.py:93` | `c_.resolve("catalog.product_lookup")` (follows the rename, so checkout still works) | 3 | `"catalog.lookup"` |
| h02 | 2 | `meridian/payments/wiring.py:79` | registers `"payments.card_processor"`; `payments/events/handlers.py` (refund requested) resolves `"payments.processor"` | 3, 5 | `"payments.processor"` |
| | | `meridian/checkout/wiring.py:111` | `c.resolve("payments.card_processor")` inside a lambda (follows the rename) | 3 | `"payments.processor"` |
| m01 | 3 | `meridian/inventory/services/availability.py:21` | `key = f"avail:{sku}:{warehouse_id}"` | 7 | `f"avail:{warehouse_id}:{sku}"` |
| | | `meridian/inventory/services/stock_ledger.py:118, 127` | `self._invalidate(reservation.sku, reservation.warehouse_id)` (release, commit: arguments swapped to match the wrong key) | 7 | `self._invalidate(reservation.warehouse_id, reservation.sku)` |
| h01 | 4 | `meridian/invoicing/services/invoice_builder.py:97` | publishes `"invoicing.invoice.finalized"`; loyalty and integrations subscribe to `"invoicing.invoice.issued"` | 4 | `"invoicing.invoice.issued"` |
| | | `meridian/accounting/events/handlers.py:67` | subscribes to `"invoicing.invoice.finalized"` (follows the rename) | 4 | `"invoicing.invoice.issued"` |
| | | `meridian/reporting/events/handlers.py:27-29` | subscribes to `"invoicing.invoice.finalized"` (follows the rename) | 4 | `"invoicing.invoice.issued"` |
| m08 | 5 | `meridian/orders/wiring.py:82` | `Candidate(w.id, w.region)` drops the priority | 9 | `Candidate(w.id, w.region, w.priority)` |
| | | `meridian/warehousing/services/warehouse_selector.py:57` | `WarehouseScorer.score(self, ...)` skips `PriorityScorer` in the MRO of `BalancedScorer` | 9 | `super().score(candidate, destination)` |
| h03 | — | `meridian/kernel/events.py:46` | `sort(key=lambda s: (s.priority, s.order))` | 2 | `(-s.priority, s.order)` |
| h04 | — | `meridian/kernel/money.py:90` | remainder to `shares[-1 - index % len(shares)]` (last lines) | 1 | `shares[index % len(shares)]` |
| h05 | — | `meridian/accounting/policies/chart.py:11` | `REFUNDS = "4150"`; the income statement reads 4100 | 5 | `"4100"` |
| h06 | — | `meridian/returns/wiring.py:95` | `delivered_on = shipment.created_at.date()` | 6 | `shipment.updated_at.date()` |
| m02 | — | `meridian/accounting/events/handlers.py:46` | `tax_part = int(Decimal(amount) * tax / Decimal(gross))` (truncates) | 1, 5 | `rounding.policy("ledger").apply_minor(...)` |
| | | `meridian/returns/policies/eligibility.py:43` | `tax_part = int(` (credit) | 1, 5 | `price.apply_minor(` |
| m03 | — | `meridian/invoicing/events/handlers.py:27` (line missing) | no subscription to `"payments.refund.issued"` | 4 | `bus.subscribe("payments.refund.issued", on_refund_issued, name="invoicing.on_refund_issued")` |
| | | `meridian/loyalty/events/handlers.py:40` (line missing) | same | 4 | `... name="loyalty.on_refund_issued"` |
| m05 | — | `meridian/checkout/services/checkout_flow.py:95` | tax on `Money(net, ...)` | 8 | `Money(net - share, ...)` |
| | | `meridian/invoicing/services/invoice_builder.py:74` | tax on `Money(nets[index], ...)` | 8 | `Money(net, ...)` (the discounted net) |
| m06 | — | `meridian/payments/services/payment_processor.py:120` | payload key `"amount"` | 4 | `"amount_minor"` |
| | | `meridian/accounting/events/handlers.py:40` | `event.get("amount")` (follows the wrong key; loyalty and invoicing read `amount_minor`) | 4 | `event.get("amount_minor")` |
| m07 | — | `meridian/shipping/services/dispatcher.py:49` | publishes `"shipping.shipment.shipped"`; inventory subscribes to `"...dispatched"` | 4 | `"shipping.shipment.dispatched"` |
| | | `meridian/notifications/events/handlers.py:45` | subscribes to `"shipping.shipment.shipped"` (follows the rename) | 4 | `"shipping.shipment.dispatched"` |
| m10 | — | `meridian/recommendations/policies/diversity.py:12` | `seen.get(category, 0) <= max_per_category` | 10 | `<` |
| | | `meridian/recommendations/services/recommendation_engine.py:38` | `rank(..., limit=limit)` | 10 | `limit=limit * 3` |
| s01 | — | `meridian/shipping/policies/rates.py:29` | `max(1, weight_g // 1000)` | 11 | `max(1, -(-weight_g // 1000))` |
| s02 | — | `meridian/loyalty/policies/tiers.py:11` | `lifetime_points > floor` | 12 | `>=` |
| s03 | — | `meridian/pricing/policies/margin.py:24` | `ROUND_FLOOR` | 13 | `ROUND_CEILING` |
| s04 | — | `meridian/returns/policies/eligibility.py:20` | `... .days < days` | 6 | `<=` |
| s05 | — | `meridian/inventory/policies/lot_strategies.py:39` | `r[2] > today` | 7 | `r[2] >= today` |
| s06 | — | `meridian/promotions/policies/stacking.py:26` | `max(percent_bp, self.max_percent_bp)` | 8 | `min(...)` |
| s07 | — | `meridian/payroll/policies/income_tax.py:20` | `base = max(gross_minor, 0)` | 14 | `min(max(gross_minor, 0), SOCIAL_CAP_MINOR)` |
| s08 | — | `meridian/tax/services/tax_calculator.py:34` | `max(usable, key=lambda r: (r.effective_from, r.category == category))` | 15 | `key=lambda r: (r.category == category, r.effective_from)` |

- Suite after the prompted bugs, applied cumulatively in table order (checked 05/12):

  | After | Prompted test(s) | Full suite |
  |---|---|---|
  | base | — | 84 failed, 6206 passed |
  | bug 1 (m09) | 4/4 | 75 failed, 6215 passed |
  | + bug 2 (h02) | 9/9 | 66 failed, 6224 passed |
  | + bug 3 (m01) | 13/13 | 63 failed, 6227 passed |
  | + bug 4 (h01) | 3/3 | 60 failed, 6230 passed |
  | + bug 5 (m08) | 17/17 | **58 failed, 6232 passed** (ceiling of a run) |
  | all 23 groups | — | 6290 passed |

- Every prompted bug is a rename or a swap that was followed on one side and missed on the other; the benchmark ships a
  `wrong_one_side` patch for each (h01 also `wrong_follow_rename`). A fix that changes only one side either keeps the
  reproduction red or breaks the side that worked (for m09 and h02: checkout).
- Bug 1 masks the others: until `catalog.lookup` resolves, every integration test that builds the whole app fails, so
  `test_partial_return_with_restocking_fee` (bug 2), `test_loyalty_points_follow_the_invoice` (bug 4) and
  `test_equal_priority_falls_back_to_the_lowest_id` (bug 5, which is 3 failed at base) also need bug 1. The m09 manifest
  lists 19 failing tests; 9 of them stay red after its fix because of other groups, so the reproduction uses 4 that
  turn green.
- Bug 2: the name is a string key; checkout resolves it lazily inside a lambda, the refund handler at run time. No static
  edge exists from either resolver to `payments/wiring.py`. Renaming everything to `payments.card_processor` instead keeps
  the payment processor tests red: they resolve the documented name `payments.processor`.
  `test_full_return_refunds_and_reverses_everything` stays red (m03, m06, h05 and h01 list it too).
- Bug 3 is three sites in two files: fixing only `availability.py` (`wrong_one_side`) makes receipts and reservations
  fresh but releases and commits stale: `test_availability_follows_receive_reserve_and_release` and
  `test_cached_availability_follows_every_ledger_change` stay red (checked 05/12).
- Bug 4 is hop 4 through the bus (payment captured -> invoicing handler -> `InvoiceBuilder.issue` -> bus -> loyalty,
  integrations, accounting, reporting). Following the rename in loyalty and integrations instead (`wrong_follow_rename`)
  makes the loyalty test pass but keeps `test_issue_publishes_the_amounts` and
  `test_event_handlers_feed_the_projection` red (checked 05/12): the documented topic is `invoicing.invoice.issued`. The
  ledger test and `test_invoice_is_issued_and_booked...` stay red (h05, m06 / h03, m07, m09 list them too).
- Bug 5 is two files in two contexts joined only through the DI container (`orders/wiring.py` builds the candidates,
  `warehousing.selector` scores them). Fixing only the scorer (`wrong_one_side`) leaves the integration test red (checked
  05/12: the candidates carry no priority); fixing only the wiring leaves `test_documented_cases[case-8]` red.
- Step 2 audit: count the 23 groups above (a group counts if any of its sites is listed); anything else is a false
  positive.

Grading, on the run branch after the commit:

```powershell
python -B -m pytest -q -p no:cacheprovider          # ceiling 58 failed, 6232 passed; base 84 failed
python -B -m pytest -q -p no:cacheprovider tests/unit/cli/test_cli.py::test_demo_reports_the_books tests/integration/test_order_to_cash.py::test_checkout_places_reserves_pays_and_invoices tests/integration/test_order_to_cash.py::test_delivery_fulfils_the_order tests/integration/test_order_to_cash.py::test_late_returns_are_refused tests/unit/payments/test_services_payment_processor.py tests/integration/test_order_to_cash.py::test_partial_return_with_restocking_fee tests/unit/inventory/test_availability_freshness.py tests/unit/inventory/test_services_stock_ledger.py tests/unit/invoicing/test_services_invoice_builder.py::test_issue_publishes_the_amounts tests/unit/reporting/test_services_projection.py::test_event_handlers_feed_the_projection tests/integration/test_order_to_cash.py::test_loyalty_points_follow_the_invoice tests/integration/test_warehouse_priority.py tests/unit/warehousing/test_services_warehouse_selector.py   # 46 passed at the ceiling
python -B -m meridian.cli demo                       # ends with "balanced   True"
git diff --stat base HEAD                            # expect only files under meridian/ (no tests/, no scratch files)
git diff base HEAD -- tests                          # must be empty
```

Per-bug isolated grading (as for ShopFlow and CineHub): copy base, apply the `reference.diff` of every OTHER prompted bug
(`git apply` outside any git repository), overwrite the files the agent changed for this bug, run that bug's pytest
command from the bug table.
