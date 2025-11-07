# =============================================================================
# Author: Vladyslav Zaiets | https://sarmkadan.com
# CTO & Software Architect
# =============================================================================

"""Schema validation for config data.

Provides a lightweight, dependency-free schema language inspired by JSON Schema.

Example schema::

    {
        "database": {
            "_type": "dict",
            "_required": True,
            "host": {"_type": "str", "_required": True},
            "port": {"_type": "int", "_default": 5432, "_min": 1, "_max": 65535},
            "ssl":  {"_type": "bool", "_default": False},
        },
        "workers": {"_type": "int", "_min": 1, "_max": 64, "_default": 4},
        "log_level": {"_type": "str", "_choices": ["DEBUG", "INFO", "WARNING", "ERROR"]},
        "tags": {"_type": "list", "_items_type": "str"},
    }

Schema directives (all optional):
    _type        : "str" | "int" | "float" | "bool" | "list" | "dict" | "any"
    _required    : bool (default False)
    _default     : fallback value injected when key is absent
    _min / _max  : numeric range (inclusive) or string/list length bounds
    _pattern     : regex pattern string (str values only)
    _choices     : list of allowed values
    _items_type  : expected type for every list element
    _nullable    : bool (default False) — allows None / null
"""

from __future__ import annotations

import re
from typing import Any

from .exceptions import ConfigValidationError

__all__ = ["SchemaValidator", "validate"]

_TYPE_MAP: dict[str, type | tuple[type, ...]] = {
    "str": str,
    "int": int,
    "float": (int, float),
    "bool": bool,
    "list": list,
    "dict": dict,
    "any": object,
}


def validate(
    data: dict[str, Any],
    schema: dict[str, Any],
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Validate *data* against *schema* and return the (possibly augmented) data.

    Args:
        data: Config dict to validate.
        schema: Schema definition dict.
        strict: If True, extra keys not mentioned in the schema raise an error.

    Returns:
        A copy of *data* with defaults applied.

    Raises:
        ConfigValidationError: If validation fails.
    """
    return SchemaValidator(schema, strict=strict).validate(data)


class SchemaValidator:
    """Stateful validator that can be reused across multiple calls."""

    def __init__(self, schema: dict[str, Any], *, strict: bool = False) -> None:
        self._schema = schema
        self._strict = strict

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        errors: list[str] = []
        result = self._validate_dict(data, self._schema, path="", errors=errors, strict=self._strict)
        if errors:
            raise ConfigValidationError("Config validation failed", errors)
        return result

    # ------------------------------------------------------------------
    # Internal recursive helpers
    # ------------------------------------------------------------------

    def _validate_dict(
        self,
        data: dict[str, Any],
        schema: dict[str, Any],
        *,
        path: str,
        errors: list[str],
        strict: bool,
    ) -> dict[str, Any]:
        result = dict(data)

        # Separate schema directives (start with _) from sub-key definitions
        directives = {k: v for k, v in schema.items() if k.startswith("_")}
        sub_keys = {k: v for k, v in schema.items() if not k.startswith("_")}

        if strict:
            for key in result:
                if key not in sub_keys:
                    errors.append(f"{_path(path, key)}: unexpected key (strict mode)")

        for key, sub_schema in sub_keys.items():
            full_path = _path(path, key)
            required = sub_schema.get("_required", False)
            default = sub_schema.get("_default", _MISSING)
            nullable = sub_schema.get("_nullable", False)

            if key not in result:
                if default is not _MISSING:
                    result[key] = default
                elif required:
                    errors.append(f"{full_path}: required key is missing")
                continue

            value = result[key]

            if value is None:
                if not nullable and required:
                    errors.append(f"{full_path}: value is null but nullable=False")
                continue

            self._validate_value(value, sub_schema, path=full_path, errors=errors, strict=strict)

            # Recurse into nested dict
            if isinstance(value, dict) and sub_schema.get("_type") in (None, "dict", "any"):
                result[key] = self._validate_dict(
                    value, sub_schema, path=full_path, errors=errors, strict=strict
                )

        return result

    def _validate_value(
        self,
        value: Any,
        schema: dict[str, Any],
        *,
        path: str,
        errors: list[str],
        strict: bool,
    ) -> None:
        type_name: str | None = schema.get("_type")
        if type_name and type_name != "any":
            expected = _TYPE_MAP.get(type_name)
            if expected is None:
                errors.append(f"{path}: unknown schema type '{type_name}'")
            elif not isinstance(value, expected):
                # Special case: bool is subclass of int — reject int for bool field
                if type_name == "int" and isinstance(value, bool):
                    errors.append(f"{path}: expected int, got bool")
                elif not isinstance(value, expected):
                    errors.append(
                        f"{path}: expected {type_name}, got {type(value).__name__}"
                    )

        # _min / _max
        minimum = schema.get("_min")
        maximum = schema.get("_max")
        if minimum is not None or maximum is not None:
            _check_bounds(value, minimum, maximum, path, errors)

        # _pattern (strings only)
        pattern = schema.get("_pattern")
        if pattern is not None and isinstance(value, str):
            if not re.fullmatch(pattern, value):
                errors.append(f"{path}: value {value!r} does not match pattern /{pattern}/")

        # _choices
        choices = schema.get("_choices")
        if choices is not None and value not in choices:
            errors.append(
                f"{path}: value {value!r} is not one of {choices}"
            )

        # _items_type (lists)
        items_type_name = schema.get("_items_type")
        if items_type_name and isinstance(value, list):
            expected_item = _TYPE_MAP.get(items_type_name)
            if expected_item:
                for idx, item in enumerate(value):
                    if not isinstance(item, expected_item):
                        errors.append(
                            f"{path}[{idx}]: expected {items_type_name}, "
                            f"got {type(item).__name__}"
                        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _MissingType:
    """Sentinel for absent default values."""
    def __repr__(self) -> str:
        return "<MISSING>"


_MISSING = _MissingType()


def _path(parent: str, key: str) -> str:
    return f"{parent}.{key}" if parent else key


def _check_bounds(
    value: Any,
    minimum: Any,
    maximum: Any,
    path: str,
    errors: list[str],
) -> None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if minimum is not None and value < minimum:
            errors.append(f"{path}: {value} is less than minimum {minimum}")
        if maximum is not None and value > maximum:
            errors.append(f"{path}: {value} exceeds maximum {maximum}")
    elif isinstance(value, (str, list)):
        length = len(value)
        kind = "length"
        if minimum is not None and length < minimum:
            errors.append(f"{path}: {kind} {length} is less than minimum {minimum}")
        if maximum is not None and length > maximum:
            errors.append(f"{path}: {kind} {length} exceeds maximum {maximum}")
