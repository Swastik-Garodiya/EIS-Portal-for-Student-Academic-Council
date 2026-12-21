"""Dashboard badges: a set for each council post, each earned by a simple count from portal data.

Each badge is (key, name, icon, colour, how to earn it). council_portal/web/dashboard.py works out
which keys a member has earned.
"""

BADGES = {
    "mentor": [
        ("tutor_test", "Tutor Ready", "check", "leaf", "Pass the Basic Tutor Test"),
        ("first_session", "First Session", "rocket", "coral", "Complete your first mentoring session"),
        ("five_sessions", "Helping Hand", "heart", "orange", "Complete 5 mentoring sessions"),
        ("five_star", "Five-Star Mentor", "star", "sun", "Average 4.5 stars or more from at least 3 feedbacks"),
        ("ten_feedback", "Class Favourite", "megaphone", "grape", "Receive 10 session feedbacks"),
        ("fifteen_sessions", "Super Mentor", "trophy", "sky", "Complete 15 mentoring sessions"),
    ],
    "curator": [
        ("first_item", "First Resource", "upload", "teal", "Submit your first resource"),
        ("first_approved", "Approved!", "check", "leaf", "Get your first resource approved"),
        ("quality", "Quality Star", "star", "sun", "Average a review score of 8 or more"),
        ("chapter_done", "Chapter Champion", "book", "grape", "Complete a whole chapter"),
        ("ten_items", "Resource Builder", "spark", "orange", "Submit 10 resources"),
        ("early_bird", "Early Bird", "clock", "sky", "Finish your initial task before its due date"),
    ],
    "analyst": [
        ("case_submitted", "Case Cracker", "search", "grape", "Submit your case study"),
        ("case_scored", "Sharp Analyst", "bulb", "sun", "Score 75 or more on your case study"),
        ("first_visit", "Field Observer", "eye", "teal", "Complete notes for your first observation visit"),
        ("five_visits", "Eagle Eye", "eye", "sky", "Complete notes for 5 observation visits"),
        ("first_report", "Pattern Spotter", "spark", "coral", "Submit your first observation report"),
        ("early_bird", "Early Bird", "clock", "orange", "Finish your initial task before its due date"),
    ],
    "class_rep": [
        ("first_request", "Voice of the Class", "megaphone", "coral", "Send your first mentor session request"),
        ("review_submitted", "Class Reviewer", "book", "grape", "Submit your Class Academic Review"),
        ("review_accepted", "Review Approved", "check", "leaf", "Get your class review accepted"),
        ("three_feedback", "Feedback Hero", "star", "sun", "Give feedback on 3 sessions"),
        ("three_concerns", "Problem Spotter", "flag", "orange", "Raise 3 academic concerns"),
        ("early_bird", "Early Bird", "clock", "sky", "Finish your initial task before its due date"),
    ],
    "grade_rep": [
        ("first_request", "Voice of the Grade", "megaphone", "coral", "Send your first mentor session request"),
        ("review_submitted", "Grade Reviewer", "book", "grape", "Submit your Grade Academic Review"),
        ("review_accepted", "Review Approved", "check", "leaf", "Get your grade review accepted"),
        ("three_concerns", "Problem Spotter", "flag", "orange", "Raise 3 academic concerns"),
        ("five_requests", "Grade Champion", "trophy", "sun", "Send 5 requests or concerns for your grade"),
        ("early_bird", "Early Bird", "clock", "sky", "Finish your initial task before its due date"),
    ],
}


def badge_list(role, earned):
    """Badges for a post, earned ones flagged, in display order."""
    return [dict(key=key, name=name, icon=icon, color=color, hint=hint, earned=key in earned)
            for key, name, icon, color, hint in BADGES.get(role, [])]
