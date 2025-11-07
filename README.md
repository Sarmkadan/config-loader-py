# config-loader-py

**Hierarchical config loader** for Python — merge YAML, JSON, TOML, and `.env` files
with environment-variable overrides, hot reload, dot-notation typed access, and
schema validation. Zero required dependencies.

```
pip install config-loader-py
```

Optional format support:

```
pip install "config-loader-py[yaml]"   # YAML via PyYAML
pip install "config-loader-py[toml]"   # TOML on Python < 3.11 via tomli
pip install "config-loader-py[all]"    # everything
```

---

## Features

- **Multi-source merge** — layer defaults → environment-specific → secrets → env vars
- **Format agnostic** — YAML, JSON, TOML, `.env` files, plain dicts, OS environment
- **Typed access** — `get_str`, `get_int`, `get_bool`, `get_float`, `get_list`, dot-notation
- **Hot reload** — poll files in a background thread, fire callbacks on change
- **Schema validation** — required fields, types, ranges, patterns, choices, defaults
- **Pure Python** — no required dependencies, works on Python 3.9+
- **Thread-safe** — all reads and reloads protected by a reentrant lock

---

## Quick Start

```python
from config_loader_py import ConfigLoader

loader = ConfigLoader.from_files(
    "config/defaults.yaml",   # lowest priority
    "config/production.yaml",
    ".env",
    env_prefix="MYAPP",       # highest priority: MYAPP_* env vars
)

# Typed getters with optional defaults
db_host  = loader.get_str("database.host")
db_port  = loader.get_int("database.port", default=5432)
debug    = loader.get_bool("app.debug", default=False)
workers  = loader.get_int("app.workers", default=4)
tags     = loader.get_list("app.tags", default=[])

# Dot-notation attribute access via .view
view = loader.view
print(view.database.host)
print(view.app.debug)

# Check presence
if "feature_flags.new_ui" in loader:
    ...

# Snapshot as plain dict
cfg_dict = loader.to_dict()
```

---

## Config Sources

### YAML

```python
from config_loader_py import YAMLSource, ConfigLoader

loader = ConfigLoader([YAMLSource("config/settings.yaml")])
```

### JSON

```python
from config_loader_py import JSONSource, ConfigLoader

loader = ConfigLoader([JSONSource("config/settings.json")])
```

### TOML

```python
from config_loader_py import TOMLSource, ConfigLoader

loader = ConfigLoader([TOMLSource("pyproject.toml")])
```

### `.env` file

```python
from config_loader_py import EnvFileSource, ConfigLoader

# Keys with APP_ prefix, lowercased, __ becomes nested dict
source = EnvFileSource(".env", prefix="APP", lowercase_keys=True, nested=True)
loader = ConfigLoader([source])
```

Example `.env`:
```
APP_DATABASE__HOST=localhost
APP_DATABASE__PORT=5432
APP_DEBUG=true
APP_WORKERS=4
```

Parsed as:
```python
{"database": {"host": "localhost", "port": 5432}, "debug": True, "workers": 4}
```

### OS Environment Variables

```python
from config_loader_py import EnvVarSource, ConfigLoader

loader = ConfigLoader([EnvVarSource(prefix="MYAPP")])
```

### Plain dict

```python
from config_loader_py import ConfigLoader

loader = ConfigLoader.from_dict({"database": {"host": "localhost", "port": 5432}})
```

---

## Hierarchical Merge

Sources are merged left-to-right — each source overrides the previous. Deep merging
is applied to nested dicts so only overlapping keys are overridden.

```python
from config_loader_py import ConfigLoader, DictSource, MergeStrategy

defaults = DictSource({"log_level": "INFO", "database": {"host": "localhost", "port": 5432}})
overrides = DictSource({"database": {"host": "db.prod.internal"}})

loader = ConfigLoader([defaults, overrides])
loader.get_str("database.host")  # → "db.prod.internal"
loader.get_int("database.port")  # → 5432  (inherited from defaults)
```

### List merge strategies

```python
from config_loader_py import ConfigLoader, DictSource, MergeStrategy

a = DictSource({"allowed_ips": ["10.0.0.1"]})
b = DictSource({"allowed_ips": ["10.0.0.2"]})

# OVERRIDE (default) — b replaces a
loader = ConfigLoader([a, b], list_strategy=MergeStrategy.OVERRIDE)
loader.get_list("allowed_ips")  # → ["10.0.0.2"]

# APPEND — b appended to a
loader = ConfigLoader([a, b], list_strategy=MergeStrategy.APPEND)
loader.get_list("allowed_ips")  # → ["10.0.0.1", "10.0.0.2"]

# UNIQUE — merged, no duplicates
loader = ConfigLoader([a, b], list_strategy=MergeStrategy.UNIQUE)
```

---

## Hot Reload

```python
loader = ConfigLoader.from_files("config/settings.yaml", "config/secrets.yaml")

def on_config_changed(path: str) -> None:
    print(f"Config reloaded from: {path}")

loader.enable_hot_reload(interval=2.0, on_reload=on_config_changed)

# ... application runs ...

loader.disable_hot_reload()
```

The watcher polls all registered file paths every `interval` seconds using
`(mtime, size)` comparison — no OS-level FS events required.

---

## Schema Validation

```python
from config_loader_py import ConfigLoader, ConfigValidationError

schema = {
    "database": {
        "_type": "dict",
        "_required": True,
        "host": {"_type": "str", "_required": True},
        "port": {"_type": "int", "_default": 5432, "_min": 1, "_max": 65535},
        "ssl":  {"_type": "bool", "_default": False},
        "name": {"_type": "str", "_required": True, "_pattern": r"[a-z][a-z0-9_]*"},
    },
    "log_level": {
        "_type": "str",
        "_default": "INFO",
        "_choices": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
    },
    "workers": {"_type": "int", "_min": 1, "_max": 64, "_default": 4},
}

try:
    loader = ConfigLoader.from_files("config/settings.yaml", schema=schema)
except ConfigValidationError as e:
    print("Config invalid:", e)
```

**Schema directives:**

| Directive      | Description                                          |
|----------------|------------------------------------------------------|
| `_type`        | `str`, `int`, `float`, `bool`, `list`, `dict`, `any` |
| `_required`    | `True` — key must be present                         |
| `_default`     | Value injected when key is absent                    |
| `_min`/`_max`  | Numeric range or string/list length bounds           |
| `_pattern`     | Regex pattern (strings only)                         |
| `_choices`     | Allowed values list                                  |
| `_items_type`  | Expected type for list elements                      |
| `_nullable`    | Allow `None` values                                  |

---

## ConfigView — Dot-notation Access

```python
view = loader.view

# Attribute access (raises AttributeError if missing)
host = view.database.host
port = view.database.port

# Subscript access
host = view["database"]["host"]

# get() with dot-path
host = view.get("database.host")
port = view.get("database.port", 5432)  # with default

# Typed getters
port = view.get_int("database.port")
debug = view.get_bool("app.debug", default=False)

# Sub-section (returns ConfigView)
db = view.section("database")
db.get_str("host")

# Convert back to plain dict
cfg = view.to_dict()
```

---

## Merge Utilities

```python
from config_loader_py import deep_merge, merge_many, flatten, unflatten

# Deep merge two dicts
result = deep_merge({"a": {"x": 1}}, {"a": {"y": 2}})
# → {"a": {"x": 1, "y": 2}}

# Merge a list of dicts in priority order
result = merge_many([base, env_specific, secrets])

# Flatten nested dict to dot-separated keys
flat = flatten({"database": {"host": "localhost", "port": 5432}})
# → {"database.host": "localhost", "database.port": 5432}

# Restore from flat
nested = unflatten({"database.host": "localhost", "database.port": 5432})
# → {"database": {"host": "localhost", "port": 5432}}
```

---

## Dynamic Source Management

```python
from config_loader_py import ConfigLoader, DictSource

loader = ConfigLoader.from_files("config/defaults.yaml")

# Add a high-priority override at runtime
secret_source = DictSource({"api_key": "s3cr3t"}, name="<runtime-secrets>")
loader.add_source(secret_source)  # immediately merged

# Remove a source
loader.remove_source(secret_source)
```

---

## Error Handling

```python
from config_loader_py import (
    ConfigLoader,
    ConfigNotFoundError,
    ConfigTypeError,
    ConfigValidationError,
    ConfigSourceError,
)

loader = ConfigLoader.from_files("config/settings.yaml")

try:
    value = loader.get("missing.key")
except ConfigNotFoundError as e:
    print(f"Key not found: {e.key}")

try:
    port = loader.get_int("app.name")  # "MyApp" cannot be int
except ConfigTypeError as e:
    print(f"Type error for {e.key}: {e.value!r} → {e.expected_type}")
```

---

## API Reference

### `ConfigLoader`

| Method / Property            | Description                                              |
|------------------------------|----------------------------------------------------------|
| `from_files(*paths, **kw)`   | Class method — auto-detect format by file extension      |
| `from_dict(data)`            | Class method — single in-memory dict source              |
| `get(key, default?)`         | Get value by dot-path                                    |
| `get_str/int/float/bool/list/dict` | Typed getters with optional default             |
| `section(key)`               | Return sub-section as `ConfigView`                       |
| `view`                       | Property — `ConfigView` proxy                            |
| `to_dict()`                  | Snapshot as plain dict                                   |
| `reload()`                   | Re-load all sources                                      |
| `add_source(src)`            | Add a source at highest priority                         |
| `remove_source(src)`         | Remove a source                                          |
| `set_schema(schema)`         | Set/replace validation schema                            |
| `validate()`                 | Manually run validation                                  |
| `enable_hot_reload(**kw)`    | Start background file watcher                            |
| `disable_hot_reload()`       | Stop file watcher                                        |
| `hot_reload_active`          | Property — True if watcher is running                    |

---

## License

MIT — see [LICENSE](LICENSE).

---

*Vladyslav Zaiets — [sarmkadan.com](https://sarmkadan.com)*
