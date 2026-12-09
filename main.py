"""Encode thermal receipts and send them over USB or a Windows print queue."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
import importlib
import os
import struct
import time

from PIL import Image

import settings

BAND_HEIGHT = 32
_RASTER_COMMAND = b"\x1dv0\x00"
_USB_INTERFACE = 0
_USB_ENDPOINT = 0x01
_USB_TIMEOUT_MS = 10_000
_BAND_DELAY_SECONDS = 0.5


def receipt_commands(image: Image.Image) -> Iterator[bytes]:
    """Encode an image as a single ESC/POS receipt.

    Args:
        image: Source image to convert to monochrome.

    Yields:
        Initialization, raster bands, and a final feed-and-cut packet.
    """
    yield b"\x1b@"
    # ESC/POS represents black dots with set bits.
    ink = image.convert("1").point(lambda pixel: 0 if pixel else 255)
    width_bytes = (ink.width + 7) // 8
    for top in range(0, ink.height, BAND_HEIGHT):
        bottom = min(top + BAND_HEIGHT, ink.height)
        band = ink.crop((0, top, ink.width, bottom))
        dimensions = struct.pack("<HH", width_bytes, band.height)
        yield _RASTER_COMMAND + dimensions + band.tobytes()
    yield b"\n" * 6 + b"\x1dV\x01"


def write_windows(commands: Iterable[bytes]) -> None:
    """Send receipt packets to the configured Windows RAW print queue.

    Args:
        commands: Packets in printer transmission order.

    Raises:
        PrintFailure: The Windows printer queue cannot be opened.
        OSError: The queue accepted only part of a packet.
    """
    if not settings.QUEUE:
        raise PrintFailure("PRINTER_QUEUE_UNAVAILABLE")

    try:
        win32print = importlib.import_module("win32print")
        handle = win32print.OpenPrinter(settings.QUEUE)
    except Exception as error:
        raise PrintFailure("PRINTER_QUEUE_UNAVAILABLE") from error
    try:
        win32print.StartDocPrinter(handle, 1, ("Photo Booth", None, "RAW"))
        try:
            win32print.StartPagePrinter(handle)
            for packet in commands:
                if win32print.WritePrinter(handle, packet) != len(packet):
                    raise OSError("Incomplete printer write.")
            win32print.EndPagePrinter(handle)
            win32print.EndDocPrinter(handle)
        except Exception:
            win32print.AbortPrinter(handle)
            raise
    finally:
        win32print.ClosePrinter(handle)


def write_usb(commands: Iterable[bytes]) -> None:
    """Send receipt packets to the configured USB printer.

    Args:
        commands: Packets in printer transmission order.

    Raises:
        PrintFailure: The configured USB printer was not found.
        OSError: A packet was only partially written.
    """
    core = importlib.import_module("usb.core")
    util = importlib.import_module("usb.util")
    device = core.find(idVendor=settings.VENDOR_ID, idProduct=settings.PRODUCT_ID)
    if device is None:
        raise PrintFailure("PRINTER_NOT_FOUND")

    try:
        util.claim_interface(device, _USB_INTERFACE)
        for packet in commands:
            written = device.write(_USB_ENDPOINT, packet, timeout=_USB_TIMEOUT_MS)
            if written != len(packet):
                raise OSError("Incomplete USB write.")
            if packet.startswith(b"\x1dv0"):
                time.sleep(_BAND_DELAY_SECONDS)
    finally:
        util.dispose_resources(device)


class PrintFailure(Exception):
    """Printer failure carrying the error code exposed by the queue."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def print_image(path=settings.ROOT / "preview.png"):
    """Load a receipt and send its packets using the configured transport.

    Raises:
        PrintFailure: The receipt could not be read or transmitted.
    """
    try:
        with Image.open(path) as preview:
            preview.load()
            # Finish all file reads before sending any printer commands.
            packets = list(receipt_commands(preview))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise PrintFailure("RECEIPT_UNAVAILABLE") from error

    try:
        if os.name == "nt":
            write_windows(packets)
        else:
            write_usb(packets)
    except PrintFailure:
        raise
    except Exception as error:
        raise PrintFailure("PRINT_TRANSFER_UNCERTAIN") from error


if __name__ == "__main__":
    print_image()
    print("Receipt sent.")
