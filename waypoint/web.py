"""Local web interface and newline-delimited run events."""

import argparse
import asyncio
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from openai import OpenAIError
from playwright.async_api import Error as PlaywrightError

from .agent import run
from .browser import NavigationError
from .demo import GOAL, START_URL

UI = Path(__file__).with_name("ui")
STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
RUN_LOCK = threading.Lock()


def parse_request(data):
    if not isinstance(data, dict):
        raise ValueError("Enter a goal and start URL.")
    demo = data.get("demo") is True
    goal = GOAL if demo else data.get("goal")
    url = START_URL if demo else data.get("url")
    steps = data.get("steps", 10)
    if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 1500:
        raise ValueError("The goal must be between 1 and 1,500 characters.")
    if not isinstance(url, str) or not 1 <= len(url.strip()) <= 2048:
        raise ValueError("Enter a start URL of at most 2,048 characters.")
    if type(steps) is not int or not 1 <= steps <= 16:
        raise ValueError("The page limit must be between 1 and 16.")
    return goal.strip(), url.strip(), steps, demo


class Handler(BaseHTTPRequestHandler):
    def valid_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.valid_host() or self.path not in STATIC:
            self.send_error(404)
            return
        name, mime = STATIC[self.path]
        body = (UI / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        # The custom header makes cross-origin browser requests preflight. This server offers no CORS.
        if not self.valid_host() or self.path != "/run" or self.headers.get("X-Waypoint") != "run":
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 32_768:
                raise ValueError("Invalid request size.")
            args = parse_request(json.loads(self.rfile.read(length)))
        except (ValueError, UnicodeDecodeError) as error:
            self.send_error(400, str(error))
            return
        if not RUN_LOCK.acquire(blocking=False):
            self.send_error(409, "Another run is active.")
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.stream_run(args)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            RUN_LOCK.release()

    def stream_run(self, args):
        def emit(kind, title, **fields):
            body = json.dumps({"kind": kind, "title": title, **fields}, ensure_ascii=False)
            self.wfile.write((body + "\n").encode())
            self.wfile.flush()

        try:
            if not args[3] and not os.environ.get("OPENAI_API_KEY"):
                raise NavigationError("Set OPENAI_API_KEY before starting a live research run.")
            state = asyncio.run(run(*args, os.getenv("WAYPOINT_MODEL", "gpt-4.1-mini"), emit))
        except (BrokenPipeError, ConnectionResetError):
            raise
        except (NavigationError, TimeoutError, PlaywrightError, OpenAIError) as error:
            if isinstance(error, NavigationError):
                detail = str(error)
            elif isinstance(error, TimeoutError):
                detail = "The run reached its three-minute time limit."
            elif isinstance(error, PlaywrightError):
                detail = "Chromium could not start. Run python -m playwright install chromium and check browser dependencies."
            else:
                detail = "The model API could not start. Check the API key and model settings."
            emit("result", "Run blocked", status="blocked", detail=detail)
        except Exception:
            logging.exception("Unexpected run error")
            emit("result", "Run blocked", status="blocked", detail="An unexpected error ended the run. See the terminal log.")
        else:
            status = state["status"]
            emit("result", "Goal achieved" if status == "achieved" else "Goal incomplete",
                 status=status, detail=state["detail"], answer=state.get("candidate", "") if status == "achieved" else "",
                 sources=state.get("sources", []), steps=state["steps"], failures=len(state["issues"]))


def main():
    parser = argparse.ArgumentParser(description="Start the local Waypoint dashboard.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"Waypoint is running at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
