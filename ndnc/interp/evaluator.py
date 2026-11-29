from __future__ import annotations

import asyncio
import operator
from typing import Any

from ndn.app import NDNApp
from opentelemetry import trace

from ..parser.ast import (
    Assignment, BinOp, Expr, ExprStatement, ExpressInterest, FunctionCall,
    NumberLiteral, PrintStatement, Program, ReturnStatement, StringLiteral,
    UnaryOp, Variable,
)
from .cache import CACHE_MISS, DEFAULT_CACHE, ExecutionCache
from .network import NDNClient, make_ndn_app


_BINARY_OPERATORS = {'+': operator.add, '-': operator.sub, '*': operator.mul, '/': operator.truediv}
tracer = trace.get_tracer(__name__)


def _normalize_number(value: float) -> int | float:
    return int(value) if value == int(value) else value


class Interpreter:
    def __init__(self, args: dict[str, Any] | None = None, *, cache: ExecutionCache | None = None):
        self._env: dict[str, Any] = dict(args or {})
        self._cache = cache if cache is not None else DEFAULT_CACHE
        self._network = NDNClient(self._cache)

    @property
    def app(self) -> NDNApp | None:
        return self._network.app

    @app.setter
    def app(self, app: NDNApp | None) -> None:
        self._network.app = app

    def requires_network(self, program: Program) -> bool:
        return any(self._has_interest(statement.expr) for statement in program)

    def prepare_network(self, app: NDNApp) -> None:
        self.app = app
        self._network.register_local_data_routes()

    def run(self, program: Program) -> Any:
        if not self.requires_network(program):
            return asyncio.run(self._exec_block(program))
        self.prepare_network(make_ndn_app())
        result = None
        failure = None

        async def after_start():
            nonlocal result, failure
            try:
                result = await self._exec_block(program)
            except Exception as exc:
                failure = exc
            finally:
                self.app.shutdown()

        self.app.run_forever(after_start=after_start())
        if failure is not None:
            raise failure
        return result

    def _has_interest(self, expr: Expr) -> bool:
        if isinstance(expr, ExpressInterest):
            return expr.name_is_var or expr.name not in self._network.local_data
        if isinstance(expr, BinOp):
            return self._has_interest(expr.left) or self._has_interest(expr.right)
        if isinstance(expr, UnaryOp):
            return self._has_interest(expr.operand)
        if isinstance(expr, FunctionCall):
            return True
        return False

    async def _exec_block(self, program: Program) -> Any:
        for statement in program:
            if isinstance(statement, ReturnStatement):
                return await self._eval_expr(statement.expr)
            elif isinstance(statement, Assignment):
                self._env[statement.name] = await self._eval_expr(statement.expr)
            elif isinstance(statement, (PrintStatement, ExprStatement)):
                value = await self._eval_expr(statement.expr)
                print(value)
            else:
                raise RuntimeError(f'Unsupported node: {statement}')

    async def _eval_expr(self, expr: Expr) -> Any:
        if isinstance(expr, (StringLiteral, NumberLiteral)):
            return expr.value
        if isinstance(expr, Variable):
            return self._lookup_variable(expr.name)
        if isinstance(expr, ExpressInterest):
            name = str(self._lookup_variable(expr.name, in_interest=True)) if expr.name_is_var else expr.name
            return await self._network.fetch_interest(name, error_name=expr.name)
        if isinstance(expr, FunctionCall):
            return await self._eval_call(expr)
        if isinstance(expr, BinOp):
            return await self._eval_binary(expr)
        if isinstance(expr, UnaryOp):
            return await self._eval_unary(expr)
        raise RuntimeError(f'Unsupported expr: {expr}')

    def _lookup_variable(self, name: str, *, in_interest: bool = False) -> Any:
        if name not in self._env:
            suffix = ' (used in interest)' if in_interest else ''
            raise RuntimeError(f"Variable '{name}' is not defined{suffix}")
        return self._env[name]

    async def _eval_binary(self, expr: BinOp) -> int | float:
        left = await self._eval_expr(expr.left)
        right = await self._eval_expr(expr.right)
        left_n, right_n = float(left), float(right)
        if expr.op == '/' and right_n == 0:
            raise RuntimeError('Division by zero')
        operation = _BINARY_OPERATORS.get(expr.op)
        if operation is None:
            raise RuntimeError(f'Unknown operator: {expr.op}')
        return _normalize_number(operation(left_n, right_n))

    async def _eval_unary(self, expr: UnaryOp) -> int | float:
        value = await self._eval_expr(expr.operand)
        if expr.op != '-':
            raise RuntimeError(f'Unknown unary operator: {expr.op}')
        return _normalize_number(-float(value))

    async def _eval_call(self, expr: FunctionCall) -> Any:
        if self.app is None:
            raise RuntimeError(f'Unknown function: {expr.name}')
        values = await self._remote_arguments(expr.args)
        return await self._call_remote_function(expr.name, values)

    async def _remote_arguments(self, arguments: list[Expr]) -> list[Any]:
        values = []
        for argument in arguments:
            if isinstance(argument, ExpressInterest):
                name = str(self._lookup_variable(argument.name)) if argument.name_is_var else argument.name
                values.append(ExpressInterest('/' + name.lstrip('/')))
            else:
                values.append(await self._eval_expr(argument))
        return values

    @tracer.start_as_current_span('ndnc.function.call')
    async def _call_remote_function(self, name: str, values: list[Any]) -> Any:
        trace.get_current_span().set_attribute('ndn.function.name', name)
        cached = self._cache.load_function_result(name, values)
        if cached is not CACHE_MISS:
            return cached
        result = await self._execute_remote_function(name, values)
        self._cache.save_function_result(name, values, result)
        return result

    async def _execute_remote_function(self, name: str, values: list[Any]) -> Any:
        wire_args, parameters = await self._network.prepare_function_arguments(values)
        content = await self._network.request_function(name, wire_args, parameters)
        return '' if content is None else await self._network.read_content(content)

    async def exec_in_context(self, program: Program, app: NDNApp | None) -> str | bytes:
        self.app = app
        result = await self._exec_block(program)
        return result if isinstance(result, bytes) else ('' if result is None else str(result))
