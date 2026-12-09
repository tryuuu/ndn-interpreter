from __future__ import annotations
import argparse
import asyncio
import logging
import subprocess
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(prog="ndnc", description="NDN DSL interpreter")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_run = sub.add_parser("run", help="Run a .ndn file using an existing connection to the cluster NFD")
    ap_run.add_argument("source", type=Path)
    ap_run.add_argument("--result-file", type=Path,
                        help="Write the result as JSON (binary results use a base64 object), separately from stdout")
    ap_run.add_argument("--output", type=Path,
                        help="Save the result directly to a file; binary results are written unchanged")
    ap_run.add_argument("ndn_args", nargs="*", metavar="ARG",
                        help="NDN names passed as arg0, arg1, ... to the script")

    ap_serve = sub.add_parser("serve", help="Start a persistent gRPC function server")
    ap_serve.add_argument("source", type=Path, help="Function source served over gRPC")
    ap_serve.add_argument("--grpc", action="store_true", help="Serve over gRPC (the default; accepted for compatibility)")
    ap_serve.add_argument("--port", type=int, default=50051, help="gRPC listen port")

    ap_apply = sub.add_parser("apply", help="Register a local function using a Kubernetes Registerer Job")
    ap_apply.add_argument("source", type=Path, help="Python or NDN function source")
    ap_apply.add_argument("--requirements", type=Path,
                         help="Path to Python requirements.txt (optional)")
    ap_apply.add_argument("--files", type=Path, nargs="+", action="extend", default=[],
                          help="Files to bundle alongside the function source")
    for resource in ("memory", "cpu", "bandwidth"):
        ap_apply.add_argument(f"--{resource}", choices=("high", "medium", "low"),
                             help=f"Override the {resource} preference (default: medium)")

    args = ap.parse_args()

    if args.cmd == "run":
        from .run import run_script

        try:
            run_script(args.source, args.ndn_args, output=args.output, result_file=args.result_file)
        except (OSError, UnicodeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            ap.exit(1, f'ndnc run: {exc}\n')
        except KeyboardInterrupt:
            ap.exit(130, 'ndnc run: interrupted\n')
    elif args.cmd == "serve":
        from .grpc_server import serve
        logging.basicConfig(level=logging.INFO)
        asyncio.run(serve(args.port, args.source))
    elif args.cmd == "apply":
        from .apply import apply_function

        try:
            apply_function(args.source, memory=args.memory, cpu=args.cpu, bandwidth=args.bandwidth,
                           requirements_path=args.requirements, files=args.files)
        except (OSError, UnicodeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            ap.exit(1, f'ndnc apply: {exc}\n')
        except KeyboardInterrupt:
            ap.exit(130, 'ndnc apply: interrupted; the registration Job may still be running\n')


if __name__ == "__main__":
    main()
