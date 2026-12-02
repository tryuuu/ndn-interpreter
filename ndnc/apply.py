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


def build_registration_job(source: Path) -> dict:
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
    requirements_path = source.with_suffix('.requirements.txt')
    if runtime == 'python' and requirements_path.exists():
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


def apply_function(source: Path) -> None:
    job = build_registration_job(source)
    command = shlex.join(['kubectl', '--namespace', NAMESPACE, '--request-timeout=10s',
                          'create', '-f', '-', '-o', 'name'])
    result = subprocess.run(
        ['ssh', '--', SSH_HOST, command],
        input=json.dumps(job),
        capture_output=True, text=True, timeout=20,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or 'kubectl failed')
    print(result.stdout.strip())
