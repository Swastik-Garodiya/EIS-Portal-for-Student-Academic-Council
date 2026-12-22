DROP TABLE password_reset_otps;
ALTER TABLE persons
    DROP COLUMN council_id,
    DROP COLUMN password_hash,
    DROP COLUMN must_reset_password,
    DROP COLUMN must_change_password;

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
