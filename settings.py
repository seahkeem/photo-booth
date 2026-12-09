"""Load filesystem and printer settings for the booth."""

import os
import pathlib

import dotenv

ROOT = pathlib.Path(__file__).resolve().parent
dotenv.load_dotenv(ROOT / ".env")

_DEFAULT_BACKUP_DIR = "" if os.name == "nt" else "/Volumes/KOICA_PHOTO/KOICA_BACKUP"
BACKUP_DIR = os.getenv("BACKUP_DIR") or _DEFAULT_BACKUP_DIR

QUEUE = os.getenv("WINDOWS_PRINTER_NAME", "").strip()
VENDOR_ID = int(os.getenv("PRINTER_VENDOR_ID", "0x0416"), 0)
PRODUCT_ID = int(os.getenv("PRINTER_PRODUCT_ID", "0x5011"), 0)
