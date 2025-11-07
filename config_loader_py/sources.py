# =============================================================================
# Author: Vladyslav Zaiets | https://sarmkadan.com
# CTO & Software Architect
# =============================================================================

"""Config source adapters: YAML, JSON, TOML, .env files, environment variables."""

from __future__ import annotations

import json
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from .exceptions import ConfigParseError, ConfigSourceError

__all__ = [
    "ConfigSource",
    "DictSource",
    "JSONSource",
    "YAMLSource",
    "TOMLSource",
    "EnvFileSource",
    "EnvVarSource",
]


class ConfigSource(ABC):
    """Abstract base for all config sources."""

    @abstractmethod
    def load(self) -> dict[str, Any]:
        """Load and return config data as a plain dict."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable identifier for error messages."""

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}({self.name!r})"


# ---------------------------------------------------------------------------
# In-memory source
# ---------------------------------------------------------------------------

class DictSource(ConfigSource):
    """Wraps a plain Python dict as a config source."""

    def __init__(self, data: dict[str, Any], name: str = "<dict>") -> None:
        self._data = data
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def load(self) -> dict[str, Any]:
        return dict(self._data)


# ---------------------------------------------------------------------------
# File-based helpers
# ---------------------------------------------------------------------------

class _FileSource(ConfigSource, ABC):
    """Base for file-based sources with optional-file support."""

    def __init__(self, path: str | Path, *, optional: bool = False) -> None:
        self._path = Path(path)
        self._optional = optional

    @property
    def name(self) -> str:
        return str(self._path)

    def _read_text(self) -> str | None:
        if not self._path.exists():
            if self._optional:
                return None
            raise ConfigSourceError(str(self._path), "file not found")
        return self._path.read_text(encoding="utf-8")

    @abstractmethod
    def _parse(self, text: str) -> dict[str, Any]:
        ...

    def load(self) -> dict[str, Any]:
        text = self._read_text()
        if text is None:
            return {}
        try:
            return self._parse(text)
        except Exception as exc:
            raise ConfigParseError(str(self._path), str(exc)) from exc


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------

class JSONSource(_FileSource):
    """Loads config from a JSON file."""

    def _parse(self, text: str) -> dict[str, Any]:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("root element must be a JSON object")
        return data


# ---------------------------------------------------------------------------
# YAML
# ---------------------------------------------------------------------------

class YAMLSource(_FileSource):
    """Loads config from a YAML file (requires PyYAML)."""

    def _parse(self, text: str) -> dict[str, Any]:
        try:
            import yaml  # type: ignore[import]
        except ImportError as exc:
            raise ConfigSourceError(
                str(self._path),
                "PyYAML is not installed — run: pip install PyYAML",
            ) from exc

        data = yaml.safe_load(text)
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ValueError("root element must be a YAML mapping")
        return data


# ---------------------------------------------------------------------------
# TOML
# ---------------------------------------------------------------------------

class TOMLSource(_FileSource):
    """Loads config from a TOML file.

    Uses the standard-library ``tomllib`` (Python ≥ 3.11) or falls back to
    the ``tomli`` third-party package on Python 3.9/3.10.
    """

    def _read_bytes(self) -> bytes | None:
        if not self._path.exists():
            if self._optional:
                return None
            raise ConfigSourceError(str(self._path), "file not found")
        return self._path.read_bytes()

    def _parse(self, text: str) -> dict[str, Any]:  # type: ignore[override]
        # Unused — we override load() directly to get bytes mode.
        return {}

    def load(self) -> dict[str, Any]:
        raw = self._read_bytes()
        if raw is None:
            return {}
        try:
            return self._load_toml(raw)
        except Exception as exc:
            raise ConfigParseError(str(self._path), str(exc)) from exc

    @staticmethod
    def _load_toml(raw: bytes) -> dict[str, Any]:
        try:
            import tomllib  # Python 3.11+
            return tomllib.loads(raw.decode())
        except ImportError:
            pass
        try:
            import tomli  # type: ignore[import]
            return tomli.loads(raw.decode())
        except ImportError:
            pass
        # Pure-Python fallback for simple TOML (subset)
        return _SimpleTOMLParser(raw.decode()).parse()


# ---------------------------------------------------------------------------
# .env file
# ---------------------------------------------------------------------------

_ENV_LINE_RE = re.compile(
    r"""
    ^\s*
    (?:export\s+)?           # optional "export " prefix
    (?P<key>[A-Za-z_][A-Za-z0-9_]*)   # key
    \s*=\s*
    (?P<value>
        "(?:[^"\\]|\\.)*"    # double-quoted
        |'[^']*'             # single-quoted
        |[^\#\r\n]*          # unquoted (stops at # or EOL)
    )
    """,
    re.VERBOSE,
)


class EnvFileSource(ConfigSource):
    """Parses a .env / dotenv file into a flat key→value dict.

    Keys are optionally lowercased and/or split on ``__`` to build
    a nested dict structure.

    Args:
        path: Path to the .env file.
        optional: If True, missing file returns empty dict.
        prefix: If set, only keys with this prefix are kept (prefix stripped).
        lowercase_keys: Convert keys to lowercase (default True).
        nested: Split ``__`` in keys to create nested dicts (default True).
    """

    def __init__(
        self,
        path: str | Path,
        *,
        optional: bool = True,
        prefix: str | None = None,
        lowercase_keys: bool = True,
        nested: bool = True,
    ) -> None:
        self._path = Path(path)
        self._optional = optional
        self._prefix = prefix.upper() if prefix else None
        self._lowercase = lowercase_keys
        self._nested = nested

    @property
    def name(self) -> str:
        return str(self._path)

    def load(self) -> dict[str, Any]:
        if not self._path.exists():
            if self._optional:
                return {}
            raise ConfigSourceError(str(self._path), "file not found")

        raw: dict[str, str] = {}
        try:
            for line in self._path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                m = _ENV_LINE_RE.match(line)
                if m:
                    raw[m.group("key")] = _unescape_env_value(m.group("value"))
        except OSError as exc:
            raise ConfigSourceError(str(self._path), str(exc)) from exc

        return self._transform(raw)

    def _transform(self, raw: dict[str, str]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in raw.items():
            if self._prefix:
                if not key.upper().startswith(self._prefix + "_"):
                    continue
                key = key[len(self._prefix) + 1:]
            if self._lowercase:
                key = key.lower()
            if self._nested and "__" in key:
                parts = key.split("__")
                node = result
                for part in parts[:-1]:
                    node = node.setdefault(part, {})
                node[parts[-1]] = _coerce_env_value(value)
            else:
                result[key] = _coerce_env_value(value)
        return result


# ---------------------------------------------------------------------------
# Environment variables (OS env)
# ---------------------------------------------------------------------------

class EnvVarSource(ConfigSource):
    """Reads config from process environment variables.

    Args:
        prefix: If set, only env vars with this prefix are loaded (prefix stripped).
        lowercase_keys: Lowercase the resulting keys (default True).
        nested: Split ``__`` to create nested dicts (default True).
    """

    def __init__(
        self,
        prefix: str | None = None,
        *,
        lowercase_keys: bool = True,
        nested: bool = True,
    ) -> None:
        self._prefix = prefix.upper() if prefix else None
        self._lowercase = lowercase_keys
        self._nested = nested

    @property
    def name(self) -> str:
        prefix_part = f"prefix={self._prefix}" if self._prefix else "all"
        return f"<env:{prefix_part}>"

    def load(self) -> dict[str, Any]:
        raw: dict[str, str] = {}
        for key, value in os.environ.items():
            if self._prefix:
                if not key.upper().startswith(self._prefix + "_"):
                    continue
                key = key[len(self._prefix) + 1:]
            raw[key] = value

        result: dict[str, Any] = {}
        for key, value in raw.items():
            if self._lowercase:
                key = key.lower()
            if self._nested and "__" in key:
                parts = key.split("__")
                node = result
                for part in parts[:-1]:
                    node = node.setdefault(part, {})
                node[parts[-1]] = _coerce_env_value(value)
            else:
                result[key] = _coerce_env_value(value)
        return result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _unescape_env_value(raw: str) -> str:
    """Strip surrounding quotes and unescape escape sequences."""
    raw = raw.strip()
    if raw.startswith('"') and raw.endswith('"'):
        raw = raw[1:-1]
        raw = raw.replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t")
    elif raw.startswith("'") and raw.endswith("'"):
        raw = raw[1:-1]
    else:
        # Remove inline comment
        raw = re.sub(r"\s+#.*$", "", raw).strip()
    return raw


def _coerce_env_value(value: str) -> Any:
    """Best-effort coercion of env-var string to Python native type."""
    if value.lower() in ("true", "yes", "1", "on"):
        return True
    if value.lower() in ("false", "no", "0", "off"):
        return False
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    return value


# ---------------------------------------------------------------------------
# Minimal pure-Python TOML parser (subset, no dependencies)
# ---------------------------------------------------------------------------

class _SimpleTOMLParser:
    """Parses a subset of TOML without external libraries.

    Supports: string, integer, float, boolean, inline arrays of scalars,
    standard tables ([section]), and array-of-tables ([[section]]).
    Does NOT support: multi-line strings, inline tables, dates, hex/oct.
    """

    def __init__(self, text: str) -> None:
        self._lines = text.splitlines()
        self._result: dict[str, Any] = {}
        self._current: dict[str, Any] = self._result
        self._aot_key: str | None = None

    def parse(self) -> dict[str, Any]:
        for raw_line in self._lines:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[["):
                self._handle_aot(line)
            elif line.startswith("["):
                self._handle_table(line)
            elif "=" in line:
                self._handle_kv(line)
        return self._result

    def _handle_table(self, line: str) -> None:
        key = line.strip("[] \t")
        self._aot_key = None
        self._current = self._ensure_path(self._result, key.split("."))

    def _handle_aot(self, line: str) -> None:
        key = line.strip("[] \t")
        parts = key.split(".")
        parent = self._ensure_path(self._result, parts[:-1]) if len(parts) > 1 else self._result
        last = parts[-1]
        if not isinstance(parent.get(last), list):
            parent[last] = []
        new_table: dict[str, Any] = {}
        parent[last].append(new_table)
        self._current = new_table
        self._aot_key = key

    def _handle_kv(self, line: str) -> None:
        eq = line.index("=")
        key = line[:eq].strip()
        val_raw = line[eq + 1:].strip()
        # Remove inline comment (naive: only outside strings)
        if "#" in val_raw and not val_raw.startswith('"') and not val_raw.startswith("'"):
            val_raw = val_raw[:val_raw.index("#")].rstrip()
        self._current[key] = self._parse_value(val_raw)

    def _parse_value(self, raw: str) -> Any:
        if raw.startswith('"') and raw.endswith('"'):
            return raw[1:-1].replace('\\"', '"')
        if raw.startswith("'") and raw.endswith("'"):
            return raw[1:-1]
        if raw.lower() == "true":
            return True
        if raw.lower() == "false":
            return False
        if raw.startswith("[") and raw.endswith("]"):
            inner = raw[1:-1].strip()
            if not inner:
                return []
            return [self._parse_value(v.strip()) for v in inner.split(",") if v.strip()]
        try:
            return int(raw)
        except ValueError:
            pass
        try:
            return float(raw)
        except ValueError:
            pass
        return raw

    @staticmethod
    def _ensure_path(root: dict[str, Any], parts: list[str]) -> dict[str, Any]:
        node = root
        for part in parts:
            if not part:
                continue
            if part not in node or not isinstance(node[part], dict):
                node[part] = {}
            node = node[part]
        return node
