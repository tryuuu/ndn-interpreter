"""Run a local NDN script in a Kubernetes Invoker Job."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess
import sys

from .kubernetes import SSH_HOST, build_job, build_job_command


INVOKER_IMAGE = 'ghcr.io/nakazato-lab/function-utils/ndn-function-invoker:latest'
RESULT_PREFIX = 'NDNC_RUN_RESULT '


def build_invocation_job(source: Path, args: list[str]) -> dict:
    if source.suffix != '.ndn':
        raise ValueError('Script must be a .ndn file')
    code = source.read_text(encoding='utf-8')
    if not code.strip() or '\x00' in code:
        raise ValueError('Script must be nonempty text without NUL characters')
    env = {
        'NFD_CONFIG_PATH': '/etc/ndn-config/ADDRESS',
        'NFD_NAME_PATH': '/etc/ndn-config/ROUTER_NAME',
        'NDN_SCRIPT_NAME': source.name,
        'NDN_SCRIPT_SOURCE': code,
        'NDN_SCRIPT_ARGS': json.dumps(args),
        'NDN_RESULT_FORMAT': 'json',
        'OTEL_SERVICE_NAME': 'invoker',
        'OTEL_EXPORTER_OTLP_ENDPOINT': 'http://jaeger.jaeger.svc.cluster.local:4318',
    }
    return build_job(source.stem, 'invoke', INVOKER_IMAGE,
                     ['python', '-u', '/app/invoke.py'], env, deadline=300)


def read_invocation_result(logs: str) -> dict:
    failure = None
    for line in reversed(logs.splitlines()):
        if line.startswith(RESULT_PREFIX):
            record = json.loads(line[len(RESULT_PREFIX):])
            if 'error' not in record:
                return record
            if failure is None:
                failure = record
    if failure is not None:
        return failure
    raise RuntimeError(logs.strip() or 'Invocation result not found in Invoker logs')


def run_script(source: Path, args: list[str], *, output: Path | None = None,
               result_file: Path | None = None) -> None:
    job = build_invocation_job(source, args)
    command = build_job_command('invoker', 'Running script...', timeout=360)
    completed = subprocess.run(
        ['ssh', '--', SSH_HOST, command], input=json.dumps(job),
        stdout=subprocess.PIPE, text=True, timeout=420,
    )
    record = read_invocation_result(completed.stdout)
    sys.stdout.write(record['stdout'])
    if record.get('error'):
        raise RuntimeError(record['error'])
    if completed.returncode:
        raise RuntimeError('Invocation Job failed')
    result = record['result']
    if output is not None:
        if isinstance(result, dict) and result.get('encoding') == 'base64':
            data = base64.b64decode(result['data'], validate=True)
        else:
            data = ('' if result is None else str(result)).encode('utf-8')
        output.write_bytes(data)
    if result_file is not None:
        result_file.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
