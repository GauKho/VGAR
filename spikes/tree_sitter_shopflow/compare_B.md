# ShopFlow: tree-sitter-python vs + tree-sitter-graph

Repo `D:\kltn\shopflow-clean\shopflow`. Both builds: static resolver, no SCIP/LSP.

| | tree-sitter-python | + tree-sitter-graph |
|---|---|---|
| Nodes | 615 | 815 |
| Edges | 930 | 1536 |
| Build time (s) | 0.28 | 3.51 |
| Nodes/edges lost by adding TSG | | 0 / 0 |

## Nodes by type

| Type | ts-python | + TSG | diff |
|---|---|---|---|
| CallSite | 247 | 247 | +0 |
| Import | 139 | 139 | +0 |
| Identifier | 0 | 115 | +115 |
| Port | 59 | 59 | +0 |
| Field | 0 | 55 | +55 |
| Method | 52 | 52 | +0 |
| Module | 36 | 36 | +0 |
| File | 27 | 27 | +0 |
| Function | 25 | 25 | +0 |
| GlobalVariable | 0 | 25 | +25 |
| Class | 22 | 22 | +0 |
| Component | 6 | 6 | +0 |
| Schema | 0 | 5 | +5 |
| Repository | 1 | 1 | +0 |
| Connector | 1 | 1 | +0 |

## Edges by type

| Type | ts-python | + TSG | diff |
|---|---|---|---|
| CONTAINS | 539 | 739 | +200 |
| HAS_CALLSITE | 0 | 247 | +247 |
| IMPORTS | 139 | 139 | +0 |
| REFERENCES | 0 | 107 | +107 |
| CALLS | 87 | 87 | +0 |
| MAY_CALL | 67 | 67 | +0 |
| EXPOSES_PORT | 59 | 59 | +0 |
| HAS_METHOD | 0 | 52 | +52 |
| DEPENDS_ON | 17 | 17 | +0 |
| CONSUMES_PORT | 10 | 10 | +0 |
| CONTAINS_COMPONENT | 6 | 6 | +0 |
| INHERITS | 5 | 5 | +0 |
| COMMUNICATES_WITH | 1 | 1 | +0 |

## TSG report

```json
{
 "status": "ready",
 "reason": null,
 "version": "tree-sitter-graph 0.12.0",
 "file_count": 27,
 "failed_files": [],
 "added": {
  "Field": 55,
  "GlobalVariable": 25,
  "HAS_CALLSITE": 247,
  "HAS_METHOD": 52,
  "Identifier": 115,
  "Schema": 5,
  "VariableReference": 102
 },
 "unmatched": {},
 "rules_sha256": "sha256:4c827ad6e7ce81abdf53446ad97cd87ea5dec9ae4bf9289ed81ad8ea4b3677cd"
}
```

## Examples of added nodes

- Field `shopflow.api.handlers.ApiHandler.orders` (shopflow/api/handlers.py:31)
- Field `shopflow.api.handlers.ApiHandler.products` (shopflow/api/handlers.py:30)
- Field `shopflow.api.handlers.ApiHandler.service` (shopflow/api/handlers.py:29)
- Field `shopflow.app.App.api` (shopflow/app.py:24)
- Field `shopflow.app.App.customers` (shopflow/app.py:19)
- Field `shopflow.app.App.inventory` (shopflow/app.py:21)
- Field `shopflow.app.App.notifier` (shopflow/app.py:22)
- Field `shopflow.app.App.orders` (shopflow/app.py:20)
- Field `shopflow.app.App.products` (shopflow/app.py:18)
- Field `shopflow.app.App.service` (shopflow/app.py:23)
- Field `shopflow.errors.NotFoundError.entity` (shopflow/errors.py:12)
- Field `shopflow.errors.NotFoundError.key` (shopflow/errors.py:13)
- Field `shopflow.errors.OutOfStockError.available` (shopflow/errors.py:25)
- Field `shopflow.errors.OutOfStockError.requested` (shopflow/errors.py:24)
- Field `shopflow.errors.OutOfStockError.sku` (shopflow/errors.py:23)
- Field `shopflow.models.customer.Customer.customer_id` (shopflow/models/customer.py:8)
- Field `shopflow.models.customer.Customer.email` (shopflow/models/customer.py:10)
- Field `shopflow.models.customer.Customer.name` (shopflow/models/customer.py:9)
- Field `shopflow.models.customer.Customer.tier` (shopflow/models/customer.py:11)
- Field `shopflow.models.order.Order.coupon_code` (shopflow/models/order.py:51)
- Field `shopflow.models.order.Order.created_at` (shopflow/models/order.py:50)
- Field `shopflow.models.order.Order.customer_id` (shopflow/models/order.py:47)
- Field `shopflow.models.order.Order.lines` (shopflow/models/order.py:48)
- Field `shopflow.models.order.Order.order_id` (shopflow/models/order.py:46)
- Field `shopflow.models.order.Order.status` (shopflow/models/order.py:49)
- Field `shopflow.models.order.Order.total` (shopflow/models/order.py:52)
- Field `shopflow.models.order.OrderLine.quantity` (shopflow/models/order.py:29)
- Field `shopflow.models.order.OrderLine.sku` (shopflow/models/order.py:28)
- Field `shopflow.models.order.OrderLine.unit_price` (shopflow/models/order.py:30)
- Field `shopflow.models.product.Product.active` (shopflow/models/product.py:13)
- Field `shopflow.models.product.Product.name` (shopflow/models/product.py:8)
- Field `shopflow.models.product.Product.price` (shopflow/models/product.py:9)
- Field `shopflow.models.product.Product.reserved` (shopflow/models/product.py:11)
- Field `shopflow.models.product.Product.sku` (shopflow/models/product.py:7)
- Field `shopflow.models.product.Product.stock` (shopflow/models/product.py:10)
- Field `shopflow.models.product.Product.weight_kg` (shopflow/models/product.py:12)
- Field `shopflow.repositories.base.InMemoryRepository._items` (shopflow/repositories/base.py:12)
- Field `shopflow.repositories.base.InMemoryRepository._key_fn` (shopflow/repositories/base.py:13)
- Field `shopflow.services.inventory.InventoryService.products` (shopflow/services/inventory.py:9)
- Field `shopflow.services.notifications.Message.body` (shopflow/services/notifications.py:14)