# Smart House Monitoring & Control System — Project Handoff

## 1. System Architecture
- **Master Controller:** ESP32 (30-pin on expansion board) — reads sensors, controls AC SSRs & DC mechanical relays, drives 16x2 I2C LCD, exchanges 115200-baud JSON over UART2 with Raspberry Pi.
- **HMI / Edge Server:** Raspberry Pi + small HDMI monitor running an **offline** touchscreen dashboard (Python/web UI) + reading AC power telemetry from a TAXNELE KWS-303L via USB-to-RS485 (Modbus RTU).
- **Power Distribution:**
  - **240V AC:** DB Box (C32 Main MCB, 40A RCCB, C10/C20 branch MCBs) -> TAXNELE KWS-303L -> D361 12V 12.5A PSU & AC lighting loads.
  - **12V DC Bus:** `D361 LED+` -> **ACS712 (Green Screw 1 -> Green Screw 2)** -> `+12V Bus Out` (feeds S1000F, Mag Locks, 12V Fan, and VCC<25V Voltage Sensor).
  - **5V DC Rail:** `D361 LED+/LED-` -> `HCW-P715` 5V buck converter -> ESP32 expansion board `5V/GND` (powers ESP32, 16x2 LCD, ACS712, SSR logic, Mechanical Relay coil).
  - **Common Ground:** `D361 LED-`, `HCW-P715 GND`, `ESP32 GND`, and `Raspberry Pi Pin 6 GND` are tied together.

## 2. Exact ESP32 GPIO Pinout
| Component | Signal / Pin | ESP32 GPIO | Power / Notes |
| :--- | :--- | :--- | :--- |
| **16x2 I2C LCD** | SDA / SCL | `GPIO 21` / `GPIO 22` | 5V, I2C addr `0x27` (or `0x3F`) |
| **DHT22 (Keyes)** | DAT | `GPIO 4` | 3.3V |
| **IR Sensor** | OUT | `GPIO 26` | 3.3V |
| **LDR Sensor** | AO | `GPIO 32` | 3.3V |
| **DC Voltage Sensor (`VCC<25V`)** | S | `GPIO 34` | 5:1 divider ratio, blue screw on `+12V Bus Out` & `LED-` |
| **ACS712 Current Sensor** | OUT | `GPIO 35` | 5V logic; green screws in series on `+12V Bus Out` |
| **S1000F Door 1 Status** | Green (`NO`) | `GPIO 13` | `INPUT_PULLDOWN`; stepped down 12V -> ~2.4V via **5x 10kΩ** divider (4 series + 1 to GND) |
| **Downlight Wall Switch** | Dry contact | `GPIO 33` & `GND` | `INPUT_PULLUP` — **ZERO AC voltage** |
| **Door 2 Exit Button** | Dry contact | `GPIO 27` & `GND` | `INPUT_PULLUP` — triggers 5s unlock on Mag Lock 2 |
| **8-Ch AC SSR (G3MB-202P)** | CH1 / CH2 / CH3 | `GPIO 18` / `19` / `23` | **Low-Level Trigger** (`LOW` = ON). CH1: Downlight, CH2: LED Long Lamp, CH3: Bulb |
| **2-Ch 5V Mech Relay** | IN1 (Fan) / IN2 (Mag 2) | `GPIO 25` / `GPIO 14` | Fan on `NO`, Mag Lock 2 (Fail-Safe) on `NC`. Both have 1N4007 flyback diodes |
| **Raspberry Pi UART2** | RX2 / TX2 | `GPIO 16` / `GPIO 17` | Crossed: Pi Pin 8 (TXD) -> GPIO 16, Pi Pin 10 (RXD) -> GPIO 17, Pi Pin 6 -> GND |

## 3. S1000F Face/RFID Access Control Wiring (Door 1)
- **2-Pin Power Plug:** Red -> `+12V Bus Out`, Black -> `D361 LED-`
- **10-Pin Harness:**
  - **White (`COM`)** -> `+12V Bus Out`
  - **Yellow (`NC`)** -> Mag Lock 1 `+12V` (with 1N4007 flyback diode, silver stripe on `+12V`)
  - **Green (`NO`)** -> 5x 10kΩ voltage divider (4 top + 1 to GND = ~2.4V) -> `ESP32 GPIO 13`
  - **Blue (`DOOR`)** & **Black (`GND`)** -> Exit Button 1 (`NO` / `COM`)
  - **Unused (taped off):** Brown (`BUT`), Grey (`ALARM`), Pink (`DOOR BELL`), Orange (`D1`), Purple (`D0`)

## 4. UART JSON Protocol (ESP32 <-> Raspberry Pi @ 115200 baud)
- **ESP32 -> Pi (every 1s):**
  `{"temp":28.5,"hum":65.0,"ldr":1420,"ir":1,"dc_v":12.05,"dc_a":0.32,"downlight":0,"lamp":0,"bulb":0,"fan":0,"door1":0,"door2":0}`
- **Pi -> ESP32 (commands):**
  - `{"cmd":"set","downlight":1,"lamp":0,"bulb":0,"fan":1}`
  - `{"cmd":"unlock_door2"}`

## 5. Non-Negotiable Safety Rules
1. Never connect DC loads (fan/mag locks) to the G3MB-202P AC SSRs.
2. Always install 1N4007 flyback diodes across Mag Lock 1, Mag Lock 2, and DC Fan (silver stripe on `+12V`).
3. Never connect S1000F Green (`NO`, 12V) directly to ESP32 `GPIO 13` without the voltage divider.
4. Keep 240V AC completely isolated from the physical wall switch (`GPIO 33`) and all low-voltage rails.

## 6. Current Status & Next Steps
- **Completed:** Stage 1 (DB Box/AC) and Stage 2 (Low-voltage/Sensors/Access Control) physical wiring; ESP32 firmware (`smart_house.ino`) written; 1N4007 diodes and 10kΩ resistors acquired and being installed.
- **Pending Verification:** Confirm TAXNELE KWS-303L output relay is ON and D361 outputs 12.0V -> HCW-P715 outputs 5.0V -> ESP32 powers up cleanly.
- **Next Build Phase (Stage 3B):**
  1. Flash & verify `esp32_firmware/smart_house.ino` over Serial Monitor.
  2. Configure Raspberry Pi UART (`/dev/serial0` or `/dev/ttyAMA0`) and USB-to-RS485 (`/dev/ttyUSB0`) for TAXNELE KWS-303L Modbus RTU.
  3. Build the **offline** Raspberry Pi touchscreen HMI dashboard (displaying AC power from TAXNELE, DC/sensor telemetry from ESP32, light/fan toggles, and Door 1/Door 2 status + unlock button).
