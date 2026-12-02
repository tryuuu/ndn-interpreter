from __future__ import annotations
import argparse
import asyncio
import logging
import base64
import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def trace_run(source: Path):
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    provider = None
    if os.getenv('OTEL_EXPORTER_OTLP_ENDPOINT'):
        provider = TracerProvider(resource=Resource.create({
            'service.name': os.getenv('OTEL_SERVICE_NAME', 'ndn-interpreter'),
        }))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(provider)
    try:
        context = TraceContextTextMapPropagator().extract({
            'traceparent': os.getenv('TRACEPARENT', ''),
            'tracestate': os.getenv('TRACESTATE', ''),
        })
        with trace.get_tracer(__name__).start_as_current_span(
                'ndnc.run', context=context, attributes={'ndn.script.name': source.name}):
            yield
    finally:
        if provider is not None:
            provider.shutdown()


def main():
    ap = argparse.ArgumentParser(prog="ndnc", description="NDN DSL interpreter")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_run = sub.add_parser("run", help="Interpret and run a .ndn file")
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
    for resource in ("memory", "cpu", "bandwidth"):
        ap_apply.add_argument(f"--{resource}", choices=("high", "medium", "low"),
                             help=f"Override the {resource} preference (default: medium)")

    args = ap.parse_args()

    if args.cmd == "run":
        from .parser.parser import parse
        from .interp.evaluator import Interpreter

        with trace_run(args.source):
            code = args.source.read_text(encoding="utf-8")
            prog = parse(code)
            ndn_args = {f"arg{i}": v for i, v in enumerate(args.ndn_args)}
            result = Interpreter(args=ndn_args).run(prog)
            if args.output is not None:
                data = result if isinstance(result, bytes) else ('' if result is None else str(result)).encode('utf-8')
                args.output.write_bytes(data)
            if args.result_file is not None:
                if isinstance(result, bytes):
                    result = {"encoding": "base64", "data": base64.b64encode(result).decode("ascii")}
                args.result_file.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    elif args.cmd == "serve":
        from .grpc_server import serve
        logging.basicConfig(level=logging.INFO)
        asyncio.run(serve(args.port, args.source))
    elif args.cmd == "apply":
        from .apply import apply_function

        try:
            apply_function(args.source, memory=args.memory, cpu=args.cpu, bandwidth=args.bandwidth,
                           requirements_path=args.requirements)
        except (OSError, UnicodeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            ap.exit(1, f'ndnc apply: {exc}\n')
        except KeyboardInterrupt:
            ap.exit(130, 'ndnc apply: interrupted; the registration Job may still be running\n')


if __name__ == "__main__":
    main()
