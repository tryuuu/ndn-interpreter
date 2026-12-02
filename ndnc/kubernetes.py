"""Kubernetes Jobs submitted through the configured SSH host."""
from __future__ import annotations

import re
import shlex


DHCP_IMAGE = 'ghcr.io/nakazato-lab/ndn-dhcp/ndn-dhcp-client:latest'
NAMESPACE = 'ndn'
SSH_HOST = 'ndnc'


def build_job(name: str, role: str, image: str, command: list[str],
              env: dict[str, str], deadline: int) -> dict:
    slug = re.sub(r'[^a-z0-9-]', '-', name.lower()).strip('-')[:30] or 'function'
    return {
        'apiVersion': 'batch/v1',
        'kind': 'Job',
        'metadata': {'generateName': f'ndnc-{role}-{slug}-', 'namespace': NAMESPACE},
        'spec': {
            'backoffLimit': 2,
            'activeDeadlineSeconds': deadline,
            'ttlSecondsAfterFinished': 3600,
            'template': {
                'metadata': {'labels': {'app': f'function-{role}'}},
                'spec': {
                    'restartPolicy': 'Never',
                    'topologySpreadConstraints': [{
                        'maxSkew': 1, 'topologyKey': 'kubernetes.io/hostname',
                        'whenUnsatisfiable': 'ScheduleAnyway',
                        'labelSelector': {'matchLabels': {'app': f'function-{role}'}},
                    }],
                    'initContainers': [{
                        'name': 'nfd-address', 'image': DHCP_IMAGE, 'imagePullPolicy': 'Always',
                        'env': [{'name': 'NODE_NAME', 'valueFrom': {
                            'fieldRef': {'fieldPath': 'spec.nodeName'}}}],
                        'volumeMounts': [{'name': 'nfd-endpoint', 'mountPath': '/etc/ndn-config'}],
                    }],
                    'containers': [{
                        'name': 'registerer' if role == 'register' else 'invoker',
                        'image': image, 'imagePullPolicy': 'Always',
                        'command': [value.replace('$', '$$') for value in command],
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


def build_job_command(container: str, progress: str, timeout: int) -> str:
    kubectl = shlex.join(['kubectl', '--namespace', NAMESPACE, '--request-timeout=10s'])
    return f'''set -eu
job=$({kubectl} create -f - -o name)
printf '%s\\n' {shlex.quote(progress)} >&2
name=${{job#*/}}
deadline=$(( $(date +%s) + {timeout} ))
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
        printf '%s\\n' {shlex.quote(progress)} >&2
        next_progress=$(( now + 5 ))
    fi
    sleep 1
done
{kubectl} logs -l "job-name=$name" -c {shlex.quote(container)} --tail=-1
if [ "$exit_code" -ne 0 ]; then
    printf 'Job %s did not complete successfully\\n' "$job" >&2
fi
exit "$exit_code"
'''
