# LocalExam MVP

LocalExam is a small, self-contained classroom testing app for a single Windows RDP host on a local network. It uses Python’s standard-library HTTP server and SQLite; the browser receives local HTML, CSS, and JavaScript only. There are no CDN links, remote fonts, bundlers, Docker requirements, or cloud login dependencies.

## Windows setup

Copy the project to `E:\LocalExam\app`. The included `run.bat` uses the requested storage layout:

```text
E:\LocalExam\app\       application code
E:\LocalExam\data\exams.sqlite
E:\LocalExam\backups\   timestamped SQLite copies
```

Install Python 3.10 or newer on the host PC, open a Command Prompt, and run:

```bat
E:\LocalExam\app\seed.py
E:\LocalExam\app\run.bat
```

The server binds to `0.0.0.0:3000`. Students on the lab network open `http://HOST-PC-IP:3000/`; the teacher opens `http://HOST-PC-IP:3000/admin`. If Windows Firewall prompts, allow the Python process on the private network. The seeded teacher PIN is `1234`; set `LOCALEXAM_ADMIN_PIN` to a different value before classroom use.

The port and storage paths are environment variables, so a different LAN port can be selected without editing code. The app creates WAL sidecar files next to the database and writes backups only under the configured backup directory.

## Seed data

The seed script is safe to run repeatedly. It creates one active 10-minute paper with two MCQs and one subjective question, plus three students: Asha Rao, Ravi Kumar, and Meera Shah. The seeded students are in class 10, section A. To reset all LocalExam rows and reseed the demo:

```bat
cd /d E:\LocalExam\app
python seed.py --reset
```

## Teacher workflow

Open `/admin`, enter the PIN, and use the separate Overview, Students, Question papers, and Results views. Students can be added with name, roll number, class, and section; bulk imports use `Name,RollNo,Class,Section`. Question-paper durations use minutes and seconds, and MCQ answer keys are selected as Option A, Option B, and so on based on the entered option order. Open a paper to view its questions and student attempts, edit or delete it, or open a student attempt for per-question marks and correctness indicators. The backend blocks paper edits/deletion while any student is actively taking that paper.

While a student works, answer drafts save to SQLite. Manual submission requires typing `completed`; timer expiry submits with the server’s timer reason. After submission, the student sees a five-second return notification. A repeat start for the same student and paper opens practice mode only; the backend creates no new attempt and does not record practice answers. Refresh shortcuts are blocked during a live test, while repeated browser-navigation attempts trigger submission. Use Backup SQLite before moving or archiving a test day.

## Verification

Start the server, seed the demo, and run the requested load check from another prompt:

```bat
python concurrency_check.py --base http://127.0.0.1:3000
```

The checker creates a temporary student, starts an attempt, sends 12 simultaneous duplicate submit requests, and removes the temporary roster row. It expects all requests to complete without `SQLITE_BUSY` and the final attempt to remain `submitted`.

## Linux/sandbox development

The same code runs without Windows. If the Windows variables are not present, it defaults to project-local `data/exams.sqlite` and `backups/`, still binds to `0.0.0.0`, and uses port 3000:

```bash
python3 seed.py
python3 server.py
python3 concurrency_check.py
```
