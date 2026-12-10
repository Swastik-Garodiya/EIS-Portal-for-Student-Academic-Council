from council_portal.config import DEFAULT_SECTIONS, DEFAULT_VENUES, JUNIOR_GRADES, TIMETABLE_SLOTS
from council_portal.db import utc_now_iso
from council_portal.question_configs import OBSERVATION_REPORT_QUESTIONS
from council_portal.services.analyst_service import schedule_observation_visit
from council_portal.services.reporting_service import events, qa
from council_portal.services.scheduling import require_candidate
from council_portal.web.handlers_mentoring import answers, questions, schedule_fields
from council_portal.web.handlers_ops import page, require
from council_portal.web.router import Response
from council_portal.web.templates import form, panels, table

BASE = "/council/analyst"


def register_analyst_routes(router):
    @router.get(BASE)
    def home(req):
        require(req, "analyst", "research_sec")
        manager = req.ctx.is_senior or req.ctx.has_role("research_sec")
        items = []
        if manager:
            items.append(
                (
                    "Schedule Classroom Observation",
                    form(
                        req,
                        BASE + "/schedule",
                        schedule_fields("analyst", JUNIOR_GRADES),
                        "Schedule Classroom Observation",
                    ),
                )
            )
        rows = events(req, "research_and_insights")
        inbox = table(
            ["Analyst Name", "Date", "Period", "Grade & Section", "Subject", "Venue", "Report"],
            (
                [
                    e["full_name"],
                    e["day"],
                    e["slot"],
                    f"{e['grade']} {e['observed_section']}",
                    e["subject"],
                    e["venue"],
                    qa(e["answers_json"]),
                ]
                for e in rows
                if e["status"] == "notes_complete"
            ),
        )
        items.append(("Observation Report Inbox", inbox))
        for e in rows:
            if req.ctx.has_role("analyst") and e["status"] == "scheduled":
                visit = req.conn.execute(
                    "SELECT analyst_person_id FROM observation_visits WHERE visit_id=?", (e["id"],)
                ).fetchone()
                if visit["analyst_person_id"] == req.ctx.person_id:
                    items.append(
                        (
                            f"{e['day']} · {e['slot']} · {e['subject']}",
                            form(
                                req,
                                BASE + "/report/" + e["id"],
                                questions(OBSERVATION_REPORT_QUESTIONS),
                                "Submit Report",
                            ),
                        )
                    )
        return page(req, "Research and Insights", panels(items))

    @router.post(BASE + "/schedule")
    def schedule(req):
        require(req, "research_sec")
        f = req.form_one
        grade = require_candidate(req, "analyst")
        if (
            grade not in JUNIOR_GRADES
            or f("slot") not in TIMETABLE_SLOTS[1:-1]
            or f("venue") not in DEFAULT_VENUES
            or f("section") not in DEFAULT_SECTIONS
        ):
            raise ValueError("Choose an observation grade, section, period and venue.")
        schedule_observation_visit(
            req.conn,
            req.config,
            req.ctx,
            analyst_person_id=f("analyst"),
            visit_date=f("date"),
            slot=f("slot"),
            classroom=f("venue"),
            grade=grade,
            section=f("section"),
            subject=f("subject"),
        )
        return Response.redirect(BASE)

    @router.post(BASE + "/report/{id}")
    def report(req):
        require(req, "analyst")
        if not req.conn.execute(
            """UPDATE observation_visits SET answers_json=?,status='notes_complete',notes_completed_at=?,updated_at=? WHERE visit_id=? AND analyst_person_id=? AND status='scheduled'""",
            (
                answers(req, OBSERVATION_REPORT_QUESTIONS),
                utc_now_iso(),
                utc_now_iso(),
                req.path_params["id"],
                req.ctx.person_id,
            ),
        ).rowcount:
            raise PermissionError("Only the assigned analyst may submit this report.")
        return Response.redirect(BASE)
