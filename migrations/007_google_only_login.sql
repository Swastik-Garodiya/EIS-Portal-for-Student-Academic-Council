DROP TABLE password_reset_otps;

CREATE TABLE persons_google_only (
    person_id TEXT PRIMARY KEY,
    sr_number TEXT UNIQUE NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    photo_url TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    is_backend_operator INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

INSERT INTO persons_google_only
    (person_id, sr_number, full_name, email, photo_url, is_active, is_backend_operator, created_at, updated_at)
SELECT person_id, sr_number, full_name, email, photo_url, is_active, is_backend_operator, created_at, updated_at
FROM persons;

DROP TABLE persons;
ALTER TABLE persons_google_only RENAME TO persons;
CREATE INDEX idx_persons_email ON persons(email);
CREATE INDEX idx_persons_name ON persons(full_name);

DELETE FROM sessions
WHERE NOT EXISTS (
    SELECT 1 FROM audit_logs AS audit
    WHERE audit.action = 'login'
      AND audit.entity_type = 'session'
      AND audit.entity_id = sessions.session_id
      AND audit.actor_person_id = sessions.person_id
      AND audit.summary = 'Signed in with Google'
);

DELETE FROM rate_limits
WHERE bucket_key LIKE 'login:%'
   OR bucket_key LIKE 'otp-send:%'
   OR bucket_key LIKE 'otp-verify:%'
   OR bucket_key LIKE 'reset:%';
