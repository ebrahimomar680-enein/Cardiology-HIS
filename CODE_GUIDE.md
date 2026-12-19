# Code Guide — دليل فهم الكود (v3)

A short, honest guide so every team member can explain the project in
the TA / doctor discussion. Read `app.py` top to bottom once — it is
organised in 8 numbered sections and commented in simple English.

## The one-sentence story

Flask receives a request → a route function in `app.py` runs SQL on the
SQLite database → it renders a Jinja template in `templates/` with the
data → Bootstrap + `static/css/style.css` make it look professional.

## Section by section (app.py)

1. **Setup** — Flask app, database path, upload folder, constants
   (weekdays, blood types, time slots) and `SERVICES_SEED`, the
   department price list used to fill the SERVICE table.
2. **Database helpers** — `get_db()` opens one connection per request;
   `query` / `query_one` / `execute` are the only three SQL helpers.
   `init_db()` creates tables from `database/schema.sql`, migrates old
   databases (adds SERVICE, FAVOURITE and the new columns if missing)
   and calls `seed_demo_data()`, which inserts demo doctors, patients,
   services, appointments, visits and payments **only if missing**, so
   restarting never duplicates data.
3. **Login helpers** — the session stores `user_id`, `role`, `name`.
   `login_required(role)` is a decorator guarding patient/doctor/admin
   pages. One login form checks ADMIN, then DOCTOR, then PATIENT.
   Passwords are hashed with werkzeug. `calculate_age()` shows the
   **derived** Age attribute (computed, never stored).
4. **Public pages** — home (statistics + previews), services catalogue
   (search `q`, category filter, sort — all built into one SQL query;
   `EXISTS(...)` marks the patient's favourites), doctors, contact.
   Favourite toggle inserts/deletes one FAVOURITE row.
5. **Registration / login / profile** — patients and doctors register;
   doctors pick working days (rows in DOCTOR_WORKDAY, the multivalued
   attribute). An email can belong to only one account.
6. **Patient area** — dashboard counters; booking checks three rules:
   not in the past, doctor works that weekday, and
   `UNIQUE(DoctorID, ApptDate, ApptTime)` stops double-booking.
   Reschedule reuses the same rule check. Payments: a patient pays only
   their own appointment and only once (`AppointmentID` on PAYMENT).
7. **Doctor area** — dashboard (today/upcoming), appointment filters,
   patient list (GROUP BY), create visit (1:1 with appointment, marks
   it Completed), add test with scan upload (`secure_filename`, file in
   `static/uploads/`, path in `TEST.ScanFilePath`), add prescription.
   `get_visit_or_404()` also checks the viewer owns the visit.
8. **Admin area** — dashboard aggregates (COUNT/GROUP BY) feed four
   Chart.js charts via a `chart_data` dict passed as JSON. User
   management creates doctor/admin accounts; **safe delete** refuses to
   delete anyone with appointments/payments so history is never lost.
   Services CRUD (used services are deactivated, not deleted), payment
   status updates, message inbox.

## Questions the TA/doctor may ask

- **Which database does it use?** Both: PostgreSQL on Supabase for
  the live site (when `DATABASE_URL` is set in Vercel), and a local
  SQLite file when running on your own machine with no setup. The
  schema is standard SQL and maps 1:1 to the Phase 1 ERD either way.
- **Why PostgreSQL/Supabase for the live site?** Vercel is serverless:
  its filesystem is temporary, so a SQLite file there would reset to
  the demo data. An external PostgreSQL database keeps every booking,
  account and payment permanently, and Supabase's free tier hosts it.
  The connection string (with the password) lives only in Vercel's
  Environment Variables — never in the code or on GitHub.
- **How does one codebase talk to two databases?** A small adapter
  (`PgConnection`, `translate_sql`, `schema_for_postgres` in
  `app.py`) translates the few dialect differences: `?` → `%s`
  placeholders, `INSERT OR IGNORE` → `ON CONFLICT DO NOTHING`,
  `date('now')`/`strftime`/`GROUP_CONCAT` equivalents,
  `AUTOINCREMENT` → `SERIAL`, and `RETURNING *` to get the new ID.
  All feature code above that layer is identical.
- **Why are SERVICE and FAVOURITE new in Phase 2?** Phase 1 modelled
  the clinical core (9 entities). The price list and patient favourites
  are presentation-layer features of the website; they link to the core
  through `APPOINTMENT.ServiceID` and `FAVOURITE.PatientID` without
  changing any Phase 1 relationship.
- **Why does PAYMENT have AppointmentID?** So a payment pays for a
  specific appointment; that is what lets us block double payment and
  show "Paid/Unpaid" per appointment.
- **How is double-booking prevented?** A UNIQUE constraint in the
  database itself, not just code — even two simultaneous requests
  cannot both succeed; the loser gets a friendly message.
- **Where is Age stored?** Nowhere — it is a derived attribute,
  calculated from DateOfBirth every time it is shown.
- **How are passwords protected?** Only a werkzeug hash is stored;
  login compares hashes. Plain passwords never touch the database.
- **What stops a patient seeing another patient's records?** Every
  patient query filters by the session's PatientID, and
  `get_visit_or_404()` returns 403 for other people's visits.
- **Arabic / English toggle?** The navbar EN | عربي buttons call
  `/language/<lang>`, which saves the choice in the session and a
  cookie. Templates write `{{ tr('Home') }}`: `tr()` in app.py looks
  the English text up in the `AR` dictionary in `translations.py`
  (unknown text such as names is shown unchanged), and base.html sets
  `lang`/`dir=rtl` plus Bootstrap's RTL stylesheet and the Cairo font
  when Arabic is chosen. No database change was needed.
- **Inside features?** Risk calculator = transparent points model in
  `risk_calculator()` (education only, disclaimer shown). Health
  tracker = `HEALTH_READING` table + Chart.js line chart, readings
  ≥140/90 flagged. Smart suggestions scan the next 14 days against
  `DOCTOR_WORKDAY` and booked slots. Notifications = `NOTIFICATION`
  table written by `notify()` on booking/visit/test/payment, bell
  shows unread count. Ticket/visit print pages generate a QR-style
  SVG from a hash of the ticket code (no extra library) and use
  browser print-to-PDF. Search is role-scoped SQL `LIKE`; the doctor
  queue is today's appointments ordered by time with a `QueueStatus`
  column (Waiting/In Visit/Done).
- **Medication schedule + reminders?** `dose_slots_for_frequency()`
  turns prescription Frequency text into daily slots (once → Morning
  08:00, twice → Morning/Evening, three times → Morning/Afternoon/
  Evening, at night → Night 21:00); the course runs from the visit
  date for `DurationDays`. `doses_for_day()` builds one day's checklist;
  ticking a dose inserts a `MEDICATION_LOG` row (unique per dose).
  `generate_patient_reminders()` runs on patient page loads
  (`before_request`) and creates deduped notifications for due/overdue
  untaken doses and for appointments tomorrow — no background job
  needed. The medications page can also fire browser Notifications.
- **My Treatment / emergency card / reviews?** My Treatment joins
  VISIT + TEST + PRESCRIPTION for the patient in one page and hosts the
  1–5 star review form (`DOCTOR_REVIEW`, one per visit, upsert on
  re-rate; averages via `AVG(Rating)` on Doctors page + doctor
  dashboard). The emergency card adds Allergies/Conditions/
  EmergencyContact columns to PATIENT and prints a wallet card with a
  QR-style SVG. Waiting-time estimate = earlier booked patients with
  the same doctor today × 15 minutes. Health tips rotate by day of
  year from `HEALTH_TIPS`. Admin busiest hours = `GROUP BY` appointment
  hour; patient growth = first-appointment month per patient.
- **Dark mode / charts / counters?** Front-end only: `static/js/app.js`
  toggles Bootstrap's `data-bs-theme` and animates numbers; Chart.js
  draws the admin charts from data the server aggregated with SQL.

## Demo script (5 minutes)

1. Home → Services: search "echo", filter Imaging, sort by price.
2. Login as Ahmed → dashboard → book Dr. Sara on Monday → pay.
3. Logout → login as Dr. Sara → today's/upcoming → record visit
   (diagnosis, BP, heart rate) → add ECG test + scan → prescription.
4. Login as Ahmed → My Records shows everything.
5. Login as admin → charts → create a doctor → edit a service price →
   payments → messages. Toggle dark mode anywhere.
