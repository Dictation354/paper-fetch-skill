"""Run existing synchronous publisher policies over service-owned async pages.

This bridge stays inside the service. No object handles, scripts, locators or
method names are accepted by its HTTP interface. Greenlets let the existing
publisher policies suspend at async browser calls on the native Stealth loop;
Chrome's CDP connection uses that same loop.
"""

from __future__ import annotations

import asyncio
import inspect
from contextvars import copy_context
from typing import Any

from greenlet import getcurrent, greenlet


def await_browser(value):
    if inspect.isawaitable(value):
        return getcurrent().parent.switch(value)
    return value


async def run_policy(function, *args, **kwargs):
    worker = greenlet(lambda: function(*args, **kwargs))
    worker.gr_context = copy_context()
    pending = worker.switch()
    while not worker.dead:
        try:
            answer = await pending
        except BaseException as exc:
            pending = worker.throw(exc)
        else:
            pending = worker.switch(answer)
    return pending


class PolicyObjects:
    def __init__(self):
        self.objects: dict[int, PolicyObject] = {}
        self.events: set[asyncio.Task] = set()

    def wrap(self, value):
        if isinstance(value, list):
            return [self.wrap(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.wrap(item) for item in value)
        if isinstance(value, dict):
            return {key: self.wrap(item) for key, item in value.items()}
        module = type(value).__module__
        if module.startswith(("playwright.", "invisible_playwright._pw.")):
            key = id(value)
            if key not in self.objects:
                self.objects[key] = PolicyObject(self, value)
            return self.objects[key]
        return value

    def unwrap(self, value):
        if isinstance(value, PolicyObject):
            return value._value
        if isinstance(value, (list, tuple)):
            return type(value)(self.unwrap(item) for item in value)
        if isinstance(value, dict):
            return {key: self.unwrap(item) for key, item in value.items()}
        return value

    async def drain(self):
        while self.events:
            pending = tuple(self.events)
            self.events.difference_update(pending)
            await asyncio.gather(*pending)


class PolicyObject:
    def __init__(self, objects: PolicyObjects, value: Any):
        self._objects = objects
        self._value = value
        self._listeners: dict[tuple[str, Any], Any] = {}

    def __getattr__(self, name):
        # Do not expose Playwright's sync-dispatch internals to legacy helpers.
        if name in {"_impl_obj", "_sync", "_loop"}:
            raise AttributeError(name)
        value = getattr(self._value, name)
        if not callable(value):
            return self._objects.wrap(await_browser(value))

        def call(*args, **kwargs):
            result = value(*self._objects.unwrap(args), **self._objects.unwrap(kwargs))
            return self._objects.wrap(await_browser(result))

        return call

    def on(self, event, callback):
        async def dispatch(*args):
            await run_policy(callback, *(self._objects.wrap(arg) for arg in args))

        def listener(*args):
            task = asyncio.create_task(dispatch(*args))
            self._objects.events.add(task)

        self._listeners[event, callback] = listener
        self._value.on(event, listener)

    def remove_listener(self, event, callback):
        listener = self._listeners.pop((event, callback), None)
        if listener is not None:
            self._value.remove_listener(event, listener)

    def __enter__(self):
        return self._objects.wrap(await_browser(self._value.__aenter__()))

    def __exit__(self, *args):
        return await_browser(self._value.__aexit__(*args))

    def rebind(self, value):
        for (event, _), callback in self._listeners.items():
            self._value.remove_listener(event, callback)
            value.on(event, callback)
        self._value = value
        self._objects.objects[id(value)] = self
