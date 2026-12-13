# Raspberry Pi HMI + C-TeCH Energy Agent (Stage 3B)

Hybrid offline/online Raspberry Pi HMI for the Smart House Monitoring & Control System, integrated with the lecturer's **C-TeCH Energy Agent** and **Google Sheets** remote switching.

## Views
- **`/` — 7-inch Touchscreen HMI** (default on boot): Large touch tiles for 800×480 / 1024×600 HDMI displays (AC Power, 12V DC Bus, Env, 4 Load Toggles, Door 1/2 status + 5s Unlock, Google Sheet sync pill, one-tap switch to C-TeCH Agent).
- **`/ctech/` — C-TeCH Energy Agent**: Duplicated lecturer dashboard bridged directly to live ESP32 + TAXNELE KWS-303L + Google Sheets, with a floating bottom bar to return to the 7" HMI and view 12V DC / Door 1 / Door 2 status.

## Hardware-to-Sheet Relay Map (`Relay!A2:G11`)
| Sheet ID | Smart House Load | ESP32 GPIO |
| :--- | :--- | :--- |
| `R1` | Downlight (AC SSR CH1) | `GPIO 18` |
| `R2` | LED Long Lamp (AC SSR CH2) | `GPIO 19` |
| `R3` | Electric Bulb (AC SSR CH3) | `GPIO 23` |
| `R6` | 12V DC Fan (Mech Relay 1) | `GPIO 25` |
| `R9` | Door 2 Unlock 5s (Mech Relay 2 NC) | `GPIO 14` |
| `R4, R5, R7, R8, R10` | Spare (virtual) | — |

## Quick Setup on Raspberry Pi (Auto-Start on Power-On)
1. **Enable UART** (`sudo raspi-config` → Interface Options → Serial Port → Login shell: **No**, Hardware: **Yes** → Reboot).
2. **Run one-command installer** (installs deps, systemd boot service, and fullscreen 7" Chromium kiosk autostart):
   ```bash
   cd pi_dashboard
   chmod +x install_pi.sh
   ./install_pi.sh
   sudo reboot
   ```
3. **Enable Remote Switching via Google Sheets** (optional — works offline without it):
   - Create a Google Cloud Service Account JSON key → save as `pi_dashboard/service_account.json`.
   - Share the lecturer's Google Sheet (`14Asu8ATYlKCRjamSXTdBgb9zHSaEWN8QvP_4707dLUA`) with the Service Account `client_email` as **Editor**.
   - Restart service: `sudo systemctl restart smart-house-hmi.service`.
4. **Verify KWS-303L Modbus registers:**
   ```bash
   python3 modbus_probe.py --port /dev/ttyUSB0 --baud 9600 --slave 1
   ```
5. **Test without hardware (PC or Pi):**
   ```bash
   python3 app.py --demo
   ```
