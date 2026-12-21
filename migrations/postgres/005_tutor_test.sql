-- Basic Tutor Test: timed computer test per subject, then an oral check by the Student Support Secretary.
CREATE TABLE IF NOT EXISTS tutor_test_questions (
    question_id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    grade INTEGER NOT NULL,
    topic TEXT NOT NULL,
    prompt TEXT NOT NULL,
    options_json TEXT NOT NULL,
    answer_index INTEGER NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_by_person_id TEXT,  -- no foreign key: the bank survives a roster reset
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tutor_test_attempts (
    attempt_id TEXT PRIMARY KEY,
    academic_year TEXT NOT NULL,
    person_id TEXT NOT NULL REFERENCES persons(person_id),
    subject TEXT NOT NULL,
    grade INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'submitted')),
    paper_json TEXT NOT NULL,
    answers_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    score INTEGER,
    total INTEGER,
    started_at TEXT NOT NULL,
    deadline_at TEXT NOT NULL,
    submitted_at TEXT NOT NULL DEFAULT '',
    auto_submitted INTEGER NOT NULL DEFAULT 0,
    decision TEXT CHECK (decision IN ('passed', 'retest')),
    oral_json TEXT NOT NULL DEFAULT '{}',
    assessed_by_person_id TEXT REFERENCES persons(person_id),
    assessed_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tutor_attempts_person ON tutor_test_attempts(academic_year, person_id, subject);
CREATE INDEX IF NOT EXISTS idx_tutor_attempts_status ON tutor_test_attempts(academic_year, status);
