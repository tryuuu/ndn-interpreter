"""Run an NDN script locally using an existing connection to the cluster NFD."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from opentelemetry import trace

from .interp.evaluator import Interpreter
from .parser.parser import parse
from .tracing import setup_tracing


def save_result(result, output: Path | None, result_file: Path | None) -> None:
    if output is not None:
        data = result if isinstance(result, bytes) else ('' if result is None else str(result)).encode('utf-8')
        output.write_bytes(data)
    if result_file is not None:
        if isinstance(result, bytes):
            result = {'encoding': 'base64', 'data': base64.b64encode(result).decode('ascii')}
        result_file.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')


def run_script(source: Path, args: list[str], *, output: Path | None = None,
               result_file: Path | None = None) -> None:
    if source.suffix != '.ndn':
        raise ValueError('Script must be a .ndn file')
    code = source.read_text(encoding='utf-8')
    if not code.strip() or '\x00' in code:
        raise ValueError('Script must be nonempty text without NUL characters')
    program = parse(code)
    interpreter = Interpreter(args={f'arg{i}': value for i, value in enumerate(args)})
    os.environ.setdefault('NDN_CLIENT_TRANSPORT', 'tcp4://127.0.0.1:16363')
    os.environ.setdefault('NDN_ROUTER_PREFIX', '/ndn-router-0')
    provider = setup_tracing('ndn-interpreter')
    try:
        with trace.get_tracer(__name__).start_as_current_span(
                'ndnc.run', attributes={'ndn.script.name': source.name}):
            result = interpreter.run(program)
    finally:
        if provider is not None:
            provider.shutdown()
    save_result(result, output, result_file)
