#!/usr/bin/env python3
"""
Simple HTTP server for Sentinel web frontend.
Serves static files and handles CORS for WebSocket connections.
"""

import http.server
import socketserver
import os
import sys
from pathlib import Path

PORT = 8000


class CORSRequestHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP request handler with CORS support."""

    def end_headers(self):
        """Add CORS headers to responses."""
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_OPTIONS(self):
        """Handle OPTIONS requests."""
        self.send_response(200)
        self.end_headers()

    def log_message(self, format, *args):
        """Log requests in a friendlier format."""
        print(f"[{self.client_address[0]}] {format % args}")


if __name__ == "__main__":
    # Change to web directory
    web_dir = Path(__file__).parent
    os.chdir(web_dir)

    # Create server
    with socketserver.TCPServer(("", PORT), CORSRequestHandler) as httpd:
        print(f"🌐 Sentinel Web Frontend")
        print(f"   Server running at http://localhost:{PORT}")
        print(f"   Serving files from {web_dir.absolute()}")
        print(f"   Press Ctrl+C to stop\n")

        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n\n👋 Server stopped.")
            sys.exit(0)
