# cinehub_workspace_main_clean: tree-sitter-python vs + tree-sitter-graph

Repo `D:\kltn\cinehub_workspace_main_clean`. Both builds: static resolver, no SCIP/LSP.

| | tree-sitter-python | + tree-sitter-graph |
|---|---|---|
| Nodes | 2096 | 2799 |
| Edges | 3368 | 5798 |
| Build time (s) | 0.26 | 6.73 |
| Nodes/edges lost by adding TSG | | 0 / 0 |

## Nodes by type

| Type | ts-python | + TSG | diff |
|---|---|---|---|
| CallSite | 1102 | 1102 | +0 |
| Identifier | 0 | 453 | +453 |
| Import | 283 | 283 | +0 |
| Field | 0 | 215 | +215 |
| Method | 164 | 164 | +0 |
| Port | 151 | 151 | +0 |
| Test | 127 | 127 | +0 |
| Class | 90 | 90 | +0 |
| Module | 73 | 73 | +0 |
| File | 59 | 59 | +0 |
| Function | 40 | 40 | +0 |
| GlobalVariable | 0 | 20 | +20 |
| Schema | 0 | 15 | +15 |
| Component | 6 | 6 | +0 |
| Repository | 1 | 1 | +0 |

## Edges by type

| Type | ts-python | + TSG | diff |
|---|---|---|---|
| CONTAINS | 1924 | 2627 | +703 |
| HAS_CALLSITE | 0 | 1102 | +1102 |
| MAY_CALL | 650 | 650 | +0 |
| REFERENCES | 0 | 334 | +334 |
| HAS_METHOD | 0 | 291 | +291 |
| IMPORTS | 283 | 283 | +0 |
| CALLS | 271 | 271 | +0 |
| EXPOSES_PORT | 151 | 151 | +0 |
| TESTS | 56 | 56 | +0 |
| DEPENDS_ON | 13 | 13 | +0 |
| INHERITS | 9 | 9 | +0 |
| CONTAINS_COMPONENT | 6 | 6 | +0 |
| CONSUMES_PORT | 5 | 5 | +0 |

## TSG report

```json
{
 "status": "ready",
 "reason": null,
 "version": "tree-sitter-graph 0.12.0",
 "file_count": 59,
 "failed_files": [],
 "added": {
  "Field": 215,
  "GlobalVariable": 20,
  "HAS_CALLSITE": 1102,
  "HAS_METHOD": 291,
  "Identifier": 453,
  "Schema": 15,
  "VariableReference": 319
 },
 "unmatched": {},
 "rules_sha256": "sha256:4c827ad6e7ce81abdf53446ad97cd87ea5dec9ae4bf9289ed81ad8ea4b3677cd"
}
```

## Examples of added nodes

- Field `cinehub.api.handlers.ApiHandlers.svc` (cinehub/api/handlers.py:23)
- Field `cinehub.api.handlers.RequestContext.body` (cinehub/api/handlers.py:15)
- Field `cinehub.api.handlers.RequestContext.query` (cinehub/api/handlers.py:16)
- Field `cinehub.api.handlers.RequestContext.user` (cinehub/api/handlers.py:14)
- Field `cinehub.api.router.Response.body` (cinehub/api/router.py:39)
- Field `cinehub.api.router.Response.raw` (cinehub/api/router.py:40)
- Field `cinehub.api.router.Response.status` (cinehub/api/router.py:38)
- Field `cinehub.api.router.Router._routes` (cinehub/api/router.py:50)
- Field `cinehub.api.router.Router.handlers` (cinehub/api/router.py:49)
- Field `cinehub.api.router.Router.svc` (cinehub/api/router.py:48)
- Field `cinehub.app.App.auth` (cinehub/app.py:47)
- Field `cinehub.app.App.bookings` (cinehub/app.py:55)
- Field `cinehub.app.App.bookings_repo` (cinehub/app.py:42)
- Field `cinehub.app.App.bus` (cinehub/app.py:35)
- Field `cinehub.app.App.cache` (cinehub/app.py:36)
- Field `cinehub.app.App.catalog` (cinehub/app.py:48)
- Field `cinehub.app.App.clock` (cinehub/app.py:33)
- Field `cinehub.app.App.ids` (cinehub/app.py:34)
- Field `cinehub.app.App.loyalty` (cinehub/app.py:52)
- Field `cinehub.app.App.movies` (cinehub/app.py:39)
- Field `cinehub.app.App.notification_repo` (cinehub/app.py:46)
- Field `cinehub.app.App.notifications` (cinehub/app.py:53)
- Field `cinehub.app.App.payment_repo` (cinehub/app.py:43)
- Field `cinehub.app.App.payments` (cinehub/app.py:51)
- Field `cinehub.app.App.pricing` (cinehub/app.py:50)
- Field `cinehub.app.App.promos` (cinehub/app.py:44)
- Field `cinehub.app.App.refunds` (cinehub/app.py:54)
- Field `cinehub.app.App.reporting` (cinehub/app.py:57)
- Field `cinehub.app.App.reviews` (cinehub/app.py:56)
- Field `cinehub.app.App.reviews_repo` (cinehub/app.py:45)
- Field `cinehub.app.App.router` (cinehub/app.py:58)
- Field `cinehub.app.App.seat_repo` (cinehub/app.py:41)
- Field `cinehub.app.App.seats` (cinehub/app.py:49)
- Field `cinehub.app.App.sessions` (cinehub/app.py:38)
- Field `cinehub.app.App.settings` (cinehub/app.py:32)
- Field `cinehub.app.App.showtimes` (cinehub/app.py:40)
- Field `cinehub.app.App.users` (cinehub/app.py:37)
- Field `cinehub.config.Settings.cancel_window_hours` (cinehub/config.py:14)
- Field `cinehub.config.Settings.catalog_cache_ttl_seconds` (cinehub/config.py:19)
- Field `cinehub.config.Settings.currency` (cinehub/config.py:9)