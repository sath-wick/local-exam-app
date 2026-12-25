# LocalExam MVP — Architecture & Design

## Architecture
A single Python `http.server.ThreadingHTTPServer` serves a server-rendered HTML shell plus local static CSS/JS and JSON API routes. SQLite is stored outside the app directory and opened per request with WAL, `synchronous=NORMAL`, `busy_timeout=5000`, foreign keys, and short explicit transactions. The browser never talks to SQLite directly.

The default Windows layout is configurable through `LOCALEXAM_APP_DIR`, `LOCALEXAM_DATA_DIR`, `LOCALEXAM_BACKUP_DIR`, `LOCALEXAM_HOST`, `LOCALEXAM_PORT`, and `LOCALEXAM_ADMIN_PIN`. On non-Windows development machines, the same code defaults to project-local `data/` and `backups/` directories so preview and verification do not write to `C:`.

Core API responsibilities:
- Student routes: active test, start/resume attempt, non-recorded practice response after a prior submission, get attempt, autosave answer, idempotent submit.
- Admin routes: PIN session, class-aware roster CRUD/bulk import, test/question creation/update/delete/activation, per-paper attempt details, result/grading data, backup.
- Domain helpers own UTC timestamps, expiry/grace enforcement, MCQ grading, and score recalculation.

Paper mutation safety is enforced server-side with an `in_progress` attempt count. A paper can only be updated or deleted when no student is currently taking it. Submitted attempts remain available for review until the teacher intentionally deletes the paper.

The admin dashboard renders one isolated view at a time inside `/admin`—overview, students, question papers, or results—rather than stacking all management surfaces in one scrolling page. Question-paper detail and student-attempt detail are nested views with explicit back controls.

## Design alternatives considered
- **Quiet exam-room utility** (probability 0.06): restrained, high-contrast, almost invisible chrome for concentration.
- **Cobalt lab console** (probability 0.05): structured instrument-panel UI with electric blue accents and dense status signals.
- **Paper-to-pixel editorial** (probability 0.04): warm paper surfaces, ink-like borders, and a confident teacher-facing dashboard.

Chosen: **Cobalt lab console**.

### Design Movement
Contemporary industrial software with the calm precision of a lab instrument: clear readouts, strong alignment, compact controls, and no decorative noise.

### Core Principles
1. Make time and state legible at a glance.
2. Separate the student’s focus surface from admin’s operational surface.
3. Use generous reading width for questions and tight data density for results.
4. Make every destructive or final action explicit and recoverable where possible.

### Color Philosophy
Deep ink navy anchors trust and focus. A slightly warm paper panel keeps long prompts readable. Cobalt is the signature action color; mint marks saved/healthy state; amber signals review or time pressure; coral is reserved for irreversible actions and errors.

### Layout Paradigm
A left-rail shell on wide screens and a top strip on small screens. Student exam content uses a vertical question stream with a sticky timer rail rather than a centered dashboard grid. Admin uses stacked work surfaces with a persistent section rail and table-like cards.

### Signature Elements
- A narrow cobalt “instrument strip” beside the page title.
- Monospaced uppercase state labels for `LIVE`, `SAVED`, `REVIEW`, and `LOCKED`.
- Thin rule dividers and capsule countdown readouts instead of oversized hero cards.

### Interaction Philosophy
Inputs respond immediately and clearly: a changed answer shows a pending-save state, then a saved state; submission locks the exam and shows the server’s recorded timestamp. Motion is functional only, limited to short fades and timer urgency changes.

### Animation
Use 120–180ms opacity/translate transitions for panels and feedback. The countdown may pulse only under one minute. Never animate question layout, autosave content, or critical state changes in a way that could distract a student.

### Typography System
Use local system sans-serif for body copy and a local monospace stack for labels, timers, roll numbers, and scores. Headings use a semibold system sans with compact line height. No remote fonts are loaded.

### Brand Essence
A focused local testing console for teachers who need dependable short exams without cloud complexity. Personality: precise, calm, practical.

### Brand Voice
Headlines are direct and operational; CTAs say exactly what will happen.
- “Your attempt is on the clock.”
- “Lock answers and submit the paper.”

### Wordmark & Logo
A compact `LX` mark built from two intersecting rule lines: the vertical of the L doubles as a lab rail, while the X is a pair of cobalt diagonals. The app renders it as a CSS mark beside the LocalExam wordmark.

### Signature Brand Color
Cobalt `#3568f0` — bright enough to read on deep navy, restrained enough to feel like equipment UI rather than a game.
