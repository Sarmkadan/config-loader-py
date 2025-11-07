# =============================================================================
# Author: Vladyslav Zaiets | https://sarmkadan.com
# CTO & Software Architect
# =============================================================================

"""Deep-merge utilities for hierarchical config dictionaries."""

from __future__ import annotations

from enum import Enum
from typing import Any


class MergeStrategy(str, Enum):
    """Controls how list values are combined during a merge."""

    OVERRIDE = "override"   # later source wins entirely
    APPEND = "append"       # lists from later source appended to earlier
    PREPEND = "prepend"     # lists from later source prepended to earlier
    UNIQUE = "unique"       # merged list with duplicates removed (order preserved)


def deep_merge(
    base: dict[str, Any],
    override: dict[str, Any],
    *,
    list_strategy: MergeStrategy = MergeStrategy.OVERRIDE,
    copy: bool = True,
) -> dict[str, Any]:
    """Recursively merge *override* into *base* and return the result.

    Args:
        base: The lower-priority dictionary.
        override: The higher-priority dictionary whose values win.
        list_strategy: How to combine list values (default: OVERRIDE).
        copy: If True a new dict is returned; otherwise *base* is mutated.

    Returns:
        Merged dictionary.
    """
    result: dict[str, Any] = dict(base) if copy else base

    for key, new_val in override.items():
        old_val = result.get(key)

        if isinstance(old_val, dict) and isinstance(new_val, dict):
            result[key] = deep_merge(
                old_val, new_val, list_strategy=list_strategy, copy=copy
            )
        elif isinstance(old_val, list) and isinstance(new_val, list):
            result[key] = _merge_lists(old_val, new_val, list_strategy)
        else:
            result[key] = new_val

    return result


def _merge_lists(
    base: list[Any], override: list[Any], strategy: MergeStrategy
) -> list[Any]:
    if strategy == MergeStrategy.APPEND:
        return base + override
    if strategy == MergeStrategy.PREPEND:
        return override + base
    if strategy == MergeStrategy.UNIQUE:
        seen: set[Any] = set()
        merged: list[Any] = []
        for item in base + override:
            try:
                hashable = item
                if isinstance(item, dict):
                    hashable = _freeze(item)
                if hashable not in seen:
                    seen.add(hashable)
                    merged.append(item)
            except TypeError:
                # Unhashable types — fall back to identity check
                if item not in merged:
                    merged.append(item)
        return merged
    # OVERRIDE (default)
    return override


def _freeze(d: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
    """Return a hashable representation of a plain dict (for de-dup)."""
    return tuple(sorted((k, _freeze(v) if isinstance(v, dict) else v) for k, v in d.items()))


def merge_many(
    dicts: list[dict[str, Any]],
    *,
    list_strategy: MergeStrategy = MergeStrategy.OVERRIDE,
) -> dict[str, Any]:
    """Merge a sequence of dicts left-to-right (each one overrides the previous).

    Args:
        dicts: List of dicts in ascending priority order.
        list_strategy: How to combine list values.

    Returns:
        A single merged dict.
    """
    result: dict[str, Any] = {}
    for d in dicts:
        result = deep_merge(result, d, list_strategy=list_strategy)
    return result


def flatten(
    d: dict[str, Any],
    *,
    sep: str = ".",
    prefix: str = "",
) -> dict[str, Any]:
    """Flatten a nested dict to dot-separated keys.

    Example::

        flatten({"a": {"b": 1, "c": 2}})
        # → {"a.b": 1, "a.c": 2}
    """
    items: dict[str, Any] = {}
    for key, val in d.items():
        full_key = f"{prefix}{sep}{key}" if prefix else key
        if isinstance(val, dict):
            items.update(flatten(val, sep=sep, prefix=full_key))
        else:
            items[full_key] = val
    return items


def unflatten(
    flat: dict[str, Any],
    *,
    sep: str = ".",
) -> dict[str, Any]:
    """Restore a flat dot-keyed dict to a nested dict.

    Example::

        unflatten({"a.b": 1, "a.c": 2})
        # → {"a": {"b": 1, "c": 2}}
    """
    result: dict[str, Any] = {}
    for compound_key, value in flat.items():
        parts = compound_key.split(sep)
        node = result
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return result
