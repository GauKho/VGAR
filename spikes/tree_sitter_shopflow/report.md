# tree-sitter on ShopFlow

Repo: `D:\kltn\shopflow-clean\shopflow`, 27 .py files

## Step 1: tree-sitter CST (syntax tree, before any graph)

| File | CST nodes | named | def | class | call | import |
|---|---|---|---|---|---|---|
| shopflow/__init__.py | 9 | 8 | 0 | 0 | 0 | 0 |
| shopflow/api/__init__.py | 1 | 1 | 0 | 0 | 0 | 0 |
| shopflow/api/handlers.py | 1278 | 824 | 6 | 1 | 40 | 7 |
| shopflow/app.py | 758 | 520 | 4 | 1 | 25 | 12 |
| shopflow/config.py | 182 | 137 | 0 | 0 | 8 | 1 |
| shopflow/errors.py | 208 | 131 | 2 | 6 | 4 | 0 |
| shopflow/models/__init__.py | 71 | 50 | 0 | 0 | 0 | 3 |
| shopflow/models/customer.py | 128 | 93 | 1 | 1 | 0 | 1 |
| shopflow/models/order.py | 783 | 517 | 8 | 3 | 12 | 7 |
| shopflow/models/product.py | 209 | 148 | 2 | 1 | 2 | 2 |
| shopflow/repositories/__init__.py | 55 | 38 | 0 | 0 | 0 | 3 |
| shopflow/repositories/base.py | 575 | 366 | 9 | 1 | 14 | 2 |
| shopflow/repositories/customer_repo.py | 152 | 97 | 2 | 1 | 4 | 3 |
| shopflow/repositories/order_repo.py | 190 | 119 | 3 | 1 | 4 | 3 |
| shopflow/repositories/product_repo.py | 266 | 165 | 4 | 1 | 8 | 4 |
| shopflow/services/__init__.py | 1 | 1 | 0 | 0 | 0 | 0 |
| shopflow/services/discount.py | 282 | 185 | 3 | 0 | 11 | 4 |
| shopflow/services/inventory.py | 455 | 299 | 5 | 1 | 16 | 4 |
| shopflow/services/notifications.py | 408 | 267 | 5 | 2 | 6 | 6 |
| shopflow/services/order_service.py | 1048 | 680 | 6 | 1 | 38 | 13 |
| shopflow/services/pricing.py | 388 | 257 | 2 | 1 | 13 | 10 |
| shopflow/services/reporting.py | 519 | 327 | 5 | 0 | 17 | 6 |
| shopflow/services/shipping.py | 155 | 100 | 2 | 0 | 5 | 5 |
| shopflow/utils/__init__.py | 1 | 1 | 0 | 0 | 0 | 0 |
| shopflow/utils/dates.py | 130 | 87 | 2 | 0 | 4 | 1 |
| shopflow/utils/money.py | 180 | 114 | 3 | 0 | 16 | 2 |
| shopflow/utils/validators.py | 281 | 180 | 3 | 0 | 17 | 2 |

**Total CST nodes: 8713**

## Step 2: VGAR graph (PythonGraphBuilder, static resolver)

**Nodes: 635  Edges: 850**

| Node type | count |
|---|---|
| CallSite | 247 |
| Import | 139 |
| Port | 59 |
| Module | 56 |
| Method | 52 |
| File | 27 |
| Function | 25 |
| Class | 22 |
| Component | 6 |
| Repository | 1 |
| Connector | 1 |

| Edge type | count |
|---|---|
| CONTAINS | 539 |
| IMPORTS | 139 |
| MAY_CALL | 67 |
| EXPOSES_PORT | 59 |
| CALLS | 33 |
| CONTAINS_COMPONENT | 6 |
| INHERITS | 5 |
| DEPENDS_ON | 1 |
| COMMUNICATES_WITH | 1 |
