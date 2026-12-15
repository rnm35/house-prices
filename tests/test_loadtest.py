import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from houseprices.loadtest import _percentile, step


class _Api(BaseHTTPRequestHandler):
    """Answers searches and estimates; similar sales are 'missing', to count as errors."""

    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        status = 404 if "similar-sales" in self.path else 200
        self.send_response(status)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"[]")

    def log_message(self, format: str, *args: object) -> None:
        pass


def test_percentile_picks_from_the_sorted_values():
    assert _percentile([5.0, 1.0, 3.0, 2.0, 4.0], 50) == 3.0
    assert _percentile([5.0, 1.0, 3.0, 2.0, 4.0], 95) == 5.0
    assert _percentile([], 95) == 0.0


def test_a_step_counts_requests_and_errors():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        summary = step(url, 2, 0.5, ids=[1, 2], searches=["dl14 0ja"])
    finally:
        server.shutdown()
    assert summary["visitors"] == 2
    assert summary["requests"] > 10
    assert 0 < summary["errors"] < summary["requests"]  # the similar-sales share
    assert summary["median_ms"] is not None
