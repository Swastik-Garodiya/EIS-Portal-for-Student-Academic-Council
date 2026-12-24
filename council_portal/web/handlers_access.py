"""Logins & Access: who has logged in and who is online, and (for the President and General Secretaries)
which members still see only their initial task."""

from datetime import datetime, timezone

from council_portal.config import IST, ROLE_DEFINITIONS
from council_portal.db import set_setting, transaction, utc_now_iso
from council_portal.initial_tasks import MONITORS
from council_portal.services.access_service import (
    LOCKABLE_ROLES, MODE_KEY, can_manage_access, initial_first_on, login_activity,
)
from council_portal.services.auth_service import record_audit
from council_portal.services.mail_service import enqueue_mail_events
from council_portal.web.dashboard import CELL_COLOURS, chapters, initial_row
from council_portal.web.handlers_initial_tasks import STATUS_LABELS, class_label, due_for
from council_portal.web.handlers_ops import page
from council_portal.web.router import Response
from council_portal.web.templates import component, role_label

BASE = "/access"
VERIFIED = {"passed", "accepted"}


def when(value):
    if not value:
        return ""
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(IST)
    return f"{moment:%d %b, %I:%M %p}".replace(" 0", " ").replace("AM", "am").replace("PM", "pm")


def task_state(conn, year, pid, role):
    """(label, chip kind, verified) of a member's initial task."""
    if role == "curator":
        rows = chapters(conn, year, pid)
        if any(c["status"] == "complete" for c in rows):
            return "Chapter approved", "done", True
        if any(c["status"] == "awaiting_review" for c in rows):
            return "Submitted for review", "review", False
        return ("Working on chapter", "progress", False) if rows else ("Chapter not allotted", "todo", False)
    row = initial_row(conn, year, pid, role)
    status = row["status"] if row else None
    label = STATUS_LABELS[status] if row else ("Test pending" if role == "mentor" else "Not started")
    kind = {"passed": "done", "accepted": "done", "submitted": "review", "returned": "alert",
            "retest": "alert", "draft": "progress"}.get(status, "todo")
    return label, kind, status in VERIFIED


def scope(ctx):
    """Posts whose logins this person may see, and how to describe them."""
    if ctx.is_senior:
        return None, "the whole council"
    roles = []
    for sec, posts in MONITORS.items():
        if ctx.has_role(sec):
            roles += [p for p in posts if p not in roles]
            roles.append(sec)
    if not roles:
        raise PermissionError("Logins & Access is for secretaries and council admins.")
    cells = sorted({ROLE_DEFINITIONS[r]["cell"] for r in roles})
    return roles, " and ".join(cells) + " cell"


def access_model(req):
    conn, year, ctx = req.conn, req.config.academic_year, req.ctx
    roles, label = scope(ctx)
    rows = login_activity(conn, year, roles)
    seen = {}
    for r in rows:  # one line per person, posts joined
        item = seen.get(r["person_id"])
        post = role_label(r["role_code"])
        if item:
            item["post"] += ", " + post
            continue
        seen[r["person_id"]] = dict(
            id=r["person_id"], name=r["full_name"], post=post, cls=class_label(r),
            color=CELL_COLOURS.get(r["cell"], CELL_COLOURS.get(ROLE_DEFINITIONS[r["role_code"]]["cell"], "sky")),
            firstLogin=when(r["first_login"]), lastSeen=when(r["last_seen"] or r["last_login"]),
            logins=r["logins"], online=r["online"])
    people = sorted(seen.values(), key=lambda p: (not p["online"], not p["firstLogin"], p["name"]))
    stats = dict(members=len(people), loggedIn=sum(bool(p["firstLogin"]) for p in people),
                 online=sum(p["online"] for p in people))
    access = None
    if can_manage_access(ctx):
        unlocked = {r["person_id"]: r["unlocked_at"] for r in rows}
        locks = []
        for r in rows:
            if r["role_code"] not in LOCKABLE_ROLES:
                continue
            task, kind, verified = task_state(conn, year, r["person_id"], r["role_code"])
            due = due_for(conn, r["role_code"])
            due = f"{datetime.fromisoformat(due):%d %b}" if due else ""
            locks.append(dict(id=r["person_id"], name=r["full_name"], post=role_label(r["role_code"]), cls=class_label(r),
                              task=task, taskKind=kind, verified=verified, due=due,
                              unlocked=bool(unlocked[r["person_id"]]), unlockedAt=when(unlocked[r["person_id"]])))
        locks.sort(key=lambda x: (x["unlocked"], not x["verified"], x["post"], x["name"]))
        access = dict(on=initial_first_on(conn), rows=locks,
                      ready=len({x["id"] for x in locks if x["verified"] and not x["unlocked"]}),
                      locked=len({x["id"] for x in locks if not x["unlocked"]}))
    return dict(scope=label, stats=stats, people=people, access=access, token=ctx.csrf_token,
                tab=req.query_one("tab") or ("access" if access and req.query_one("done") else "logins"),
                done=req.query_one("done"))


def unlock(conn, config, year, actor, person_ids, unlocked):
    now = utc_now_iso()
    with transaction(conn):
        for pid in person_ids:
            if unlocked:
                if not conn.execute("SELECT 1 FROM member_unlocks WHERE academic_year=? AND person_id=?",
                                    (year, pid)).fetchone():
                    conn.execute("INSERT INTO member_unlocks(academic_year,person_id,unlocked_by_person_id,unlocked_at) "
                                 "VALUES (?,?,?,?)", (year, pid, actor, now))
                    enqueue_mail_events(
                        conn, config,
                        event_type="dashboard_unlocked",
                        event_key=f"unlock:{year}:{pid}:{now}",
                        recipient_person_ids=[pid],
                        subject="Your full council dashboard is now unlocked",
                        next_action="Sign in to the portal to access your full council dashboard, calendar, and regular tasks.",
                        deep_link="/activity",
                    )
            else:
                conn.execute("DELETE FROM member_unlocks WHERE academic_year=? AND person_id=?", (year, pid))
            record_audit(conn, actor_person_id=actor, action="dashboard_unlocked" if unlocked else "dashboard_locked",
                         entity_type="person", entity_id=pid, effective_owner_person_id=pid,
                         summary="Full dashboard unlocked" if unlocked else "Back to initial task only")


def register_access_routes(router):
    @router.get(BASE)
    def home(req):
        return page(req, "Logins & Access", component("access", access_model(req)))

    @router.post(BASE + "/unlock")
    def set_unlock(req):
        if not can_manage_access(req.ctx):
            raise PermissionError("Only the President and the General Secretaries unlock dashboards.")
        conn, year = req.conn, req.config.academic_year
        action = req.form_one("action")
        if action == "verified":
            model = access_model(req)["access"]
            ids = sorted({x["id"] for x in model["rows"] if x["verified"] and not x["unlocked"]})
            unlock(conn, req.config, year, req.ctx.person_id, ids, True)
            return Response.redirect(f"{BASE}?tab=access&done=bulk{len(ids)}")
        pid = req.form_one("person_id")
        known = {r["person_id"] for r in login_activity(conn, year, LOCKABLE_ROLES)}
        if pid not in known:
            raise ValueError("Choose a council member with an initial task.")
        if action not in ("unlock", "lock"):
            raise ValueError("Choose Unlock or Lock.")
        unlock(conn, req.config, year, req.ctx.person_id, [pid], action == "unlock")
        return Response.redirect(f"{BASE}?tab=access&done={action}")

    @router.post(BASE + "/mode")
    def set_mode(req):
        if not can_manage_access(req.ctx):
            raise PermissionError("Only the President and the General Secretaries change this.")
        value = "on" if req.form_one("mode") == "on" else "off"
        with transaction(req.conn):
            set_setting(req.conn, MODE_KEY, value, req.ctx.person_id)
            record_audit(req.conn, actor_person_id=req.ctx.person_id, action="access_mode", entity_type="setting",
                         entity_id=MODE_KEY, changed_fields={"value": value},
                         summary=f"Initial tasks first turned {value}")
        return Response.redirect(f"{BASE}?tab=access&done=mode")

