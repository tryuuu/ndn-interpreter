"""Register a local function using the function-utils Registerer Job."""
from __future__ import annotations

import json
import re
import shlex
import subprocess
from pathlib import Path


REGISTERER_IMAGE = 'ghcr.io/nakazato-lab/function-utils/ndn-function-registerer:latest'
DHCP_IMAGE = 'ghcr.io/nakazato-lab/ndn-dhcp/ndn-dhcp-client:latest'
NAMESPACE = 'ndn'
SSH_HOST = 'ndnc'


def build_registration_job(source: Path, *, memory: str | None = None,
                           cpu: str | None = None, bandwidth: str | None = None,
                           requirements_path: Path | None = None) -> dict:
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
    slug = re.sub(r'[^a-z0-9-]', '-', name.lower()).strip('-')[:30] or 'function'
    return {
        'apiVersion': 'batch/v1',
        'kind': 'Job',
        'metadata': {'generateName': f'ndnc-register-{slug}-', 'namespace': NAMESPACE},
        'spec': {
            'backoffLimit': 2,
            'activeDeadlineSeconds': 180,
            'ttlSecondsAfterFinished': 3600,
            'template': {
                'metadata': {'labels': {'app': 'function-register'}},
                'spec': {
                    'restartPolicy': 'Never',
                    'topologySpreadConstraints': [{
                        'maxSkew': 1, 'topologyKey': 'kubernetes.io/hostname',
                        'whenUnsatisfiable': 'ScheduleAnyway',
                        'labelSelector': {'matchLabels': {'app': 'function-register'}},
                    }],
                    'initContainers': [{
                        'name': 'nfd-address', 'image': DHCP_IMAGE, 'imagePullPolicy': 'Always',
                        'env': [{'name': 'NODE_NAME', 'valueFrom': {
                            'fieldRef': {'fieldPath': 'spec.nodeName'}}}],
                        'volumeMounts': [{'name': 'nfd-endpoint', 'mountPath': '/etc/ndn-config'}],
                    }],
                    'containers': [{
                        'name': 'registerer', 'image': REGISTERER_IMAGE, 'imagePullPolicy': 'Always',
                        'command': ['python', '-u', '/app/register.py'],
                        # Kubernetes expands $(VAR) in env values; escape source literally.
                        'env': [{'name': key, 'value': value.replace('$', '$$')}
                                for key, value in env.items()],
                        'volumeMounts': [{'name': 'nfd-endpoint', 'mountPath': '/etc/ndn-config',
                                          'readOnly': True}],
                    }],
                    'volumes': [{'name': 'nfd-endpoint', 'emptyDir': {}}],
                },
            },
        },
    }


def build_registration_command() -> str:
    kubectl = shlex.join(['kubectl', '--namespace', NAMESPACE, '--request-timeout=10s'])
    return f'''set -eu
job=$({kubectl} create -f - -o name)
printf 'Applying function...\\n' >&2
name=${{job#*/}}
deadline=$(( $(date +%s) + 240 ))
next_progress=$(( $(date +%s) + 5 ))
exit_code=0
while true; do
    status=$({kubectl} get "$job" -o 'jsonpath={{.status.conditions[?(@.status=="True")].type}}')
    case "$status" in
        *Complete*) break ;;
        *Failed*) exit_code=1; break ;;
    esac
    now=$(date +%s)
    if [ "$now" -ge "$deadline" ]; then
        printf 'Timed out waiting for %s\\n' "$job" >&2
        exit_code=1
        break
    fi
    if [ "$now" -ge "$next_progress" ]; then
        printf 'Applying function...\\n' >&2
        next_progress=$(( now + 5 ))
    fi
    sleep 1
done
{kubectl} logs -l "job-name=$name" -c registerer --tail=-1
if [ "$exit_code" -ne 0 ]; then
    printf 'Registration Job %s did not complete successfully\\n' "$job" >&2
fi
exit "$exit_code"
'''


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
                   requirements_path: Path | None = None) -> None:
    job = build_registration_job(source, memory=memory, cpu=cpu, bandwidth=bandwidth,
                                 requirements_path=requirements_path)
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
