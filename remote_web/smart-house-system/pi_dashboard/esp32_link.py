"""ESP32 UART2 JSON telemetry listener and command sender (/dev/serial0 @ 115200)."""

import json
import threading
import time
from typing import Any, Dict, Optional

import serial


class ESP32Link:
    """Thread-safe UART JSON link to ESP32 master controller."""

    def __init__(self, cfg: Dict[str, Any], demo: bool = False):
        self.cfg = cfg
        self.demo = demo
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ser: Optional[serial.Serial] = None

        self._state: Dict[str, Any] = {
            "temp": 0.0,
            "hum": 0.0,
            "ldr": 0,
            "ir": 0,
            "dc_v": 0.0,
            "dc_a": 0.0,
            "downlight": 0,
            "lamp": 0,
            "bulb": 0,
            "fan": 0,
            "door1": 0,
            "door2": 0,
        }
        self._last_ok: float = 0.0
        self._last_error: str = ""
        self._demo_door2_until: float = 0.0

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="esp32-uart", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._ser and self._ser.is_open:
            try:
                self._ser.close()
            except Exception:
                pass

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            now = time.time()
            stale_after = float(self.cfg.get("stale_after_sec", 5.0))
            online = self.demo or (self._last_ok > 0 and (now - self._last_ok) <= stale_after)
            dc_w = round(float(self._state["dc_v"]) * float(self._state["dc_a"]), 2)
            return {
                "online": online,
                "mode": "demo" if self.demo else "live",
                "port": self.cfg.get("port", "/dev/serial0"),
                "last_update": self._last_ok,
                "error": "" if online else self._last_error,
                "dc_w": dc_w,
                **self._state,
            }

    def set_outputs(
        self,
        downlight: Optional[int] = None,
        lamp: Optional[int] = None,
        bulb: Optional[int] = None,
        fan: Optional[int] = None,
    ) -> bool:
        with self._lock:
            payload = {
                "cmd": "set",
                "downlight": int(self._state["downlight"] if downlight is None else (1 if downlight else 0)),
                "lamp": int(self._state["lamp"] if lamp is None else (1 if lamp else 0)),
                "bulb": int(self._state["bulb"] if bulb is None else (1 if bulb else 0)),
                "fan": int(self._state["fan"] if fan is None else (1 if fan else 0)),
            }
            # Optimistic local update for snappy touchscreen response
            self._state["downlight"] = payload["downlight"]
            self._state["lamp"] = payload["lamp"]
            self._state["bulb"] = payload["bulb"]
            self._state["fan"] = payload["fan"]

        if self.demo:
            return True
        return self._send_json(payload)

    def unlock_door2(self) -> bool:
        if self.demo:
            with self._lock:
                self._state["door2"] = 1
                self._demo_door2_until = time.time() + 5.0
            return True
        ok = self._send_json({"cmd": "unlock_door2"})
        if ok:
            with self._lock:
                self._state["door2"] = 1
        return ok

    def _send_json(self, payload: Dict[str, Any]) -> bool:
        line = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        with self._write_lock:
            if not self._ser or not self._ser.is_open:
                with self._lock:
                    self._last_error = "ESP32 UART not connected"
                return False
            try:
                self._ser.write(line)
                self._ser.flush()
                return True
            except Exception as exc:
                with self._lock:
                    self._last_error = f"UART write error: {exc}"
                return False

    def _open_serial(self) -> Optional[serial.Serial]:
        try:
            return serial.Serial(
                port=self.cfg.get("port", "/dev/serial0"),
                baudrate=int(self.cfg.get("baudrate", 115200)),
                timeout=float(self.cfg.get("timeout", 1.0)),
            )
        except Exception as exc:
            with self._lock:
                self._last_error = f"UART open failed: {exc}"
            return None

    def _run(self) -> None:
        tick = 0
        while not self._stop.is_set():
            if self.demo:
                tick += 1
                now = time.time()
                with self._lock:
                    if self._demo_door2_until > 0 and now >= self._demo_door2_until:
                        self._state["door2"] = 0
                        self._demo_door2_until = 0.0
                    base_a = 0.25 + (0.35 if self._state["fan"] else 0.0)
                    self._state.update(
                        {
                            "temp": round(28.2 + (tick % 4) * 0.1, 1),
                            "hum": round(64.0 + (tick % 3) * 0.5, 1),
                            "ldr": 1450 + (tick % 5) * 20,
                            "ir": 1 if (tick % 7 == 0) else 0,
                            "dc_v": round(12.04 - (0.06 if self._state["fan"] else 0.0), 2),
                            "dc_a": round(base_a, 2),
                        }
                    )
                    self._last_ok = now
                self._stop.wait(1.0)
                continue

            if self._ser is None or not self._ser.is_open:
                self._ser = self._open_serial()
                if self._ser is None:
                    self._stop.wait(2.5)
                    continue

            try:
                raw = self._ser.readline()
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="ignore").strip()
                if not line.startswith("{"):
                    continue
                data = json.loads(line)
                if not isinstance(data, dict):
                    continue
                with self._lock:
                    for key in self._state:
                        if key in data:
                            self._state[key] = data[key]
                    self._last_ok = time.time()
                    self._last_error = ""
            except json.JSONDecodeError:
                continue
            except Exception as exc:
                with self._lock:
                    self._last_error = f"UART read error: {exc}"
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None
                self._stop.wait(2.0)
