-- Initial tasks for members (induction 2026-27): one row per member and post once work starts.
CREATE TABLE IF NOT EXISTS initial_tasks (
    task_id TEXT PRIMARY KEY,
    academic_year TEXT NOT NULL,
    person_id TEXT NOT NULL REFERENCES persons(person_id),
    role_code TEXT NOT NULL,
    case_number INTEGER,
    status TEXT NOT NULL DEFAULT 'assigned' CHECK (status IN ('assigned', 'draft', 'submitted', 'returned', 'accepted', 'passed', 'retest')),
    answers_json TEXT NOT NULL DEFAULT '{}',
    review_json TEXT NOT NULL DEFAULT '{}',
    assigned_by_person_id TEXT REFERENCES persons(person_id),
    reviewed_by_person_id TEXT REFERENCES persons(person_id),
    submitted_at TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (academic_year, person_id, role_code)
);

CREATE INDEX IF NOT EXISTS idx_initial_tasks_role ON initial_tasks(academic_year, role_code, status);
