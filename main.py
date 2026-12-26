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
    inspect_console as inspect_ps4_console,
    inspect_saved_outfits,
    replace_native_outfit_values,
    save_native_outfit,
)
from core.classes.ps5debug import (
    _Client as PS5DebugClient,
    PS5DebugError,
    SUPPORTED_TITLE_IDS as PS5_SUPPORTED_TITLE_IDS,
    TARGET_VERSION as PS5_SUPPORTED_VERSION,
    inspect_saved_outfits as inspect_ps5_saved_outfits,
    replace_saved_outfit_values as replace_ps5_saved_outfit_values,
    supports_build as supports_ps5_build,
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
        raise ValueError("Enter the console private IPv4 address.")
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError as exc:
        raise ValueError("Enter a valid console private IPv4 address.") from exc
    if address.version != 4 or not address.is_private or address.is_loopback:
        raise ValueError("Use the console's private IPv4 address on your local network.")
    return str(address)


def _busy_response():
    return jsonify({"error": "Another console outfit request is running. Wait for it to finish and retry."}), 409


@app.get("/health")
def health():
    return jsonify({"service": SERVICE_NAME, "version": 1})


@app.post("/detect-console")
def detect_console():
    """Identify supported GTA builds at the two console IPs without writing memory."""
    try:
        body = _body()
        ps4_host = _host({"host": body.get("ps4_host", "192.168.0.85")})
        ps5_host = _host({"host": body.get("ps5_host", "192.168.0.24")})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not PS4_LOCK.acquire(blocking=False):
        return _busy_response()
    detected = []
    details = []
    try:
        try:
            console = inspect_ps4_console(ps4_host)
            gta = [row for row in console.get("game_processes", [])
                   if row.get("title_id") == "CUSA00411"]
            if gta:
                detected.append("ps4")
                details.append(f"PS4 GTA V found at {ps4_host} (CUSA00411)")
        except (PS4DebugError, OSError, TimeoutError) as exc:
            details.append(f"PS4 {ps4_host}: unavailable ({exc})")
        try:
            client = PS5DebugClient(ps5_host, connect_timeout=2)
            try:
                foreground = client.foreground()
            finally:
                client.close()
            title_id = foreground.get("title_id", "unknown")
            app_version = foreground.get("app_version", "unknown")
            if supports_ps5_build(title_id, app_version):
                detected.append("ps5")
                details.append(
                    f"PS5 GTA V Enhanced found at {ps5_host} ({title_id} {app_version})"
                )
            elif title_id in PS5_SUPPORTED_TITLE_IDS:
                details.append(
                    f"PS5 GTA V Enhanced was found at {ps5_host} ({title_id}), but build "
                    f"{app_version} is not supported by the outfit profile. "
                    f"Supported build: {PS5_SUPPORTED_VERSION}."
                )
            else:
                details.append(f"PS5 {ps5_host}: foreground app is {title_id}")
        except (PS5DebugError, OSError, TimeoutError) as exc:
            details.append(f"PS5 {ps5_host}: unavailable ({exc})")
        selected = detected[0] if detected else None
        return jsonify({"success": bool(selected), "console": selected,
                        "detected": detected, "details": details,
                        "message": ("Detected " + ", ".join(detected).upper() + "." if detected
                                    else "No supported GTA process was detected. Check both IPs and port 744.")})
    finally:
        PS4_LOCK.release()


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


@app.post("/ps5/read-outfit-slots")
def read_ps5_outfit_slots():
    try:
        body = _body()
        host = _host(body)
        # The PS5 layout is currently anchored by the user's confirmed probe
        # outfit. Keep this internal so normal slot discovery needs no name entry.
        marker_name = body.get("marker_name", "Max1382Probe")
        marker_slot = body.get("marker_slot", 0)
        if isinstance(marker_slot, str) and marker_slot.strip().isdigit():
            marker_slot = int(marker_slot.strip())
        if isinstance(marker_slot, bool) or not isinstance(marker_slot, int):
            raise ValueError("The built-in PS5 slot anchor is invalid. Use the supported build profile.")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not PS4_LOCK.acquire(blocking=False):
        return _busy_response()
    try:
        return jsonify(inspect_ps5_saved_outfits(host, marker_name, marker_slot))
    except PS5DebugError as exc:
        return jsonify({"error": str(exc)}), 409
    except (OSError, TimeoutError, ValueError) as exc:
        return jsonify({"error": f"Could not read candidate GTA outfit slots from ps5debug-NG port 744: {exc}"}), 502
    finally:
        PS4_LOCK.release()


@app.post("/ps5/save-outfit-slot")
def save_ps5_outfit_slot():
    try:
        body = _body()
        host = _host(body)
        marker_name = body.get("marker_name", "Max1382Probe")
        marker_slot = body.get("marker_slot", 0)
        target_slot = body.get("target_slot")
        if isinstance(marker_slot, str) and marker_slot.strip().isdigit():
            marker_slot = int(marker_slot.strip())
        if isinstance(target_slot, str) and target_slot.strip().isdigit():
            target_slot = int(target_slot.strip())
        if isinstance(marker_slot, bool) or not isinstance(marker_slot, int):
            raise ValueError("The built-in PS5 slot anchor is invalid. Read slots again.")
        if isinstance(target_slot, bool) or not isinstance(target_slot, int):
            raise ValueError("Enter a zero-based PS5 target slot number.")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not PS4_LOCK.acquire(blocking=False):
        return _busy_response()
    try:
        result = replace_ps5_saved_outfit_values(
            host, marker_name, marker_slot, target_slot,
            body.get("expected_name"), body.get("expected_values"),
            body.get("values"), body.get("name"),
        )
        return jsonify(result)
    except PS5DebugError as exc:
        return jsonify({"error": str(exc)}), 409
    except (OSError, TimeoutError, ValueError) as exc:
        return jsonify({"error": f"Could not update the PS5 GTA outfit in memory through ps5debug-NG port 744: {exc}"}), 502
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
