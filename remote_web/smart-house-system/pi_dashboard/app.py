#!/usr/bin/env python3
"""Offline/Hybrid Raspberry Pi HMI Server for Smart House + C-TeCH Energy Agent."""

import argparse
import json
import signal
import sys
import time
from pathlib import Path
from typing import Any, Dict

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory

from esp32_link import ESP32Link
from kws303l_modbus import KWS303LReader
from sheets_sync import HybridSheetBridge

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
CTECH_DIR = BASE_DIR / "ctech"
DATA_DIR = BASE_DIR / "data"


def load_config(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def create_app(cfg: Dict[str, Any], demo: bool = False) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )

    esp32 = ESP32Link(cfg.get("esp32", {}), demo=demo)
    meter = KWS303LReader(cfg.get("kws303l", {}), demo=demo)
    sheets = HybridSheetBridge(
        cfg.get("google_sheets", {}),
        esp32_link=esp32,
        kws_reader=meter,
        data_dir=DATA_DIR,
        demo=demo,
    )

    esp32.start()
    meter.start()
    sheets.start()

    app.config["ESP32_LINK"] = esp32
    app.config["KWS303L_READER"] = meter
    app.config["SHEETS_BRIDGE"] = sheets

    # 7-inch Touchscreen HMI (default kiosk view)
    @app.route("/")
    def index():
        return render_template("index.html", demo=demo)

    # Lecturer's C-TeCH Energy Agent Dashboard (bridged to ESP32 + KWS-303L + Google Sheets)
    @app.route("/ctech")
    def ctech_redirect():
        return redirect("/ctech/")

    @app.route("/ctech/")
    def ctech_index():
        return send_from_directory(str(CTECH_DIR), "index.html")

    @app.route("/ctech/ridz/<path:filename>")
    def ctech_ridz(filename: str):
        return send_from_directory(str(CTECH_DIR / "ridz"), filename)

    # Local HMI REST API
    @app.route("/api/state", methods=["GET"])
    def api_state():
        return jsonify(
            {
                "timestamp": time.time(),
                "demo": demo,
                "esp32": esp32.get_snapshot(),
                "ac": meter.get_snapshot(),
                "sheets": sheets.get_status(),
            }
        )

    @app.route("/api/control", methods=["POST"])
    def api_control():
        body = request.get_json(silent=True) or {}
        ok = esp32.set_outputs(
            downlight=body.get("downlight"),
            lamp=body.get("lamp"),
            bulb=body.get("bulb"),
            fan=body.get("fan"),
        )
        sheets.notify_local_output_change()
        return jsonify({"ok": ok, "esp32": esp32.get_snapshot()}), (200 if ok else 503)

    @app.route("/api/unlock_door2", methods=["POST"])
    def api_unlock_door2():
        ok = esp32.unlock_door2()
        sheets.notify_local_output_change()
        return jsonify({"ok": ok, "esp32": esp32.get_snapshot()}), (200 if ok else 503)

    # C-TeCH Energy Agent MCP Sheet Bridge API
    @app.route("/api/sheet/get", methods=["GET"])
    def api_sheet_get():
        a1_range = request.args.get("range", "Live!A2:K2")
        return jsonify({"range": a1_range, "values": sheets.get_values(a1_range)})

    @app.route("/api/sheet/update", methods=["POST"])
    def api_sheet_update():
        body = request.get_json(silent=True) or {}
        a1_range = str(body.get("range", ""))
        values = body.get("values", [])
        ok = sheets.update_values(a1_range, values)
        return jsonify({"ok": ok, "range": a1_range})

    return app


def main() -> int:
    parser = argparse.ArgumentParser(description="Smart House + C-TeCH Energy Agent Pi HMI")
    parser.add_argument("--config", default=str(CONFIG_PATH), help="Path to config.json")
    parser.add_argument("--demo", action="store_true", help="Run with simulated sensor/meter data")
    parser.add_argument("--port", type=int, default=None, help="Override HTTP port")
    args = parser.parse_args()

    cfg = load_config(Path(args.config))
    server_cfg = cfg.get("server", {})
    host = server_cfg.get("host", "0.0.0.0")
    port = args.port or int(server_cfg.get("port", 5000))

    app = create_app(cfg, demo=args.demo)

    def _shutdown(*_args):
        app.config["SHEETS_BRIDGE"].stop()
        app.config["ESP32_LINK"].stop()
        app.config["KWS303L_READER"].stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    mode = "DEMO" if args.demo else "LIVE"
    print(f"[Smart House HMI] Starting in {mode} mode at http://{host}:{port}")
    print(f"[Smart House HMI] 7-inch HMI: http://{host}:{port}/  |  C-TeCH Agent: http://{host}:{port}/ctech/")
    app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
