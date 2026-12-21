-- Star rating (1-5) a class representative gives a mentoring session, shown on the mentor's dashboard.
ALTER TABLE mentoring_feedback_tasks ADD COLUMN IF NOT EXISTS rating INTEGER;
