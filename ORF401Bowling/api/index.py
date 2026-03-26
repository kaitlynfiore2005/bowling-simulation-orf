from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse

from app import application


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        status_holder: list[str] = []
        headers_holder: list[list[tuple[str, str]]] = []

        def start_response(status: str, headers: list[tuple[str, str]]) -> None:
            status_holder.append(status)
            headers_holder.append(headers)

        body = b"".join(application({"QUERY_STRING": parsed.query}, start_response))

        status_code = int(status_holder[0].split()[0]) if status_holder else 200
        self.send_response(status_code)
        for key, value in headers_holder[0]:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

