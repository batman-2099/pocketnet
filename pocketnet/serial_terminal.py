"""Serial terminal helpers using only the Python standard library."""

from __future__ import annotations

from pathlib import Path
import glob
import os
import termios

COMMON_BAUDS = tuple(
    rate for rate in ("9600", "19200", "38400", "57600", "115200", "230400")
    if hasattr(termios, f"B{rate}")
)
SERIAL_GLOBS = (
    "/dev/serial/by-id/*",
    "/dev/ttyUSB*",
    "/dev/ttyACM*",
    "/dev/ttyAMA*",
    "/dev/ttyS*",
)


def list_serial_devices() -> list[str]:
    devices: list[str] = []
    for pattern in SERIAL_GLOBS:
        for match in glob.glob(pattern):
            path = Path(match)
            try:
                resolved = str(path.resolve()) if path.is_symlink() else str(path)
            except OSError:
                resolved = str(path)
            devices.append(str(path) if pattern.startswith("/dev/serial/by-id") else resolved)
    return sorted(dict.fromkeys(devices))


def baud_to_constant(value: str) -> int:
    rate = value.strip()
    baud = getattr(termios, f"B{rate}", None) if rate.isdecimal() and rate != "0" else None
    if baud is None:
        raise ValueError(f"Unsupported baud rate: {value}")
    return int(baud)


def open_serial_device(path: str, baud: str) -> tuple[int, list[int | bytes]]:
    baud_const = baud_to_constant(baud)
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        original_attrs = termios.tcgetattr(fd)
        attrs = termios.tcgetattr(fd)
        attrs[0] = 0
        attrs[1] = 0
        attrs[2] = attrs[2] | termios.CLOCAL | termios.CREAD
        attrs[2] = attrs[2] & ~termios.PARENB
        attrs[2] = attrs[2] & ~termios.CSTOPB
        attrs[2] = attrs[2] & ~termios.CSIZE
        attrs[2] &= ~getattr(termios, "CRTSCTS", 0)
        attrs[2] = attrs[2] | termios.CS8
        attrs[3] = 0
        attrs[4] = baud_const
        attrs[5] = baud_const
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except BaseException:
        os.close(fd)
        raise
    return fd, original_attrs


def close_serial_device(fd: int, original_attrs: list[int | bytes] | None) -> None:
    try:
        if original_attrs is not None:
            termios.tcsetattr(fd, termios.TCSANOW, original_attrs)
    finally:
        os.close(fd)


def serial_permission_help(path: str) -> list[str]:
    return [
        f"Could not open {path}.",
        "Check the device path and serial adapter permissions.",
        "Most Raspberry Pi OS systems require dialout group membership:",
        "  sudo usermod -aG dialout $USER",
        "Then log out/in or reboot before retrying.",
    ]
