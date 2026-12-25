(() => {
  const app = document.querySelector('#app');
  const view = document.body.dataset.view;
  const state = { active: null, attempt: null, practice: false, timer: null, saving: new Map(), admin: null, adminView: 'overview', selectedPaperId: null, selectedAttemptId: null, classFilter: '' };
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const esc = (value = '') => String(value).replace(/[&<>'"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[c]));
  const fmt = seconds => `${String(Math.max(0, Math.floor(Number(seconds) || 0) / 60 | 0)).padStart(2, '0')}:${String(Math.max(0, Number(seconds) || 0) % 60).padStart(2, '0')}`;
  const fmtDate = value => value ? new Date(value).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '—';
  const money = value => Number(value || 0).toFixed(1).replace('.0', '');
  const statusLabel = value => ({ in_progress: 'IN PROGRESS', submitted: 'SUBMITTED', auto_submitted: 'AUTO-SUBMITTED', pending_review: 'PENDING REVIEW', graded: 'GRADED', practice: 'PRACTICE' }[value] || String(value || '').toUpperCase());
  const letter = index => String.fromCharCode(65 + index);

  async function api(path, options = {}) {
    const response = await fetch(path, { headers: { 'Content-Type': 'application/json', ...(options.headers || {}) }, ...options });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) { const error = new Error(data.error || `Request failed (${response.status})`); error.status = response.status; error.data = data; throw error; }
    return data;
  }

  function notice(message, kind = 'info', duration = 4200) {
    let node = $('.flash');
    if (!node) { node = document.createElement('div'); node.className = 'flash'; document.body.appendChild(node); }
    node.className = `flash ${kind}`; node.textContent = message; clearTimeout(notice.timer); notice.timer = setTimeout(() => node.remove(), duration);
  }

  function shellIntro(kicker, title, body, action = '') { return `<div class="section-kicker">${esc(kicker)}</div><h1>${esc(title)}</h1><p class="lede">${esc(body)}</p>${action}`; }

  function studentGroupKey(student) { return `${student.class_name || 'Unassigned'}|||${student.section || '—'}`; }
  function studentGroupLabel(student) { return `${student.class_name || 'Unassigned'} · Section ${student.section || '—'}`; }
  function sortedStudents(students) { return [...students].sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), undefined, { sensitivity: 'base', numeric: true })); }
  function renderStudentOptions(students, groupKey) {
    return sortedStudents(students.filter(student => studentGroupKey(student) === groupKey)).map(student => `<option value="${student.id}">${esc(student.roll_no || '—')}. ${esc(student.name)}</option>`).join('');
  }

  async function renderStudent() {
    clearInterval(state.timer); state.attempt = null; state.practice = false;
    try {
      const data = await api('/api/active'); state.active = data.test;
      if (!data.test) { app.innerHTML = `<section class="empty-state">${shellIntro('STUDENT PORTAL', 'No paper is live yet', 'Ask your teacher to publish the active question paper. This room is ready when they are.')}</section>`; return; }
      const groups = [...new Map(sortedStudents(data.students).map(student => [studentGroupKey(student), student])).values()].sort((a, b) => studentGroupLabel(a).localeCompare(studentGroupLabel(b), undefined, { numeric: true, sensitivity: 'base' }));
      app.innerHTML = `<div class="portal-layout"><section class="intro-panel">${shellIntro('STUDENT PORTAL', 'Your attempt is on the clock.', 'Choose your class and section first, then select your name and start when you are ready.', '<div class="signal-line"><span class="status-dot"></span> Local server connected</div>')}</section><section class="card start-card"><div class="card-label">ACTIVE PAPER</div><h2>${esc(data.test.title)}</h2><div class="paper-facts"><div><span>TIME LIMIT</span><strong>${Math.floor(data.test.duration_seconds / 60)} min ${data.test.duration_seconds % 60 ? `${data.test.duration_seconds % 60} sec` : ''}</strong></div><div><span>QUESTIONS</span><strong>${data.test.questions.length}</strong></div><div><span>MODE</span><strong>LAN / LOCAL</strong></div></div><form id="start-form" class="stack-form"><label>Class & section<select id="student-group" required><option value="">Select class and section</option>${groups.map(group => `<option value="${esc(studentGroupKey(group))}">${esc(studentGroupLabel(group))}</option>`).join('')}</select></label><label>Student name<select id="student-id" required disabled><option value="">Select class and section first</option></select></label>${data.test.test_pin ? '<label>Test code<input id="test-pin" autocomplete="off" placeholder="Enter the code from your teacher"></label>' : ''}<button class="button primary full" type="submit">Start exam <span>→</span></button><p class="form-note">If this student has already submitted, the next session opens as practice only and is not recorded.</p></form></section></div>`;
      const groupSelect = $('#student-group'); const studentSelect = $('#student-id');
      groupSelect.addEventListener('change', () => { const selected = groupSelect.value; studentSelect.innerHTML = selected ? `<option value="">Select your name</option>${renderStudentOptions(data.students, selected)}` : '<option value="">Select class and section first</option>'; studentSelect.disabled = !selected; });
      $('#start-form').addEventListener('submit', async e => {
        e.preventDefault(); const button = $('button', e.currentTarget); button.disabled = true;
        try {
          const result = await api('/api/student/start', { method: 'POST', body: JSON.stringify({ student_id: Number(studentSelect.value), test_pin: $('#test-pin')?.value || '' }) });
          if (result.already_submitted) { state.practice = true; state.attempt = practiceAttempt(result.test, result.student); notice('This test was already submitted. You are entering practice mode; nothing here will be recorded.', 'info', 6500); }
          else { state.attempt = result; state.practice = false; }
          renderExam();
        } catch (error) { notice(error.message, 'error'); button.disabled = false; }
      });
    } catch (error) { app.innerHTML = `<section class="empty-state"><h1>Could not load the portal</h1><p>${esc(error.message)}</p></section>`; }
  }

  function practiceAttempt(test, student) {
    const now = new Date(), duration = Number(test.duration_seconds);
    return { id: null, status: 'practice', practice: true, title: test.title, student_name: student.name, roll_no: student.roll_no, started_at: now.toISOString(), expires_at: new Date(now.getTime() + duration * 1000).toISOString(), remaining_seconds: duration, questions: test.questions.map(q => ({ ...q, response_text: '', awarded_marks: 0, is_correct: null })) };
  }

  function renderExam() {
    const attempt = state.attempt; if (!attempt) return renderStudent();
    const practice = state.practice || attempt.practice; const locked = !practice && attempt.status !== 'in_progress'; const questions = attempt.questions || [];
    app.innerHTML = `<div class="exam-layout"><section class="exam-main"><div class="exam-heading"><div><div class="section-kicker">${practice ? 'PRACTICE SESSION' : locked ? 'ATTEMPT CLOSED' : 'LIVE ATTEMPT'}</div><h1>${esc(attempt.title)}</h1><p class="muted">${esc(attempt.student_name)}${attempt.roll_no ? ` · ${esc(attempt.roll_no)}` : ''}</p></div><span class="state-badge ${practice ? 'practice' : locked ? 'locked' : 'live'}">${practice ? 'NOT RECORDED' : locked ? statusLabel(attempt.status) : 'IN PROGRESS'}</span></div><div id="question-list" class="question-list">${questions.map((q, index) => questionMarkup(q, index, locked && !practice)).join('')}</div>${practice ? '<button id="practice-exit" class="button ghost full">Exit practice and return home</button>' : locked ? `<div class="submitted-panel"><span class="checkmark">✓</span><div><strong>Answers locked.</strong><p>This attempt was recorded ${fmtDate(attempt.submitted_at)}. Your teacher can review the result in the admin dashboard.</p></div></div>` : '<button id="submit-open" class="button danger full">Lock answers and submit the paper</button>'}</section><aside class="exam-rail"><div class="timer-card ${locked ? 'locked' : ''}"><div class="card-label">${practice ? 'PRACTICE CLOCK' : 'SERVER CLOCK'}</div><div id="timer" class="timer">${fmt(attempt.remaining_seconds)}</div><p id="timer-caption">${practice ? 'Practice answers are not saved.' : locked ? 'This attempt is closed.' : 'Remaining time'}</p></div><div class="rail-card"><div class="card-label">PAPER MAP</div>${questions.map((q, i) => `<a href="#question-${q.id}" class="map-row"><span>${String(i + 1).padStart(2, '0')}</span><span>${q.q_type === 'mcq' ? 'MCQ' : 'WRITTEN'}</span></a>`).join('')}</div><div id="save-state" class="save-state">${practice ? 'Practice only · not saved' : locked ? 'Submission recorded' : 'Ready to save'}</div></aside></div>`;
    if (practice || !locked) { attachAnswerHandlers(); startTimer(); installExamGuards(); }
    if (practice) $('#practice-exit').addEventListener('click', renderStudent);
    if (!practice && !locked) $('#submit-open').addEventListener('click', openSubmitModal);
    if (!practice && locked) scheduleReturnHome();
  }

  function questionMarkup(q, index, locked) {
    const response = q.response_text || ''; const disabled = locked ? 'disabled' : '';
    const control = q.q_type === 'mcq' ? `<div class="option-list">${(q.options || []).map((option, i) => `<label class="option"><input type="radio" name="q-${q.id}" value="${esc(option)}" ${response === option ? 'checked' : ''} ${disabled}><span class="option-key">${letter(i)}</span><span>${esc(option)}</span></label>`).join('')}</div>` : `<textarea class="subjective-input" data-question-id="${q.id}" ${disabled} placeholder="Write your answer here…">${esc(response)}</textarea>`;
    return `<article id="question-${q.id}" class="question-card"><div class="question-top"><span class="question-number">${String(index + 1).padStart(2, '0')}</span><span class="question-type">${q.q_type === 'mcq' ? 'MULTIPLE CHOICE' : 'SUBJECTIVE'} · ${money(q.max_marks)} ${Number(q.max_marks) === 1 ? 'MARK' : 'MARKS'}</span></div><h2>${esc(q.prompt)}</h2>${control}<div class="question-save" data-save-for="${q.id}"></div></article>`;
  }

  function attachAnswerHandlers() {
    $$('#question-list input[type="radio"], #question-list textarea').forEach(input => {
      const save = (immediate = false) => { const questionId = Number(input.dataset.questionId || input.name.replace('q-', '')); const response = input.value; if (state.practice) { const q = state.attempt.questions.find(item => item.id === questionId); if (q) q.response_text = response; return; } queueSave(questionId, response, immediate); };
      input.addEventListener('change', save); input.addEventListener('blur', () => save(true));
    });
  }

  function queueSave(questionId, response, immediate = false) {
    const local = state.saving.get(questionId) || {}; clearTimeout(local.timer); const target = document.querySelector(`[data-save-for="${questionId}"]`); if (target) target.textContent = 'Saving…'; if ($('#save-state')) $('#save-state').textContent = 'Saving draft…';
    const persist = async () => { try { await api(`/api/attempt/${state.attempt.id}/answer`, { method: 'POST', body: JSON.stringify({ question_id: questionId, response_text: response }) }); if (target) target.textContent = 'Saved'; if ($('#save-state')) $('#save-state').textContent = `All changes saved · ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`; } catch (error) { if (error.status === 409) { state.attempt = { ...state.attempt, status: 'auto_submitted' }; renderExam(); } else notice(error.message, 'error'); } };
    local.timer = setTimeout(persist, immediate ? 0 : 3000); state.saving.set(questionId, local);
  }

  function startTimer() {
    clearInterval(state.timer); let remaining = Number(state.attempt.remaining_seconds || 0);
    state.timer = setInterval(async () => { remaining -= 1; const timer = $('#timer'); if (timer) { timer.textContent = fmt(remaining); timer.classList.toggle('urgent', remaining <= 60); } if (remaining <= 0) { clearInterval(state.timer); if (state.practice) { notice('Practice clock finished. Nothing was recorded.', 'info'); setTimeout(renderStudent, 2500); } else await autoSubmit(); } }, 1000);
  }

  function installExamGuards() {
    if (state.practice) return;
    window.onkeydown = event => {
      const refresh = event.key === 'F5' || ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'r');
      if (refresh) { event.preventDefault(); notice('Refresh is disabled during an active test. Your exam is still open.', 'info'); return; }
      const navigation = (event.altKey && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) || event.key === 'BrowserBack' || event.key === 'BrowserForward';
      if (navigation) { event.preventDefault(); state.navViolations = (state.navViolations || 0) + 1; if (state.navViolations === 1) notice('Navigation is blocked during the test. A second attempt will submit your test.', 'error', 6000); else { notice('This test is now being submitted. If this was accidental, contact your teacher.', 'error', 7000); autoSubmit(); } }
    };
  }

  async function autoSubmit() {
    $$('#question-list input, #question-list textarea, #submit-open').forEach(node => node.disabled = true); if ($('#timer-caption')) $('#timer-caption').textContent = 'Recording submission…';
    try { state.attempt = await api(`/api/attempt/${state.attempt.id}/submit`, { method: 'POST', body: JSON.stringify({ submit_reason: 'timer_expired' }) }); clearInterval(state.timer); renderExam(); } catch (error) { notice(error.message, 'error'); }
  }

  function scheduleReturnHome() {
    if (state.returnTimer) return;
    let seconds = 5; notice(`Submission recorded. Returning to the student portal in ${seconds} seconds.`, 'success', 6000);
    state.returnTimer = setInterval(() => { seconds -= 1; if (seconds > 0) notice(`Submission recorded. Returning to the student portal in ${seconds} seconds.`, 'success', 1500); else { clearInterval(state.returnTimer); state.returnTimer = null; window.onkeydown = null; renderStudent(); } }, 1000);
  }

  function openSubmitModal() {
    const modal = document.createElement('div'); modal.className = 'modal-backdrop'; modal.innerHTML = `<div class="modal" role="dialog" aria-modal="true"><div class="card-label">FINAL SUBMISSION</div><h2>Lock answers and submit?</h2><p>This cannot be undone. Type <strong>completed</strong> to confirm that you are ready to submit this attempt.</p><input id="confirm-word" autocomplete="off" placeholder="Type completed"><div class="modal-actions"><button class="button ghost" id="cancel-submit">Keep working</button><button class="button danger" id="confirm-submit" disabled>Submit attempt</button></div></div>`; document.body.appendChild(modal);
    const input = $('#confirm-word', modal), confirm = $('#confirm-submit', modal); input.focus(); input.addEventListener('input', () => confirm.disabled = input.value.trim().toLowerCase() !== 'completed'); $('#cancel-submit', modal).addEventListener('click', () => modal.remove());
    confirm.addEventListener('click', async () => { confirm.disabled = true; try { state.attempt = await api(`/api/attempt/${state.attempt.id}/submit`, { method: 'POST', body: JSON.stringify({ submit_reason: 'manual' }) }); modal.remove(); clearInterval(state.timer); renderExam(); } catch (error) { notice(error.message, 'error'); confirm.disabled = false; } });
  }

  async function renderAdmin() {
    try { state.admin = await api('/api/admin/data'); renderAdminView(); } catch (error) { if (error.status === 401) return renderAdminLogin(); app.innerHTML = `<section class="empty-state"><h1>Admin dashboard unavailable</h1><p>${esc(error.message)}</p></section>`; }
  }

  function renderAdminLogin() {
    app.innerHTML = `<div class="admin-login"><section class="intro-panel">${shellIntro('TEACHER CONSOLE', 'Keep the room moving.', 'The admin console stays on this local host. Use the local PIN to manage the roster, publish a paper, and review submissions.', '<div class="signal-line"><span class="status-dot"></span> Local-only access gate</div>')}</section><section class="card login-card"><div class="card-label">ADMIN ACCESS</div><h2>Enter teacher PIN</h2><form id="admin-login" class="stack-form"><label>PIN<input id="admin-pin" type="password" inputmode="numeric" autocomplete="current-password" required autofocus></label><button class="button primary full">Open dashboard <span>→</span></button><p class="form-note">For the seeded demo, the default PIN is <code>1234</code>. Change it with <code>LOCALEXAM_ADMIN_PIN</code> before classroom use.</p></form></section></div>`;
    $('#admin-login').addEventListener('submit', async e => { e.preventDefault(); try { await api('/api/admin/login', { method: 'POST', body: JSON.stringify({ pin: $('#admin-pin').value }) }); renderAdmin(); } catch (error) { notice(error.message, 'error'); } });
  }

  function adminNav() { return `<aside class="admin-rail"><div class="section-kicker">TEACHER CONSOLE</div><h1>Control room</h1><p class="muted">One class. One live paper. No cloud dependency.</p><nav class="admin-nav"><button data-view="overview" class="${state.adminView === 'overview' ? 'selected' : ''}">Overview</button><button data-view="students" class="${state.adminView === 'students' ? 'selected' : ''}">Students</button><button data-view="papers" class="${state.adminView === 'papers' ? 'selected' : ''}">Question papers</button><button data-view="results" class="${state.adminView === 'results' ? 'selected' : ''}">Results</button></nav><button id="backup" class="button ghost full">Backup SQLite</button></aside>`; }

  function renderAdminView() {
    const data = state.admin; app.innerHTML = `<div class="admin-layout">${adminNav()}<section class="admin-content"><div class="admin-header"><div><div class="section-kicker">${data.tests.some(t => t.is_active) ? 'PAPER LIVE' : 'NO PAPER LIVE'}</div><h2>${state.adminView === 'overview' ? 'Control room overview' : state.adminView === 'students' ? 'Student roster' : state.adminView === 'papers' ? 'Question papers' : 'Results & grading'}</h2></div><span class="state-badge ${data.tests.some(t => t.is_active) ? 'live' : 'locked'}">${data.tests.some(t => t.is_active) ? 'LIVE' : 'DRAFT MODE'}</span></div><div id="admin-view-content">${adminViewMarkup(data)}</div></section></div>`;
    $$('.admin-nav button').forEach(button => button.addEventListener('click', () => { state.adminView = button.dataset.view; state.selectedPaperId = null; state.selectedAttemptId = null; renderAdminView(); }));
    $('#backup').addEventListener('click', async () => { try { const result = await api('/api/admin/backup', { method: 'POST', body: '{}' }); notice(`Backup written: ${result.filename}`, 'success'); } catch (error) { notice(error.message, 'error'); } });
    attachAdminViewActions();
  }

  function adminViewMarkup(data) { if (state.adminView === 'students') return studentSection(data.students); if (state.adminView === 'papers') return state.selectedAttemptId ? attemptDetail(data) : state.selectedPaperId ? paperDetail(data, state.selectedPaperId) : papersSection(data.tests); if (state.adminView === 'results') return resultsSection(data); return overviewSection(data); }

  function overviewSection(data) { const active = data.tests.find(t => t.is_active); return `<section class="overview-grid"><div class="stat-card"><span>STUDENTS</span><strong>${data.students.length}</strong><small>in current roster</small></div><div class="stat-card"><span>SUBMISSIONS</span><strong>${data.stats.count}</strong><small>ready for review</small></div><div class="stat-card"><span>AVERAGE</span><strong>${money(data.stats.average)}</strong><small>marks across submissions</small></div><div class="stat-card"><span>RANGE</span><strong>${money(data.stats.lowest)} — ${money(data.stats.highest)}</strong><small>lowest to highest</small></div></section><section class="card admin-section overview-note"><div class="card-label">CURRENT PAPER</div><h2>${active ? esc(active.title) : 'No paper is live'}</h2><p class="muted">${active ? `${active.questions.length} questions · ${Math.floor(active.duration_seconds / 60)} minutes · ${active.active_attempts} students currently taking it.` : 'Open Question papers to create or publish a paper.'}</p></section>`; }

  function studentSection(students) {
    const classes = [...new Set(students.map(s => s.class_name).filter(Boolean))].sort(); const visible = state.classFilter ? students.filter(s => s.class_name === state.classFilter) : students;
    return `<section class="card admin-section"><div class="section-heading"><div><div class="card-label">ROSTER</div><h2>Students</h2></div><span class="count-pill">${visible.length} shown</span></div><form id="student-form" class="student-form"><label>Name<input id="student-name" required placeholder="Student name"></label><label>Roll no.<input id="student-roll" placeholder="e.g. 07"></label><label>Class<input id="student-class" placeholder="e.g. 10"></label><label>Section<input id="student-section" placeholder="e.g. A"></label><button class="button primary">Add student</button></form><form id="bulk-form" class="bulk-form"><textarea id="bulk-lines" placeholder="Bulk paste: Name, RollNo, Class, Section&#10;Asha Rao, 07, 10, A"></textarea><button class="button ghost">Import lines</button></form><div class="filter-row"><label>Show class<select id="class-filter"><option value="">All classes</option>${classes.map(c => `<option ${state.classFilter === c ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label></div><div class="roster-list">${visible.length ? visible.map(s => `<div class="roster-row"><div><strong>${esc(s.name)}</strong><span>${esc(s.roll_no || 'No roll')} · Class ${esc(s.class_name || '—')}${s.section ? ` · Section ${esc(s.section)}` : ''}</span></div><div><button class="icon-button edit-student" data-id="${s.id}" title="Edit student">✎</button><button class="icon-button delete-student" data-id="${s.id}" title="Remove student">×</button></div></div>`).join('') : '<p class="muted">No students match this class.</p>'}</div></section>`;
  }

  function durationFields(seconds, prefix = 'test') { const value = Number(seconds || 600); return `<label>Minutes<input id="${prefix}-minutes" type="number" min="0" max="1440" value="${Math.floor(value / 60)}" required></label><label>Seconds<input id="${prefix}-seconds" type="number" min="0" max="59" value="${value % 60}" required></label>`; }
  function builderQuestion(index, type, q = {}) {
    const options = q.options || []; const selected = q.correct_option || ''; const select = options.length ? options.map((option, i) => `<option value="${esc(option)}" ${selected === option ? 'selected' : ''}>Option ${letter(i)}</option>`).join('') : '<option value="">Add options first</option>';
    return `<div class="builder-question" data-builder-index="${index}"><div class="builder-q-head"><span class="question-number">${String(index + 1).padStart(2, '0')}</span><select class="builder-type"><option value="mcq" ${type === 'mcq' ? 'selected' : ''}>MCQ</option><option value="subjective" ${type === 'subjective' ? 'selected' : ''}>Subjective</option></select><button type="button" class="icon-button remove-question">×</button></div><label>Prompt<textarea class="builder-prompt" required>${esc(q.prompt || '')}</textarea></label><div class="builder-q-fields">${type === 'mcq' ? `<label>Options <span class="muted">one per line</span><textarea class="builder-options" placeholder="Option A&#10;Option B&#10;Option C&#10;Option D">${esc(options.join('\n'))}</textarea></label><label>Correct option<select class="builder-correct">${select}</select><small>Select by option letter; option text is never shown in the key selector.</small></label>` : `<label>Rubric note <span class="muted">optional</span><textarea class="builder-rubric">${esc(q.rubric || '')}</textarea></label>`}<label>Max marks<input class="builder-marks" type="number" min="0" step="0.5" value="${q.max_marks ?? (type === 'mcq' ? 1 : 2)}"></label></div></div>`;
  }

  function paperForm(test = null) {
    const questions = test?.questions || [{ q_type: 'mcq', prompt: '', options: [], correct_option: '', max_marks: 1 }];
    return `<form id="paper-form" class="paper-form"><div class="builder-meta"><label>Test title<input id="test-title" value="${esc(test?.title || '')}" required></label>${durationFields(test?.duration_seconds || 600)}<label>Test PIN <span class="muted">optional</span><input id="test-pin-create" value="${esc(test?.test_pin || '')}"></label></div><div id="builder-questions" class="builder-questions">${questions.map((q, i) => builderQuestion(i, q.q_type, q)).join('')}</div><div class="builder-actions"><button type="button" class="button ghost" id="add-mcq">+ MCQ</button><button type="button" class="button ghost" id="add-subjective">+ Subjective</button><button class="button primary">${test ? 'Save changes' : 'Save paper'}</button></div></form>`;
  }

  function papersSection(data) { return `<section class="card admin-section"><div class="section-heading"><div><div class="card-label">PAPER LIBRARY</div><h2>Create or open a paper</h2></div><span class="count-pill">${data.length} saved</span></div>${paperForm()}<div class="saved-papers">${data.length ? data.map(t => `<div class="paper-row"><div><strong>${esc(t.title)}</strong><span>${Math.floor(t.duration_seconds / 60)}m ${t.duration_seconds % 60}s · ${t.questions.length} questions · ${t.active_attempts} active takers</span></div><div class="row-actions"><button class="button tiny open-paper" data-id="${t.id}">Open</button>${t.is_active ? '<span class="state-badge live">LIVE</span>' : `<button class="button tiny activate-test" data-id="${t.id}">Publish</button>`}</div></div>`).join('') : '<p class="muted">No papers yet.</p>'}</div></section>`; }

  function paperDetail(data, id) { const paper = data.tests.find(t => t.id === Number(id)); if (!paper) return '<p class="muted">Paper not found.</p>'; const attempts = data.attempts.filter(a => a.test_id === paper.id); return `<section class="card admin-section"><button class="button ghost back-paper">← Back to papers</button><div class="section-heading detail-heading"><div><div class="card-label">QUESTION PAPER</div><h2>${esc(paper.title)}</h2><p class="muted">${Math.floor(paper.duration_seconds / 60)}m ${paper.duration_seconds % 60}s · ${paper.questions.length} questions · ${paper.active_attempts} currently taking</p></div><div class="row-actions"><button class="button tiny edit-paper" data-id="${paper.id}" ${paper.active_attempts ? 'disabled title="Cannot edit while students are taking this paper"' : ''}>Edit</button><button class="button tiny danger delete-paper" data-id="${paper.id}" ${paper.active_attempts ? 'disabled title="Cannot delete while students are taking this paper"' : ''}>Delete</button></div></div><div class="paper-question-preview">${paper.questions.map((q, i) => `<article class="preview-question"><span class="question-number">${String(i + 1).padStart(2, '0')}</span><div><strong>${esc(q.prompt)}</strong><span>${q.q_type === 'mcq' ? `MCQ · ${q.options.map((o, j) => `Option ${letter(j)}`).join(', ')}` : 'Subjective'} · ${money(q.max_marks)} marks</span></div></article>`).join('')}</div><h3 class="subheading">Students who gave this test</h3><div class="paper-attempts">${attempts.length ? attempts.map(a => `<button class="attempt-row" data-attempt-id="${a.id}"><span><strong>${esc(a.student_name)}</strong><small>${esc(a.roll_no || 'No roll')} · ${statusLabel(a.status)}</small></span><b>${money(a.total_score)} marks</b></button>`).join('') : '<p class="muted">No attempts yet.</p>'}</div></section>`; }

  function indicator(answer, q) { if (!answer || !answer.response_text) return '<span class="mark-indicator warn">!</span>'; if (q.q_type === 'mcq') return answer.is_correct === 1 ? '<span class="mark-indicator correct">✓</span>' : '<span class="mark-indicator wrong">×</span>'; if (Number(answer.awarded_marks) >= Number(q.max_marks)) return '<span class="mark-indicator correct">✓</span>'; if (Number(answer.awarded_marks) > 0) return '<span class="mark-indicator partial">~</span>'; return '<span class="mark-indicator wrong">×</span>'; }
  function attemptDetail(data) { const attempt = data.attempts.find(a => a.id === Number(state.selectedAttemptId)); if (!attempt) return '<p class="muted">Attempt not found.</p>'; const paper = data.tests.find(t => t.id === attempt.test_id); return `<section class="card admin-section"><button class="button ghost back-paper">← Back to paper</button><div class="section-heading"><div><div class="card-label">STUDENT REVIEW</div><h2>${esc(attempt.student_name)}</h2><p class="muted">${esc(paper?.title || attempt.title)} · ${statusLabel(attempt.status)} · ${fmtDate(attempt.submitted_at)}</p></div><strong class="detail-score">${money(attempt.total_score)} marks</strong></div><div class="attempt-questions">${(paper?.questions || []).map((q, i) => { const answer = attempt.answers.find(a => a.question_id === q.id); return `<article class="attempt-question"><div class="attempt-question-head"><span>${String(i + 1).padStart(2, '0')}</span>${indicator(answer, q)}<strong>${esc(q.prompt)}</strong><b>${money(answer?.awarded_marks || 0)} / ${money(q.max_marks)}</b></div><p>${esc(answer?.response_text || 'Not attempted')}</p>${q.q_type === 'subjective' ? `<div class="grade-controls"><input class="grade-score" data-answer-id="${answer?.id || ''}" type="number" min="0" max="${q.max_marks}" step="0.5" value="${answer?.awarded_marks || 0}" ${answer ? '' : 'disabled'}><button class="button tiny grade-answer" data-answer-id="${answer?.id || ''}" ${answer ? '' : 'disabled'}>Save marks</button></div>` : ''}</article>`; }).join('')}</div></section>`; }

  function resultsSection(data) { return `<section class="card admin-section"><div class="section-heading"><div><div class="card-label">MARKBOOK</div><h2>Results & grading</h2></div><span class="count-pill">${data.attempts.length} attempts</span></div><div class="accuracy-list"><div class="card-label">MCQ ACCURACY</div>${data.stats.accuracy.length ? data.stats.accuracy.map(row => `<div class="accuracy-row"><span>${esc(row.prompt)}</span><strong>${row.percentage}%</strong><div class="bar"><i style="width:${row.percentage}%"></i></div></div>`).join('') : '<p class="muted">Accuracy appears after students submit.</p>'}</div><div class="results-list">${data.attempts.length ? data.attempts.map(a => `<button class="attempt-row result-link" data-paper-id="${a.test_id}" data-attempt-id="${a.id}"><span><strong>${esc(a.student_name)}</strong><small>${esc(a.title)} · ${statusLabel(a.grading_status)}</small></span><b>${money(a.total_score)} marks</b></button>`).join('') : '<div class="empty-inline">No submissions yet.</div>'}</div></section>`; }

  function attachAdminViewActions() {
    if (state.adminView === 'students') attachStudentActions();
    if (state.adminView === 'papers') attachPaperActions();
    if (state.adminView === 'results') $$('.result-link').forEach(b => b.addEventListener('click', () => { state.adminView = 'papers'; state.selectedPaperId = Number(b.dataset.paperId); state.selectedAttemptId = Number(b.dataset.attemptId); renderAdminView(); }));
    if (state.adminView === 'papers' && state.selectedPaperId && state.selectedAttemptId) attachAttemptActions();
  }

  function attachStudentActions() {
    $('#class-filter')?.addEventListener('change', e => { state.classFilter = e.target.value; renderAdminView(); });
    $('#student-form')?.addEventListener('submit', async e => { e.preventDefault(); try { await api('/api/admin/students', { method: 'POST', body: JSON.stringify({ name: $('#student-name').value, roll_no: $('#student-roll').value, class_name: $('#student-class').value, section: $('#student-section').value }) }); await renderAdmin(); notice('Student added.', 'success'); } catch (error) { notice(error.message, 'error'); } });
    $('#bulk-form')?.addEventListener('submit', async e => { e.preventDefault(); try { const result = await api('/api/admin/students/bulk', { method: 'POST', body: JSON.stringify({ lines: $('#bulk-lines').value }) }); await renderAdmin(); notice(`${result.inserted} students imported.`, 'success'); } catch (error) { notice(error.message, 'error'); } });
    $$('.delete-student').forEach(button => button.addEventListener('click', async () => { if (!confirm('Remove this student? Their attempts will also be removed.')) return; try { await api(`/api/admin/students/${button.dataset.id}`, { method: 'DELETE' }); renderAdmin(); } catch (error) { notice(error.message, 'error'); } }));
    $$('.edit-student').forEach(button => button.addEventListener('click', async () => { const s = state.admin.students.find(item => item.id === Number(button.dataset.id)); const name = prompt('Student name', s.name); if (name === null) return; const roll = prompt('Roll number', s.roll_no || ''); if (roll === null) return; const cls = prompt('Class', s.class_name || ''); if (cls === null) return; const section = prompt('Section', s.section || ''); if (section === null) return; try { await api(`/api/admin/students/${s.id}`, { method: 'POST', body: JSON.stringify({ name, roll_no: roll, class_name: cls, section }) }); await renderAdmin(); notice('Student updated.', 'success'); } catch (error) { notice(error.message, 'error'); } }));
  }

  function attachPaperActions() {
    const builder = $('#builder-questions');
    const renumber = () => $$('.builder-question', builder).forEach((node, i) => { node.dataset.builderIndex = i; $('.question-number', node).textContent = String(i + 1).padStart(2, '0'); });
    const refreshCorrect = node => { const options = $('.builder-options', node)?.value.split(/\r?\n/).map(v => v.trim()).filter(Boolean) || []; const select = $('.builder-correct', node); if (!select) return; const old = select.value; select.innerHTML = options.length ? options.map((option, i) => `<option value="${esc(option)}">Option ${letter(i)}</option>`).join('') : '<option value="">Add options first</option>'; select.value = options.includes(old) ? old : options[0] || ''; };
    const attachNode = node => { $('.builder-options', node)?.addEventListener('input', () => refreshCorrect(node)); $('.builder-type', node).addEventListener('change', e => { const replacement = document.createElement('div'); replacement.innerHTML = builderQuestion(Number(node.dataset.builderIndex), e.target.value); node.replaceWith(replacement.firstElementChild); attachNode($(`.builder-question[data-builder-index="${node.dataset.builderIndex}"]`)); }); $('.remove-question', node).addEventListener('click', () => { if ($$('.builder-question', builder).length > 1) { node.remove(); renumber(); } }); };
    const add = type => { const index = $$('.builder-question', builder).length; builder.insertAdjacentHTML('beforeend', builderQuestion(index, type)); attachNode($('.builder-question:last-child', builder)); };
    $$('.builder-question', builder).forEach(attachNode); $('#add-mcq')?.addEventListener('click', () => add('mcq')); $('#add-subjective')?.addEventListener('click', () => add('subjective'));
    $('#paper-form')?.addEventListener('submit', async e => { e.preventDefault(); const questions = $$('.builder-question', builder).map(node => { const type = $('.builder-type', node).value; const options = type === 'mcq' ? $('.builder-options', node).value.split(/\r?\n/).map(v => v.trim()).filter(Boolean) : []; return { q_type: type, prompt: $('.builder-prompt', node).value, options, correct_option: type === 'mcq' ? $('.builder-correct', node).value : '', max_marks: Number($('.builder-marks', node).value || 0), rubric: type === 'subjective' ? $('.builder-rubric', node).value : '' }; }); const minutes = Number($('#test-minutes').value || 0), seconds = Number($('#test-seconds').value || 0); const payload = { title: $('#test-title').value, duration_seconds: minutes * 60 + seconds, test_pin: $('#test-pin-create').value, questions }; try { const editId = $('#paper-form').dataset.editId; await api(editId ? `/api/admin/tests/${editId}` : '/api/admin/tests', { method: 'POST', body: JSON.stringify(payload) }); await renderAdmin(); notice(editId ? 'Paper updated.' : 'Paper saved.', 'success'); } catch (error) { notice(error.message, 'error'); } });
    $$('.open-paper').forEach(b => b.addEventListener('click', () => { state.selectedPaperId = Number(b.dataset.id); renderAdminView(); })); $$('.back-paper').forEach(b => b.addEventListener('click', () => { state.selectedPaperId = null; state.selectedAttemptId = null; renderAdminView(); })); $$('.activate-test').forEach(b => b.addEventListener('click', async () => { try { await api(`/api/admin/tests/${b.dataset.id}/activate`, { method: 'POST', body: '{}' }); await renderAdmin(); notice('Paper is now live.', 'success'); } catch (error) { notice(error.message, 'error'); } })); $$('.edit-paper').forEach(b => b.addEventListener('click', () => { const paper = state.admin.tests.find(t => t.id === Number(b.dataset.id)); app.querySelector('#admin-view-content').innerHTML = `<section class="card admin-section"><button class="button ghost back-paper">← Cancel</button><div class="card-label">EDIT PAPER</div>${paperForm(paper)}</section>`; $('#paper-form').dataset.editId = paper.id; attachPaperActions(); })); $$('.delete-paper').forEach(b => b.addEventListener('click', async () => { if (!confirm('Delete this question paper and its recorded attempts?')) return; try { await api(`/api/admin/tests/${b.dataset.id}`, { method: 'DELETE' }); state.selectedPaperId = null; await renderAdmin(); notice('Paper deleted.', 'success'); } catch (error) { notice(error.message, 'error'); } })); $$('.attempt-row').forEach(b => b.addEventListener('click', () => { state.selectedAttemptId = Number(b.dataset.attemptId); renderAdminView(); }));
  }

  function attachAttemptActions() { $('.back-paper')?.addEventListener('click', () => { state.selectedAttemptId = null; renderAdminView(); }); attachResultActions(); }
  function attachResultActions() { $$('.grade-answer').forEach(button => button.addEventListener('click', async () => { const input = $(`.grade-score[data-answer-id="${button.dataset.answerId}"]`); try { await api(`/api/admin/answers/${button.dataset.answerId}/grade`, { method: 'POST', body: JSON.stringify({ awarded_marks: Number(input.value) }) }); await renderAdmin(); state.adminView = 'papers'; notice('Grade saved and total recalculated.', 'success'); } catch (error) { notice(error.message, 'error'); } })); }

  if (view === 'admin') renderAdmin(); else renderStudent();
})();
