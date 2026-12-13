"""Hybrid Local Store + Google Sheets Bidirectional Sync for C-TeCH Energy Agent.

Maps Smart House physical ESP32 + KWS-303L hardware onto the C-TeCH Energy Agent
Google Sheet schema (Live!A2:K2, Trend!A2:K721, Relay!A2:G11, Schedule, Config, Users,
RelayLog, Hourly) while remaining 100% functional offline on the Raspberry Pi.
"""

import json
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import gspread
    from google.oauth2.service_account import Credentials
except ImportError:
    gspread = None
    Credentials = None

# Smart House hardware mapping onto C-TeCH 10-relay table (preserves R1..R10 sheet layout)
DEFAULT_RELAYS = [
    ["R1", "Lampu 1 (Downlight)", "Lampu", 0, "GPIO 18 · AC SSR CH1", "", 0],
    ["R2", "Lampu 2 (LED Long)",  "Lampu", 0, "GPIO 19 · AC SSR CH2", "", 0],
    ["R3", "Lampu 3 (Bulb)",      "Lampu", 0, "GPIO 23 · AC SSR CH3", "", 0],
    ["R4", "Lampu 4 (Spare)",     "Lampu", 0, "Spare",                "", 0],
    ["R5", "Lampu 5 (Spare)",     "Lampu", 0, "Spare",                "", 0],
    ["R6", "Kipas 1 (12V Fan)",   "Kipas", 0, "GPIO 25 · Mech Rly 1", "", 0],
    ["R7", "Kipas 2 (Spare)",     "Kipas", 0, "Spare",                "", 0],
    ["R8", "Kipas 3 (Spare)",     "Kipas", 0, "Spare",                "", 0],
    ["R9", "Soket 1 (Door 2 5s)", "Soket", 0, "GPIO 14 · Mag Lock 2", "", 0],
    ["R10","Soket 2 (Spare)",     "Soket", 0, "Spare",                "", 0],
]

# Maps relay row index (0-based) to ESP32 field name
RELAY_TO_ESP = {
    0: "downlight",
    1: "lamp",
    2: "bulb",
    5: "fan",
    8: "door2",
}


def now_stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def col_to_idx(col: str) -> int:
    idx = 0
    for ch in col.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def parse_a1_range(a1: str) -> Tuple[str, int, int, int, int]:
    """Parse 'Tab!A2:G11' -> (tab, r0, c0, r1, c1) with 0-based indices (row 2 -> r0=1)."""
    if "!" in a1:
        tab, cell_range = a1.split("!", 1)
    else:
        tab, cell_range = a1, "A1:Z100"
    tab = tab.strip().strip("'")
    m = re.match(r"^([A-Za-z]+)(\d+)(?::([A-Za-z]+)(\d+))?$", cell_range.strip())
    if not m:
        return tab, 0, 0, 999, 25
    c0 = col_to_idx(m.group(1))
    r0 = int(m.group(2)) - 1
    c1 = col_to_idx(m.group(3)) if m.group(3) else c0
    r1 = int(m.group(4)) - 1 if m.group(4) else r0
    return tab, r0, c0, r1, c1


class HybridSheetBridge:
    """Stores C-TeCH sheet tables locally and syncs bidirectionally to Google Sheets."""

    def __init__(
        self,
        cfg: Dict[str, Any],
        esp32_link: Any,
        kws_reader: Any,
        data_dir: Path,
        demo: bool = False,
    ):
        self.cfg = cfg or {}
        self.esp32 = esp32_link
        self.kws = kws_reader
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.store_path = self.data_dir / "ctech_store.json"
        self.demo = demo

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._gs_client = None
        self._gs_sheet = None
        self._apps_script_url: str = str(self.cfg.get("apps_script_url", "") or "").strip()
        self._sheets_connected = False
        self._sheets_error = ""
        self._last_sync = 0.0
        self._last_local_cmd_ts = 0.0

        self._store: Dict[str, List[List[Any]]] = self._load_store()

    def _load_store(self) -> Dict[str, List[List[Any]]]:
        default = {
            "Relay": [row[:] for row in DEFAULT_RELAYS],
            "Trend": [],
            "Hourly": [],
            "Schedule": [],
            "Config": [],
            "Users": [],
            "RelayLog": [],
        }
        if self.store_path.exists():
            try:
                loaded = json.loads(self.store_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for k, v in default.items():
                        if k not in loaded or not isinstance(loaded[k], list):
                            loaded[k] = v
                    if len(loaded["Relay"]) < 10:
                        loaded["Relay"] = [row[:] for row in DEFAULT_RELAYS]
                    return loaded
            except Exception:
                pass
        return default

    def _save_store(self) -> None:
        try:
            tmp = self.store_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._store, separators=(",", ":")), encoding="utf-8")
            tmp.replace(self.store_path)
        except Exception:
            pass

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="sheets-sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._save_store()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "enabled": bool(self.cfg.get("enabled", False)),
                "connected": self._sheets_connected,
                "spreadsheet_id": self.cfg.get("spreadsheet_id", ""),
                "last_sync": self._last_sync,
                "error": self._sheets_error,
            }

    def build_live_row(self) -> List[Any]:
        """Build 11-column C-TeCH Live!A2:K2 row from live KWS-303L + ESP32 data."""
        ac = self.kws.get_snapshot()
        esp = self.esp32.get_snapshot()
        ldr_raw = float(esp.get("ldr", 0) or 0)
        light_pct = round(max(0.0, min(100.0, (ldr_raw / 4095.0) * 100.0)), 1)
        return [
            now_stamp(),
            round(float(ac.get("voltage", 0.0)), 2),
            round(float(ac.get("current", 0.0)), 3),
            round(float(ac.get("power", 0.0)), 1),
            round(float(ac.get("energy_kwh", 0.0)), 3),
            round(float(ac.get("frequency", 0.0)), 2),
            round(float(ac.get("power_factor", 0.0)), 3),
            round(float(esp.get("temp", 0.0)), 1),
            round(float(esp.get("hum", 0.0)), 1),
            light_pct,
            int(esp.get("ir", 0) or 0),
        ]

    def _sync_relays_from_esp_locked(self) -> None:
        """Mirror actual ESP32 states into Relay rows R1, R2, R3, R6, R9."""
        esp = self.esp32.get_snapshot()
        for idx, field in RELAY_TO_ESP.items():
            val = 1 if int(esp.get(field, 0) or 0) == 1 else 0
            if self._store["Relay"][idx][3] != val:
                self._store["Relay"][idx][3] = val
                self._store["Relay"][idx][5] = now_stamp()

    def get_values(self, a1_range: str) -> List[List[Any]]:
        """Serve Google Sheets `get_values` calls for the local C-TeCH dashboard."""
        tab, r0, c0, r1, c1 = parse_a1_range(a1_range)
        with self._lock:
            if tab == "Live":
                return [self.build_live_row()[c0 : c1 + 1]]

            if tab == "Relay":
                self._sync_relays_from_esp_locked()

            rows = self._store.get(tab, [])
            # Sheet row 1 is header; stored lists start at sheet row 2 (index 0 -> row 2)
            start_idx = max(0, r0 - 1) if r0 >= 1 else 0
            end_idx = max(start_idx, r1 - 1) if r1 >= 1 else r1
            sliced = rows[start_idx : end_idx + 1]
            return [row[c0 : c1 + 1] for row in sliced]

    def update_values(self, a1_range: str, values: List[List[Any]]) -> bool:
        """Handle Google Sheets `update_values` calls from C-TeCH dashboard."""
        tab, r0, c0, _r1, _c1 = parse_a1_range(a1_range)
        esp_updates: Dict[str, int] = {}
        trigger_door2 = False

        with self._lock:
            if tab == "Relay":
                start_idx = max(0, r0 - 1)
                for offset, incoming in enumerate(values):
                    row_idx = start_idx + offset
                    if row_idx < 0 or row_idx >= len(self._store["Relay"]):
                        continue
                    row = self._store["Relay"][row_idx]
                    for j, cell in enumerate(incoming):
                        if cell is None:
                            continue
                        col = c0 + j
                        while len(row) <= col:
                            row.append("")
                        if col == 3:
                            state_val = 1 if str(cell).strip() in ("1", "true", "True", "ON") else 0
                            row[3] = state_val
                            if row_idx in RELAY_TO_ESP:
                                field = RELAY_TO_ESP[row_idx]
                                if field == "door2":
                                    if state_val == 1:
                                        trigger_door2 = True
                                else:
                                    esp_updates[field] = state_val
                        else:
                            row[col] = cell
                self._last_local_cmd_ts = time.time()
            else:
                table = self._store.setdefault(tab, [])
                start_idx = max(0, r0 - 1) if r0 >= 1 else 0
                for offset, incoming in enumerate(values):
                    row_idx = start_idx + offset
                    while len(table) <= row_idx:
                        table.append([])
                    row = table[row_idx]
                    for j, cell in enumerate(incoming):
                        if cell is None:
                            continue
                        col = c0 + j
                        while len(row) <= col:
                            row.append("")
                        row[col] = cell

            self._save_store()

        # Dispatch hardware commands to ESP32
        if esp_updates:
            self.esp32.set_outputs(**esp_updates)
        if trigger_door2:
            self.esp32.unlock_door2()
            self._schedule_door2_sheet_reset()

        # Mirror update to Google Sheets in background if connected
        if self._sheets_connected:
            threading.Thread(
                target=self._push_range_to_google,
                args=(tab, a1_range, values),
                daemon=True,
            ).start()
        return True

    def notify_local_output_change(self) -> None:
        """Called when 7-inch HMI changes outputs so Google Sheet stays synced."""
        with self._lock:
            self._sync_relays_from_esp_locked()
            self._last_local_cmd_ts = time.time()
            rows = [r[:] for r in self._store["Relay"]]
            self._save_store()

        if self._sheets_connected:
            threading.Thread(
                target=self._push_relays_to_google,
                args=(rows,),
                daemon=True,
            ).start()
        if int(rows[8][3] or 0) == 1:
            self._schedule_door2_sheet_reset()

    def _schedule_door2_sheet_reset(self) -> None:
        """Reset R9 (Door 2 5s unlock) back to 0 in local store + Google Sheet after 5.5s."""
        def _reset():
            time.sleep(5.5)
            ts = now_stamp()
            with self._lock:
                self._store["Relay"][8][3] = 0
                self._store["Relay"][8][5] = ts
                self._last_local_cmd_ts = time.time()
                note = self._store["Relay"][8][4]
                self._save_store()
            if self._sheets_connected:
                self._push_range_to_google("Relay", "Relay!D10:F10", [[0, note, ts]])

        threading.Thread(target=_reset, daemon=True).start()

    def _apps_get(self, a1_range: str) -> Optional[List[List[Any]]]:
        url = f"{self._apps_script_url}?range={urllib.parse.quote(a1_range)}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(data.get("error", "Apps Script GET failed"))
        return data.get("values", [])

    def _apps_post(self, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self._apps_script_url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(data.get("error", "Apps Script POST failed"))

    def _connect_google(self) -> bool:
        if self.demo or not self.cfg.get("enabled", False):
            return False

        # Mode 1: Free Google Apps Script Web App URL (no credit card / no JSON key)
        if self._apps_script_url:
            try:
                self._apps_get("Relay!A2:G11")
                with self._lock:
                    self._sheets_connected = True
                    self._last_sync = time.time()
                    self._sheets_error = ""
                return True
            except Exception as exc:
                with self._lock:
                    self._sheets_connected = False
                    self._sheets_error = f"Apps Script connect failed: {exc}"
                return False

        # Mode 2: Google Cloud Service Account JSON (optional)
        if gspread is None or Credentials is None:
            with self._lock:
                self._sheets_error = "Offline mode (set apps_script_url in config.json)"
            return False

        cred_file = Path(self.cfg.get("credentials_file", "service_account.json"))
        if not cred_file.is_absolute():
            cred_file = self.data_dir.parent / cred_file
        if not cred_file.exists():
            with self._lock:
                self._sheets_error = "Offline mode (set apps_script_url in config.json)"
            return False

        try:
            scopes = ["https://www.googleapis.com/auth/spreadsheets"]
            creds = Credentials.from_service_account_file(str(cred_file), scopes=scopes)
            self._gs_client = gspread.authorize(creds)
            self._gs_sheet = self._gs_client.open_by_key(self.cfg["spreadsheet_id"])
            with self._lock:
                self._sheets_connected = True
                self._sheets_error = ""
            return True
        except Exception as exc:
            with self._lock:
                self._sheets_connected = False
                self._sheets_error = f"Google Sheets connect failed: {exc}"
            return False

    def _push_range_to_google(self, tab: str, a1_range: str, values: List[List[Any]]) -> None:
        try:
            cleaned = [[("" if c is None else c) for c in row] for row in values]
            if self._apps_script_url:
                self._apps_post({"action": "update", "range": a1_range, "values": cleaned})
            elif self._gs_sheet is not None:
                ws = self._gs_sheet.worksheet(tab)
                cell_part = a1_range.split("!", 1)[1] if "!" in a1_range else a1_range
                ws.update(cell_part, cleaned, value_input_option="USER_ENTERED")
            with self._lock:
                self._last_sync = time.time()
        except Exception as exc:
            with self._lock:
                self._sheets_error = f"Sheet write error: {exc}"

    def _push_relays_to_google(self, rows: List[List[Any]]) -> None:
        try:
            payload = [[r[3], r[4], r[5]] for r in rows[:10]]
            if self._apps_script_url:
                self._apps_post({"action": "relays", "values": payload})
            elif self._gs_sheet is not None:
                ws = self._gs_sheet.worksheet("Relay")
                ws.update("D2:F11", payload, value_input_option="USER_ENTERED")
            with self._lock:
                self._last_sync = time.time()
        except Exception as exc:
            with self._lock:
                self._sheets_error = f"Relay push error: {exc}"

    def _poll_google_relays(self) -> None:
        """Pull Relay!A2:G11 from Google Sheet so remote lecturer clicks switch ESP32."""
        # Avoid race right after a local touchscreen tap
        if time.time() - self._last_local_cmd_ts < 4.0:
            return
        try:
            if self._apps_script_url:
                remote_rows = self._apps_get("Relay!A2:G11")
            elif self._gs_sheet is not None:
                ws = self._gs_sheet.worksheet("Relay")
                remote_rows = ws.get("A2:G11")
            else:
                return
            if not remote_rows:
                return
            esp_updates: Dict[str, int] = {}
            trigger_door2 = False

            with self._lock:
                for idx, r in enumerate(remote_rows[:10]):
                    if len(r) < 4:
                        continue
                    remote_state = 1 if str(r[3]).strip() in ("1", "true", "True", "ON") else 0
                    local_state = 1 if int(self._store["Relay"][idx][3] or 0) == 1 else 0
                    if remote_state != local_state:
                        self._store["Relay"][idx][3] = remote_state
                        self._store["Relay"][idx][5] = r[5] if len(r) > 5 else now_stamp()
                        if idx in RELAY_TO_ESP:
                            field = RELAY_TO_ESP[idx]
                            if field == "door2":
                                if remote_state == 1:
                                    trigger_door2 = True
                            else:
                                esp_updates[field] = remote_state
                self._last_sync = time.time()
                self._sheets_error = ""

            if esp_updates:
                self.esp32.set_outputs(**esp_updates)
            if trigger_door2:
                self.esp32.unlock_door2()
                self._schedule_door2_sheet_reset()
        except Exception as exc:
            with self._lock:
                self._sheets_error = f"Relay poll error: {exc}"
                self._sheets_connected = False

    def _run(self) -> None:
        live_interval = float(self.cfg.get("live_push_interval_sec", 5.0))
        trend_interval = float(self.cfg.get("trend_push_interval_sec", 60.0))
        relay_interval = float(self.cfg.get("relay_poll_interval_sec", 3.0))

        last_live = 0.0
        last_trend = 0.0
        last_relay = 0.0
        last_conn_try = 0.0

        while not self._stop.is_set():
            now = time.time()

            # 1. Always record local Trend every trend_interval seconds
            if now - last_trend >= trend_interval:
                last_trend = now
                row = self.build_live_row()
                with self._lock:
                    self._store["Trend"].append(row)
                    if len(self._store["Trend"]) > 720:
                        self._store["Trend"] = self._store["Trend"][-720:]
                    self._save_store()
                if self._sheets_connected:
                    try:
                        if self._apps_script_url:
                            self._apps_post({"action": "trend", "row": row})
                        elif self._gs_sheet is not None:
                            ws = self._gs_sheet.worksheet("Trend")
                            ws.append_row(row, value_input_option="USER_ENTERED")
                    except Exception:
                        pass

            # 2. Try Google Sheets connection if enabled
            if not self._sheets_connected and not self.demo and self.cfg.get("enabled", False):
                if now - last_conn_try >= 30.0:
                    last_conn_try = now
                    self._connect_google()

            # 3. Push Live!A2:K2 to Google Sheets
            if self._sheets_connected and (now - last_live >= live_interval):
                last_live = now
                try:
                    live_row = self.build_live_row()
                    if self._apps_script_url:
                        self._apps_post({"action": "live", "row": live_row})
                    elif self._gs_sheet is not None:
                        ws = self._gs_sheet.worksheet("Live")
                        ws.update("A2:K2", [live_row], value_input_option="USER_ENTERED")
                    with self._lock:
                        self._last_sync = time.time()
                        self._sheets_error = ""
                except Exception as exc:
                    with self._lock:
                        self._sheets_error = f"Live push error: {exc}"
                        self._sheets_connected = False

            # 4. Poll Relay!A2:G11 from Google Sheets for remote switching
            if self._sheets_connected and (now - last_relay >= relay_interval):
                last_relay = now
                self._poll_google_relays()

            self._stop.wait(1.0)
