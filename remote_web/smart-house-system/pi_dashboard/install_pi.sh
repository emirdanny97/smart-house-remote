#!/usr/bin/env bash
# One-command Raspberry Pi installer:
# 1. Installs Python dependencies (Flask, pyserial, gspread, google-auth)
# 2. Adds current user to dialout group (UART + USB-RS485)
# 3. Installs & enables systemd service (runs immediately on power-on)
# 4. Configures desktop autostart for 7-inch fullscreen Chromium kiosk
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PI_USER="${SUDO_USER:-$USER}"
PYTHON_BIN="$(command -v python3)"

echo "[1/4] Installing Python dependencies..."
pip3 install --break-system-packages -r "$DIR/requirements.txt" 2>/dev/null || pip3 install -r "$DIR/requirements.txt"

echo "[2/4] Granting serial port access (dialout) to $PI_USER..."
sudo usermod -aG dialout "$PI_USER"

echo "[3/4] Installing systemd boot service (smart-house-hmi.service)..."
chmod +x "$DIR/launch_kiosk.sh" "$DIR/modbus_probe.py"
sudo tee /etc/systemd/system/smart-house-hmi.service >/dev/null <<EOF
[Unit]
Description=Smart House + C-TeCH Energy Agent HMI Server
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$PI_USER
WorkingDirectory=$DIR
ExecStart=$PYTHON_BIN $DIR/app.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable smart-house-hmi.service
sudo systemctl restart smart-house-hmi.service

echo "[4/4] Configuring 7-inch touchscreen kiosk autostart on boot..."
AUTOSTART_DIR="/home/$PI_USER/.config/autostart"
mkdir -p "$AUTOSTART_DIR"
cat > "$AUTOSTART_DIR/smart-house-kiosk.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Smart House HMI Kiosk
Exec=$DIR/launch_kiosk.sh http://127.0.0.1:5000/
X-GNOME-Autostart-enabled=true
EOF

echo ""
echo "[DONE] Smart House HMI will now auto-start on every power-on!"
echo "  - 7-inch Touch HMI : http://127.0.0.1:5000/"
echo "  - C-TeCH Agent UI  : http://127.0.0.1:5000/ctech/"
echo "  - Service status   : sudo systemctl status smart-house-hmi.service"
echo "  - For Google Sheet sync, place service_account.json in $DIR and share the Sheet with its client_email."
echo "Reboot now: sudo reboot"
