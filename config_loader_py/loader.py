# =============================================================================
# Author: Vladyslav Zaiets | https://sarmkadan.com
# CTO & Software Architect
# =============================================================================

"""Core ConfigLoader — hierarchical merge of multiple sources with hot reload."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable

from .exceptions import ConfigNotFoundError, ConfigValidationError
from .hot_reload import FileWatcher, HotReloadMixin
from .merge import MergeStrategy, deep_merge, merge_many
from .sources import (
    ConfigSource,
    DictSource,
    EnvFileSource,
    EnvVarSource,
    JSONSource,
    TOMLSource,
    YAMLSource,
)
from .types import ConfigView
from .validators import SchemaValidator

__all__ = ["ConfigLoader"]

logger = logging.getLogger(__name__)

_SENTINEL = object()


class ConfigLoader(HotReloadMixin):
    """Hierarchical config loader that merges multiple sources in priority order.

    Sources are loaded left-to-right; each source overrides the previous one.
    The last source in the list has the highest priority.

    Args:
        sources: Ordered list of :class:`~config_loader_py.sources.ConfigSource` instances.
        list_strategy: How list values are merged (default ``MergeStrategy.OVERRIDE``).
        schema: Optional schema dict for validation (see :mod:`~config_loader_py.validators`).
        strict_schema: If True, extra keys not in schema raise errors.
        env_prefix: Shortcut to automatically append an :class:`EnvVarSource` with a prefix.

    Example::

        loader = ConfigLoader.from_files(
            "config/defaults.yaml",
            "config/settings.yaml",
            "config/.env",
            env_prefix="MYAPP",
        )
        host = loader.get_str("database.host")
        port = loader.get_int("database.port", default=5432)
        loader.enable_hot_reload(interval=2.0, on_reload=lambda p: print(f"Reloaded: {p}"))
    """

    def __init__(
        self,
        sources: list[ConfigSource],
        *,
        list_strategy: MergeStrategy = MergeStrategy.OVERRIDE,
        schema: dict[str, Any] | None = None,
        strict_schema: bool = False,
        env_prefix: str | None = None,
    ) -> None:
        self._sources: list[ConfigSource] = list(sources)
        self._list_strategy = list_strategy
        self._schema = schema
        self._strict_schema = strict_schema
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {}
        self._view: ConfigView | None = None

        if env_prefix:
            self._sources.append(EnvVarSource(prefix=env_prefix))

        self._load()

    # ------------------------------------------------------------------
    # Factory helpers
    # ------------------------------------------------------------------

    @classmethod
    def from_files(
        cls,
        *paths: str | Path,
        env_prefix: str | None = None,
        optional: bool = False,
        list_strategy: MergeStrategy = MergeStrategy.OVERRIDE,
        schema: dict[str, Any] | None = None,
        strict_schema: bool = False,
    ) -> "ConfigLoader":
        """Create a loader from file paths, auto-detecting format by extension.

        Supported extensions: ``.yaml``, ``.yml``, ``.json``, ``.toml``, ``.env``.

        Args:
            *paths: File paths in ascending priority order.
            env_prefix: Optional env-var prefix appended as the highest-priority source.
            optional: If True, missing files are silently ignored.
            list_strategy: Merge strategy for list values.
            schema: Optional validation schema.
            strict_schema: Reject keys not defined in schema.
        """
        sources: list[ConfigSource] = []
        for path in paths:
            path = Path(path)
            suffix = path.suffix.lower()
            if suffix in (".yaml", ".yml"):
                sources.append(YAMLSource(path, optional=optional))
            elif suffix == ".json":
                sources.append(JSONSource(path, optional=optional))
            elif suffix == ".toml":
                sources.append(TOMLSource(path, optional=optional))
            elif suffix == ".env" or path.name.startswith(".env"):
                sources.append(EnvFileSource(path, optional=optional))
            else:
                logger.warning(
                    "Unrecognised file extension for %s — skipping. "
                    "Supported: .yaml, .json, .toml, .env",
                    path,
                )
        return cls(
            sources,
            env_prefix=env_prefix,
            list_strategy=list_strategy,
            schema=schema,
            strict_schema=strict_schema,
        )

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        schema: dict[str, Any] | None = None,
    ) -> "ConfigLoader":
        """Create a loader backed by a single in-memory dict."""
        return cls([DictSource(data)], schema=schema)

    # ------------------------------------------------------------------
    # Data access (typed proxy)
    # ------------------------------------------------------------------

    @property
    def view(self) -> ConfigView:
        """Return a :class:`~config_loader_py.types.ConfigView` over current data."""
        with self._lock:
            if self._view is None:
                self._view = ConfigView(self._data)
            return self._view

    def get(self, key: str, default: Any = _SENTINEL) -> Any:
        """Retrieve a value by dot-separated *key*.

        Args:
            key: Dot-separated path, e.g. ``"database.host"``.
            default: Returned when key is not found instead of raising.

        Raises:
            ConfigNotFoundError: If key is absent and no default given.
        """
        if default is _SENTINEL:
            return self.view.get(key)
        return self.view.get(key, default)

    def get_str(self, key: str, default: str | None = None) -> str:
        return self.view.get_str(key, default)

    def get_int(self, key: str, default: int | None = None) -> int:
        return self.view.get_int(key, default)

    def get_float(self, key: str, default: float | None = None) -> float:
        return self.view.get_float(key, default)

    def get_bool(self, key: str, default: bool | None = None) -> bool:
        return self.view.get_bool(key, default)

    def get_list(self, key: str, default: list[Any] | None = None) -> list[Any]:
        return self.view.get_list(key, default)

    def get_dict(self, key: str, default: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.view.get_dict(key, default)

    def section(self, key: str) -> ConfigView:
        """Return a sub-section as a :class:`~config_loader_py.types.ConfigView`."""
        return self.view.section(key)

    def __contains__(self, key: str) -> bool:  # type: ignore[override]
        try:
            self.view.get(key)
            return True
        except ConfigNotFoundError:
            return False

    def to_dict(self) -> dict[str, Any]:
        """Return a plain Python dict snapshot of the current config."""
        with self._lock:
            return dict(self._data)

    # ------------------------------------------------------------------
    # Source management
    # ------------------------------------------------------------------

    def add_source(self, source: ConfigSource, *, reload: bool = True) -> None:
        """Append a new source at the highest priority and optionally re-merge.

        Args:
            source: The source to add.
            reload: If True, immediately re-merge all sources (default True).
        """
        with self._lock:
            self._sources.append(source)
        if reload:
            self._load()

    def remove_source(self, source: ConfigSource, *, reload: bool = True) -> None:
        """Remove *source* and optionally re-merge."""
        with self._lock:
            try:
                self._sources.remove(source)
            except ValueError:
                return
        if reload:
            self._load()

    @property
    def sources(self) -> list[ConfigSource]:
        with self._lock:
            return list(self._sources)

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def set_schema(self, schema: dict[str, Any], *, strict: bool = False) -> None:
        """Set or replace the validation schema and re-validate current data."""
        with self._lock:
            self._schema = schema
            self._strict_schema = strict
            if schema:
                self._apply_schema()

    def validate(self) -> None:
        """Manually trigger schema validation on current data.

        Raises:
            ConfigValidationError: If validation fails.
        """
        with self._lock:
            if not self._schema:
                return
            self._apply_schema()

    # ------------------------------------------------------------------
    # Reload
    # ------------------------------------------------------------------

    def reload(self) -> None:
        """Re-load all sources and re-merge.  Thread-safe."""
        self._load()
        logger.info("Config reloaded from %d source(s)", len(self._sources))

    # ------------------------------------------------------------------
    # Hot-reload file path discovery (for HotReloadMixin)
    # ------------------------------------------------------------------

    @property
    def _file_paths(self) -> list[str]:
        paths: list[str] = []
        for src in self._sources:
            name = src.name
            if name and not name.startswith("<"):
                p = Path(name)
                if p.exists():
                    paths.append(str(p.resolve()))
        return paths

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _load(self) -> None:
        with self._lock:
            raw_dicts: list[dict[str, Any]] = []
            for source in self._sources:
                try:
                    raw_dicts.append(source.load())
                except Exception as exc:
                    logger.warning("Could not load source %s: %s", source, exc)

            merged = merge_many(raw_dicts, list_strategy=self._list_strategy)

            if self._schema:
                validator = SchemaValidator(self._schema, strict=self._strict_schema)
                try:
                    merged = validator.validate(merged)
                except ConfigValidationError:
                    raise

            self._data = merged
            self._view = None  # Invalidate cached view

    def _apply_schema(self) -> None:
        """Re-validate and augment (defaults) current data. Must be called under lock."""
        if not self._schema:
            return
        validator = SchemaValidator(self._schema, strict=self._strict_schema)
        self._data = validator.validate(self._data)
        self._view = None
