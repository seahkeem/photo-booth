"""Run from the project root: python tests/test_print_errors.py"""

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import uuid

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as booth
import main as driver


class PrintTests(unittest.TestCase):
    """Exercise queue failures with isolated storage and mocked transports."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(booth, "_DB", self.root / "test.sqlite3"))
        self.enterContext(patch.object(booth.settings, "BACKUP_DIR", str(self.root)))
        self.enterContext(patch.object(booth, "_worker", None))
        self.enterContext(patch.object(booth.threading, "Thread"))
        self.enterContext(patch.object(booth.app.logger, "disabled", True))
        self.client = booth.app.test_client()
        self.assertEqual(self.client.get("/print/queue").status_code, 200)
        self.key = uuid.uuid4().hex
        self.receipt = booth.backup_folder(self.key, create=True) / "receipt.png"
        self.receipt.parent.mkdir()
        Image.new("1", (16, 16)).save(self.receipt)
        # No physical device or Windows spooler is used by this test suite.
        self.usb = self.enterContext(patch.object(driver, "write_usb", autospec=True))
        self.windows = self.enterContext(
            patch.object(driver, "write_windows", autospec=True)
        )
        self.transport = self.windows if driver.os.name == "nt" else self.usb

    def order(self, number=1, total=1):
        return self.client.post(
            "/print", json={"session_id": self.key, "copy": number, "copies": total}
        )

    def error(self, response, status, code):
        self.assertEqual(
            (response.status_code, response.get_json()["code"]), (status, code)
        )

    def blocked(self):
        return self.client.get("/print/queue").get_json()["blocked"]

    def test_invalid_print_request(self):
        for number, total in [(0, 1), (2, 1), (True, 1), (1, 0)]:
            self.error(self.order(number, total), 400, "INVALID_PRINT_REQUEST")
        self.key = "invalid"
        self.error(self.order(), 400, "INVALID_PRINT_REQUEST")

    def test_copy_count_conflict(self):
        self.assertEqual(self.order(1, 3).status_code, 202)
        self.error(self.order(2, 2), 409, "COPY_COUNT_CONFLICT")
        self.assertFalse(booth.process_next_copy())

    def test_receipt_unavailable(self):
        self.receipt.unlink()
        self.error(self.order(), 503, "RECEIPT_UNAVAILABLE")
        Image.new("1", (16, 16)).save(self.receipt)
        self.assertEqual(self.order().status_code, 202)
        self.receipt.write_bytes(b"damaged")
        self.assertTrue(booth.process_next_copy())
        self.assertEqual(self.blocked()["code"], "RECEIPT_UNAVAILABLE")
        self.transport.assert_not_called()

    def test_queue_unavailable(self):
        with patch.object(
            booth, "database", side_effect=sqlite3.OperationalError("test")
        ):
            self.error(self.client.get("/print/queue"), 503, "QUEUE_UNAVAILABLE")
            self.error(self.order(), 503, "QUEUE_UNAVAILABLE")

    def driver_failure(self, code, function, *args):
        with self.assertRaises(driver.PrintFailure) as failure:
            function(*args)
        self.assertEqual(failure.exception.code, code)
        self.transport.side_effect = failure.exception
        self.assertEqual(self.order().status_code, 202)
        booth.process_next_copy()
        self.assertEqual(self.blocked()["code"], code)

    def test_printer_not_found(self):
        core = MagicMock()
        core.find.return_value = None
        with patch.object(
            driver.importlib, "import_module", side_effect=[core, MagicMock()]
        ):
            self.driver_failure("PRINTER_NOT_FOUND", real_usb, [])

    def test_printer_queue_unavailable(self):
        with patch.object(driver.settings, "QUEUE", ""):
            with self.assertRaises(driver.PrintFailure) as failure:
                real_windows([])
            self.assertEqual(failure.exception.code, "PRINTER_QUEUE_UNAVAILABLE")
        spooler = MagicMock()
        spooler.OpenPrinter.side_effect = OSError("test open")
        with patch.object(driver.settings, "QUEUE", "Test"), patch.object(
            driver.importlib, "import_module", return_value=spooler
        ):
            self.driver_failure("PRINTER_QUEUE_UNAVAILABLE", real_windows, [])

    def test_print_transfer_uncertain_and_job_state_changed(self):
        for n in (1, 2, 3, 3):
            self.assertEqual(self.order(n, 3).status_code, 202)
        self.transport.side_effect = [None, None, OSError("test short write"), None]
        for _ in range(3):
            self.assertTrue(booth.process_next_copy())
        job = self.blocked()
        self.assertEqual((job["copy"], job["code"]), (3, "PRINT_TRANSFER_UNCERTAIN"))
        self.assertFalse(booth.process_next_copy())
        url = f"/print/jobs/{job['id']}/retry"
        payload = {"revision": job["revision"]}
        self.assertEqual(self.client.post(url, json=payload).status_code, 200)
        self.error(self.client.post(url, json=payload), 409, "JOB_STATE_CHANGED")
        self.assertTrue(booth.process_next_copy())
        self.assertFalse(booth.process_next_copy())
        self.assertEqual(self.transport.call_count, 4)
        with booth.database() as db:
            rows = db.execute(
                "SELECT copy,state,revision FROM jobs ORDER BY copy"
            ).fetchall()
        self.assertEqual(
            list(map(tuple, rows)), [(1, "sent", 0), (2, "sent", 0), (3, "sent", 1)]
        )

    def test_already_printed(self):
        self.order()
        self.transport.side_effect = OSError("test transfer")
        booth.process_next_copy()
        job = self.blocked()
        response = self.client.post(
            f"/print/jobs/{job['id']}/received", json={"revision": job["revision"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(booth.process_next_copy())
        self.assertEqual(self.transport.call_count, 1)


real_usb, real_windows = driver.write_usb, driver.write_windows
if __name__ == "__main__":
    unittest.main(verbosity=2)
