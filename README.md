# Cardiology Department HIS — Phase 2 (v3)

A web-based Hospital Information System for a **Cardiology department**,
built as the Phase 2 implementation of our Database final project
(SBES150, Cairo University). It implements the Phase 1 ER design as a
working system for visitors, patients, doctors and an admin.

**Team**

| Name | Code |
|---|---|
| Omar Ibrahim Abouelenein | 4250184 |
| Logine Fathy Ahmed | 4250187 |
| Ahmed Hamza | 1230151 |

## What the site includes

**Public site (no login needed)**
- Home page with hero, animated department statistics, services preview,
  how-it-works steps, doctors preview, FAQ accordion and contact form
- **Services & prices catalogue** — 13 cardiology services (consultation,
  ECG, echo, stress test, Holter, ABPM, coronary CT, cardiac MRI, labs,
  pacemaker check) with EGP prices, duration and preparation notes;
  live **search**, **category filter**, **sort** by name/price/duration,
  and a **favourite** (heart) toggle for patients
- Doctors page — subspecialty, clinic room, working days, book button
- Contact page + FAQ; messages land in the admin inbox
- **Dark mode** toggle (remembered in the browser), responsive Bootstrap 5
- **Inside features** — heart **risk calculator** (guest/patient, with
  disclaimer), patient **health tracker** (BP/heart-rate log + chart +
  high-reading flags), **smart appointment suggestions** (next free
  slots per doctor), **notifications center** (bell + unread count for
  booking/visit/test/payment events), **printable appointment ticket
  and visit summary** with QR-style code, **global search**
  (admin/doctor; patients search their own records), and a doctor
  **daily queue** (waiting → in visit → done)
- **Arabic / English language toggle** (EN | عربي in the navbar): the
  whole site switches to Arabic with right-to-left layout; the choice
  is remembered (session + cookie). Default is English.

**Patient** — dashboard with upcoming appointments and counters,
**tomorrow-appointment banner**, **waiting-time estimate** for today's
appointment and a rotating **heart tip of the day**; book an appointment
(doctor + optional service, working-day rule, double-booking prevented);
**reschedule** or cancel; **My Treatment (ملفي العلاجي)** — one page with
visits/diagnoses, test results with scans, all prescriptions and today's
doses; **medication schedule** — daily dose checklist generated from
prescriptions (morning/afternoon/evening/night by frequency), tick each
dose as taken, today's progress, last-7-days adherence, **dose reminders**
(in-app notification + optional browser notification) and
**appointment reminder the day before**; **emergency card** (blood type,
allergies, conditions, emergency contact, printable wallet card with
QR-style code); **rate your doctor** 1–5 stars after a visit; my records;
**pay for an appointment** and payment history (cannot pay twice or pay
for someone else); favourites list.

**Doctor** — dashboard (today + upcoming appointments, counters,
**patient rating average + recent reviews**; averages also shown on the
public Doctors page);
appointments with today/upcoming/completed filters; patient list;
record a visit (diagnosis, blood pressure systolic/diastolic, heart
rate, notes) which completes the appointment; order tests with scan
upload (PNG/JPG/PDF); write prescriptions.

**Hospital referral / transfer + online consultation** (teammate
suggestions) — a doctor can **refer/transfer a patient case** to
another Cairo hospital (Kasr Al Ainy, Ain Shams University Hospital,
National Heart Institute Imbaba, Dar Al Fouad, Cleopatra Hospital)
with a reason and urgency (Routine/Urgent/**Critical**); the status is
tracked **Pending → Accepted → Completed/Cancelled** by the doctor or
admin, the patient sees it in **My Treatment** and gets a
notification, and the admin has a referrals list. **Online
consultation** (500 EGP, shown before booking) is a video appointment
bookable from Home/Services on Friday only, with doctors who opted in (other days in-person clinic only; emergency online doctor separate, all week).
**Friday is the doctors' day off** and the clinics are closed:
Friday online consultations exist **only with doctors who opted in**
themselves (a switch on the doctor's profile, off by default;
patients see "Friday online available" next to those doctors, and
switching off never cancels existing Friday bookings). Booking shows a video-call confirmation page
with a personal **join link**; the appointment carries an **Online**
badge everywhere and is paid through the normal Payments page.
**Before paying**, the patient must confirm a checklist and upload
essential tests / X-rays / reports for remote diagnosis; payment is
blocked until documents are uploaded. **Public registration is
patient-only** — doctor accounts are created by the admin only, so
nobody can register themselves as a doctor. **Online emergency
chat** is a three-party live chat (patient + AI triage + an
online-only emergency doctor who works all week, not only Friday):
AI triage checks urgency first and routes urgent cases straight to
the doctor in the same chat. Realtime delivery uses fast polling
(websocket-style) because Vercel serverless Flask cannot hold a
persistent websocket.

**Admin** — statistics dashboard with **Chart.js charts** (appointments
by status, per day, per doctor; revenue by month) plus data tables;
create doctor/admin accounts; **busiest-hours heatmap table** and
**new-patients-per-month chart**; **safe delete** (users with clinical or
financial history cannot be deleted); manage services and prices
(add/edit/deactivate/delete); update payment statuses; contact-message
inbox.

## How to run it (step by step, Windows)

1. **Install Python**: go to <https://www.python.org/downloads/>, download
   Python 3, run the installer and tick **"Add python.exe to PATH"**.
2. **Unzip** this project folder somewhere easy, e.g. your Desktop.
3. **Open a terminal in the folder**: open the folder in File Explorer,
   click the address bar at the top, type `cmd` and press Enter.
   A black window opens — leave everything already written in it as it is.
4. **Install Flask** (only the first time). Type this line exactly
   (note the spaces) and press Enter:
   ```
   pip install -r requirements.txt
   ```
   Wait until it finishes and a new empty line appears.
5. **Start the app**. Type and press Enter:
   ```
   python app.py
   ```
   You should see `Running on http://127.0.0.1:5000`.
   (If `python` is not recognised, try `py app.py`.)
   The first run automatically creates the database
   `database/cardiology_his.db` and fills it with demo data
   (5 doctors, 8 patients, 12 services, appointments, visits, payments).
6. **Open the site**: in your browser go to <http://127.0.0.1:5000>
7. **Stop the app**: click the black terminal window and press `Ctrl + C`.
   Closing it with the X is also fine; data stays saved in the database.

> macOS/Linux: same steps, use `python3` / `pip3` if needed.
> Internet is needed for Bootstrap/Chart.js CDN styling; the app logic
> itself runs locally.

## Demo accounts

| Role | Email | Password |
|---|---|---|
| Admin | `admin@cardio.his` | `admin123` |
| Doctor (Sat/Mon/Wed) | `sara@cardio.his` | `doctor123` |
| Doctor (Sun/Tue/Thu) | `karim@cardio.his` | `doctor123` |
| Emergency doctor, night shift 00:00-08:00 Cairo | `online.night@cardio.his` | `doctor123` |
| Emergency doctor, day shift 08:00-16:00 Cairo | `online@cardio.his` | `doctor123` |
| Emergency doctor, evening shift 16:00-24:00 Cairo | `online.evening@cardio.his` | `doctor123` |
| Patient | `ahmed@patient.his` | `patient123` |
| Patient | `mona@patient.his` | `patient123` |

Suggested demo path: browse Services and search "echo" → log in as
Ahmed → dashboard → book with Dr. Sara on a Monday → pay for it →
log in as Dr. Sara → record the visit, add a test with a scan and a
prescription → log in as admin → charts, users, services, payments.

## Database design

Created from `database/schema.sql` — the Phase 1 mapping (10 tables)
plus v3 tables. Two engines are supported with the **same code**:

- **PostgreSQL (Supabase)** when the `DATABASE_URL` environment
  variable is set — used for the live Vercel deployment so data
  persists permanently. See `SUPABASE_STEPS_AR.md` for the
  click-by-click setup (Arabic).
- **SQLite** file otherwise — zero setup for local runs/demos.

A thin adapter in `app.py` (`PgConnection` / `translate_sql`)
converts SQLite-style SQL (`?` placeholders, `INSERT OR IGNORE`,
`date('now')`, `strftime`, `GROUP_CONCAT`) to PostgreSQL dialect,
and `schema_for_postgres()` converts the DDL (`AUTOINCREMENT` →
`SERIAL`, date/time columns → ISO `TEXT`, exactly how SQLite stores
them). Tables and demo seed are created automatically and
idempotently on first start against an empty database.

| Table | Notes |
|---|---|
| `ADMIN` / `PATIENT` / `DOCTOR` | Accounts; passwords hashed, never plain text. Patient age is **derived** from `DateOfBirth`. Gender/BloodType restricted by `CHECK` |
| `DOCTOR_WORKDAY` | Multivalued `WorkingDays` attribute of DOCTOR; PK = (DoctorID, WorkDay) |
| `APPOINTMENT` | `UNIQUE(DoctorID, ApptDate, ApptTime)` prevents double-booking; Status ∈ Booked/Completed/Cancelled; `Mode` ∈ In-person/Online (regular doctors: online Friday-only and only if `DOCTOR.FridayOnline` opt-in is on; other days in-person only); optional `ServiceID` |
| `REFERRAL` | Hospital transfer: patient + referring doctor (+ optional visit), hospital name, reason, Urgency ∈ Routine/Urgent/Critical, Status ∈ Pending/Accepted/Completed/Cancelled |
| `VISIT` | 1:1 with APPOINTMENT; composite BloodPressure split into `BPSystolic`/`BPDiastolic` + `HeartRate` |
| `TEST` | `ScanFilePath` for uploaded scans; `CHECK (ResultDate >= OrderDate)` |
| `PRESCRIPTION` | Medication, dosage, frequency, duration per visit |
| `PAYMENT` | Amount/method/date/status; `AppointmentID` links a payment to the appointment it pays for |
| `CONTACT_MESSAGE` | `PatientID` nullable — visitors can write without an account |
| `SERVICE` (v3) | Department price list: name, category, price, duration, preparation, active flag |
| `FAVOURITE` (v3) | Services a patient saved; PK = (PatientID, ServiceID) |
| `HEALTH_READING` | Patient BP/heart-rate log for the health tracker |
| `NOTIFICATION` | In-app notifications; `DedupeKey` unique index stops duplicate reminders |
| `MEDICATION_LOG` | One row per dose marked taken; `UNIQUE(PrescriptionID, DoseDate, DoseSlot)` |
| `DOCTOR_REVIEW` | Patient 1–5 star rating per visit; `UNIQUE(VisitID)` |
| `PATIENT` extra columns | Allergies, Conditions, EmergencyContactName/Phone for the emergency card |

Databases created by earlier versions are upgraded automatically on
start-up (new tables/columns are added if missing; data is kept).

**Standalone SQL files** (in `database/`, for reading/discussion —
the same SQL the app runs, organised by type): `01_schema.sql`
(table definitions, PostgreSQL version), `02_seed_data.sql`
(demo-data INSERTs), `03_queries.sql` (main SELECTs: booking
checks, patient records, doctor queue, admin statistics) and
`04_updates_deletes.sql` (INSERT/UPDATE/DELETE statements).

## Project structure

```
phase2_app/
├── app.py                  # all routes and database logic (commented)
├── translations.py         # Arabic UI dictionary used by tr()
├── requirements.txt        # Python packages needed (Flask)
├── README.md               # this file
├── CODE_GUIDE.md           # Arabic + English guide to understanding the code
├── tests_smoke.py          # automated checks (python tests_smoke.py)
├── database/
│   ├── schema.sql          # CREATE TABLE statements (run by the app)
│   ├── 01_schema.sql       # same DDL, PostgreSQL version
│   ├── 02_seed_data.sql    # demo-data INSERTs
│   ├── 03_queries.sql      # main SELECT queries
│   ├── 04_updates_deletes.sql # INSERT/UPDATE/DELETE statements
│   └── cardiology_his.db   # SQLite database (created on first run)
├── templates/              # one Jinja HTML file per page
└── static/
    ├── css/style.css       # crimson/charcoal theme + dark mode
    ├── js/app.js           # dark-mode toggle, animated counters
    └── uploads/            # uploaded patient scans
```

## Tests

```
python tests_smoke.py
```

Runs **132 automated checks** against a temporary database: public
pages, services search/filter/sort, registration, favourites, booking
rules (working day, double-booking, past date), reschedule/cancel,
payments (including double-payment rejection), doctor visit/test/
prescription flow with scan upload, admin charts/users/services/
payments/messages, role protection, Arabic RTL, medication schedule +
dose ticking + reminders, My Treatment, emergency card, doctor
reviews, waiting-time estimate, health tips, admin analytics,
change password in profile + forgot-password reset code (hashed, 15-min expiry; emailed for real when SMTP env vars are set, demo-inbox fallback otherwise; real SMS needs a paid provider), hospital referrals (create/track/admin/patient view), online
consultation (Friday rule, fee payment, join page, access control),
Arabic rendering of the new pages, idempotent re-init and migration
of an old database without `Mode`/`REFERRAL`.


## Real password-reset email (SMTP setup)

Forgot-password codes are emailed for real when these environment
variables are set (Vercel: Project → Settings → Environment
Variables, then redeploy):

- `SMTP_USER` — the Gmail address that sends the code
- `SMTP_PASSWORD` — a Gmail **App Password** for that account
  (Google Account → Security → 2-Step Verification → App passwords;
  this is NOT the normal account password)
- Optional: `SMTP_HOST` (default `smtp.gmail.com`), `SMTP_PORT`
  (default `587`), `SMTP_FROM` (default `SMTP_USER`)

There is no free no-key way to email arbitrary addresses, so without
these variables the code falls back to the clearly-labelled demo
inbox on the forgot-password page. Real SMS likewise needs a paid
SMS provider, so the phone channel stays demo-inbox only.
