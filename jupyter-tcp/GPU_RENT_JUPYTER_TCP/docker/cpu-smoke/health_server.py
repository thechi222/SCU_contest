"""CPU lifecycle probe; deliberately provides no shell, notebooks or uploads."""

from http.server import BaseHTTPRequestHandler, HTTPServer


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"status":"ok","runtime":"cpu-smoke"}\n'
        if self.path != '/health':
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


if __name__ == '__main__':
    # Container loopback only; Executor also uses network=none and no ports.
    HTTPServer(('127.0.0.1', 8080), HealthHandler).serve_forever()
