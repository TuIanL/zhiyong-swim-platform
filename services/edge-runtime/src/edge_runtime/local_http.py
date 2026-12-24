from http.server import HTTPServer
from select import select
from socket import SHUT_RDWR
from threading import Lock, Thread
from time import monotonic


_busy_body = b'{"error":"server_busy"}'
_busy_response = (
    b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n"
    b"Content-Type: application/json\r\nCache-Control: no-store\r\n"
    + f"Content-Length: {len(_busy_body)}\r\n\r\n".encode("ascii")
    + _busy_body
)


class BoundedHTTPServer(HTTPServer):
    """Run a bounded number of socket handlers with no user-space queue."""

    request_queue_size = 16

    def __init__(self, address, handler, *, max_handlers):
        self.max_handlers = max_handlers
        self._handlers = {}
        self._handlers_lock = Lock()
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        with self._handlers_lock:
            if len(self._handlers) < self.max_handlers:
                thread = Thread(target=self._serve_request, args=(request, client_address), name="edge-http-request")
                self._handlers[request] = thread
                try:
                    thread.start()
                except RuntimeError:
                    del self._handlers[request]
                else:
                    return
        try:
            request.settimeout(0.02)
            request.sendall(_busy_response)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)

    def _serve_request(self, request, client_address):
        try:
            self.finish_request(request, client_address)
        except OSError:
            # A client may leave before receiving even the response headers.
            pass
        except Exception:
            self.handle_error(request, client_address)
        finally:
            try:
                self.shutdown_request(request)
            finally:
                with self._handlers_lock:
                    del self._handlers[request]

    def server_close(self):
        super().server_close()
        with self._handlers_lock:
            active = tuple(self._handlers.items())
        for request, _ in active:
            try:
                request.shutdown(SHUT_RDWR)
            except OSError:
                pass
        for _, thread in active:
            thread.join()


def send_stream_chunk(connection, data, deadline, stopping):
    """Write a chunk on a nonblocking socket within its existing send budget."""
    pending = memoryview(data)
    while pending:
        if stopping():
            raise ConnectionError("service_stopping")
        budget = deadline - monotonic()
        if budget <= 0:
            raise TimeoutError("media_write_timeout")
        _, writable, _ = select([], [connection], [], min(budget, 0.1))
        if not writable:
            continue
        try:
            sent = connection.send(pending)
        except BlockingIOError:
            continue
        if not sent:
            raise ConnectionError("media_socket_closed")
        pending = pending[sent:]
