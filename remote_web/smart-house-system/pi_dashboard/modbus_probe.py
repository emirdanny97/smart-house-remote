#!/usr/bin/env python3
"""Diagnostic probe for TAXNELE KWS-303L over USB-to-RS485 (/dev/ttyUSB0).

Usage:
  python3 modbus_probe.py --port /dev/ttyUSB0 --baud 9600 --slave 1
"""

import argparse
import sys
import time
import serial

from kws303l_modbus import build_read_holding_frame, parse_read_holding_response


def main() -> int:
    parser = argparse.ArgumentParser(description="TAXNELE KWS-303L Modbus RTU register scanner")
    parser.add_argument("--port", default="/dev/ttyUSB0", help="RS485 serial port")
    parser.add_argument("--baud", type=int, default=9600, help="Baud rate (default: 9600)")
    parser.add_argument("--parity", default="N", choices=["N", "E", "O"], help="Parity (N/E/O)")
    parser.add_argument("--slave", type=int, default=1, help="Modbus slave ID (default: 1)")
    parser.add_argument("--max-reg", type=int, default=72, help="Highest register to scan")
    args = parser.parse_args()

    parity_map = {"N": serial.PARITY_NONE, "E": serial.PARITY_EVEN, "O": serial.PARITY_ODD}
    try:
        ser = serial.Serial(
            port=args.port,
            baudrate=args.baud,
            bytesize=8,
            parity=parity_map[args.parity],
            stopbits=1,
            timeout=0.5,
        )
    except Exception as exc:
        print(f"[ERROR] Could not open {args.port}: {exc}")
        return 1

    print(f"Scanning {args.port} @ {args.baud} 8{args.parity}1, slave={args.slave} (regs 0..{args.max_reg})")
    found = 0
    for addr in range(0, args.max_reg + 1):
        req = build_read_holding_frame(args.slave, addr, 1)
        ser.reset_input_buffer()
        ser.write(req)
        ser.flush()
        resp = ser.read(7)
        vals = parse_read_holding_response(resp, args.slave, 1)
        if vals is not None:
            raw = vals[0]
            if raw != 0 or addr in (14, 18, 26, 48, 51, 55, 60, 63):
                print(
                    f"  Reg {addr:2d} (0x{addr:02X}): raw={raw:6d}  "
                    f"(/10={raw/10:.1f}, /100={raw/100:.2f}, /1000={raw/1000:.3f})"
                )
            found += 1
        time.sleep(0.03)

    ser.close()
    if found == 0:
        print("[FAIL] No Modbus responses. Check RS485 A/B polarity, power, baud (9600/4800), parity (N/E), or slave ID.")
        return 2
    print(f"[OK] Received {found} register responses.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
