# =============================================================================
# Author: Vladyslav Zaiets | https://sarmkadan.com
# CTO & Software Architect
# =============================================================================

"""Custom exceptions for config-loader-py."""

from __future__ import annotations


class ConfigError(Exception):
    """Base exception for all config-loader errors."""


class ConfigNotFoundError(ConfigError):
    """Raised when a required config key is not found."""

    def __init__(self, key: str) -> None:
        self.key = key
        super().__init__(f"Config key not found: '{key}'")


class ConfigTypeError(ConfigError):
    """Raised when a config value cannot be coerced to the requested type."""

    def __init__(self, key: str, value: object, expected_type: type) -> None:
        self.key = key
        self.value = value
        self.expected_type = expected_type
        super().__init__(
            f"Cannot convert config key '{key}' value {value!r} to {expected_type.__name__}"
        )


class ConfigValidationError(ConfigError):
    """Raised when config data fails schema validation."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        self.errors = errors or []
        detail = "\n  - ".join([""] + self.errors) if self.errors else ""
        super().__init__(f"{message}{detail}")


class ConfigSourceError(ConfigError):
    """Raised when a config source cannot be loaded or parsed."""

    def __init__(self, source: str, reason: str) -> None:
        self.source = source
        self.reason = reason
        super().__init__(f"Failed to load config source '{source}': {reason}")


class ConfigParseError(ConfigSourceError):
    """Raised when a config file cannot be parsed."""

    def __init__(self, path: str, reason: str) -> None:
        super().__init__(path, f"parse error — {reason}")


class HotReloadError(ConfigError):
    """Raised when the hot-reload watcher encounters an unrecoverable error."""
