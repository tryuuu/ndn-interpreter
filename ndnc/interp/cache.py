from __future__ import annotations

import hashlib
import json
from typing import Any

from opentelemetry import trace

from ..parser.ast import ExpressInterest


CACHE_MISS = object()


def _function_result_key(name: str, values: list[Any]) -> str:
    arguments = []
    for value in values:
        if isinstance(value, bytes):
            arguments.append(['bytes', hashlib.sha256(value).hexdigest()])
        elif isinstance(value, ExpressInterest):
            arguments.append(['interest', value.name])
        else:
            arguments.append(['value', value])
    encoded = json.dumps([name, arguments], ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


class ExecutionCache:
    def __init__(self):
        self._interests: dict[str, Any] = {}
        self._function_results: dict[str, Any] = {}

    def load_interest(self, name: str) -> Any:
        if name in self._interests:
            trace.get_current_span().add_event('ndnc.cache.hit', {
                'ndn.name': name, 'cache.type': 'memory',
            })
            return self._interests[name]
        return CACHE_MISS

    def save_interest(self, name: str, value: Any) -> None:
        self._interests[name] = value

    def load_function_result(self, name: str, arguments: list[Any]) -> Any:
        key = _function_result_key(name, arguments)
        if key in self._function_results:
            trace.get_current_span().add_event('ndnc.cache.hit', {
                'ndn.function.name': name, 'cache.type': 'memory', 'cache.target': 'function_result',
            })
            return self._function_results[key]
        return CACHE_MISS

    def save_function_result(self, name: str, arguments: list[Any], result: Any) -> None:
        self._function_results[_function_result_key(name, arguments)] = result


DEFAULT_CACHE = ExecutionCache()
