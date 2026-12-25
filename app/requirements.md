# LocalExam MVP — Requirements

## Product
LocalExam is a single-class, offline/LAN-safe exam application for 10–15 minute computer-lab tests hosted on one Windows RDP host PC. It is intentionally narrow: one active test at a time, no cloud auth, no proctoring, no multi-class management, and no external services.

## Student flow
- `/` lets a student select a pre-added roster name, optionally enter the active test PIN, and view the active test title and time limit.
- Starting an exam creates or resumes one attempt per student/test. The server owns `started_at` and `expires_at` in UTC ISO-8601.
- Questions are native HTML controls: radio buttons for MCQs and textareas for subjective answers.
- Draft answers autosave approximately every three seconds after changes and on blur.
- Manual submission requires the exact confirmation text `completed`, case-insensitive after trimming.
- At zero, the browser locks inputs and calls the idempotent submit endpoint with `submit_reason=timer_expired`; the server marks the attempt `auto_submitted`.
- A ten-second grace window tolerates LAN/RDP jitter for automatic submission, but answer mutations after submission/expiry are rejected.
- After a recorded submission, starting the same paper again returns a visible practice-only session. The backend creates no second attempt and does not persist practice answers or submissions.
- After recorded submission, the student sees a non-browser notification that counts down five seconds before returning to `/`.
- During a live attempt, refresh keyboard shortcuts are blocked without changing the attempt. Browser navigation keys are blocked with a first-warning notification; a second navigation attempt auto-submits and displays a non-browser warning.

## Admin flow
- `/admin` is protected by a simple local admin PIN gate. The default seed PIN is `1234` and can be changed through `LOCALEXAM_ADMIN_PIN`.
- Admin can add, edit, remove, and bulk-paste students as `Name,RollNo,Class,Section` lines. Each student has editable name, roll number, class, and section fields, and the roster can be filtered by class.
- Admin can create a question paper with a title, minutes/seconds duration fields, optional test PIN, MCQs, subjective questions, marks, and rubric notes.
- MCQ answer keys are selected from a dynamic `Option A`, `Option B`, etc. dropdown derived from the entered option order; the option text is not shown in the answer-key selector.
- Admin has isolated dashboard views for overview, students, question papers, and results. A paper can be opened to view questions, edit/delete it, and see its student attempts and scores. Edit/delete is rejected by the backend while any attempt for that paper is `in_progress`.
- Only one test is active/published at a time.
- Admin can view attempts, MCQ auto-score, subjective manual score, total, and grading status.
- Subjective answers can be marked Correct, Wrong, or Partial with a numeric score from `0..max_marks`; totals recalculate immediately.
- Admin sees basic class statistics: average, highest, lowest, completion count, and per-MCQ accuracy.
- Admin can trigger a timestamped SQLite backup.
- Opening an individual attempt shows every question with marks and a green tick for correct, red cross for wrong, or blue warning indicator for not attempted.

## Technical constraints
- Python standard library server; no external CDN, font, JS, CSS, ORM, or bundler.
- Bind to `0.0.0.0` by default with configurable `LOCALEXAM_HOST` and `LOCALEXAM_PORT`.
- Windows deployment paths are `E:\LocalExam\app`, `E:\LocalExam\data\exams.sqlite`, and `E:\LocalExam\backups\`. The server also runs in the sandbox using environment overrides.
- SQLite uses WAL, NORMAL synchronous mode, a five-second busy timeout, foreign keys, parameterized queries, and transaction guards.
- Include `run.bat`, `seed.py`, and `concurrency_check.py`.
