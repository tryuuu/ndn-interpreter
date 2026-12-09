"""Register a local function using the function-utils Registerer Job."""
from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import zipfile
from pathlib import Path

from .kubernetes import SSH_HOST, build_job, build_job_command

REGISTERER_IMAGE = 'ghcr.io/nakazato-lab/function-utils/ndn-function-registerer:latest'


def build_registration_job(source: Path, *, memory: str | None = None,
                           cpu: str | None = None, bandwidth: str | None = None,
                           requirements_path: Path | None = None,
                           files: list[Path] | None = None) -> dict:
    runtime = {'.py': 'python', '.ndn': 'ndn'}.get(source.suffix)
    if runtime is None:
        raise ValueError('Function source must be a .py or .ndn file')
    name = source.stem
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', name):
        raise ValueError('Function filename must use letters, digits, underscores, dots, or hyphens')
    code = source.read_text(encoding='utf-8')
    if not code.strip() or '\x00' in code:
        raise ValueError('Function source must be nonempty text without NUL characters')
    requirements = []
    if requirements_path is not None and runtime != 'python':
        raise ValueError('--requirements is supported only for Python functions')
    if requirements_path is not None:
        requirements = [line.strip() for line in requirements_path.read_text(encoding='utf-8').splitlines()
                        if line.strip() and not line.lstrip().startswith('#')]
        if any('\x00' in line for line in requirements):
            raise ValueError('Function requirements must not contain NUL characters')
    env = {
        'NFD_CONFIG_PATH': '/etc/ndn-config/ADDRESS',
        'NFD_NAME_PATH': '/etc/ndn-config/ROUTER_NAME',
        'FUNCTION_OPERATION': 'CREATE',
        'FUNCTION_NAME': name,
        'FUNCTION_RUNTIME': runtime,
        'FUNCTION_CODE': code,
        'FUNCTION_REQUIREMENTS': json.dumps(requirements),
        'FUNCTION_PREFERENCE_CPU': 'medium',
        'FUNCTION_PREFERENCE_MEMORY': 'medium',
        'FUNCTION_PREFERENCE_BANDWIDTH': 'medium',
        'MANAGER_REGISTER_NAME': '/Manager/register',
        'OTEL_SERVICE_NAME': 'registerer',
        'OTEL_EXPORTER_OTLP_ENDPOINT': 'http://jaeger.jaeger.svc.cluster.local:4318',
    }
    for resource, value in {'memory': memory, 'cpu': cpu, 'bandwidth': bandwidth}.items():
        if value is not None:
            if value not in ('high', 'medium', 'low'):
                raise ValueError(f'{resource} preference must be high, medium, or low')
            env[f'FUNCTION_PREFERENCE_{resource.upper()}'] = value
    command = ['python', '-u', '/app/register.py']
    if files:
        del env['FUNCTION_CODE']
        archive = io.BytesIO()
        names = {source.name}
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as package:
            package.writestr(source.name, code.encode('utf-8'))
            for path in files:
                if path.name in names:
                    raise ValueError(f'Duplicate package filename: {path.name}')
                names.add(path.name)
                package.writestr(path.name, path.read_bytes())
        encoded = base64.b64encode(archive.getvalue()).decode('ascii')
        # Split the payload to avoid the operating system's per-environment-string limit.
        chunks = [encoded[i:i + 60000] for i in range(0, len(encoded), 60000)]
        for i, chunk in enumerate(chunks):
            env[f'FUNCTION_PACKAGE_CHUNK_{i}'] = chunk
        env['FUNCTION_PACKAGE_PATH'] = '/tmp/function-package.zip'
        env['FUNCTION_SOURCE'] = source.name
        command = ['python', '-u', '-c',
                   'import base64, os, runpy; '
                   f'data = "".join(os.environ.pop("FUNCTION_PACKAGE_CHUNK_" + str(i)) for i in range({len(chunks)})); '
                   'open(os.environ["FUNCTION_PACKAGE_PATH"], "wb").write(base64.b64decode(data)); '
                   'runpy.run_path("/app/register.py", run_name="__main__")']
    return build_job(name, 'register', REGISTERER_IMAGE, command, env, deadline=180)


def build_registration_command() -> str:
    return build_job_command('registerer', 'Applying function...', timeout=240)


def print_placement_result(logs: str) -> None:
    records = re.split(
        r'(?m)(?=^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} (?:DEBUG|INFO|WARNING|ERROR|CRITICAL) )',
        logs,
    )
    has_container_error = False
    failure = None
    for record in records:
        if not record.strip():
            continue
        header = record.splitlines()[0]
        if ' INFO Function placement result:' in header:
            print(header)
            return
        if 'ERROR Container ' in header and ' error log:' in header:
            print(record.rstrip())
            has_container_error = True
        elif 'Function placement failed:' in header:
            failure = header
    if has_container_error:
        raise RuntimeError(failure or 'Function placement failed')
    raise RuntimeError(failure or 'Placement result not found in Registerer logs')


def apply_function(source: Path, *, memory: str | None = None,
                   cpu: str | None = None, bandwidth: str | None = None,
                   requirements_path: Path | None = None,
                   files: list[Path] | None = None) -> None:
    job = build_registration_job(source, memory=memory, cpu=cpu, bandwidth=bandwidth,
                                 requirements_path=requirements_path, files=files)
    command = build_registration_command()
    result = subprocess.run(
        ['ssh', '--', SSH_HOST, command],
        input=json.dumps(job),
        stdout=subprocess.PIPE, text=True, timeout=300,
    )
    try:
        print_placement_result(result.stdout)
    except RuntimeError:
        if result.returncode:
            raise RuntimeError('Registration Job failed') from None
        raise
    if result.returncode:
        raise RuntimeError('Registration Job failed')
