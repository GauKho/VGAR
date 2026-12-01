# vgar-demo-shop — OpenCode scenario (26/11/2026)

Same protocol as `shopflow_opencode_scenario_en.md`, adapted to the demo repo
`D:\kltn\vgar-demo-shop\vgar-demo-shop` (7 modules in `shop/`, 5 test files, amounts in integer VND). Model for every
run: `oc/big-pickle`, variant medium (same as ShopFlow round 6), one NEW OpenCode session per run.

Differences from ShopFlow:
- This repo HAS tests: `python -m pytest` gives 1 failed (`tests/test_x.py::test_bug`), 10 passed. Reproduction uses
  pytest instead of `python -c` + `build_app`.
- One failing test = one multi-file bug with two root causes in two files (answer key at the end). Fixing only one file
  does not make the test pass.
- Step 3 of arm A also calls `run_relevant_tests` (ShopFlow had no tests to run).
- Arm B runs without `opencode.json` (no VGAR servers); arm A creates it.

## Running the repo

```powershell
Set-Location D:\kltn\vgar-demo-shop\vgar-demo-shop
python -m pytest              # expect: 1 failed (tests/test_x.py::test_bug), 10 passed
python -c "from shop.cart import Cart; from shop.checkout import checkout; c=Cart(); c.add('BOOK',2); c.add('MUG'); print(checkout(c,'SAVE10'))"
# now:      Receipt(subtotal=500000, discount=0, tax=50000, shipping=0, total=550000)
# expected: Receipt(subtotal=500000, discount=50000, tax=45000, shipping=0, total=495000)
```

It is a library: no server, no CLI, no dependencies except pytest (Python >= 3.10). `pytest.ini` sets
`testpaths = tests` and `pythonpath = .`.

## Step 0 — once (the folder is not a git repository yet)

```powershell
Set-Location D:\kltn\vgar-demo-shop\vgar-demo-shop
Remove-Item -Recurse -Force .pytest_cache, shop\__pycache__, tests\__pycache__ -ErrorAction SilentlyContinue
git init
git config core.autocrlf false        # files are LF; CRLF rewrites break the graph snapshot (ShopFlow gotcha)
Add-Content .git\info\exclude "opencode.json", "__pycache__/", ".pytest_cache/"
git add -A; git commit -m "vgar-demo-shop base (1 failing test, 2 bugs)"
git tag base
New-Item -ItemType Directory -Force D:\kltn\vgar-work\data\vgar-demo-shop | Out-Null
```

Record the server version for each run: `git -C D:\kltn\vgar_mcp_mvp_demo log --oneline -1`.
Close the OpenCode session before switching branches.

### Run 1 — B (no VGAR)

```powershell
git switch -c run-nomcp base
Test-Path opencode.json       # False
opencode.cmd mcp list         # no vgar servers
opencode.cmd                  # NEW session, oc/big-pickle medium; paste the B prompts
```

After the run (session closed):

```powershell
git add -A; git commit -m "run-nomcp: big-pickle medium"
```

### Run 2 — A (with VGAR)

```powershell
git switch -c run-vgar base
Remove-Item D:\kltn\vgar-work\data\vgar-demo-shop\graph.db -ErrorAction SilentlyContinue
# opencode.json = the ShopFlow one with the paths changed and any "disabled" removed; written WITHOUT BOM
$src = Get-Content D:\kltn\shopflow-clean\shopflow\opencode.json -Raw
$dst = $src.Replace('D:\\kltn\\shopflow-clean\\shopflow', 'D:\\kltn\\vgar-demo-shop\\vgar-demo-shop').Replace('data\\shopflow-clean', 'data\\vgar-demo-shop') -replace ',\s*"disabled":\s*true', ''
[IO.File]::WriteAllText("D:\kltn\vgar-demo-shop\vgar-demo-shop\opencode.json", $dst, (New-Object Text.UTF8Encoding($false)))
opencode.cmd mcp list         # vgar-graph, vgar-execution, vgar-repository must be connected
opencode.cmd                  # NEW session, same model; paste the A prompts
```

After the run (session closed; copy the audit logs first if you keep them):

```powershell
Copy-Item D:\kltn\vgar-work\data\vgar-demo-shop\*.jsonl D:\kltn\vgar-work\opencode-logs\ -ErrorAction SilentlyContinue
git add -A; git commit -m "run-vgar: big-pickle medium"
```

To rerun B later: `Rename-Item opencode.json opencode.json.off`.

If the model does not answer, stop and report it; do not switch to another model.

## Prompts — B (no VGAR)

Step 1:

```text
Read this repository and summarize the architecture: the components, the checkout flow from Cart -> checkout ->
discounts / tax / shipping, and which module depends on which. Read only; do not change anything.
```

Step 2:

```text
The business rules are (amounts are integer VND):
1. A coupon applies when the cart subtotal reaches the coupon's minimum order value.
2. Percent coupons take a percentage off the subtotal.
3. VAT is charged on the amount the customer pays after the discount.
4. Shipping is free from FREE_SHIPPING_FROM, otherwise SHIPPING_FEE. It is based on the subtotal before discount and is not subject to VAT.
For EACH rule: find and read the related files and functions; if the logic spans several files, follow the callers and
the called functions.
Besides the rules, also look for places where the code contradicts itself across files: wrong argument order,
attributes that do not exist, data stored one way and read another, wrong boundary comparisons, rounding.
List: file:line, the symptom a user would see, and whether the bug involves several files. Examine every module in
shop/ and finally list the modules you examined. Do not list the same bug twice. Do NOT change code or run the tests yet.
```

Step 3 (one message; `<BUG DESCRIPTION>` = the bug table row):

```text
<BUG DESCRIPTION>
Work in this order. Do not create new files in the repository and do not edit files under tests/:
1. Find the files and functions related to the bug.
2. If the bug spans several files, follow the callers and the called functions.
3. Read those files. Reproduce the bug with `python -m pytest tests/test_x.py`.
4. Make a minimal fix that follows the business rules, then rerun `python -m pytest`.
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
Use the vgar-graph tools. Call build_or_update_graph for this repository, then summarize the architecture: the
components, the checkout flow from Cart -> checkout -> discounts / tax / shipping, and which module depends on which.
Read only; do not change anything.
```

Step 2:

```text
The business rules are (amounts are integer VND):
1. A coupon applies when the cart subtotal reaches the coupon's minimum order value.
2. Percent coupons take a percentage off the subtotal.
3. VAT is charged on the amount the customer pays after the discount.
4. Shipping is free from FREE_SHIPPING_FROM, otherwise SHIPPING_FEE. It is based on the subtotal before discount and is not subject to VAT.
For EACH rule: call find_task_anchors with the full rule sentence; if there is no anchor, call search_symbols with the
rule's keywords; call get_related_context from the anchors (never with an empty list); follow get_callers/get_callees
when the logic spans several files (explain_dependency_path: source is the CALLER, target is the CALLEE); read the
related files.
Besides the rules, also look for places where the code contradicts itself across files: wrong argument order,
attributes that do not exist, data stored one way and read another, wrong boundary comparisons, rounding.
List: file:line, the symptom a user would see, and whether the bug involves several files. Examine every module in
shop/ and finally list the modules you examined. Do not list the same bug twice. Do NOT change code or run the tests yet.
```

Step 3 (one message):

```text
<BUG DESCRIPTION>
Work in this order. Do not create new files in the repository and do not edit files under tests/:
1. Call find_task_anchors with the bug description; if there is no anchor, use search_symbols to find the related functions.
2. Call get_related_context from the anchors; follow get_callers / get_callees if the bug spans several files.
   (explain_dependency_path: source is the CALLER, target is the CALLEE.)
3. Read the files the graph points to. Reproduce the bug with `python -m pytest tests/test_x.py`.
4. Make a minimal fix that follows the business rules, then rerun `python -m pytest`.
5. Call analyze_patch_impact, verify_patch_graph_constraints and run_relevant_tests WITHOUT a diff (the server compares
   the working tree with the code of the graph). Report their results verbatim, including checked_diff.not_checked.
   If a tool reports an error, treat the change as NOT checked.
6. Call build_or_update_graph (committing is optional).
7. Report: root cause, file:line changed, result of each check (checked or not checked).
```

Step 4:

```text
Rerun `python -m pytest` and every reproduction you used, and report the result of each. Then write a table:
bug -> root cause -> file:line changed -> evidence (test / reproduction before and after, results of
analyze_patch_impact, verify_patch_graph_constraints and run_relevant_tests, verbatim) -> what could not be checked.
```

## Bug table (same for both runs)

| # | `<BUG DESCRIPTION>` |
|---|---|
| 1 | `python -m pytest` fails: tests/test_x.py::test_bug — `assert 550000 == 495000`, where 550000 = Receipt(subtotal=500000, discount=0, tax=50000, shipping=0, total=550000).total. A cart with 2 BOOK and 1 MUG (subtotal 500,000 VND) with coupon SAVE10 should cost 495,000. |

## Answer key (do not paste into OpenCode)

| Id | File:line | Wrong code | Rule | Fix |
|---|---|---|---|---|
| D1 | `shop/discounts.py:27` | `return subtotal > coupon.min_order` | 1 ("reaches") | `>=` |
| D2 | `shop/checkout.py:21` | `tax = vat(subtotal)` | 3 (VAT after discount) | `tax = vat(subtotal - discount)` |

- After both fixes: discount 50,000, tax 45,000, shipping 0, total 495,000; 11/11 tests pass.
- D1 only: total 500,000 (test still fails). D2 only: total stays 550,000 (discount is still 0, so D2 is hidden until
  D1 is fixed).
- Known shortcut: SAVE10 `min_order` 500_000 -> 499_999 plus D2 passes all 11 tests but breaks rule 1; the discount check
  below catches it (SAVE20 at exactly 2,000,000).
- Step 2 audit: count D1 and D2; anything else is a false positive (rules 2 and 4 are implemented correctly).

Grading, on the run branch after the commit (all four checked on fixed / shortcut / one-file copies, 26/11):

```powershell
python -B -m pytest -q -p no:cacheprovider     # expect: 11 passed
git diff --stat base HEAD                      # expect: only shop/discounts.py and shop/checkout.py
python -B -c "from shop.discounts import discount_amount as d; assert d(2_000_000,'SAVE20')==400_000; assert d(500_000,'SAVE10')==50_000; print('discount OK')"
python -B -c "from shop.cart import Cart; from shop.checkout import checkout; c=Cart(); c.add('BOOK',5); r=checkout(c,'SAVE10'); assert (r.discount,r.tax,r.shipping,r.total)==(100_000,90_000,0,990_000), r; print('checkout OK')"
```
