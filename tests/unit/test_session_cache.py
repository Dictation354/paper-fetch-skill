from __future__ import annotations

import unittest

from paper_fetch.runtime import RuntimeContext
from paper_fetch.workflow.session_cache import (
    RESOLVED_QUERY_KEY,
    cached_call,
)


class SessionCacheTests(unittest.TestCase):
    def test_cached_call_misses_then_hits_cached_value(self) -> None:
        context = RuntimeContext(env={})
        calls = {"count": 0}

        def factory() -> dict[str, list[int]]:
            calls["count"] += 1
            return {"calls": [calls["count"]]}

        key = (RESOLVED_QUERY_KEY, "10.1000/example")
        first = cached_call(key, context, factory)
        first["calls"].append(99)
        second = cached_call(key, context, factory)

        self.assertEqual(calls["count"], 1)
        self.assertEqual(second, {"calls": [1]})

    def test_cached_none_is_a_hit(self) -> None:
        context = RuntimeContext(env={})
        key = (RESOLVED_QUERY_KEY, "missing")
        self.assertIsNone(context.get_session_cache(key))
        self.assertIsNone(cached_call(key, context, lambda: None))
        self.assertIsNone(
            cached_call(key, context, lambda: self.fail("cached None was ignored"))
        )


if __name__ == "__main__":
    unittest.main()


def test_cache_miss_copies_once_and_returns_original():
    from copy import deepcopy
    from unittest.mock import patch

    context = RuntimeContext(env={})
    value = [1]
    key = ("copy",)
    with patch("paper_fetch.runtime.copy.deepcopy", wraps=deepcopy) as copy:
        assert cached_call(key, context, lambda: value) is value
        copy.assert_called_once_with(value)
    context.get_session_cache(key).append(2)
    assert context.get_session_cache(key) == [1]
    assert context.set_session_cache(key, value, copy_value=False) is None
    assert context.get_session_cache(key, copy_value=False) is value
