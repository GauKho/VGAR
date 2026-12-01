# django-11087: tree-sitter-python vs + tree-sitter-graph

Repo `C:\Users\nlhnh\AppData\Local\Temp\django-11087`. Both builds: static resolver, no SCIP/LSP.

| | tree-sitter-python | + tree-sitter-graph |
|---|---|---|
| Nodes | 177290 | 207511 |
| Edges | 282772 | 470989 |
| Build time (s) | 41.63 | 392.34 |
| Nodes/edges lost by adding TSG | | 0 / 0 |

## Nodes by type

| Type | ts-python | + TSG | diff |
|---|---|---|---|
| CallSite | 120351 | 120351 | +0 |
| Identifier | 0 | 14449 | +14449 |
| Import | 14244 | 14244 | +0 |
| Field | 0 | 13305 | +13305 |
| Test | 12024 | 12024 | +0 |
| Method | 9357 | 9357 | +0 |
| Class | 8421 | 8421 | +0 |
| Port | 5305 | 5305 | +0 |
| Module | 2720 | 2720 | +0 |
| File | 2545 | 2545 | +0 |
| GlobalVariable | 0 | 2458 | +2458 |
| Function | 2109 | 2109 | +0 |
| Component | 172 | 172 | +0 |
| Connector | 30 | 30 | +0 |
| ExternalSystem | 11 | 11 | +0 |
| ConfigEntry | 0 | 9 | +9 |
| Repository | 1 | 1 | +0 |

## Edges by type

| Type | ts-python | + TSG | diff |
|---|---|---|---|
| CONTAINS | 171596 | 201808 | +30212 |
| HAS_CALLSITE | 0 | 120351 | +120351 |
| MAY_CALL | 54898 | 54898 | +0 |
| CALLS | 21732 | 21732 | +0 |
| HAS_METHOD | 0 | 21379 | +21379 |
| REFERENCES | 0 | 16267 | +16267 |
| IMPORTS | 14244 | 14244 | +0 |
| TESTS | 9298 | 9298 | +0 |
| EXPOSES_PORT | 5305 | 5305 | +0 |
| INHERITS | 4408 | 4408 | +0 |
| DEPENDS_ON | 665 | 665 | +0 |
| CONSUMES_PORT | 421 | 421 | +0 |
| CONTAINS_COMPONENT | 172 | 172 | +0 |
| COMMUNICATES_WITH | 33 | 33 | +0 |
| CONFIGURES | 0 | 8 | +8 |

## TSG report

```json
{
 "status": "ready",
 "reason": null,
 "version": "tree-sitter-graph 0.12.0",
 "file_count": 2545,
 "failed_files": [],
 "added": {
  "ConfigEntry": 9,
  "Field": 13305,
  "GlobalVariable": 2458,
  "HAS_CALLSITE": 120351,
  "HAS_METHOD": 21379,
  "Identifier": 14449,
  "VariableReference": 16255
 },
 "unmatched": {},
 "rules_sha256": "sha256:cfab4ab4e8b960cce8d89f876dc6bbd204a2b2400ac20ec7e8c1a1910edd8ed7"
}
```

## Examples of added nodes

- ConfigEntry `env:COMP_CWORD` (None:None)
- ConfigEntry `env:COMP_WORDS` (None:None)
- ConfigEntry `env:DJANGO_AUTO_COMPLETE` (None:None)
- ConfigEntry `env:DJANGO_COLORS` (None:None)
- ConfigEntry `env:DJANGO_SETTINGS_MODULE` (None:None)
- ConfigEntry `env:DJANGO_TEST_PROCESSES` (None:None)
- ConfigEntry `env:PATH` (None:None)
- ConfigEntry `env:PATHEXT` (None:None)
- ConfigEntry `env:PYTHONSTARTUP` (None:None)
- Field `django.apps.config.AppConfig.apps` (django/apps/config.py:23)
- Field `django.apps.config.AppConfig.label` (django/apps/config.py:31)
- Field `django.apps.config.AppConfig.models` (django/apps/config.py:49)
- Field `django.apps.config.AppConfig.models_module` (django/apps/config.py:45)
- Field `django.apps.config.AppConfig.module` (django/apps/config.py:19)
- Field `django.apps.config.AppConfig.name` (django/apps/config.py:15)
- Field `django.apps.config.AppConfig.path` (django/apps/config.py:40)
- Field `django.apps.config.AppConfig.verbose_name` (django/apps/config.py:35)
- Field `django.apps.registry.Apps._lock` (django/apps/registry.py:49)
- Field `django.apps.registry.Apps._pending_operations` (django/apps/registry.py:55)
- Field `django.apps.registry.Apps.all_models` (django/apps/registry.py:34)
- Field `django.apps.registry.Apps.app_configs` (django/apps/registry.py:37)
- Field `django.apps.registry.Apps.apps_ready` (django/apps/registry.py:44)
- Field `django.apps.registry.Apps.loading` (django/apps/registry.py:50)
- Field `django.apps.registry.Apps.models_ready` (django/apps/registry.py:44)
- Field `django.apps.registry.Apps.ready` (django/apps/registry.py:44)
- Field `django.apps.registry.Apps.ready_event` (django/apps/registry.py:46)
- Field `django.apps.registry.Apps.stored_app_configs` (django/apps/registry.py:41)
- Field `django.conf.LazySettings._wrapped` (django/conf/__init__.py:63)
- Field `django.conf.Settings.SETTINGS_MODULE` (django/conf/__init__.py:140)
- Field `django.conf.Settings._explicit_settings` (django/conf/__init__.py:149)
- Field `django.conf.SettingsReference.setting_name` (django/conf/__init__.py:39)
- Field `django.conf.UserSettingsHolder.SETTINGS_MODULE` (django/conf/__init__.py:192)
- Field `django.conf.UserSettingsHolder.default_settings` (django/conf/__init__.py:200)
- Field `django.contrib.admin.apps.SimpleAdminConfig.default_site` (django/contrib/admin/apps.py:10)
- Field `django.contrib.admin.apps.SimpleAdminConfig.name` (django/contrib/admin/apps.py:11)
- Field `django.contrib.admin.apps.SimpleAdminConfig.verbose_name` (django/contrib/admin/apps.py:12)
- Field `django.contrib.admin.filters.AllValuesFieldListFilter.empty_value_display` (django/contrib/admin/filters.py:378)
- Field `django.contrib.admin.filters.AllValuesFieldListFilter.lookup_choices` (django/contrib/admin/filters.py:385)
- Field `django.contrib.admin.filters.AllValuesFieldListFilter.lookup_kwarg` (django/contrib/admin/filters.py:374)
- Field `django.contrib.admin.filters.AllValuesFieldListFilter.lookup_kwarg_isnull` (django/contrib/admin/filters.py:375)