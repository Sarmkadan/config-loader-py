# =============================================================================
# Author: Vladyslav Zaiets | https://sarmkadan.com
# CTO & Software Architect
# =============================================================================

"""File-watching hot-reload support — pure Python, no watchdog dependency."""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable

from .exceptions import HotReloadError

__all__ = ["FileWatcher", "HotReloadMixin"]

logger = logging.getLogger(__name__)

# Type for reload callbacks: receives the changed path as a string
ReloadCallback = Callable[[str], None]


class FileWatcher:
    """Polls a set of files at a fixed interval and fires callbacks on change.

    Comparisons are based on (mtime, size) pairs — no hashing, no inotify,
    works on every OS.

    Args:
        interval: Polling interval in seconds (default 2.0).
        error_handler: Optional callable invoked on watcher-thread errors.

    Example::

        watcher = FileWatcher(interval=1.0)
        watcher.watch("config/settings.yaml", reload_callback)
        watcher.start()
        ...
        watcher.stop()
    """

    def __init__(
        self,
        interval: float = 2.0,
        error_handler: Callable[[Exception], None] | None = None,
    ) -> None:
        if interval <= 0:
            raise ValueError("interval must be positive")
        self._interval = interval
        self._error_handler = error_handler
        self._watched: dict[str, tuple[float, int]] = {}          # path → (mtime, size)
        self._callbacks: dict[str, list[ReloadCallback]] = {}     # path → [cb, ...]
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def watch(self, path: str | Path, callback: ReloadCallback) -> None:
        """Register *callback* to be invoked when *path* changes.

        Multiple callbacks can be registered for the same path.
        Can be called before or after :meth:`start`.
        """
        path = str(Path(path).resolve())
        with self._lock:
            self._callbacks.setdefault(path, []).append(callback)
            self._watched[path] = self._stat(path)

    def unwatch(self, path: str | Path, callback: ReloadCallback | None = None) -> None:
        """Remove *callback* (or all callbacks) for *path*."""
        path = str(Path(path).resolve())
        with self._lock:
            if callback is None:
                self._callbacks.pop(path, None)
                self._watched.pop(path, None)
            else:
                cbs = self._callbacks.get(path, [])
                try:
                    cbs.remove(callback)
                except ValueError:
                    pass
                if not cbs:
                    self._callbacks.pop(path, None)
                    self._watched.pop(path, None)

    def start(self) -> None:
        """Start the background polling thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop,
            name="config-loader-filewatcher",
            daemon=True,
        )
        self._thread.start()
        logger.debug("FileWatcher started (interval=%.1fs)", self._interval)

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the polling thread to stop and wait for it to finish."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=timeout)
            self._thread = None
        logger.debug("FileWatcher stopped")

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def __enter__(self) -> "FileWatcher":
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._check_files()
            except Exception as exc:  # noqa: BLE001
                if self._error_handler:
                    try:
                        self._error_handler(exc)
                    except Exception:  # noqa: BLE001
                        pass
                else:
                    logger.exception("FileWatcher error: %s", exc)
            self._stop_event.wait(self._interval)

    def _check_files(self) -> None:
        with self._lock:
            paths = list(self._watched.keys())

        for path in paths:
            new_stat = self._stat(path)
            with self._lock:
                old_stat = self._watched.get(path)
                if old_stat is None:
                    continue
                if new_stat != old_stat:
                    self._watched[path] = new_stat
                    callbacks = list(self._callbacks.get(path, []))
            if new_stat != old_stat:
                logger.info("Config file changed: %s", path)
                for cb in callbacks:
                    try:
                        cb(path)
                    except Exception as exc:  # noqa: BLE001
                        logger.error("Reload callback error for %s: %s", path, exc)

    @staticmethod
    def _stat(path: str) -> tuple[float, int]:
        """Return (mtime, size) or (0, 0) if the file is missing."""
        try:
            st = os.stat(path)
            return (st.st_mtime, st.st_size)
        except OSError:
            return (0.0, 0)


class HotReloadMixin:
    """Mixin that adds file-watching hot-reload to a config loader.

    Expects the host class to implement:
        - ``_file_paths: list[str]`` — source file paths to watch.
        - ``reload() -> None``       — re-reads all sources.

    Usage::

        class MyLoader(HotReloadMixin, ConfigLoader):
            ...

        loader = MyLoader(sources)
        loader.enable_hot_reload(interval=2.0)
        # ... loader.get("key") always returns fresh values
        loader.disable_hot_reload()
    """

    def enable_hot_reload(
        self,
        interval: float = 2.0,
        on_reload: ReloadCallback | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Start watching config files for changes.

        Args:
            interval: Polling interval in seconds.
            on_reload: Optional callback called after each successful reload.
            on_error: Optional callback for watcher errors.
        """
        self._hot_reload_callback = on_reload
        self._watcher = FileWatcher(interval=interval, error_handler=on_error)

        def _reload_handler(path: str) -> None:
            try:
                self.reload()  # type: ignore[attr-defined]
            except Exception as exc:
                logger.error("Hot reload failed for %s: %s", path, exc)
                return
            if self._hot_reload_callback:
                self._hot_reload_callback(path)

        for path in getattr(self, "_file_paths", []):
            self._watcher.watch(path, _reload_handler)

        self._watcher.start()
        logger.info("Hot reload enabled for %d file(s)", len(getattr(self, "_file_paths", [])))

    def disable_hot_reload(self) -> None:
        """Stop the file watcher."""
        watcher: FileWatcher | None = getattr(self, "_watcher", None)
        if watcher:
            watcher.stop()
            self._watcher = None
            logger.info("Hot reload disabled")

    @property
    def hot_reload_active(self) -> bool:
        watcher: FileWatcher | None = getattr(self, "_watcher", None)
        return bool(watcher and watcher.is_running)
