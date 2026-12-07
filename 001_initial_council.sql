-- 001_initial_council.sql
-- Eurotools Academics Vertical Council Portal Schema (SQLite compatible, migration-safe)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT
);

-- Core Identity & Roster
CREATE TABLE IF NOT EXISTS persons (
    person_id TEXT PRIMARY KEY,
    sr_number TEXT UNIQUE NOT NULL,
    council_id TEXT UNIQUE NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    photo_url TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    is_backend_operator INTEGER NOT NULL DEFAULT 0,
    must_reset_password INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_persons_email ON persons(email);
CREATE INDEX IF NOT EXISTS idx_persons_name ON persons(full_name);

CREATE TABLE IF NOT EXISTS role_assignments (
    assignment_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL REFERENCES persons(person_id),
    academic_year TEXT NOT NULL,
    role_code TEXT NOT NULL,
    cell TEXT NOT NULL,
    grade INTEGER,
    section TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (person_id, academic_year, role_code, grade, section)
);

CREATE INDEX IF NOT EXISTS idx_roles_person_year ON role_assignments(person_id, academic_year, is_active);
CREATE INDEX IF NOT EXISTS idx_roles_code ON role_assignments(role_code, is_active);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL REFERENCES persons(person_id),
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_person ON sessions(person_id);

CREATE TABLE IF NOT EXISTS rate_limits (
    bucket_key TEXT PRIMARY KEY,
    window_start INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    actor_person_id TEXT REFERENCES persons(person_id),
    effective_owner_person_id TEXT REFERENCES persons(person_id),
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    changed_fields_json TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_logs(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_logs(actor_person_id, created_at);

-- Activity Feed (persistent My Activity)
CREATE TABLE IF NOT EXISTS activity_entries (
    activity_id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id TEXT NOT NULL REFERENCES persons(person_id),
    created_at TEXT NOT NULL,
    action_label TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    link_url TEXT NOT NULL,
    current_state TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_activity_person ON activity_entries(person_id, created_at DESC);

-- Mentoring & General Concerns
CREATE TABLE IF NOT EXISTS mentoring_requests (
    request_id TEXT PRIMARY KEY,
    academic_year TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('portal', 'paper', 'grade_concern', 'mentor_proposal')),
    concern_kind TEXT NOT NULL DEFAULT 'mentoring' CHECK (concern_kind IN ('mentoring', 'other_academic')),
    routed_cell TEXT NOT NULL DEFAULT 'student_support',
    originating_person_id TEXT NOT NULL REFERENCES persons(person_id),
    entered_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    proposer_person_id TEXT REFERENCES persons(person_id),
    grade INTEGER NOT NULL,
    sections_json TEXT NOT NULL, -- JSON array e.g. ["A"] or ["A", "B"]
    subject TEXT NOT NULL,
    chapter_topic TEXT NOT NULL,
    difficulty TEXT NOT NULL DEFAULT '',
    attendee_names_json TEXT NOT NULL DEFAULT '[]',
    planned_headcount INTEGER NOT NULL DEFAULT 0,
    need_by_date TEXT NOT NULL DEFAULT '',
    preferred_time TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    claimed_by_person_id TEXT REFERENCES persons(person_id),
    claimed_at TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    resolution_note TEXT NOT NULL DEFAULT '',
    referred_to_cell TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mreq_status ON mentoring_requests(status, routed_cell);
CREATE INDEX IF NOT EXISTS idx_mreq_origin ON mentoring_requests(originating_person_id);

CREATE TABLE IF NOT EXISTS mentoring_series (
    series_id TEXT PRIMARY KEY,
    academic_year TEXT NOT NULL,
    subject TEXT NOT NULL,
    topic TEXT NOT NULL,
    grade INTEGER NOT NULL,
    sections_json TEXT NOT NULL,
    proposer_person_id TEXT REFERENCES persons(person_id),
    assigned_mentor_id TEXT NOT NULL REFERENCES persons(person_id),
    created_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    planned_headcount INTEGER NOT NULL DEFAULT 0,
    attendee_names_json TEXT NOT NULL DEFAULT '[]',
    verbal_approval_confirmed INTEGER NOT NULL DEFAULT 0,
    verbal_approval_by TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'cancelled')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mentoring_series_requests (
    series_id TEXT NOT NULL REFERENCES mentoring_series(series_id),
    request_id TEXT NOT NULL REFERENCES mentoring_requests(request_id),
    linked_at TEXT NOT NULL,
    linked_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    PRIMARY KEY (series_id, request_id),
    UNIQUE (request_id)
);

CREATE TABLE IF NOT EXISTS mentoring_meetings (
    meeting_id TEXT PRIMARY KEY,
    series_id TEXT NOT NULL REFERENCES mentoring_series(series_id),
    session_number INTEGER NOT NULL,
    meeting_date TEXT NOT NULL, -- YYYY-MM-DD
    slot TEXT NOT NULL,         -- Assembly, Lecture 1..8, Stay-back
    time_label TEXT NOT NULL,
    venue TEXT NOT NULL,
    assigned_mentor_id TEXT NOT NULL REFERENCES persons(person_id),
    status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'clash_reported', 'done', 'cancelled')),
    clash_reason TEXT NOT NULL DEFAULT '',
    clash_reported_by TEXT DEFAULT '',
    completed_at TEXT NOT NULL DEFAULT '',
    completed_by_person_id TEXT REFERENCES persons(person_id),
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_meetings_mentor_date ON mentoring_meetings(assigned_mentor_id, meeting_date, status);
CREATE INDEX IF NOT EXISTS idx_meetings_series ON mentoring_meetings(series_id, session_number);

CREATE TABLE IF NOT EXISTS mentoring_meeting_changes (
    change_id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id TEXT NOT NULL REFERENCES mentoring_meetings(meeting_id),
    changed_at TEXT NOT NULL,
    changed_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    change_type TEXT NOT NULL,
    old_values_json TEXT NOT NULL,
    new_values_json TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS mentoring_feedback_tasks (
    task_id TEXT PRIMARY KEY,
    meeting_id TEXT NOT NULL REFERENCES mentoring_meetings(meeting_id),
    series_id TEXT NOT NULL REFERENCES mentoring_series(series_id),
    grade INTEGER NOT NULL,
    section TEXT NOT NULL,
    rep_person_id TEXT REFERENCES persons(person_id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'submitted')),
    actual_attended_count INTEGER,
    actual_answered_count INTEGER,
    q1_alone_count INTEGER,
    q1_little_help_count INTEGER,
    q1_showing_count INTEGER,
    q2_explanation_notes TEXT NOT NULL DEFAULT '',
    q3_qa_outcome TEXT NOT NULL DEFAULT '',
    q3_notes TEXT NOT NULL DEFAULT '',
    q4_activity_notes TEXT NOT NULL DEFAULT '',
    q5_keep_change_notes TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL DEFAULT '',
    submitted_by_person_id TEXT REFERENCES persons(person_id),
    created_at TEXT NOT NULL,
    UNIQUE (meeting_id, grade, section)
);

-- Curriculum Catalogue & Content Curators
CREATE TABLE IF NOT EXISTS curriculum_import_runs (
    import_id TEXT PRIMARY KEY,
    imported_at TEXT NOT NULL,
    imported_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    source_name TEXT NOT NULL,
    column_mapping_json TEXT NOT NULL,
    summary_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS curriculum_books (
    book_id TEXT PRIMARY KEY,
    academic_year TEXT NOT NULL,
    grade INTEGER NOT NULL,
    subject TEXT NOT NULL,
    book_or_part TEXT NOT NULL,
    external_key TEXT NOT NULL DEFAULT '',
    views_count INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (academic_year, grade, subject, book_or_part)
);

CREATE TABLE IF NOT EXISTS curriculum_chapters (
    chapter_id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL REFERENCES curriculum_books(book_id),
    chapter_order INTEGER NOT NULL,
    chapter_title TEXT NOT NULL,
    external_row_key TEXT NOT NULL DEFAULT '',
    source_row_json TEXT NOT NULL DEFAULT '{}',
    required_coverage_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (book_id, chapter_order)
);

CREATE TABLE IF NOT EXISTS curriculum_concepts (
    concept_id TEXT PRIMARY KEY,
    chapter_id TEXT NOT NULL REFERENCES curriculum_chapters(chapter_id),
    concept_order INTEGER NOT NULL,
    concept_title TEXT NOT NULL,
    external_key TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (chapter_id, concept_order)
);

CREATE TABLE IF NOT EXISTS curriculum_assignments (
    assignment_id TEXT PRIMARY KEY,
    academic_year TEXT NOT NULL,
    curator_person_id TEXT NOT NULL REFERENCES persons(person_id),
    assigned_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    scope_type TEXT NOT NULL CHECK (scope_type IN ('chapter', 'subject')),
    grade INTEGER NOT NULL,
    subject TEXT NOT NULL,
    book_id TEXT NOT NULL REFERENCES curriculum_books(book_id),
    chapter_id TEXT REFERENCES curriculum_chapters(chapter_id),
    brief TEXT NOT NULL DEFAULT '',
    deadline TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'closed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chapter_tasks (
    chapter_task_id TEXT PRIMARY KEY,
    assignment_id TEXT NOT NULL REFERENCES curriculum_assignments(assignment_id),
    chapter_id TEXT NOT NULL REFERENCES curriculum_chapters(chapter_id),
    curator_person_id TEXT NOT NULL REFERENCES persons(person_id),
    chapter_order INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'assigned' CHECK (status IN ('assigned', 'in_progress', 'awaiting_review', 'returned', 'complete')),
    review_owner_person_id TEXT REFERENCES persons(person_id),
    accepted_at TEXT NOT NULL DEFAULT '',
    accepted_by_person_id TEXT REFERENCES persons(person_id),
    withdrawn_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (assignment_id, chapter_id)
);

CREATE TABLE IF NOT EXISTS resource_items (
    item_id TEXT PRIMARY KEY,
    chapter_task_id TEXT NOT NULL REFERENCES chapter_tasks(chapter_task_id),
    curator_person_id TEXT NOT NULL REFERENCES persons(person_id),
    title TEXT NOT NULL,
    item_kind TEXT NOT NULL CHECK (item_kind IN ('pdf', 'worksheet', 'image', 'link')),
    concept_ids_json TEXT NOT NULL DEFAULT '[]',
    current_version_num INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'submitted', 'approved', 'changes_requested', 'declined', 'withdrawn')),
    is_public_to_approved_collection INTEGER NOT NULL DEFAULT 0,
    internal_score INTEGER,
    latest_comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_item_versions (
    version_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES resource_items(item_id),
    version_num INTEGER NOT NULL,
    submission_batch_id TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    concept_ids_json TEXT NOT NULL DEFAULT '[]',
    external_url TEXT NOT NULL DEFAULT '',
    stored_file_path TEXT NOT NULL DEFAULT '',
    original_filename TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    created_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    UNIQUE (item_id, version_num)
);

CREATE TABLE IF NOT EXISTS resource_submissions (
    submission_id TEXT PRIMARY KEY,
    chapter_task_id TEXT NOT NULL REFERENCES chapter_tasks(chapter_task_id),
    submission_num INTEGER NOT NULL,
    submitted_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    submitted_at TEXT NOT NULL,
    claimed_by_person_id TEXT REFERENCES persons(person_id),
    claimed_at TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_review', 'reviewed')),
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE (chapter_task_id, submission_num)
);

CREATE TABLE IF NOT EXISTS resource_review_decisions (
    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES resource_items(item_id),
    version_num INTEGER NOT NULL,
    submission_id TEXT REFERENCES resource_submissions(submission_id),
    reviewer_person_id TEXT NOT NULL REFERENCES persons(person_id),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'changes_requested', 'declined', 'withdrawn')),
    comment TEXT NOT NULL DEFAULT '',
    internal_score INTEGER,
    decided_at TEXT NOT NULL
);

-- Academic Analysts: Induction & Fieldwork
CREATE TABLE IF NOT EXISTS induction_cases (
    case_id TEXT PRIMARY KEY,
    batch_title TEXT NOT NULL,
    analyst_grade INTEGER NOT NULL,
    classroom_grade INTEGER NOT NULL,
    subject TEXT NOT NULL,
    title TEXT NOT NULL,
    visits_json TEXT NOT NULL,
    questions_json TEXT NOT NULL,
    instructions TEXT NOT NULL,
    release_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    cutoff_iso TEXT NOT NULL,
    max_words_per_answer INTEGER NOT NULL DEFAULT 100,
    case_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS induction_assignments (
    induction_assignment_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES induction_cases(case_id),
    analyst_person_id TEXT NOT NULL REFERENCES persons(person_id),
    assigned_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    frozen_case_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'assigned' CHECK (status IN ('assigned', 'released', 'submitted')),
    released_at TEXT NOT NULL DEFAULT '',
    released_by_person_id TEXT REFERENCES persons(person_id),
    reopened_until_iso TEXT NOT NULL DEFAULT '',
    reopened_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (case_id),
    UNIQUE (analyst_person_id)
);

CREATE TABLE IF NOT EXISTS induction_drafts (
    induction_assignment_id TEXT PRIMARY KEY REFERENCES induction_assignments(induction_assignment_id),
    answers_json TEXT NOT NULL DEFAULT '{}', -- {"q1": "...", ...}
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS induction_submissions (
    submission_id TEXT PRIMARY KEY,
    induction_assignment_id TEXT NOT NULL UNIQUE REFERENCES induction_assignments(induction_assignment_id),
    analyst_person_id TEXT NOT NULL REFERENCES persons(person_id),
    answers_json TEXT NOT NULL,
    word_counts_json TEXT NOT NULL,
    submitted_at_ist TEXT NOT NULL,
    submitted_at_utc TEXT NOT NULL,
    client_retry_key TEXT NOT NULL DEFAULT ''
);

-- Analyst Fieldwork Visits & Combined Reports
CREATE TABLE IF NOT EXISTS observation_visits (
    visit_id TEXT PRIMARY KEY,
    academic_year TEXT NOT NULL,
    analyst_person_id TEXT NOT NULL REFERENCES persons(person_id),
    scheduled_by_person_id TEXT NOT NULL REFERENCES persons(person_id),
    visit_date TEXT NOT NULL, -- YYYY-MM-DD
    slot TEXT NOT NULL,
    time_label TEXT NOT NULL DEFAULT '',
    classroom TEXT NOT NULL,
    grade INTEGER NOT NULL,
    section TEXT NOT NULL,
    subject TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'done_unfinished', 'notes_complete', 'cancelled')),
    prompt1_learning TEXT NOT NULL DEFAULT '',
    prompt2_helped TEXT NOT NULL DEFAULT '',
    prompt3_stuck_easy TEXT NOT NULL DEFAULT '',
    prompt4_repeated_changed TEXT NOT NULL DEFAULT '',
    prompt5_try_next TEXT NOT NULL DEFAULT '',
    completed_at TEXT NOT NULL DEFAULT '',
    notes_completed_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_obs_analyst_date ON observation_visits(analyst_person_id, visit_date);

CREATE TABLE IF NOT EXISTS observation_reports (
    report_id TEXT PRIMARY KEY,
    academic_year TEXT NOT NULL,
    analyst_person_id TEXT NOT NULL REFERENCES persons(person_id),
    grade INTEGER NOT NULL,
    subject TEXT NOT NULL,
    cited_visit_ids_json TEXT NOT NULL,
    pattern_or_exception TEXT NOT NULL,
    observation_summary TEXT NOT NULL,
    interpretation TEXT NOT NULL,
    change_category TEXT NOT NULL CHECK (change_category IN ('teaching', 'curriculum', 'study')),
    proposed_change TEXT NOT NULL,
    effect_check_method TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted', 'claimed', 'clarification_requested', 'escalated', 'closed')),
    claimed_by_person_id TEXT REFERENCES persons(person_id),
    escalation_note TEXT NOT NULL DEFAULT '',
    escalated_by_person_id TEXT REFERENCES persons(person_id),
    escalated_at TEXT NOT NULL DEFAULT '',
    closure_reason TEXT NOT NULL DEFAULT '',
    suggestion_shared INTEGER NOT NULL DEFAULT 0,
    suggestion_agreed INTEGER NOT NULL DEFAULT 0,
    suggestion_tried INTEGER NOT NULL DEFAULT 0,
    outcome_summary TEXT NOT NULL DEFAULT '',
    outcome_recorded_by_person_id TEXT REFERENCES persons(person_id),
    outcome_recorded_at TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS observation_report_comments (
    comment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id TEXT NOT NULL REFERENCES observation_reports(report_id),
    author_person_id TEXT NOT NULL REFERENCES persons(person_id),
    author_role TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Transactional Gmail Outbox & Test Mailbox
CREATE TABLE IF NOT EXISTS mail_events (
    mail_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    event_key TEXT NOT NULL,
    recipient_person_id TEXT NOT NULL REFERENCES persons(person_id),
    recipient_email TEXT NOT NULL,
    sender_address TEXT NOT NULL,
    subject TEXT NOT NULL,
    body_text TEXT NOT NULL,
    deep_link TEXT NOT NULL,
    due_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed', 'ambiguous')),
    attempts INTEGER NOT NULL DEFAULT 0,
    provider_ref TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    next_retry_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    sent_at TEXT NOT NULL DEFAULT '',
    UNIQUE (event_key, recipient_person_id)
);

CREATE INDEX IF NOT EXISTS idx_mail_status ON mail_events(status, created_at);
