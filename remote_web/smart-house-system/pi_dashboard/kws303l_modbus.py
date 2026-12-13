"""Pure-pyserial Modbus RTU (FC03) reader for TAXNELE KWS-303L over USB-to-RS485."""

import struct
import threading
import time
from typing import Any, Dict, List, Optional

import serial


def modbus_crc16(data: bytes) -> int:
    """Compute standard Modbus RTU CRC-16 (poly 0xA001, init 0xFFFF)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


def build_read_holding_frame(slave_id: int, start_addr: int, count: int) -> bytes:
    """Build Modbus RTU Read Holding Registers (0x03) request frame."""
    payload = struct.pack(">BBHH", slave_id, 0x03, start_addr, count)
    crc = modbus_crc16(payload)
    return payload + struct.pack("<H", crc)


def parse_read_holding_response(
    frame: bytes, expected_slave: int, expected_count: int
) -> Optional[List[int]]:
    """Validate CRC and extract big-endian 16-bit register values."""
    expected_bytes = 5 + expected_count * 2
    if len(frame) < expected_bytes:
        return None
    frame = frame[:expected_bytes]
    body, crc_bytes = frame[:-2], frame[-2:]
    if struct.unpack("<H", crc_bytes)[0] != modbus_crc16(body):
        return None
    slave, fc, byte_count = struct.unpack(">BBB", body[:3])
    if slave != expected_slave or fc != 0x03 or byte_count != expected_count * 2:
        return None
    return list(struct.unpack(f">{expected_count}H", body[3:]))


class KWS303LReader:
    """Background Modbus RTU poller for TAXNELE KWS-303L."""

    def __init__(self, cfg: Dict[str, Any], demo: bool = False):
        self.cfg = cfg
        self.demo = demo
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ser: Optional[serial.Serial] = None

        self._data: Dict[str, Any] = {
            "voltage": 0.0,
            "current": 0.0,
            "power": 0.0,
            "power_factor": 0.0,
            "frequency": 0.0,
            "energy_kwh": 0.0,
            "temperature": 0.0,
            "relay_state": 0,
        }
        self._last_ok: float = 0.0
        self._last_error: str = ""

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="kws303l-modbus", daemon=True)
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
            stale_after = float(self.cfg.get("stale_after_sec", 8.0))
            online = self.demo or (self._last_ok > 0 and (now - self._last_ok) <= stale_after)
            return {
                "online": online,
                "mode": "demo" if self.demo else "live",
                "port": self.cfg.get("port", "/dev/ttyUSB0"),
                "last_update": self._last_ok,
                "error": "" if online else self._last_error,
                **self._data,
            }

    def _open_serial(self) -> Optional[serial.Serial]:
        parity_map = {
            "N": serial.PARITY_NONE,
            "E": serial.PARITY_EVEN,
            "O": serial.PARITY_ODD,
        }
        parity = parity_map.get(str(self.cfg.get("parity", "N")).upper(), serial.PARITY_NONE)
        try:
            return serial.Serial(
                port=self.cfg.get("port", "/dev/ttyUSB0"),
                baudrate=int(self.cfg.get("baudrate", 9600)),
                bytesize=serial.EIGHTBITS,
                parity=parity,
                stopbits=int(self.cfg.get("stopbits", 1)),
                timeout=float(self.cfg.get("timeout", 0.6)),
            )
        except Exception as exc:
            with self._lock:
                self._last_error = f"RS485 open failed: {exc}"
            return None

    def _read_registers(self, start_addr: int, count: int) -> Optional[List[int]]:
        if not self._ser or not self._ser.is_open:
            return None
        slave_id = int(self.cfg.get("slave_id", 1))
        req = build_read_holding_frame(slave_id, start_addr, count)
        expected_len = 5 + count * 2
        self._ser.reset_input_buffer()
        self._ser.write(req)
        self._ser.flush()
        resp = self._ser.read(expected_len)
        return parse_read_holding_response(resp, slave_id, count)

    def _poll_once(self) -> bool:
        reg_map: Dict[str, Dict[str, Any]] = self.cfg.get("registers", {})
        if not reg_map:
            return False

        # Read contiguous block covering all configured registers in one transaction
        min_addr = min(int(r["addr"]) for r in reg_map.values())
        max_end = max(int(r["addr"]) + int(r.get("words", 1)) for r in reg_map.values())
        total_words = max_end - min_addr

        regs = self._read_registers(min_addr, total_words)
        if regs is None:
            # Fallback: read each register individually (some KWS-303L units reject wide block reads)
            parsed: Dict[str, Any] = {}
            any_ok = False
            for key, spec in reg_map.items():
                addr = int(spec["addr"])
                words = int(spec.get("words", 1))
                scale = float(spec.get("scale", 1.0))
                vals = self._read_registers(addr, words)
                if vals is not None:
                    raw = vals[0] if words == 1 else ((vals[0] << 16) | vals[1])
                    parsed[key] = int(raw) if key == "relay_state" else round(raw / scale, 3)
                    any_ok = True
                time.sleep(0.05)
            if not any_ok:
                with self._lock:
                    self._last_error = "No valid Modbus response (check A/B wiring, baud, slave ID)"
                return False
            with self._lock:
                self._data.update(parsed)
                self._last_ok = time.time()
                self._last_error = ""
            return True

        parsed = {}
        for key, spec in reg_map.items():
            idx = int(spec["addr"]) - min_addr
            words = int(spec.get("words", 1))
            scale = float(spec.get("scale", 1.0))
            raw = regs[idx] if words == 1 else ((regs[idx] << 16) | regs[idx + 1])
            parsed[key] = int(raw) if key == "relay_state" else round(raw / scale, 3)

        with self._lock:
            self._data.update(parsed)
            self._last_ok = time.time()
            self._last_error = ""
        return True

    def _run(self) -> None:
        interval = float(self.cfg.get("poll_interval_sec", 2.0))
        tick = 0
        while not self._stop.is_set():
            if self.demo:
                tick += 1
                with self._lock:
                    self._data.update(
                        {
                            "voltage": round(239.4 + (tick % 5) * 0.2, 1),
                            "current": round(0.42 + (tick % 3) * 0.03, 3),
                            "power": round(98.5 + (tick % 4) * 3.2, 1),
                            "power_factor": 0.96,
                            "frequency": 50.0,
                            "energy_kwh": round(12.45 + tick * 0.001, 3),
                            "temperature": 31.0,
                            "relay_state": 1,
                        }
                    )
                    self._last_ok = time.time()
                self._stop.wait(interval)
                continue

            if self._ser is None or not self._ser.is_open:
                self._ser = self._open_serial()
                if self._ser is None:
                    self._stop.wait(3.0)
                    continue

            try:
                self._poll_once()
            except Exception as exc:
                with self._lock:
                    self._last_error = f"RS485 read error: {exc}"
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None

            self._stop.wait(interval)
