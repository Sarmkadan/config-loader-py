# =============================================================================
# Author: Vladyslav Zaiets | https://sarmkadan.com
# CTO & Software Architect
# =============================================================================

"""config-loader-py: Hierarchical config loader with YAML/JSON/TOML/.env merge,
hot reload, typed access, and schema validation.

Quickstart::

    from config_loader_py import ConfigLoader

    loader = ConfigLoader.from_files(
        "config/defaults.yaml",
        "config/settings.yaml",
        ".env",
        env_prefix="MYAPP",
    )

    host = loader.get_str("database.host")
    port = loader.get_int("database.port", default=5432)
    debug = loader.get_bool("app.debug", default=False)

    loader.enable_hot_reload(interval=2.0)
"""

from __future__ import annotations

from .exceptions import (
    ConfigError,
    ConfigNotFoundError,
    ConfigParseError,
    ConfigSourceError,
    ConfigTypeError,
    ConfigValidationError,
    HotReloadError,
)
from .hot_reload import FileWatcher, HotReloadMixin
from .loader import ConfigLoader
from .merge import MergeStrategy, deep_merge, flatten, merge_many, unflatten
from .sources import (
    ConfigSource,
    DictSource,
    EnvFileSource,
    EnvVarSource,
    JSONSource,
    TOMLSource,
    YAMLSource,
)
from .types import ConfigView, cast_value
from .validators import SchemaValidator, validate

__version__ = "1.0.0"
__author__ = "Vladyslav Zaiets"
__email__ = "rutova2@gmail.com"

__all__ = [
    # Core
    "ConfigLoader",
    "ConfigView",
    # Sources
    "ConfigSource",
    "DictSource",
    "JSONSource",
    "YAMLSource",
    "TOMLSource",
    "EnvFileSource",
    "EnvVarSource",
    # Merge utilities
    "MergeStrategy",
    "deep_merge",
    "merge_many",
    "flatten",
    "unflatten",
    # Validation
    "SchemaValidator",
    "validate",
    # Types
    "cast_value",
    # Hot reload
    "FileWatcher",
    "HotReloadMixin",
    # Exceptions
    "ConfigError",
    "ConfigNotFoundError",
    "ConfigTypeError",
    "ConfigValidationError",
    "ConfigSourceError",
    "ConfigParseError",
    "HotReloadError",
    # Meta
    "__version__",
]
