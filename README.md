# LocalExam MVP

A lightweight, self-contained classroom exam app built for a single Windows RDP host on a LAN. It runs on Python's standard-library HTTP server and SQLite, serving plain local HTML, CSS, and JS—no CDNs, remote fonts, bundlers, Docker, or cloud logins.

## Windows setup

Drop the project into `E:\LocalExam\app`. `run.bat` expects this layout:

```text
E:\LocalExam\app\       app code
E:\LocalExam\data\exams.sqlite
E:\LocalExam\backups\   timestamped SQLite backups

```

Install Python 3.10+, open Command Prompt, and run:

```bat
E:\LocalExam\app\seed.py
E:\LocalExam\app\run.bat

```

It listens on `0.0.0.0:3000`. Students open `http://HOST-PC-IP:3000/`, and the teacher uses `http://HOST-PC-IP:3000/admin`. Allow Python on the private network if Windows Firewall asks. The default teacher PIN is `1234`—change `LOCALEXAM_ADMIN_PIN` before real classes.

Port and storage paths are read from environment variables, so you can move the LAN port without touching code. WAL sidecar files live next to the database, and backups stay inside the configured backup folder.

## Seed data

`seed.py` is idempotent. It sets up one active 10-minute paper (two MCQs, one subjective question) and three Class 10 Section A students: Asha Rao, Ravi Kumar, and Meera Shah. To wipe and reseed the demo:

```bat
cd /d E:\LocalExam\app
python seed.py --reset

```

## Teacher workflow

Head to `/admin`, sign in with the PIN, and switch between Overview, Students, Question papers, and Results. You can add students one by one or bulk-import `Name,RollNo,Class,Section`. Durations take minutes and seconds, and MCQ keys map to Option A, Option B, etc., in entry order. Opening a paper shows its questions and attempts (and lets you edit or delete it, unless someone is actively taking it); opening an attempt lets you inspect per-question marks and correctness.

Drafts auto-save to SQLite as students work. Submitting manually requires typing `completed`; letting the clock run out submits with a server timer reason, followed by a 5-second return notice. Re-opening a finished paper drops into practice mode without creating a new attempt or saving answers. Refresh shortcuts are blocked mid-exam, and repeated browser navigation forces submission. Run a SQLite backup before archiving or moving a test day.

## Verification

With the server running and seeded, open a second prompt and run:

```bat
python concurrency_check.py --base http://127.0.0.1:3000

```

This creates a throwaway student, starts an attempt, fires 12 duplicate submits at once, and deletes the temp row. Every request should finish without `SQLITE_BUSY`, leaving the attempt `submitted`.

## Linux / sandbox dev

Works on Linux too. Without the Windows env vars, it falls back to local `data/exams.sqlite` and `backups/`, still binding `0.0.0.0:3000`:

```bash
python3 seed.py
python3 server.py
python3 concurrency_check.py

```
