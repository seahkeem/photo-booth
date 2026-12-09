"""Serve the photo booth, save session backups, and process print jobs."""

import contextlib
import datetime
import errno
import os
import pathlib
import sqlite3
import stat
import tempfile
import threading
import uuid

import flask
from PIL import Image

import image
import main as printer
import settings

app = flask.Flask(__name__)
app.config.update(
    TEMPLATES_AUTO_RELOAD=True,
    MAX_CONTENT_LENGTH=200 * 1024 * 1024,
)

_CARD = pathlib.Path("/Volumes/KOICA_PHOTO/KOICA_BACKUP")
_DB = settings.ROOT / "print-queue.sqlite3"

_start_lock = threading.Lock()
_backup_lock = threading.Lock()
_wake = threading.Event()
_worker = None


@contextlib.contextmanager
def database():
    """Open a queue database connection and commit successful changes."""
    with contextlib.closing(sqlite3.connect(_DB, timeout=15)) as db:
        db.row_factory = sqlite3.Row
        with db:
            yield db


def fail(message, status):
    """Return a JSON failure response with a participant-facing message."""
    return flask.jsonify(success=False, message=message), status


def session_key(value):
    """Return a normalized session UUID, or None for an invalid value."""
    try:
        return uuid.UUID(str(value)).hex
    except ValueError:
        return None


def backup_folder(key, *, create=False):
    """Find a session folder or reserve a timestamped name for a new backup."""
    root = pathlib.Path(settings.BACKUP_DIR)

    with database() as db:
        if create:
            db.execute("BEGIN IMMEDIATE")

        row = db.execute(
            "SELECT folder FROM backup_folders WHERE session = ?",
            (key,),
        ).fetchone()

        if row is not None:
            return root / row["folder"]

        # Older backups used the session UUID as the directory name.
        previous = root / key
        if previous.is_dir() or not create:
            return previous

        timestamp = datetime.datetime.now()
        while True:
            name = timestamp.strftime("%Y%m%d_%H%M%S_%f")
            folder = root / name

            if not folder.exists():
                saved = db.execute(
                    "INSERT OR IGNORE INTO backup_folders (session, folder) "
                    "VALUES (?, ?)",
                    (key, name),
                )
                if saved.rowcount == 1:
                    return folder

            timestamp += datetime.timedelta(microseconds=1)


def print_error(code, status):
    """Return a queue error code for the browser to translate."""
    return flask.jsonify(success=False, code=code), status


@app.errorhandler(sqlite3.Error)
def queue_database_error(error):
    """Log the SQLite failure and report queue unavailability."""
    app.logger.exception("Queue database unavailable")
    return print_error("QUEUE_UNAVAILABLE", 503)


def hold_waiting_copies(db):
    """Hold copies that were waiting when a transfer failed."""
    db.execute("""
        UPDATE jobs
        SET state = 'held'
        WHERE state IN ('queued', 'retrying')
    """)


def process_next_copy():
    """Send one selected retry, or one regular copy if the queue is running."""
    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        job = db.execute("""
            SELECT id, session
            FROM jobs
            WHERE state IN ('queued', 'retrying')
            ORDER BY
                CASE WHEN state = 'retrying' THEN 0 ELSE 1 END,
                id
            LIMIT 1
        """).fetchone()

        if job is None:
            return False

        db.execute(
            "UPDATE jobs SET state = 'sending' WHERE id = ?",
            (job["id"],),
        )

    state, code = "sent", ""

    try:
        receipt = backup_folder(job["session"]) / "receipt.png"
        printer.print_image(receipt)
    except sqlite3.Error:
        app.logger.exception("Cannot resolve receipt path for job %s", job["id"])
        state, code = "check", "QUEUE_UNAVAILABLE"
    except printer.PrintFailure as error:
        app.logger.exception("Print job %s failed", job["id"])
        state, code = "check", error.code
    except Exception:
        app.logger.exception("Unexpected transfer error for job %s", job["id"])
        state, code = "check", "PRINT_TRANSFER_UNCERTAIN"

    with database() as db:
        updated = db.execute(
            """
            UPDATE jobs
            SET state = ?, message = ?
            WHERE id = ? AND state = 'sending'
            """,
            (state, code, job["id"]),
        )

        if updated.rowcount == 1 and state == "check":
            hold_waiting_copies(db)

    return True


def run_worker():
    """Process available copies and wait for new work when idle."""
    try:
        while True:
            _wake.clear()
            if not process_next_copy():
                _wake.wait(5)
    except Exception:
        # start_worker marks any interrupted sending job for operator review.
        app.logger.exception("Queue worker stopped")


@app.post("/print")
def enqueue():
    """Register one copy and release a batch once all copies are present."""
    data = flask.request.get_json(silent=True)
    if not isinstance(data, dict):
        return print_error("INVALID_PRINT_REQUEST", 400)
    key = session_key(data.get("session_id"))
    number, total = data.get("copy"), data.get("copies")
    if (
        not key
        or type(number) is not int
        or type(total) is not int
        or not 1 <= number <= total <= 9_007_199_254_740_991
    ):
        return print_error("INVALID_PRINT_REQUEST", 400)

    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        batch = db.execute(
            "SELECT total FROM batches WHERE session=?", (key,)
        ).fetchone()
        if batch and batch["total"] != total:
            return print_error("COPY_COUNT_CONFLICT", 409)
        exists = db.execute(
            "SELECT id FROM jobs WHERE session=? AND copy=?", (key, number)
        ).fetchone()
        if exists:
            return flask.jsonify(success=True), 202
        try:
            with (backup_folder(key) / "receipt.png").open("rb") as receipt:
                if not receipt.read(1):
                    return print_error("RECEIPT_UNAVAILABLE", 503)
        except OSError:
            app.logger.exception("Cannot read receipt for %s", key)
            return print_error("RECEIPT_UNAVAILABLE", 503)

        if not batch:
            db.execute("INSERT INTO batches(session,total) VALUES (?,?)", (key, total))
        db.execute("INSERT INTO jobs(session,copy) VALUES (?,?)", (key, number))
        count = db.execute(
            "SELECT COUNT(*) FROM jobs WHERE session=?", (key,)
        ).fetchone()[0]
        if count == total:
            db.execute(
                "UPDATE jobs SET state='queued' WHERE session=? AND state='staged'",
                (key,),
            )
    _wake.set()
    return flask.jsonify(success=True), 202


@app.get("/print/queue")
def queue_status():
    """Return queue status and ordered copies for the booth grid."""
    with database() as db:
        # Read one snapshot even if the worker finishes a copy mid-request.
        db.execute("BEGIN")

        paused = bool(
            db.execute("SELECT paused FROM queue_control WHERE id = 1").fetchone()[0]
        )

        active = db.execute("""
            SELECT id, session, copy, state, revision, message
            FROM jobs
            WHERE state IN ('queued', 'held', 'retrying', 'sending', 'check')
            ORDER BY id
            """).fetchall()

        recent = [dict(row) for row in db.execute("""
                SELECT id, session, copy, state, revision
                FROM jobs
                WHERE state = 'sent'
                ORDER BY id DESC
                LIMIT 100
                """)]

        batch_rows = {
            row["session"]: row["total"]
            for row in db.execute("SELECT session, total FROM batches").fetchall()
        }
        # Look up the first job in each visible session, including older copies
        # that may have fallen outside the recent-history limit.
        visible_sessions = {row["session"] for row in active}
        visible_sessions.update(row["session"] for row in recent)

        first_ids = {}
        order_times = {}

        for session_id in visible_sessions:
            row = db.execute(
                """
                SELECT MIN(j.id) AS first_id, b.folder
                FROM jobs AS j
                LEFT JOIN backup_folders AS b ON b.session = j.session
                WHERE j.session = ?
                GROUP BY j.session, b.folder
                """,
                (session_id,),
            ).fetchone()

            first_ids[session_id] = row["first_id"]

            try:
                saved_at = datetime.datetime.strptime(
                    row["folder"] or "", "%Y%m%d_%H%M%S_%f"
                )
            except ValueError:
                order_times[session_id] = None
            else:
                order_times[session_id] = saved_at.isoformat(timespec="minutes")

    jobs = recent.copy()
    blocked = None

    known_errors = {
        "RECEIPT_UNAVAILABLE",
        "QUEUE_UNAVAILABLE",
        "PRINTER_NOT_FOUND",
        "PRINTER_QUEUE_UNAVAILABLE",
        "PRINT_TRANSFER_UNCERTAIN",
    }

    for row in active:
        job = dict(row)
        message = job.pop("message")

        if job["state"] == "check":
            job["code"] = (
                message if message in known_errors else "PRINT_TRANSFER_UNCERTAIN"
            )
            if blocked is None:
                blocked = job.copy()

        jobs.append(job)

    jobs.sort(key=lambda job: (first_ids[job["session"]], job["copy"]))

    state_priority = {
        "check": 0,
        "retrying": 1,
        "sending": 2,
        "held": 3,
        "queued": 3,
        "staged": 4,
        "sent": 5,
    }
    grouped = {}
    for job in jobs:
        sid = job["session"]
        if sid not in grouped:
            session_jobs = [j for j in jobs if j["session"] == sid]
            target_job = next(
                (j for j in session_jobs if j["state"] == "check"),
                session_jobs[0],
            )
            grouped[sid] = {
                "session": sid,
                "ordered_at": order_times.get(sid),
                "total": batch_rows.get(sid, len(session_jobs)),
                "sent_count": sum(1 for j in session_jobs if j["state"] == "sent"),
                "state": min(
                    (j["state"] for j in session_jobs),
                    key=lambda s: state_priority.get(s, 99),
                ),
                "job_id": target_job["id"],
                "revision": target_job["revision"],
                "code": (
                    target_job.get("message") if target_job["state"] == "check" else ""
                ),
            }
    batches = list(grouped.values())

    if paused and blocked is None:
        fallback_job = next((j for j in jobs if j["state"] == "check"), None)
        if fallback_job is not None:
            raw_code = fallback_job.get("message") or ""
            blocked = {
                **fallback_job,
                "code": (
                    raw_code if raw_code in known_errors else "PRINT_TRANSFER_UNCERTAIN"
                ),
            }
    return flask.jsonify(
        success=True,
        pending=len(active),
        paused=paused,
        blocked=blocked,
        recent=recent,
        jobs=jobs,
        batches=batches,
    )


@app.post("/print/jobs/<int:job_id>/<action>")
def resolve(job_id, action):
    """Apply an operator action to the specified copy and revision."""
    data = flask.request.get_json(silent=True)
    if (
        action not in ("retry", "received")
        or not isinstance(data, dict)
        or type(data.get("revision")) is not int
    ):
        return print_error("INVALID_PRINT_REQUEST", 400)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if job is None or job["revision"] != data["revision"]:
            return print_error("JOB_STATE_CHANGED", 409)

        if action == "retry" and job["state"] not in ("sent", "check"):
            return print_error("JOB_STATE_CHANGED", 409)

        if action == "received" and job["state"] != "check":
            return print_error("JOB_STATE_CHANGED", 409)
        state = "retrying" if action == "retry" else "sent"
        db.execute(
            "UPDATE jobs SET state=?, revision=revision+1, message='' WHERE id=?",
            (state, job_id),
        )
    _wake.set()
    return flask.jsonify(success=True)


@app.post("/print/sessions/<session_id>/received")
def mark_session_received(session_id):
    """Mark every remaining copy in one session as sent."""
    key = session_key(session_id)
    if key is None:
        return print_error("INVALID_PRINT_REQUEST", 400)

    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        batch = db.execute(
            "SELECT total FROM batches WHERE session = ?",
            (key,),
        ).fetchone()

        counts = db.execute(
            """
            SELECT COUNT(*) AS registered,
                   COUNT(CASE WHEN state = 'staged' THEN 1 END) AS staged
            FROM jobs
            WHERE session = ?
            """,
            (key,),
        ).fetchone()

        if (
            batch is None
            or counts["registered"] != batch["total"]
            or counts["staged"] > 0
        ):
            return print_error("JOB_STATE_CHANGED", 409)

        db.execute(
            """
            UPDATE jobs
            SET state = 'sent', message = '', revision = revision + 1
            WHERE session = ?
              AND state IN ('queued', 'held', 'retrying', 'check', 'sending')
            """,
            (key,),
        )

    return flask.jsonify(success=True)


@app.post("/print/sessions/<session_id>/retry")
def retry_session(session_id):
    """Retry only the remaining copies of the selected session."""
    key = session_key(session_id)
    if key is None:
        return print_error("INVALID_PRINT_REQUEST", 400)

    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        exists = db.execute(
            "SELECT 1 FROM batches WHERE session = ?",
            (key,),
        ).fetchone()
        if exists is None:
            return print_error("INVALID_PRINT_REQUEST", 400)

        updated = db.execute(
            """
            UPDATE jobs
            SET state = 'retrying', message = '', revision = revision + 1
            WHERE session = ?
              AND state IN ('queued', 'held', 'check')
            """,
            (key,),
        )

    _wake.set()
    return flask.jsonify(success=True)


@app.post("/print/queue/resume")
def resume_queue():
    """Resume regular printing after the operator resolves the affected copy."""
    with database() as db:
        db.execute("BEGIN IMMEDIATE")

        unresolved = db.execute("""
            SELECT 1
            FROM jobs
            WHERE state IN ('check', 'retrying', 'sending')
            LIMIT 1
        """).fetchone()

        if unresolved is not None:
            return print_error("JOB_STATE_CHANGED", 409)

        db.execute("UPDATE queue_control SET paused = 0 WHERE id = 1")

    _wake.set()
    return flask.jsonify(success=True)


@app.before_request
def start_worker():
    """Initialize the database and start the worker once per server process."""
    global _worker
    if flask.request.endpoint in ("index", "static"):
        return

    with _start_lock:
        if _worker is not None and _worker.is_alive():
            return

        with database() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS backup_folders (
                    session TEXT PRIMARY KEY,
                    folder TEXT NOT NULL UNIQUE
                );

                CREATE TABLE IF NOT EXISTS batches (
                    session TEXT PRIMARY KEY,
                    total INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY,
                    session TEXT NOT NULL,
                    copy INTEGER NOT NULL,
                    state TEXT NOT NULL DEFAULT 'staged',
                    revision INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    UNIQUE(session, copy)
                );

                CREATE TABLE IF NOT EXISTS queue_control (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1))
                );

                INSERT OR IGNORE INTO queue_control (id, paused) VALUES (1, 0);

                BEGIN IMMEDIATE;

                UPDATE jobs
                SET state = 'held'
                WHERE state IN ('queued', 'retrying')
                  AND (
                      (SELECT paused FROM queue_control WHERE id = 1) = 1
                      OR EXISTS (SELECT 1 FROM jobs WHERE state = 'sending')
                  );

                UPDATE jobs
                SET state = 'check', message = 'PRINT_TRANSFER_UNCERTAIN'
                WHERE state = 'sending';

                UPDATE queue_control SET paused = 0 WHERE id = 1;

                COMMIT;
                """)

        _worker = threading.Thread(
            target=run_worker,
            daemon=True,
            name="printer",
        )
        _worker.start()


@app.get("/")
def index():
    """Render the camera and print preview page."""
    return flask.render_template("index.html")


def backup_error(code, status):
    """Return a backup error code and HTTP status."""
    return flask.jsonify(success=False, code=code), status


def storage_error(error):
    """Return a specific backup-drive error when the OS identifies one."""
    if error.errno == errno.ENOSPC or getattr(error, "winerror", None) in (39, 112):
        return backup_error("BACKUP_STORAGE_FULL", 507)

    if error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return backup_error("BACKUP_NOT_WRITABLE", 503)

    return None


def valid_composite(path):
    """Check PNG integrity, dimensions, and whether its pixels can be decoded."""
    try:
        with Image.open(path, formats=("PNG",)) as photo:
            if photo.size != (576, 576):
                return False
            photo.verify()

        # Pillow requires reopening an image after verify().
        with Image.open(path, formats=("PNG",)) as photo:
            photo.load()
    except OSError as error:
        # Preserve filesystem errors such as permission denied or I/O failure.
        if error.errno is not None:
            raise
        return False
    except (ValueError, SyntaxError, Image.DecompressionBombError):
        return False

    return True


@app.post("/backup")
def backup():
    """Publish a session backup after validating its files and receipt."""
    key = session_key(flask.request.form.get("session_id"))
    if key is None:
        return fail("Invalid session ID.", 400)

    root = pathlib.Path(settings.BACKUP_DIR)
    files = flask.request.files

    try:
        if root == _CARD and not root.parent.is_mount():
            return backup_error("SD_CARD_MISSING", 503)

        if not root.is_absolute():
            return backup_error("BACKUP_UNAVAILABLE", 503)

        try:
            root_mode = root.stat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            return backup_error("BACKUP_UNAVAILABLE", 503)

        if not stat.S_ISDIR(root_mode):
            return backup_error("BACKUP_UNAVAILABLE", 503)

        with _backup_lock:
            folder = backup_folder(key, create=True)

            # A completed upload may be retried if its response was lost.
            if folder.is_dir():
                return flask.jsonify(success=True, folder=folder.name)

            required = ("photo_1", "photo_2", "combined", "recording")
            if any(field not in files for field in required):
                return backup_error("SESSION_INCOMPLETE", 400)

            with tempfile.TemporaryDirectory(dir=root) as temporary:
                stage = pathlib.Path(temporary) / "session"
                stage.mkdir()

                for field in required:
                    upload = files[field]
                    if field == "recording":
                        suffix = "mp4" if upload.mimetype == "video/mp4" else "webm"
                    else:
                        suffix = "png"

                    destination = stage / f"{field}.{suffix}"
                    upload.save(destination)

                    if destination.stat().st_size == 0:
                        return backup_error("SESSION_INCOMPLETE", 400)

                combined = stage / "combined.png"
                if not valid_composite(combined):
                    return backup_error("INVALID_PHOTO", 400)

                receipt = stage / "receipt.png"
                try:
                    image.convert_image(combined, receipt)
                except OSError as error:
                    # A full drive can also fail during the final PNG write.
                    if error.errno == errno.ENOSPC or (
                        getattr(error, "winerror", None) in (39, 112)
                    ):
                        raise
                    if error.filename and pathlib.Path(error.filename) == receipt:
                        raise
                    app.logger.exception("Could not build receipt for %s", key)
                    return backup_error("RECEIPT_BUILD_FAILED", 500)
                except Exception:
                    app.logger.exception("Could not build receipt for %s", key)
                    return backup_error("RECEIPT_BUILD_FAILED", 500)

                stage.rename(folder)

    except OSError as error:
        app.logger.exception("Backup storage error for %s", key)
        response = storage_error(error)
        if response is not None:
            return response
        return backup_error("BACKUP_FAILED", 500)
    except sqlite3.Error:
        app.logger.exception("Could not look up backup folder for %s", key)
        return backup_error("BACKUP_FAILED", 500)

    return flask.jsonify(success=True, folder=folder.name)


@app.errorhandler(413)
def too_large(_error):
    """Report a request that exceeds the booth upload limit."""
    return backup_error("UPLOAD_TOO_LARGE", 413)


if __name__ == "__main__":
    app.run(
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("APP_PORT", "5000")),
        debug=False,
    )
