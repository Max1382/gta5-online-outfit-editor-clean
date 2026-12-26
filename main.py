"""Local web server for the standalone GTA saved outfit slots page."""
from __future__ import annotations

import argparse
import ipaddress
import os
import sys
import threading
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, redirect, request, send_from_directory
from waitress import serve

from core.classes.ps4debug import (
    PS4DebugError,
    inspect_saved_outfits,
    replace_native_outfit_values,
    save_native_outfit,
)


RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
HOST = "127.0.0.1"
DEFAULT_PORT = 1382
SERVICE_NAME = "max1382-outfit-slots"
OUTFIT_PAGE = "outfit-slots.html"
app = Flask(__name__)
PS4_LOCK = threading.Lock()


def _port() -> int:
    try:
        value = int(os.environ.get("OUTFIT_SLOTS_PORT", str(DEFAULT_PORT)))
    except ValueError as exc:
        raise ValueError("OUTFIT_SLOTS_PORT must be a number.") from exc
    if not 1 <= value <= 65535:
        raise ValueError("OUTFIT_SLOTS_PORT must be from 1 to 65535.")
    return value


def _body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("Send the outfit request as a JSON object.")
    return body


def _host(body: dict) -> str:
    value = body.get("host", "")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Enter the PS4 private IPv4 address.")
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError as exc:
        raise ValueError("Enter a valid PS4 private IPv4 address.") from exc
    if address.version != 4 or not address.is_private or address.is_loopback:
        raise ValueError("Use the PS4's private IPv4 address on your local network.")
    return str(address)


def _busy_response():
    return jsonify({"error": "Another PS4 outfit request is running. Wait for it to finish and retry."}), 409


@app.get("/health")
def health():
    return jsonify({"service": SERVICE_NAME, "version": 1})


@app.get("/")
def home():
    return redirect("/outfit-slots")


@app.get("/outfit-slots")
def outfit_slots_page():
    return send_from_directory(RESOURCE_ROOT, OUTFIT_PAGE)


@app.get("/gta-chalet-font.css")
def gta_chalet_font():
    return send_from_directory(RESOURCE_ROOT, "gta-chalet-font.css")


@app.post("/ps4/read-outfit-slots")
def read_outfit_slots():
    try:
        host = _host(_body())
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not PS4_LOCK.acquire(blocking=False):
        return _busy_response()
    try:
        return jsonify(inspect_saved_outfits(host))
    except PS4DebugError as exc:
        return jsonify({"error": str(exc)}), 409
    except (OSError, TimeoutError, ValueError) as exc:
        return jsonify({"error": f"Could not read GTA native saved outfits from ps4debug-NG port 744: {exc}"}), 502
    finally:
        PS4_LOCK.release()


@app.post("/ps4/save-outfit-slot")
def save_outfit_slot():
    try:
        body = _body()
        host = _host(body)
        expected_pid = body.get("expected_pid")
        if expected_pid is not None and (isinstance(expected_pid, bool)
                                         or not isinstance(expected_pid, int) or expected_pid <= 0):
            raise ValueError("The expected GTA PID must be a positive whole number.")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not PS4_LOCK.acquire(blocking=False):
        return _busy_response()
    try:
        result = save_native_outfit(
            host, body.get("name", "Max 1382"), body.get("values"), expected_pid, body.get("slot")
        )
        return jsonify(result)
    except PS4DebugError as exc:
        return jsonify({"error": str(exc)}), 409
    except (OSError, TimeoutError, ValueError) as exc:
        return jsonify({"error": f"Could not save the native GTA outfit through ps4debug-NG port 744: {exc}"}), 502
    finally:
        PS4_LOCK.release()


@app.post("/ps4/replace-saved-outfit-values")
def replace_outfit_slot():
    try:
        body = _body()
        host = _host(body)
        expected_pid = body.get("expected_pid")
        if expected_pid is not None and (isinstance(expected_pid, bool)
                                         or not isinstance(expected_pid, int) or expected_pid <= 0):
            raise ValueError("The expected GTA PID must be a positive whole number.")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not PS4_LOCK.acquire(blocking=False):
        return _busy_response()
    try:
        result = replace_native_outfit_values(
            host,
            body.get("slot"),
            body.get("expected_name"),
            body.get("expected_values"),
            body.get("values"),
            expected_pid,
            body.get("name"),
        )
        return jsonify(result)
    except PS4DebugError as exc:
        return jsonify({"error": str(exc)}), 409
    except (OSError, TimeoutError, ValueError) as exc:
        return jsonify({"error": f"Could not update the native GTA outfit through ps4debug-NG port 744: {exc}"}), 502
    finally:
        PS4_LOCK.release()


def main() -> int:
    parser = argparse.ArgumentParser(description="Max 1382 GTA saved outfit slots")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page automatically")
    args = parser.parse_args()
    try:
        port = _port()
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    url = f"http://{HOST}:{port}/outfit-slots"
    if not args.no_browser:
        timer = threading.Timer(1.0, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()
    print(f"Max 1382 GTA Outfit Slots running at {url}")
    print("Close this window to stop the local server.")
    serve(app, host=HOST, port=port, threads=8)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
