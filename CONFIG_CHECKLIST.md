# School Inputs & Configuration Checklist (Pre-Production)

The council workflows are implemented end-to-end in `d:\AntiGravity_EIS_SAC` using configurable defaults and clearly labelled test fixtures. Confirm and supply the following school-owned values before production cutover:

## 1. Existing Eurotools Repository & Hosting Integration (Blocking Real Deployment)
- [ ] **Existing repository location / connection**: `d:\AntiGravity_EIS_SAC` was empty on start, so Grade 10 & 12 board routes (`/`, `/boards/grade-10`, `/boards/grade-12`) are currently served from fixture data (`council_portal/seeds.py:FIXTURE_BOARD_RESOURCES`). Confirm the real Eurotools repository URL/path, hosting environment, PostgreSQL connection URI (`EUROTOOLS_DATABASE_URL` / `DATABASE_URL`), file storage bucket/volume, and whether `/council` mounts into the existing app or runs behind a reverse proxy under the existing domain.
- [ ] **Council URL & Release Owner**: Confirm production URL (e.g. `https://<eurotools-domain>/council`) and named release operator.
- [ ] **Data retention & academic-year rollover owner**: Confirm retention period for activity logs, uploaded resources, and who triggers yearly `academic_year` rollover (`EUROTOOLS_ACADEMIC_YEAR`).

## 2. Design Palette
- [ ] **Final colour palette**: Update `council_portal/static/tokens.css` once the school confirms final brand colours (all colours and tokens are isolated to that single file).

## 3. Curriculum Source & Resource Cell Decisions
- [ ] **Authoritative workbook and tab**: Confirm exact spreadsheet/tab and maintainer.
- [ ] **Book parts, chapter order, concepts & `views` column**: Confirm column mappings in `/council/curriculum/import` and clarify the meaning of `views` if retained from the sheet.
- [ ] **Chapter progression (`allow_next_chapter_while_pending`)**: Provisional default is `True` (curator can begin next chapter while previous awaits review; only secretary acceptance increments completed count). Confirm who defines required chapter coverage per chapter.
- [ ] **Secretary review scope & optional 10-point score**: Confirm whether either Academic Resource Secretary may claim any submission (current default) or whether subjects will be divided; confirm whether `enable_optional_internal_score` (`1–10`) is required or hidden.
- [ ] **Approved content destination**: Currently goes to the council-only **Internal Approved Collection** (`/council/curriculum/approved`). Confirm separately if designated items should be published to existing Grade 10/12 board pages.

## 4. Gmail & Authoritative Roster
- [ ] **School Gmail sender & reply owner**: Replace provisional `EUROTOOLS_MAIL_SENDER` (`council-noreply@eis-sikar.example.edu`) and set `EUROTOOLS_MAIL_TRANSPORT=smtp` with `EUROTOOLS_SMTP_HOST`, `EUROTOOLS_SMTP_PORT`, `EUROTOOLS_SMTP_USER`, `EUROTOOLS_SMTP_PASSWORD` (keep secrets in environment variables, never in code).
- [ ] **Invalid-address & reply owner**: Confirm who corrects invalid Gmail addresses surfaced in `/council/ops` and handles replies.
- [ ] **Authoritative SR-number / post / email roster**: Replace `FIXTURE_ROSTER` with verified 103-member roster import (preserving `person_id` across overlapping roles).
- [ ] **Both secretaries notified on new items**: Provisional default `both_secretaries_receive_new_items=True`.

## 5. School Operations & Timetable
- [ ] **Bell timings (`DEFAULT_SLOT_TIMES`)**: Confirm actual start/end times for `Assembly`, `Lectures 1–8`, and `Stay-back` in `council_portal/config.py`.
- [ ] **Room / venue list (`DEFAULT_VENUES`)**: Confirm physical rooms/halls available for mentoring and observations.
- [ ] **Operational owners**: Confirm observation scheduling owner during secretary absences, paper-request entry owner (`Student Support secretary` provisionally), last-minute change relay owner, and monthly meeting/report owner.

## 6. December 2026 Analyst Induction
- [ ] **Analyst-to-case mapping**: Confirm private pairing of the 12 cases (`AA-01`..`AA-12`) to the 12 actual analysts (`2x G6, 6x G7, 1x G8, 1x G9, 1x G11, 1x G12`) on staging before the 11 December 2026 meeting.
- [ ] **Cutoff boundary (`EUROTOOLS_INDUCTION_CUTOFF`)**: Provisional default is `2026-12-26T00:00:00+05:30` (start of 26 December, India time). Confirm whether end-of-day `2026-12-25T23:59:59+05:30` or `2026-12-26T00:00:00+05:30` is authoritative, and who can grant exceptional reopening (`/council/analyst/induction/{id}/reopen`).
