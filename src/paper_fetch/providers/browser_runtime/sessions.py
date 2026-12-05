"""Thread-affine browser sessions owned by a single request."""

from __future__ import annotations

import contextlib
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .types import BrowserRuntimeFailure

if TYPE_CHECKING:
    from ...runtime import RuntimeContext


@dataclass
class BrowserSessions:
    lock: threading.RLock = field(default_factory=threading.RLock)
    managers: dict[tuple[int, bool, str], Any] = field(default_factory=dict)

    def new_browser_context_for_runtime_config(
        self,
        config: Any,
        *,
        runtime_context: RuntimeContext,
        **context_kwargs: Any,
    ) -> Any:
        """Borrow the publisher's thread-affine persistent context."""
        del context_kwargs
        from .api import create_runtime_manager
        from .profile import browser_launch_key, profile_path

        path = profile_path(config)
        key = (threading.get_ident(), bool(config.headless), str(path))
        with self.lock:
            manager = self.managers.get(key)
            if (
                manager is not None
                and getattr(manager, "runtime_context", runtime_context) is None
            ):
                if browser_launch_key(manager.config) != browser_launch_key(config):
                    self.close_browser_for_current_thread(runtime_context)
                    manager = None
                else:
                    runtime_context.raise_if_cancelled()
                    manager.attach_request(config, runtime_context)
            if manager is not None and manager.config.provider != config.provider:
                raise BrowserRuntimeFailure(
                    "browser_profile_provider_conflict",
                    f"Publisher profile {path} belongs to {manager.config.provider}; cannot use it for {config.provider}.",
                )
            if manager is not None and (
                manager.config.backend != config.backend
                or manager.config.binary_path != config.binary_path
            ):
                raise RuntimeError(
                    f"Conflicting browser executable for native profile: {path}"
                )
            if manager is None:
                # Release the prior publisher before waiting for another directory.
                # This prevents two requests from holding opposite profile leases.
                self.close_browser_for_current_thread(runtime_context)
                manager = create_runtime_manager(
                    config, runtime_context=runtime_context
                )
                self.managers[key] = manager
        try:
            return manager.new_context()
        except BaseException:
            with self.lock:
                self.managers.pop(key, None)
            manager.close()
            raise

    def refresh_browser_profiles(self) -> None:
        for key, manager in list(self.managers.items()):
            if key[0] == threading.get_ident():
                manager.refresh()

    def browser_profile_diagnostics(self, context: Any) -> dict[str, Any]:
        for manager in self.managers.values():
            if manager.context is context:
                return dict(manager.diagnostics)
        return {}

    def can_handoff(self, launch_key: tuple[Any, ...]) -> bool:
        from .profile import browser_launch_key

        with self.lock:
            if len(self.managers) != 1:
                return False
            ((key, manager),) = self.managers.items()
            return (
                key[0] == threading.get_ident()
                and manager.context is not None
                and browser_launch_key(manager.config) == launch_key
            )

    def handoff(self, source: RuntimeContext, target: RuntimeContext) -> None:
        """Move a lease between item runtimes while its owner is still active."""
        with self.lock:
            ((key, manager),) = self.managers.items()
        self._close_cached_pages(source, manager)
        try:
            manager.detach_request()
        except Exception:
            self.close_browser_for_current_thread(source)
            return
        with self.lock, target._browser_sessions.lock:
            if target.cancelled or target._closed:
                return
            target._browser_sessions.managers[key] = self.managers.pop(key)

    def close_browser(self, runtime_context: RuntimeContext) -> None:
        """Close browser managers owned by this runtime context."""

        self.close_browser_for_current_thread(runtime_context)

    def close_browser_for_current_thread(self, runtime_context: RuntimeContext) -> None:
        """Close browser managers while still on their owning worker thread."""

        owner_thread_id = threading.get_ident()
        with self.lock:
            owned_items = [
                (key, manager)
                for key, manager in self.managers.items()
                if key[0] == owner_thread_id
            ]
        seen: set[int] = set()
        try:
            for _key, manager in owned_items:
                if id(manager) in seen:
                    continue
                seen.add(id(manager))
                # Keep the manager handle visible until its owner has closed all
                # pages. A concurrent outer close must fence, never close them.
                self._close_cached_pages(runtime_context, manager)
                manager.close()
        finally:
            with self.lock:
                for key, manager in owned_items:
                    if self.managers.get(key) is manager:
                        self.managers.pop(key, None)

    @staticmethod
    def _close_cached_pages(runtime_context: RuntimeContext, manager: Any) -> None:
        with runtime_context._session_cache_lock:
            cached = list(runtime_context.session_cache.items())
        for cache_key, value in cached:
            if (
                manager.context is not None
                and getattr(value, "context", None) is manager.context
            ):
                close = getattr(value, "close", None)
                if callable(close):
                    with contextlib.suppress(Exception):
                        close()
                    with runtime_context._session_cache_lock:
                        runtime_context.session_cache.pop(cache_key, None)
