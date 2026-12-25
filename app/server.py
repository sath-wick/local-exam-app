#!/usr/bin/env python3
"""LocalExam: a tiny LAN-safe classroom exam server.

Standard-library only. Configure Windows deployment with:
  LOCALEXAM_APP_DIR=E:\\LocalExam\\app
  LOCALEXAM_DATA_DIR=E:\\LocalExam\\data
  LOCALEXAM_BACKUP_DIR=E:\\LocalExam\\backups
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import mimetypes
import os
import secrets
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

APP_DIR = Path(os.environ.get("LOCALEXAM_APP_DIR", Path(__file__).resolve().parent)).resolve()
if os.name == "nt" and "LOCALEXAM_DATA_DIR" not in os.environ:
    DATA_DIR = Path(r"E:\LocalExam\data")
    BACKUP_DIR = Path(r"E:\LocalExam\backups")
else:
    DATA_DIR = Path(os.environ.get("LOCALEXAM_DATA_DIR", APP_DIR / "data")).resolve()
    BACKUP_DIR = Path(os.environ.get("LOCALEXAM_BACKUP_DIR", APP_DIR / "backups")).resolve()
DB_PATH = Path(os.environ.get("LOCALEXAM_DB", DATA_DIR / "exams.sqlite")).resolve()
HOST = os.environ.get("LOCALEXAM_HOST", "0.0.0.0")
PORT = int(os.environ.get("LOCALEXAM_PORT", "3000"))
ADMIN_PIN = os.environ.get("LOCALEXAM_ADMIN_PIN", "1234")
GRACE_SECONDS = int(os.environ.get("LOCALEXAM_GRACE_SECONDS", "10"))
SESSION_SECRET = os.environ.get("LOCALEXAM_SESSION_SECRET", "localexam-dev-secret-change-me").encode()
STATIC_DIR = APP_DIR / "static"
PUBLIC_DIR = APP_DIR / "public"

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS students (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  roll_no TEXT NOT NULL DEFAULT '',
  class_name TEXT NOT NULL DEFAULT '',
  section TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  duration_seconds INTEGER NOT NULL CHECK(duration_seconds > 0),
  test_pin TEXT NOT NULL DEFAULT '',
  is_active INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  test_id INTEGER NOT NULL REFERENCES tests(id) ON DELETE CASCADE,
  q_type TEXT NOT NULL CHECK(q_type IN ('mcq','subjective')),
  prompt TEXT NOT NULL,
  options_json TEXT NOT NULL DEFAULT '[]',
  correct_option TEXT NOT NULL DEFAULT '',
  max_marks REAL NOT NULL DEFAULT 1 CHECK(max_marks >= 0),
  rubric TEXT NOT NULL DEFAULT '',
  sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  test_id INTEGER NOT NULL REFERENCES tests(id) ON DELETE CASCADE,
  student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'in_progress' CHECK(status IN ('in_progress','submitted','auto_submitted')),
  started_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  submitted_at TEXT,
  submit_reason TEXT NOT NULL DEFAULT '',
  auto_score REAL NOT NULL DEFAULT 0,
  manual_score REAL NOT NULL DEFAULT 0,
  grading_status TEXT NOT NULL DEFAULT 'pending_review' CHECK(grading_status IN ('pending_review','graded')),
  UNIQUE(test_id, student_id)
);
CREATE TABLE IF NOT EXISTS answers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  response_text TEXT NOT NULL DEFAULT '',
  is_correct INTEGER,
  awarded_marks REAL NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  UNIQUE(attempt_id, question_id)
);
CREATE INDEX IF NOT EXISTS idx_questions_test_order ON questions(test_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_attempts_test ON attempts(test_id);
CREATE INDEX IF NOT EXISTS idx_answers_attempt ON answers(attempt_id);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def db_connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=5.0, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    with db_connect() as con:
        con.executescript(SCHEMA)
        # Existing MVP databases need the new roster fields without losing data.
        columns = {row["name"] for row in con.execute("PRAGMA table_info(students)")}
        if "class_name" not in columns:
            con.execute("ALTER TABLE students ADD COLUMN class_name TEXT NOT NULL DEFAULT ''")
        if "section" not in columns:
            con.execute("ALTER TABLE students ADD COLUMN section TEXT NOT NULL DEFAULT ''")


def row_dict(row):
    return dict(row) if row else None


def json_load(value, fallback):
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def total_marks_for_test(con: sqlite3.Connection, test_id: int) -> float:
    row = con.execute("SELECT COALESCE(SUM(max_marks), 0) AS total FROM questions WHERE test_id=?", (test_id,)).fetchone()
    return float(row["total"] or 0)


def recalculate_attempt(con: sqlite3.Connection, attempt_id: int) -> dict:
    attempt = con.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
    if not attempt:
        raise KeyError("attempt not found")
    con.execute(
        """UPDATE answers SET is_correct=CASE WHEN questions.q_type='mcq' AND answers.response_text=questions.correct_option THEN 1 WHEN questions.q_type='mcq' THEN 0 ELSE is_correct END,
           awarded_marks=CASE WHEN questions.q_type='mcq' AND answers.response_text=questions.correct_option THEN questions.max_marks WHEN questions.q_type='mcq' THEN 0 ELSE answers.awarded_marks END
           FROM questions WHERE answers.question_id=questions.id AND answers.attempt_id=?""",
        (attempt_id,),
    )
    scores = con.execute(
        """SELECT COALESCE(SUM(CASE WHEN q.q_type='mcq' THEN a.awarded_marks ELSE 0 END),0) AS auto_score,
                  COALESCE(SUM(CASE WHEN q.q_type='subjective' THEN a.awarded_marks ELSE 0 END),0) AS manual_score,
                  SUM(CASE WHEN q.q_type='subjective' AND a.response_text<>'' THEN 1 ELSE 0 END) AS subjective_answered,
                  SUM(CASE WHEN q.q_type='subjective' THEN 1 ELSE 0 END) AS subjective_total
           FROM questions q LEFT JOIN answers a ON a.question_id=q.id AND a.attempt_id=?
           WHERE q.test_id=?""",
        (attempt_id, attempt["test_id"]),
    ).fetchone()
    auto_score = float(scores["auto_score"] or 0)
    manual_score = float(scores["manual_score"] or 0)
    grading_status = "graded" if int(scores["subjective_total"] or 0) == 0 or int(scores["subjective_answered"] or 0) == 0 and attempt["grading_status"] == "graded" else attempt["grading_status"]
    con.execute("UPDATE attempts SET auto_score=?, manual_score=?, grading_status=? WHERE id=?", (auto_score, manual_score, grading_status, attempt_id))
    return {"auto_score": auto_score, "manual_score": manual_score, "total_score": auto_score + manual_score}


def serialize_attempt(con: sqlite3.Connection, attempt_id: int, include_answers=True) -> dict:
    attempt = con.execute(
        """SELECT a.*, s.name AS student_name, s.roll_no, t.title, t.duration_seconds
           FROM attempts a JOIN students s ON s.id=a.student_id JOIN tests t ON t.id=a.test_id WHERE a.id=?""",
        (attempt_id,),
    ).fetchone()
    if not attempt:
        raise KeyError("attempt not found")
    result = dict(attempt)
    result["total_score"] = float(result.get("auto_score", 0) or 0) + float(result.get("manual_score", 0) or 0)
    result["remaining_seconds"] = max(0, int((parse_iso(result["expires_at"]) - utc_now()).total_seconds())) if result["status"] == "in_progress" else 0
    questions = con.execute("SELECT * FROM questions WHERE test_id=? ORDER BY sort_order, id", (attempt["test_id"],)).fetchall()
    result["questions"] = []
    answers = {r["question_id"]: r for r in con.execute("SELECT * FROM answers WHERE attempt_id=?", (attempt_id,)).fetchall()}
    for q in questions:
        item = {"id": q["id"], "q_type": q["q_type"], "prompt": q["prompt"], "options": json_load(q["options_json"], []), "max_marks": q["max_marks"], "rubric": q["rubric"], "sort_order": q["sort_order"]}
        if include_answers:
            answer = answers.get(q["id"])
            item["response_text"] = answer["response_text"] if answer else ""
            item["awarded_marks"] = answer["awarded_marks"] if answer else 0
            item["is_correct"] = answer["is_correct"] if answer else None
        result["questions"].append(item)
    return result


def submit_attempt(attempt_id: int, reason: str) -> dict:
    with db_connect() as con:
        con.execute("BEGIN IMMEDIATE")
        attempt = con.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
        if not attempt:
            con.rollback()
            raise KeyError("attempt not found")
        if attempt["status"] != "in_progress":
            con.commit()
            return serialize_attempt(con, attempt_id)
        now = utc_now()
        expiry = parse_iso(attempt["expires_at"])
        if reason == "timer_expired" and now < expiry - timedelta(seconds=2):
            # Allow a small client/server clock edge, but not a materially early timer submit.
            con.rollback()
            raise ValueError("timer_expired is only valid at or after expiry")
        final_status = "auto_submitted" if reason == "timer_expired" or now >= expiry else "submitted"
        con.execute("UPDATE attempts SET status=?, submitted_at=?, submit_reason=? WHERE id=?", (final_status, iso(now), reason, attempt_id))
        recalculate_attempt(con, attempt_id)
        con.commit()
        return serialize_attempt(con, attempt_id)


def active_test(con):
    test = con.execute("SELECT * FROM tests WHERE is_active=1 ORDER BY id DESC LIMIT 1").fetchone()
    if not test:
        return None
    result = dict(test)
    result["questions"] = [
        {"id": q["id"], "q_type": q["q_type"], "prompt": q["prompt"], "options": json_load(q["options_json"], []), "max_marks": q["max_marks"], "rubric": q["rubric"], "sort_order": q["sort_order"]}
        for q in con.execute("SELECT * FROM questions WHERE test_id=? ORDER BY sort_order, id", (test["id"],)).fetchall()
    ]
    return result


def seed_if_empty() -> None:
    """Keep a blank install usable with a clear admin login, but do not invent a test."""
    with db_connect() as con:
        con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('schema_version','1')")


def admin_signature(token: str) -> str:
    return hmac.new(SESSION_SECRET, token.encode(), hashlib.sha256).hexdigest()


ADMIN_SESSIONS: set[str] = set()
ADMIN_LOCK = threading.Lock()


def new_admin_cookie() -> str:
    token = secrets.token_urlsafe(24)
    with ADMIN_LOCK:
        ADMIN_SESSIONS.add(token)
    return token


class LocalExamHandler(BaseHTTPRequestHandler):
    server_version = "LocalExam/1.0"

    def log_message(self, format, *args):
        # Keep terminal output useful on a shared RDP host.
        print(f"[{self.log_date_time_string()}] {self.address_string()} {format % args}")

    def send_json(self, payload, status=HTTPStatus.OK, headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def send_text(self, body, content_type="text/html; charset=utf-8", status=HTTPStatus.OK, headers=None):
        encoded = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(encoded)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length > 2_000_000:
            raise ValueError("request too large")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def cookies(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        return {key: morsel.value for key, morsel in cookie.items()}

    def is_admin(self) -> bool:
        token = self.cookies().get("localexam_admin", "")
        with ADMIN_LOCK:
            return token in ADMIN_SESSIONS

    def require_admin(self):
        if not self.is_admin():
            self.send_json({"error": "admin authentication required"}, HTTPStatus.UNAUTHORIZED)
            return False
        return True

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path in ("/", "/admin"):
                self.send_text(render_shell("admin" if path == "/admin" else "student"))
                return
            if path == "/health":
                self.send_json({"ok": True, "db": str(DB_PATH), "utc": iso(utc_now())})
                return
            if path == "/manus-routes.json":
                self.serve_file(PUBLIC_DIR / "manus-routes.json")
                return
            if path.startswith("/static/"):
                relative = path[len("/static/"):].replace("..", "")
                self.serve_file(STATIC_DIR / relative)
                return
            if path == "/api/active":
                with db_connect() as con:
                    self.send_json({"test": active_test(con), "students": [dict(r) for r in con.execute("SELECT id,name,roll_no,class_name,section FROM students ORDER BY name COLLATE NOCASE")], "grace_seconds": GRACE_SECONDS})
                return
            if path.startswith("/api/exam/"):
                attempt_id = int(path.rsplit("/", 1)[1])
                with db_connect() as con:
                    self.send_json(serialize_attempt(con, attempt_id))
                return
            if path == "/api/admin/data":
                if not self.require_admin():
                    return
                with db_connect() as con:
                    self.send_json(admin_payload(con))
                return
            self.send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except FileNotFoundError:
            self.send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            print("GET error:", repr(exc))
            self.send_json({"error": "server error"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            data = self.read_json()
            if path == "/api/admin/login":
                if str(data.get("pin", "")) != ADMIN_PIN:
                    self.send_json({"error": "incorrect admin PIN"}, HTTPStatus.UNAUTHORIZED)
                    return
                token = new_admin_cookie()
                cross_site_preview = self.headers.get("X-Forwarded-Proto", "").lower() == "https" or "manus.computer" in self.headers.get("Host", "")
                cookie_policy = "SameSite=None; Secure" if cross_site_preview else "SameSite=Lax"
                self.send_json({"ok": True}, headers={"Set-Cookie": f"localexam_admin={token}; HttpOnly; {cookie_policy}; Path=/"})
                return
            if path == "/api/student/start":
                self.start_exam(data)
                return
            if path.startswith("/api/attempt/") and path.endswith("/answer"):
                self.save_answer(int(path.split("/")[3]), data)
                return
            if path.startswith("/api/attempt/") and path.endswith("/submit"):
                attempt = submit_attempt(int(path.split("/")[3]), str(data.get("submit_reason", "manual")))
                self.send_json(attempt)
                return
            if not self.require_admin():
                return
            if path == "/api/admin/students":
                self.student_create(data)
            elif path == "/api/admin/students/bulk":
                self.student_bulk(data)
            elif path.startswith("/api/admin/students/"):
                self.student_update(int(path.rsplit("/", 1)[1]), data)
            elif path == "/api/admin/tests":
                self.test_create(data)
            elif path.startswith("/api/admin/tests/") and path.endswith("/activate"):
                self.test_activate(int(path.split("/")[4]))
            elif path.startswith("/api/admin/tests/"):
                self.test_update(int(path.rsplit("/", 1)[1]), data)
            elif path.startswith("/api/admin/answers/") and path.endswith("/grade"):
                self.grade_answer(int(path.split("/")[4]), data)
            elif path == "/api/admin/backup":
                self.backup()
            else:
                self.send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except sqlite3.IntegrityError as exc:
            self.send_json({"error": "database constraint failed", "detail": str(exc)}, HTTPStatus.CONFLICT)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            print("POST error:", repr(exc))
            self.send_json({"error": "server error", "detail": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_DELETE(self):
        try:
            if not self.require_admin():
                return
            path = urlparse(self.path).path
            if path.startswith("/api/admin/students/"):
                student_id = int(path.rsplit("/", 1)[1])
                with db_connect() as con:
                    con.execute("DELETE FROM students WHERE id=?", (student_id,))
                self.send_json({"ok": True})
            elif path.startswith("/api/admin/tests/"):
                self.test_delete(int(path.rsplit("/", 1)[1]))
            else:
                self.send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def serve_file(self, path: Path):
        path = path.resolve()
        if not (path == STATIC_DIR.resolve() or STATIC_DIR.resolve() in path.parents or path == PUBLIC_DIR.resolve() or PUBLIC_DIR.resolve() in path.parents):
            raise FileNotFoundError()
        body = path.read_bytes()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_text(body, content_type)

    def start_exam(self, data):
        student_id = int(data.get("student_id"))
        test_pin = str(data.get("test_pin", "")).strip()
        with db_connect() as con:
            con.execute("BEGIN IMMEDIATE")
            test = con.execute("SELECT * FROM tests WHERE is_active=1 ORDER BY id DESC LIMIT 1").fetchone()
            student = con.execute("SELECT * FROM students WHERE id=?", (student_id,)).fetchone()
            if not test or not student:
                con.rollback()
                raise ValueError("active test or student not found")
            if test["test_pin"] and not hmac.compare_digest(test["test_pin"], test_pin):
                con.rollback()
                self.send_json({"error": "incorrect test code"}, HTTPStatus.UNAUTHORIZED)
                return
            attempt = con.execute("SELECT * FROM attempts WHERE test_id=? AND student_id=?", (test["id"], student_id)).fetchone()
            if attempt and attempt["status"] == "in_progress" and utc_now() >= parse_iso(attempt["expires_at"]) + timedelta(seconds=GRACE_SECONDS):
                con.execute("UPDATE attempts SET status='auto_submitted', submitted_at=?, submit_reason='timer_expired' WHERE id=?", (iso(utc_now()), attempt["id"]))
                recalculate_attempt(con, attempt["id"])
                attempt = con.execute("SELECT * FROM attempts WHERE id=?", (attempt["id"],)).fetchone()
            if attempt and attempt["status"] in ("submitted", "auto_submitted"):
                con.commit()
                self.send_json({"already_submitted": True, "test": active_test(con), "student": dict(student), "message": "This test was already submitted. This session is practice only and will not be recorded."})
                return
            if not attempt:
                started = utc_now()
                expires = started + timedelta(seconds=int(test["duration_seconds"]))
                cursor = con.execute("INSERT INTO attempts(test_id,student_id,started_at,expires_at) VALUES(?,?,?,?)", (test["id"], student_id, iso(started), iso(expires)))
                assert cursor.lastrowid is not None
                attempt_id = cursor.lastrowid
            else:
                attempt_id = attempt["id"]
            con.commit()
            self.send_json(serialize_attempt(con, attempt_id))

    def save_answer(self, attempt_id, data):
        question_id = int(data.get("question_id"))
        response = str(data.get("response_text", ""))[:10000]
        with db_connect() as con:
            attempt = con.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            question = con.execute("SELECT * FROM questions WHERE id=?", (question_id,)).fetchone()
            if not attempt or not question or int(question["test_id"]) != int(attempt["test_id"]):
                raise ValueError("attempt or question not found")
            if attempt["status"] != "in_progress":
                self.send_json({"error": "attempt is already submitted", "locked": True}, HTTPStatus.CONFLICT)
                return
            if utc_now() > parse_iso(attempt["expires_at"]) + timedelta(seconds=GRACE_SECONDS):
                self.send_json({"error": "attempt has expired", "locked": True}, HTTPStatus.CONFLICT)
                return
            now = iso(utc_now())
            con.execute(
                """INSERT INTO answers(attempt_id,question_id,response_text,is_correct,awarded_marks,updated_at) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(attempt_id,question_id) DO UPDATE SET response_text=excluded.response_text, is_correct=excluded.is_correct, awarded_marks=excluded.awarded_marks, updated_at=excluded.updated_at""",
                (attempt_id, question_id, response, None if question["q_type"] == "subjective" else int(response == question["correct_option"]), 0 if question["q_type"] == "subjective" else (float(question["max_marks"]) if response == question["correct_option"] else 0), now),
            )
            self.send_json({"ok": True, "saved_at": now})

    def student_create(self, data):
        name = str(data.get("name", "")).strip()
        if not name:
            raise ValueError("student name is required")
        with db_connect() as con:
            cursor = con.execute("INSERT INTO students(name,roll_no,class_name,section,created_at) VALUES(?,?,?,?,?)", (name, str(data.get("roll_no", "")).strip(), str(data.get("class_name", "")).strip(), str(data.get("section", "")).strip(), iso(utc_now())))
            self.send_json({"id": cursor.lastrowid, "ok": True})

    def student_update(self, student_id, data):
        name = str(data.get("name", "")).strip()
        if not name:
            raise ValueError("student name is required")
        with db_connect() as con:
            con.execute("UPDATE students SET name=?, roll_no=?, class_name=?, section=? WHERE id=?", (name, str(data.get("roll_no", "")).strip(), str(data.get("class_name", "")).strip(), str(data.get("section", "")).strip(), student_id))
            self.send_json({"ok": True})

    def student_bulk(self, data):
        lines = str(data.get("lines", "")).splitlines()
        inserted = 0
        with db_connect() as con:
            for raw in lines:
                raw = raw.strip()
                if not raw:
                    continue
                fields = [part.strip() for part in raw.split(",")]
                name = fields[0] if fields else ""
                roll = fields[1] if len(fields) > 1 else ""
                class_name = fields[2] if len(fields) > 2 else ""
                section = fields[3] if len(fields) > 3 else ""
                name = name.strip()
                if name:
                    con.execute("INSERT INTO students(name,roll_no,class_name,section,created_at) VALUES(?,?,?,?,?)", (name, roll, class_name, section, iso(utc_now())))
                    inserted += 1
        self.send_json({"ok": True, "inserted": inserted})

    def test_create(self, data):
        title = str(data.get("title", "")).strip()
        duration = int(data.get("duration_seconds", 600))
        questions = data.get("questions", [])
        if not title or duration < 30 or duration > 86400 or not isinstance(questions, list) or not questions:
            raise ValueError("title, duration, and at least one question are required")
        with db_connect() as con:
            con.execute("BEGIN IMMEDIATE")
            cursor = con.execute("INSERT INTO tests(title,duration_seconds,test_pin,is_active,created_at) VALUES(?,?,?,?,?)", (title, duration, str(data.get("test_pin", "")).strip(), 0, iso(utc_now())))
            test_id = cursor.lastrowid
            for order, question in enumerate(questions):
                q_type = question.get("q_type", "mcq")
                if q_type not in ("mcq", "subjective"):
                    raise ValueError("invalid question type")
                prompt = str(question.get("prompt", "")).strip()
                if not prompt:
                    raise ValueError("question prompt is required")
                options = question.get("options", []) if q_type == "mcq" else []
                if q_type == "mcq" and (not isinstance(options, list) or len(options) < 2 or not str(question.get("correct_option", ""))):
                    raise ValueError("MCQs need options and a correct option")
                con.execute("INSERT INTO questions(test_id,q_type,prompt,options_json,correct_option,max_marks,rubric,sort_order) VALUES(?,?,?,?,?,?,?,?)", (test_id, q_type, prompt, json.dumps(options, ensure_ascii=False), str(question.get("correct_option", "")), float(question.get("max_marks", 1)), str(question.get("rubric", "")), order))
            con.commit()
        self.send_json({"ok": True, "test_id": test_id})

    def _paper_questions(self, con, test_id, questions):
        for order, question in enumerate(questions):
            q_type = question.get("q_type", "mcq")
            if q_type not in ("mcq", "subjective"):
                raise ValueError("invalid question type")
            prompt = str(question.get("prompt", "")).strip()
            if not prompt:
                raise ValueError("question prompt is required")
            options = question.get("options", []) if q_type == "mcq" else []
            correct = str(question.get("correct_option", ""))
            if q_type == "mcq" and (not isinstance(options, list) or len(options) < 2 or not correct or correct not in options):
                raise ValueError("MCQs need at least two options and a selected correct option")
            con.execute("INSERT INTO questions(test_id,q_type,prompt,options_json,correct_option,max_marks,rubric,sort_order) VALUES(?,?,?,?,?,?,?,?)", (test_id, q_type, prompt, json.dumps(options, ensure_ascii=False), correct, float(question.get("max_marks", 1)), str(question.get("rubric", "")), order))

    def _assert_paper_editable(self, con, test_id):
        active = con.execute("SELECT COUNT(*) AS count FROM attempts WHERE test_id=? AND status='in_progress'", (test_id,)).fetchone()["count"]
        if active:
            raise ValueError("this paper cannot be edited or deleted while a student is taking it")

    def test_update(self, test_id, data):
        title = str(data.get("title", "")).strip()
        duration = int(data.get("duration_seconds", 600))
        questions = data.get("questions", [])
        if not title or duration < 30 or duration > 86400 or not isinstance(questions, list) or not questions:
            raise ValueError("title, duration, and at least one question are required")
        with db_connect() as con:
            con.execute("BEGIN IMMEDIATE")
            self._assert_paper_editable(con, test_id)
            if not con.execute("SELECT 1 FROM tests WHERE id=?", (test_id,)).fetchone():
                raise ValueError("paper not found")
            con.execute("UPDATE tests SET title=?,duration_seconds=?,test_pin=? WHERE id=?", (title, duration, str(data.get("test_pin", "")).strip(), test_id))
            con.execute("DELETE FROM questions WHERE test_id=?", (test_id,))
            self._paper_questions(con, test_id, questions)
            con.commit()
        self.send_json({"ok": True, "test_id": test_id})

    def test_delete(self, test_id):
        with db_connect() as con:
            con.execute("BEGIN IMMEDIATE")
            self._assert_paper_editable(con, test_id)
            con.execute("DELETE FROM tests WHERE id=?", (test_id,))
            con.commit()
        self.send_json({"ok": True})

    def test_activate(self, test_id):
        with db_connect() as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("UPDATE tests SET is_active=0")
            con.execute("UPDATE tests SET is_active=1 WHERE id=?", (test_id,))
            con.commit()
        self.send_json({"ok": True})

    def grade_answer(self, answer_id, data):
        with db_connect() as con:
            con.execute("BEGIN IMMEDIATE")
            answer = con.execute("SELECT a.*, q.q_type, q.max_marks FROM answers a JOIN questions q ON q.id=a.question_id WHERE a.id=?", (answer_id,)).fetchone()
            if not answer or answer["q_type"] != "subjective":
                raise ValueError("subjective answer not found")
            score = float(data.get("awarded_marks", 0))
            score = max(0, min(float(answer["max_marks"]), score))
            con.execute("UPDATE answers SET awarded_marks=?, is_correct=?, updated_at=? WHERE id=?", (score, int(score == float(answer["max_marks"])) if score in (0, float(answer["max_marks"])) else None, iso(utc_now()), answer_id))
            attempt_id = answer["attempt_id"]
            con.execute("UPDATE attempts SET grading_status='graded' WHERE id=?", (attempt_id,))
            recalculate_attempt(con, attempt_id)
            con.commit()
            self.send_json({"ok": True, "attempt_id": attempt_id})

    def backup(self):
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup_path = BACKUP_DIR / f"exams-{utc_now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.sqlite"
        source = db_connect()
        try:
            destination = sqlite3.connect(backup_path)
            with destination:
                source.backup(destination)
            destination.close()
        finally:
            source.close()
        self.send_json({"ok": True, "path": str(backup_path), "filename": backup_path.name})


def admin_payload(con: sqlite3.Connection) -> dict:
    tests = []
    for t in con.execute("SELECT * FROM tests ORDER BY id DESC").fetchall():
        item = dict(t)
        item["questions"] = [dict(q) | {"options": json_load(q["options_json"], [])} for q in con.execute("SELECT * FROM questions WHERE test_id=? ORDER BY sort_order,id", (t["id"],)).fetchall()]
        item["active_attempts"] = con.execute("SELECT COUNT(*) AS count FROM attempts WHERE test_id=? AND status='in_progress'", (t["id"],)).fetchone()["count"]
        tests.append(item)
    attempts = []
    for a in con.execute("""SELECT a.*,s.name AS student_name,s.roll_no,t.title FROM attempts a JOIN students s ON s.id=a.student_id JOIN tests t ON t.id=a.test_id ORDER BY a.id DESC""").fetchall():
        item = dict(a)
        item["total_score"] = float(item["auto_score"] or 0) + float(item["manual_score"] or 0)
        item["answers"] = [dict(row) for row in con.execute("SELECT a.*,q.prompt,q.q_type,q.max_marks,q.rubric FROM answers a JOIN questions q ON q.id=a.question_id WHERE a.attempt_id=? ORDER BY q.sort_order,q.id", (a["id"],)).fetchall()]
        attempts.append(item)
    submitted = [a for a in attempts if a["status"] in ("submitted", "auto_submitted")]
    scores = [float(a["total_score"]) for a in submitted]
    accuracy = []
    for q in con.execute("SELECT * FROM questions WHERE q_type='mcq' ORDER BY test_id,sort_order,id").fetchall():
        row = con.execute("SELECT COUNT(*) AS total, COALESCE(SUM(is_correct),0) AS correct FROM answers WHERE question_id=? AND attempt_id IN (SELECT id FROM attempts WHERE status IN ('submitted','auto_submitted'))", (q["id"],)).fetchone()
        accuracy.append({"question_id": q["id"], "prompt": q["prompt"], "total": int(row["total"]), "correct": int(row["correct"]), "percentage": round(100 * int(row["correct"]) / int(row["total"]), 1) if row["total"] else 0})
    return {"students": [dict(r) for r in con.execute("SELECT * FROM students ORDER BY name COLLATE NOCASE")], "tests": tests, "attempts": attempts, "stats": {"count": len(scores), "average": round(sum(scores) / len(scores), 2) if scores else 0, "highest": max(scores) if scores else 0, "lowest": min(scores) if scores else 0, "accuracy": accuracy}}


def render_shell(view: str) -> str:
    title = "Admin Dashboard" if view == "admin" else "Student Portal"
    view_attr = html.escape(view, quote=True)
    return f"""<!doctype html>
<html lang=\"en\">
<head>
<meta charset=\"utf-8\">
<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">
<meta name=\"theme-color\" content=\"#101936\">
<title>LocalExam · {html.escape(title)}</title>
<link rel=\"stylesheet\" href=\"/static/styles.css\">
</head>
<body data-view=\"{view_attr}\">
<div class=\"app-shell\">
  <header class=\"topbar\">
    <a class=\"brand\" href=\"/\" aria-label=\"LocalExam student portal\"><span class=\"brand-mark\">LX</span><span>LocalExam</span></a>
    <div class=\"topbar-meta\"><span class=\"status-dot\"></span><span>LAN MODE</span><a href=\"/admin\">Admin</a></div>
  </header>
  <main id=\"app\" class=\"page\"><div class=\"loading\">Loading {html.escape(title)}…</div></main>
</div>
<script src=\"/static/app.js\"></script>
</body>
</html>"""


def main():
    init_db()
    seed_if_empty()
    server = ThreadingHTTPServer((HOST, PORT), LocalExamHandler)
    print(f"LocalExam listening on http://{HOST}:{PORT}")
    print(f"Database: {DB_PATH}")
    print(f"Backups:  {BACKUP_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\\nStopping LocalExam")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
