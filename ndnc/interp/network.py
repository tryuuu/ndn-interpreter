from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from ndn.app import NDNApp
from ndn.security import KeychainDigest
from ndn.transport.stream_face import TcpFace, UnixFace
from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from segmented_node_wrapper import SegmentedNodeWrapper

from ..ndn_routing import RoutedNDNApp
from ..parser.ast import ExpressInterest
from .cache import CACHE_MISS, ExecutionCache


tracer = trace.get_tracer(__name__)


class RemoteTcpFace(TcpFace):
    def isLocalFace(self):
        return False


def make_ndn_app() -> NDNApp:
    uri = urlparse(os.environ['NDN_CLIENT_TRANSPORT'])
    if uri.scheme == 'unix' and uri.path:
        face = UnixFace(uri.path)
    elif uri.scheme in ('tcp', 'tcp4', 'tcp6') and uri.hostname:
        face = RemoteTcpFace(uri.hostname, uri.port or 6363)
    else:
        raise ValueError('NDN_CLIENT_TRANSPORT must be unix:///path or tcp://host:port')
    return RoutedNDNApp(face=face, keychain=KeychainDigest())


def normalize_interest_name(name: str) -> str:
    if not name.startswith('/'):
        name = '/' + name
    if not name.endswith('/'):
        name += '/'
    return name


def interest_value(value: str | bytes) -> int | str | bytes:
    try:
        return int(value) if isinstance(value, str) else value
    except ValueError:
        return value


class NDNClient:
    def __init__(self, cache: ExecutionCache):
        self.cache = cache
        self.app: NDNApp | None = None
        self.local_data: dict[str, str] = {'/data/local/': 'data from local'}
        self._argument_publisher = None

    async def fetch_interest(self, name: str, *, error_name: str | None = None) -> Any:
        ndn_name = normalize_interest_name(name)
        if ndn_name in self.local_data:
            return interest_value(self.local_data[ndn_name])
        if self.app is None:
            return f"mock_{ndn_name.replace('/', '_')}"
        cached = self.cache.load_interest(ndn_name)
        if cached is not CACHE_MISS:
            return cached
        try:
            return await self._fetch_interest(ndn_name)
        except Exception as exc:
            print(f'Error expressing interest for {name if error_name is None else error_name}: {exc}')
            raise

    async def _fetch_interest(self, name: str) -> Any:
        with tracer.start_as_current_span('ndnc.interest', kind=trace.SpanKind.CLIENT,
                                          attributes={'ndn.name': name}):
            content = await self._request(name, {}, lifetime=6000)
        if content is None:
            return ''
        value = interest_value(await self.read_content(content))
        self.cache.save_interest(name, value)
        return value

    async def read_content(self, content: Any) -> str | bytes:
        try:
            response = json.loads(bytes(content))
        except ValueError:
            response = None
        if isinstance(response, dict):
            reference = response.get('image_ref') or response.get('result_ref')
            if reference:
                with tracer.start_as_current_span('ndnc.fetch.result', attributes={'ndn.name': reference}):
                    content = await SegmentedNodeWrapper(self.app).fetch(reference, must_be_fresh=True)
                if response.get('image_ref'):
                    return bytes(content)
        raw = bytes(content)
        try:
            return raw.decode('utf-8').strip()
        except UnicodeDecodeError:
            return raw

    async def prepare_function_arguments(self, values: list[Any]) -> tuple[list[Any], dict]:
        wire_args = []
        parameters = {}
        for value in values:
            if isinstance(value, bytes):
                if 'image_ref' in parameters:
                    raise ValueError('Only one image argument can be passed through stdin')
                reference = await self._publish_argument(value)
                parameters['image_ref'] = reference
                wire_args.append(reference)
            else:
                wire_args.append(value)
        return wire_args, parameters

    async def _publish_argument(self, value: bytes) -> str:
        prefix = os.environ['NDN_ROUTER_PREFIX'].rstrip('/') + '/image/arg/' + uuid4().hex
        if self._argument_publisher is None:
            self._argument_publisher = SegmentedNodeWrapper(self.app, serve=True)
        with tracer.start_as_current_span('ndnc.publish.argument', attributes={
                'ndn.name': prefix, 'ndn.content.bytes': len(value)}):
            return await self._argument_publisher.publish(prefix, value)

    async def request_function(self, name: str, values: list[Any], parameters: dict) -> Any:
        args = ', '.join(value.name if isinstance(value, ExpressInterest)
                         else json.dumps(value, ensure_ascii=False) for value in values)
        interest_name = '/' + name + '/(' + args + ')'
        with tracer.start_as_current_span('ndnc.function.request', kind=trace.SpanKind.CLIENT,
                                          attributes={'ndn.function.name': name, 'ndn.name': interest_name}):
            return await self._request(interest_name, parameters, lifetime=20000)

    async def _request(self, name: str, parameters: dict, *, lifetime: int) -> Any:
        TraceContextTextMapPropagator().inject(parameters)
        _, _, content = await self.app.express_interest(
            name,
            app_param=json.dumps(parameters).encode('utf-8') if parameters else None,
            must_be_fresh=True,
            can_be_prefix=True,
            lifetime=lifetime,
        )
        return content

    def register_local_data_routes(self) -> None:
        for name, value in self.local_data.items():
            def make_handler(content):
                def handler(name, param, app_param):
                    self.app.put_data(name, content=content, freshness_period=10000)
                return handler
            self.app.route(name.rstrip('/'))(make_handler(str(value).encode()))
