"""
server.py — DEPOT//OS Tatu Warehouse Management System
Pure Python HTTP server — zero external dependencies.
Run: python server.py
"""
import os
import sys
import json
import mimetypes
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from api.config import HOST, PORT
from api.database import init_db
from api.auth import get_token_from_request, get_session, purge_expired_sessions
from api.handlers.auth_handler          import handle as handle_auth
from api.handlers.employee_portal_handler import handle as handle_portal
from api.handlers.dashboard_handler    import handle as handle_dashboard
from api.handlers.inventory_handler    import handle as handle_inventory
from api.handlers.other_handler import (
    handle_tracking, handle_orders, handle_receipts,
    handle_employees, handle_attendance, handle_payroll,
    handle_suppliers, handle_reports
)

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')


class TatuHandler(BaseHTTPRequestHandler):

    # Silence default request logging (we log our own)
    def log_message(self, format, *args):
        pass

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,PATCH,DELETE,OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Access-Control-Allow-Credentials', 'true')
        self.end_headers()

    def do_GET(self):    self._route()
    def do_POST(self):   self._route()
    def do_PATCH(self):  self._route()
    def do_DELETE(self): self._route()

    def _route(self):
        parsed = urlparse(self.path)
        path   = parsed.path.rstrip('/')
        method = self.command
        parts  = [p for p in path.split('/') if p]  # ['api','inventory','abc']

        # ── API routes ───────────────────────────────────────
        if parts and parts[0] == 'api':
            resource = parts[1] if len(parts) > 1 else ''
            session  = self._get_session()

            # Public routes — no auth needed
            if resource == 'auth':
                return handle_auth(self, method, parts, session)

            # Protected routes
            routes = {
                'portal':    handle_portal,
                'dashboard': handle_dashboard,
                'inventory': handle_inventory,
                'tracking':  handle_tracking,
                'orders':    handle_orders,
                'receipts':  handle_receipts,
                'employees': handle_employees,
                'attendance':handle_attendance,
                'payroll':   handle_payroll,
                'suppliers': handle_suppliers,
                'reports':   handle_reports,
            }

            handler_fn = routes.get(resource)
            if handler_fn:
                return handler_fn(self, method, parts, session)

            return self._json_error(f"Endpoint '{resource}' not found", 404)

        # ── Static file routes ───────────────────────────────
        self._serve_static(path)

    def _serve_static(self, path):
        """Serve static files — HTML, CSS, JS."""
        if path == '' or path == '/':
            # Admin must be logged in — redirect to login if not
            return self._serve_file(os.path.join(STATIC_DIR, 'login.html'))

        # Map paths to files
        if path == '/admin' or path == '/admin/':
            return self._serve_file(os.path.join(STATIC_DIR, 'index.html'))

        if path == '/employee' or path == '/employee/':
            return self._serve_file(os.path.join(STATIC_DIR, 'employee', 'index.html'))

        # Direct file request
        file_path = os.path.join(STATIC_DIR, path.lstrip('/'))
        self._serve_file(file_path)

    def _serve_file(self, file_path):
        if not os.path.isfile(file_path):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'404 Not Found')
            return

        mime, _ = mimetypes.guess_type(file_path)
        mime    = mime or 'application/octet-stream'

        with open(file_path, 'rb') as f:
            content = f.read()

        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _get_session(self):
        token = get_token_from_request(self)
        return get_session(token) if token else None

    def _json_error(self, message, code=400):
        body = json.dumps({'success': False, 'error': message}).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run():
    print("=" * 55)
    print("  DEPOT//OS — Tatu Warehouse Management System")
    print("=" * 55)

    # Initialise database + seed admin
    init_db()
    purge_expired_sessions()

    print(f"\n  Server : http://localhost:{PORT}")
    print(f"  Admin  : http://localhost:{PORT}/admin")
    print(f"  Portal : http://localhost:{PORT}/employee")
    print(f"  DB     : SQLite (auto-created)")
    print("\n  Press CTRL+C to stop\n")

    server = HTTPServer((HOST, PORT), TatuHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Server stopped.")
        server.server_close()


if __name__ == '__main__':
    run()