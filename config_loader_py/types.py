# =============================================================================
# Author: Vladyslav Zaiets | https://sarmkadan.com
# CTO & Software Architect
# =============================================================================

"""Typed access helpers and the ConfigView dot-notation proxy."""

from __future__ import annotations

from typing import Any, Iterator, List, Optional, TypeVar, Union

from .exceptions import ConfigNotFoundError, ConfigTypeError

__all__ = ["ConfigView", "cast_value"]

T = TypeVar("T")

_SENTINEL = object()


class ConfigView:
    """A read-only proxy over a plain dict that supports:

    * Dot-notation attribute access: ``view.database.host``
    * Subscript access: ``view["database"]["host"]``
    * Typed getters: ``view.get_int("port")``, ``view.get_bool("ssl")``, etc.
    * Nested path shortcut: ``view.get("database.host")``
    * Iteration over top-level keys
    * ``in`` operator

    Instances are created by :class:`~config_loader_py.loader.ConfigLoader`
    but can also be constructed directly::

        view = ConfigView({"app": {"name": "MyApp", "port": 8080}})
        view.app.name        # → "MyApp"
        view.get_int("app.port")  # → 8080
    """

    __slots__ = ("_data",)

    def __init__(self, data: dict[str, Any]) -> None:
        object.__setattr__(self, "_data", data)

    # ------------------------------------------------------------------
    # Attribute and item access
    # ------------------------------------------------------------------

    def __getattr__(self, name: str) -> Any:
        try:
            return self._wrap(self._data[name])
        except KeyError:
            raise AttributeError(f"Config has no key '{name}'") from None

    def __getitem__(self, key: str) -> Any:
        try:
            return self._wrap(self._data[key])
        except KeyError:
            raise KeyError(key) from None

    def __contains__(self, key: object) -> bool:
        return key in self._data

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __repr__(self) -> str:
        return f"ConfigView({self._data!r})"

    # ------------------------------------------------------------------
    # Generic get with optional default
    # ------------------------------------------------------------------

    def get(self, key: str, default: Any = _SENTINEL) -> Any:
        """Retrieve a value by dot-separated *key*.

        Args:
            key: Dot-separated path (e.g. ``"database.host"``).
            default: Value to return if the key is not found.

        Raises:
            ConfigNotFoundError: If key is absent and no default is given.
        """
        try:
            value = self._dig(key)
            return self._wrap(value)
        except KeyError:
            if default is not _SENTINEL:
                return default
            raise ConfigNotFoundError(key) from None

    def get_or_none(self, key: str) -> Any:
        """Like :meth:`get` but returns ``None`` instead of raising."""
        return self.get(key, None)

    # ------------------------------------------------------------------
    # Typed getters
    # ------------------------------------------------------------------

    def get_str(self, key: str, default: str | None = None) -> str:
        """Return value as :class:`str`, optionally falling back to *default*."""
        val = self.get(key, default)
        if val is None:
            return ""
        return cast_value(key, val, str)

    def get_int(self, key: str, default: int | None = None) -> int:
        val = self.get(key, default)
        return cast_value(key, val, int)

    def get_float(self, key: str, default: float | None = None) -> float:
        val = self.get(key, default)
        return cast_value(key, val, float)

    def get_bool(self, key: str, default: bool | None = None) -> bool:
        val = self.get(key, default)
        return _to_bool(key, val)

    def get_list(self, key: str, default: list[Any] | None = None) -> list[Any]:
        val = self.get(key, default if default is not None else [])
        if not isinstance(val, list):
            raise ConfigTypeError(key, val, list)
        return val

    def get_dict(self, key: str, default: dict[str, Any] | None = None) -> dict[str, Any]:
        val = self.get(key, default if default is not None else {})
        if isinstance(val, ConfigView):
            return dict(val._data)
        if not isinstance(val, dict):
            raise ConfigTypeError(key, val, dict)
        return val

    def section(self, key: str) -> "ConfigView":
        """Return a sub-section as a :class:`ConfigView`.

        Raises:
            ConfigNotFoundError: If key is absent.
            ConfigTypeError: If the value is not a dict.
        """
        val = self.get(key)
        if isinstance(val, ConfigView):
            return val
        raise ConfigTypeError(key, val, dict)

    # ------------------------------------------------------------------
    # Dict-like helpers
    # ------------------------------------------------------------------

    def keys(self) -> list[str]:
        return list(self._data.keys())

    def values(self) -> list[Any]:
        return [self._wrap(v) for v in self._data.values()]

    def items(self) -> list[tuple[str, Any]]:
        return [(k, self._wrap(v)) for k, v in self._data.items()]

    def to_dict(self) -> dict[str, Any]:
        """Return a plain Python dict (deep copy)."""
        return _unwrap(self._data)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _dig(self, key: str) -> Any:
        """Navigate dot-separated *key* through nested dicts."""
        parts = key.split(".")
        node: Any = self._data
        for part in parts:
            if not isinstance(node, dict):
                raise KeyError(key)
            node = node[part]
        return node

    @staticmethod
    def _wrap(value: Any) -> Any:
        if isinstance(value, dict):
            return ConfigView(value)
        return value


# ---------------------------------------------------------------------------
# Type coercion utilities
# ---------------------------------------------------------------------------

def cast_value(key: str, value: Any, target: type) -> Any:
    """Coerce *value* to *target* type, raising :class:`ConfigTypeError` on failure."""
    if isinstance(value, target):
        return value
    # int/float → float widening
    if target is float and isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    # String → numeric coercion
    if target in (int, float) and isinstance(value, str):
        try:
            return target(value)
        except (ValueError, TypeError):
            raise ConfigTypeError(key, value, target) from None
    # Anything → str
    if target is str:
        return str(value)
    # bool: handled by _to_bool
    raise ConfigTypeError(key, value, target)


def _to_bool(key: str, value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("true", "yes", "1", "on"):
            return True
        if normalized in ("false", "no", "0", "off"):
            return False
    raise ConfigTypeError(key, value, bool)


def _unwrap(value: Any) -> Any:
    """Recursively convert ConfigView instances to plain dicts."""
    if isinstance(value, ConfigView):
        return {k: _unwrap(v) for k, v in value._data.items()}
    if isinstance(value, dict):
        return {k: _unwrap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unwrap(i) for i in value]
    return value
