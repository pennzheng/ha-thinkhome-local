"""Decode only clock frames from a passive 19200 8N1 RS-485 tap or .raw file.

No bus writes. A P9S broadcast is NOT an acknowledgement from a panel.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import os
import re
import select
import struct
import time


HEADER = re.compile(rb"(?:\x00\x06\x00\x00|[\x90-\x97]\x13\x00\x13)\x10\x08")


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def decode(chunks):
    """Scan across arbitrary read boundaries, ignoring noise and bad CRCs."""
    tail = b""
    for chunk in chunks:
        buf = tail + chunk
        for match in HEADER.finditer(buf):
            frame = buf[match.start() : match.start() + 16]
            if len(frame) != 16 or crc16(frame):
                continue
            if frame[0]:
                yield f"K8pro {frame[0]:02X} time request, payload={frame[6:14].hex()}"
                continue
            y, m, d, weekday, hh, mm, ss = struct.unpack("<H6B", frame[6:14])
            if not 1970 <= y <= 2099:
                y = int.from_bytes(frame[6:8], "big")
            try:
                stamp = datetime(y, m, d, hh, mm, ss)
            except ValueError:
                yield f"P9S invalid clock payload={frame[6:14].hex()}"
            else:
                yield f"P9S broadcast {stamp} weekday={weekday}"
        tail = buf[-15:]


def listen(port: str, seconds: int):
    import termios
    import tty

    fd = os.open(port, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        original = termios.tcgetattr(fd)
        try:
            tty.setraw(fd, termios.TCSANOW)
            settings = termios.tcgetattr(fd)
            settings[2] &= ~termios.CSTOPB
            settings[4] = settings[5] = termios.B19200
            termios.tcsetattr(fd, termios.TCSANOW, settings)
            deadline = time.monotonic() + seconds
            while (remaining := deadline - time.monotonic()) > 0:
                if not select.select([fd], [], [], remaining)[0]:
                    break
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                yield chunk
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, original)
    finally:
        os.close(fd)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--raw", nargs="+")
    source.add_argument("--port")
    parser.add_argument("--seconds", type=int, default=180)
    args = parser.parse_args()
    if args.raw:
        for path in args.raw:
            with open(path, "rb") as stream:
                for event in decode(iter(lambda: stream.read(4096), b"")):
                    print(path, event)
    else:
        for event in decode(listen(args.port, args.seconds)):
            print(datetime.now().isoformat(timespec="milliseconds"), event, flush=True)
