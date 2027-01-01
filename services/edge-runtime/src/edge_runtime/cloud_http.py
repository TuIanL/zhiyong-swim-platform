"""Isolated loopback HTTPS transport for the Cloud sync v1 control API."""

import http.client
import re
import socket
import ssl
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from threading import Event, Timer
from urllib.parse import urlencode

from .adapters import Response
from .db import canonical
from .protocol import ContractError, integer, parse, uuid_value


SYNC = "/api/v1/edge/sync"
MAX_BODY_BYTES = 512 * 1024


def retry_seconds(value):
    if value is None:
        return None
    if re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    try:
        date = parsedate_to_datetime(value)
        return max(0, (date - datetime.now(UTC)).total_seconds()) if date.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def interrupt(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class LoopbackCloudAdapter:
    def __init__(self, origin, scope, generation, token, ca_file):
        # An explicit numeric loopback origin bypasses DNS, proxies and redirects.
        match = re.fullmatch(r"https://127\.0\.0\.1:([0-9]{1,5})", origin)
        if not match or not 1 <= int(match[1]) <= 65535:
            raise ValueError("isolated_cloud_origin_required")
        if not re.fullmatch(r"swim_edge_[A-Za-z0-9_-]{43}", token):
            raise ValueError("invalid_cloud_edge_credential")
        self.port = int(match[1])
        self.context = ssl.create_default_context(cafile=ca_file)
        self.scope = tuple(uuid_value(value) for value in scope)
        if len(self.scope) != 3:
            raise ValueError("invalid_cloud_scope")
        self.generation = integer(generation, 0)
        self._token = token
        self._verified = False
        self._closed = Event()

    def verify_node(self, timing):
        """Check the server-authenticated node before using its command stream."""
        self._verified = False
        status, raw, _ = self._exchange(
            "POST", "/api/v1/edge/heartbeat", b"{}", timing.connect, timing.request,
        )
        if status == 429 or status >= 500:
            raise TimeoutError("cloud_verification_unavailable")
        body = self._decode(raw)
        self._verified = (
            status == 200 and isinstance(body, dict) and body.get("edge_node_id") == self.scope[2]
        )
        return self._verified

    def binding(self):
        return (self.scope, self.generation) if self._verified and not self._closed.is_set() else None

    def close(self):
        self._closed.set()

    @staticmethod
    def _decode(raw):
        try:
            return parse(raw)
        except ContractError:
            return None

    def _exchange(self, method, path, data, connect_timeout, total_timeout, *, idempotency_key=None):
        if self._closed.is_set():
            raise TimeoutError("cloud_transport_closed")
        deadline = time.monotonic() + total_timeout
        connection = http.client.HTTPSConnection(
            "127.0.0.1", self.port, context=self.context, timeout=min(connect_timeout, total_timeout),
        )
        timer = None
        try:
            connection.connect()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("cloud_request_deadline")
            connection.sock.settimeout(remaining)
            timer = Timer(remaining, interrupt, args=(connection.sock,))
            timer.daemon = True
            timer.start()
            headers = {"Authorization": "Bearer " + self._token, "Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            if idempotency_key is not None:
                headers["Idempotency-Key"] = idempotency_key
            connection.request(method, path, body=data, headers=headers)
            with connection.getresponse() as response:
                raw = response.read(MAX_BODY_BYTES + 1)
                if time.monotonic() >= deadline:
                    raise TimeoutError("cloud_request_deadline")
                # read(amt) can return an incomplete fixed-length response without
                # raising. A valid-looking prefix must never stand in for a receipt.
                if len(raw) > MAX_BODY_BYTES or (response.length not in (None, 0)):
                    raise TimeoutError("cloud_response_incomplete_or_oversized")
                return response.status, raw, retry_seconds(response.getheader("Retry-After"))
        except (OSError, http.client.HTTPException):
            raise TimeoutError("cloud_transport_failed") from None
        finally:
            if timer is not None:
                timer.cancel()
            connection.close()

    def _call(self, request, method, path, data=None, *, raw_page=False):
        if self.binding() != (request.scope, request.credential_generation):
            raise TimeoutError("cloud_binding_changed")
        try:
            status, raw, retry_after = self._exchange(
                method, SYNC + path, data, request.connect_timeout, request.total_timeout,
            )
        except TimeoutError:
            self._verified = False
            raise
        body = raw if raw_page and status == 200 else self._decode(raw)
        return Response(request.request_id, request.scope, status, body, retry_after)

    def commands(self, request, after, through):
        params = {"after": after}
        if through is not None:
            params["through"] = through
        return self._call(request, "GET", "/commands?" + urlencode(params), raw_page=True)

    def ack(self, request, through):
        return self._call(request, "POST", "/command-acks", canonical({"through": through}).encode("utf-8"))

    def send(self, request, envelope):
        return self._call(request, "POST", "/events", envelope.encode("utf-8"))

    def reconcile(self, request, assignment_id):
        query = "" if assignment_id is None else "?" + urlencode({"assignment_id": uuid_value(assignment_id)})
        return self._call(request, "GET", "/reconcile" + query)
