"""
Cardiology Department Hospital Information System (HIS) - Phase 2 v3

Flask web application built from the Phase 1 design. Database:
PostgreSQL (e.g. Supabase) when the DATABASE_URL environment variable
is set, otherwise a local SQLite file (zero setup for local runs).
9 entities (PATIENT, DOCTOR, ADMIN, APPOINTMENT, VISIT, TEST,
PRESCRIPTION, PAYMENT, CONTACT_MESSAGE) plus DOCTOR_WORKDAY (the
multivalued WorkingDays attribute), SERVICE (department price list)
and FAVOURITE (services a patient saved).

v3 adds: a rich public site (home / services catalogue with search,
filter, sort and favourites / doctors / contact), dark mode, patient
dashboard with reschedule + payments, doctor dashboard + patient list,
and an admin area with charts, user/service/payment/message management.

Teammate suggestions: hospital transfer/referral (REFERRAL table: a
doctor refers a patient to another Cairo hospital with reason +
urgency, status tracked Pending/Accepted/Completed/Cancelled) and
online consultation (APPOINTMENT.Mode = 'Online') is Friday-only
for regular clinic doctors who opted in; other days are in-person
clinic only. The online-only emergency doctor is separate/all week.

Run it with:  python app.py   then open http://127.0.0.1:5000
"""

import hashlib
import hmac
import os
import re
import secrets
import shutil
import smtplib
import sqlite3
from email.message import EmailMessage
from datetime import date, datetime, time, timedelta, timezone
try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None
from functools import wraps

from flask import (Flask, Response, abort, flash, g, jsonify, redirect,
                   render_template,
                   request, send_from_directory, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from translations import AR

# ----------------------------------------------------------------------
# 1. Application setup
# ----------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)


class _VercelPathFix:
    """Undo Vercel rewrite prefixes before Flask routing.

    If a vercel.json rewrite ever sends requests to the serverless
    entrypoint (``/api/index.py``), Flask would see that literal path
    instead of the visitor's real path and answer 404 for every page,
    including ``/``. Strip the entrypoint prefix so ``/api/index.py``
    behaves as ``/`` and ``/api/index.py/services`` as ``/services``.
    Normal paths (local runs, Flask-preset routing) pass through
    unchanged.
    """

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "") or "/"
        for prefix in ("/api/index.py", "/api/index"):
            if path == prefix:
                environ["PATH_INFO"] = "/"
                break
            if path.startswith(prefix + "/"):
                environ["PATH_INFO"] = path[len(prefix):]
                break
        return self.wsgi_app(environ, start_response)


app.wsgi_app = _VercelPathFix(app.wsgi_app)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "cardiology-his-student-project")
# On Vercel (serverless) the project folder is read-only, so the SQLite
# database and uploaded scans live in /tmp and are re-seeded on cold start.
# Locally nothing changes: database/ and static/uploads/ are used as before.
IS_VERCEL = bool(os.environ.get("VERCEL"))
# External PostgreSQL (Supabase) when DATABASE_URL is set; SQLite else.
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
if IS_VERCEL:
    app.config["DATABASE"] = "/tmp/cardiology_his.db"
    app.config["UPLOAD_FOLDER"] = "/tmp/uploads"
else:
    app.config["DATABASE"] = os.path.join(BASE_DIR, "database", "cardiology_his.db")
    app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "static", "uploads")
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

ALLOWED_UPLOAD_EXTENSIONS = {"png", "jpg", "jpeg", "pdf"}
# Bundled scan images for Ahmed's seeded ECG/echo results. They live in
# static/scans (committed with the app) and are copied into the upload
# folder on start-up, because on Vercel uploads live in /tmp.
SEED_SCAN_FILES = ("seed_ecg_ahmed.svg", "seed_echo_ahmed.svg")
WEEKDAYS = ["Saturday", "Sunday", "Monday", "Tuesday",
            "Wednesday", "Thursday", "Friday"]
BLOOD_TYPES = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
TIME_SLOTS = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30",
              "12:00", "12:30", "13:00", "13:30", "14:00", "14:30",
              "15:00", "15:30", "16:00"]
PAST_SLOT_MESSAGE = ("That appointment time has already passed and is "
                     "not available. Please choose a future time.")


def cairo_now():
    """Current time in Cairo (all appointment times are Cairo time)."""
    if ZoneInfo is not None:
        return datetime.now(ZoneInfo("Africa/Cairo"))
    return datetime.now(timezone.utc) + timedelta(hours=2)


def slot_has_passed(appt_date, appt_time, now=None):
    """True if a date/time slot is now or in the past (Cairo time)."""
    now = now or cairo_now()
    try:
        chosen = date.fromisoformat(str(appt_date))
        slot = datetime.strptime(str(appt_time), "%H:%M").time()
    except (ValueError, TypeError):
        return False
    return datetime.combine(chosen, slot) <= now.replace(tzinfo=None)


def future_time_slots(appt_date, now=None):
    """Bookable slots for a date: today keeps only future times."""
    return [slot for slot in TIME_SLOTS
            if not slot_has_passed(appt_date, slot, now)]

# Department price list: (name, category, description, price EGP,
# duration minutes, preparation note)
SERVICES_SEED = [
    ("Cardiology Consultation", "Consultation",
     "Full assessment by a consultant cardiologist with ECG review.",
     750, 30, "Bring previous reports and your medication list."),
    ("ECG (Electrocardiogram)", "Diagnostics",
     "12-lead resting ECG recording and interpretation.",
     300, 15, "No preparation needed. Wear a loose top."),
    ("Echocardiography (Echo)", "Imaging",
     "Ultrasound of the heart: chambers, valves and pumping function.",
     1000, 40, "No fasting needed."),
    ("Stress ECG (Exercise Test)", "Diagnostics",
     "ECG and blood pressure monitored while walking on a treadmill.",
     1100, 45, "Light meal only; wear sports shoes. Ask us about beta-blockers."),
    ("24-Hour Holter Monitor", "Monitoring",
     "Continuous ECG recording for 24 hours to catch rhythm problems.",
     1200, 20, "Shower before fitting; keep a symptom diary."),
    ("24-Hour Blood Pressure Monitor", "Monitoring",
     "Automatic blood pressure readings day and night (ABPM).",
     900, 15, "Wear a short-sleeved top; keep your arm still during readings."),
    ("Coronary CT Angiography", "Imaging",
     "CT scan of the coronary arteries with contrast dye.",
     3500, 30, "Fast 4 hours. Tell us about kidney problems or dye allergy."),
    ("Cardiac MRI", "Imaging",
     "Detailed magnetic resonance imaging of heart muscle and valves.",
     5500, 60, "Remove all metal. Tell us about pacemakers or implants."),
    ("Lipid Profile Blood Test", "Laboratory",
     "Cholesterol, LDL, HDL and triglycerides.",
     300, 10, "Fast 9-12 hours (water is allowed)."),
    ("Troponin Blood Test", "Laboratory",
     "Heart-muscle injury marker used in chest-pain assessment.",
     450, 10, "No preparation needed."),
    ("BNP Blood Test", "Laboratory",
     "B-type natriuretic peptide, a heart-failure marker.",
     900, 10, "No preparation needed."),
    ("Pacemaker / ICD Check", "Monitoring",
     "Device interrogation, battery and lead check, reprogramming if needed.",
     750, 30, "Bring your device ID card."),
    ("Online Consultation", "Consultation",
     "Video consultation with a cardiologist from home on Friday "
     "only, with doctors who opted in to Friday online clinics. "
     "On all other days, clinic doctors are in-person only.",
     500, 30, "You need a phone or computer with a camera and internet. "
              "Have your reports and medication list beside you."),
]

# --- Hospital transfer / referral -------------------------------------
# Real Cairo hospitals a case can be referred/transferred to:
# (hospital name, area, what it is known for)
REFERRAL_HOSPITALS = [
    ("Kasr Al Ainy Hospital", "El-Manial, Cairo",
     "Cairo University teaching hospital — full cardiology and surgery."),
    ("Ain Shams University Hospital", "Abbassia, Cairo",
     "University hospital with cardiology and cardiac surgery units."),
    ("National Heart Institute", "Imbaba, Giza",
     "Specialist heart institute — catheterisation and open-heart surgery."),
    ("Dar Al Fouad Hospital", "Nasr City, Cairo",
     "Private hospital with advanced cardiac care and surgery."),
    ("Cleopatra Hospital", "Heliopolis, Cairo",
     "Private hospital with cardiology, imaging and intensive care."),
]
REFERRAL_URGENCIES = ["Routine", "Urgent", "Critical"]
REFERRAL_STATUSES = ["Pending", "Accepted", "Completed", "Cancelled"]

# --- Online consultation ----------------------------------------------
ONLINE_SERVICE_NAME = "Online Consultation"
APPOINTMENT_MODES = ["In-person", "Online"]


# ----------------------------------------------------------------------
# 2. Database helpers
# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# 2b. PostgreSQL adapter
# ----------------------------------------------------------------------
# The whole app writes SQLite-style SQL (?, INSERT OR IGNORE,
# date('now'), strftime). When DATABASE_URL points at PostgreSQL
# (Supabase), this thin adapter translates each statement so the
# rest of the code stays identical for both databases.
try:
    import psycopg2
    import psycopg2.extras
except ImportError:                      # local SQLite-only install
    psycopg2 = None

DB_ERRORS = (sqlite3.Error,) + ((psycopg2.Error,) if psycopg2 else ())
DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError,) + \
    ((psycopg2.IntegrityError,) if psycopg2 else ())


# PostgreSQL lower-cases unquoted column names ("patientid"); SQLite
# returns them as written ("PatientID"). This registry restores the
# written casing so templates/code see identical keys on both.
COLUMN_CASE = {'adminid': 'AdminID', 'allergies': 'Allergies', 'amount': 'Amount', 'appointmentid': 'AppointmentID', 'apptdate': 'ApptDate', 'appttime': 'ApptTime', 'avgrating': 'AvgRating', 'bpdiastolic': 'BPDiastolic', 'bpsystolic': 'BPSystolic', 'bloodtype': 'BloodType', 'body': 'Body', 'category': 'Category', 'clinicroom': 'ClinicRoom', 'comment': 'Comment', 'conditions': 'Conditions', 'createdat': 'CreatedAt', 'dateofbirth': 'DateOfBirth', 'dedupekey': 'DedupeKey', 'description': 'Description', 'diagnosis': 'Diagnosis', 'doctorid': 'DoctorID', 'doctorname': 'DoctorName', 'dosage': 'Dosage', 'dosedate': 'DoseDate', 'doseslot': 'DoseSlot', 'durationdays': 'DurationDays', 'durationminutes': 'DurationMinutes', 'email': 'Email', 'emergencycontactname': 'EmergencyContactName', 'emergencycontactphone': 'EmergencyContactPhone', 'frequency': 'Frequency', 'fullname': 'FullName', 'gender': 'Gender', 'heartrate': 'HeartRate', 'hour': 'Hour', 'isactive': 'IsActive', 'isfavourite': 'IsFavourite', 'isread': 'IsRead', 'lastvisit': 'LastVisit', 'link': 'Link', 'logid': 'LogID', 'medication': 'Medication', 'messagebody': 'MessageBody', 'messageid': 'MessageID', 'method': 'Method', 'mode': 'Mode', 'hospitalname': 'HospitalName', 'referralid': 'ReferralID', 'referraldate': 'ReferralDate', 'urgency': 'Urgency', 'updatedat': 'UpdatedAt', 'queuestatus': 'QueueStatus', 'month': 'Month', 'mycomment': 'MyComment', 'myrating': 'MyRating', 'name': 'Name', 'note': 'Note', 'notes': 'Notes', 'notificationid': 'NotificationID', 'orderdate': 'OrderDate', 'password': 'Password', 'patientid': 'PatientID', 'patientname': 'PatientName', 'patientphone': 'PatientPhone', 'paymentdate': 'PaymentDate', 'paymentid': 'PaymentID', 'paymentstatus': 'PaymentStatus', 'payments': 'Payments', 'phone': 'Phone', 'preparation': 'Preparation', 'prescriptionid': 'PrescriptionID', 'price': 'Price', 'rating': 'Rating', 'readingdate': 'ReadingDate', 'readingid': 'ReadingID', 'reason': 'Reason', 'resultdate': 'ResultDate', 'resultsummary': 'ResultSummary', 'reviewcount': 'ReviewCount', 'reviewid': 'ReviewID', 'role': 'Role', 'scanfilepath': 'ScanFilePath', 'senderemail': 'SenderEmail', 'sendername': 'SenderName', 'sentat': 'SentAt', 'serviceid': 'ServiceID', 'servicename': 'ServiceName', 'status': 'Status', 'subspecialty': 'SubSpecialty', 'subject': 'Subject', 'takenat': 'TakenAt', 'testid': 'TestID', 'testtype': 'TestType', 'title': 'Title', 'total': 'Total', 'totalamount': 'TotalAmount', 'totalappointments': 'TotalAppointments', 'userid': 'UserID', 'visitdate': 'VisitDate', 'visitid': 'VisitID', 'workday': 'WorkDay', 'workdays': 'WorkDays', 'isonlineonly': 'IsOnlineOnly', 'fridayonline': 'FridayOnline', 'shiftstart': 'ShiftStart', 'shiftend': 'ShiftEnd', 'chatid': 'ChatID', 'senderrole': 'SenderRole', 'sendername': 'SenderName', 'documentid': 'DocumentID', 'doctype': 'DocType', 'filename': 'FileName', 'filepath': 'FilePath', 'uploadedat': 'UploadedAt', 'n': 'n', 't': 't', 'resetid': 'ResetID', 'codehash': 'CodeHash', 'expiresat': 'ExpiresAt', 'used': 'Used', 'attempts': 'Attempts', 'channel': 'Channel', 'destination': 'Destination', 'insurancecompany': 'InsuranceCompany', 'insurancememberno': 'InsuranceMemberNo', 'insurancecoverage': 'InsuranceCoverage', 'coveragepercent': 'CoveragePercent', 'coveredamount': 'CoveredAmount'}


class Row(dict):
    """Dict-like row that also supports index access, like sqlite3.Row."""

    def __init__(self, columns, values):
        # PostgreSQL folds unquoted identifiers to lower case, so
        # column names arrive as "patientid" while the app asks for
        # "PatientID" (as SQLite returns). Match case-insensitively.
        columns = [COLUMN_CASE.get(c.lower(), c) for c in columns]
        super().__init__(zip(columns, values))
        self._values = list(values)
        self._lower = {c.lower(): v for c, v in zip(columns, values)}

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        try:
            return super().__getitem__(key)
        except KeyError:
            return self._lower[key.lower()]

    def __getattr__(self, name):
        try:
            return self._lower[name.lower()]
        except KeyError:
            raise AttributeError(name)


def translate_sql(sql):
    """Translate one SQLite-style statement to PostgreSQL dialect."""
    sql = sql.strip().rstrip(";")
    # INSERT OR IGNORE -> INSERT ... ON CONFLICT DO NOTHING
    if re.match(r"(?i)INSERT\s+OR\s+IGNORE\b", sql):
        sql = re.sub(r"(?i)^INSERT\s+OR\s+IGNORE\b", "INSERT", sql)
        sql += " ON CONFLICT DO NOTHING"
    # date('now') -> today's date as ISO text (date columns are TEXT)
    sql = sql.replace("date('now')", "CURRENT_DATE::text")
    # strftime('%Y-%m', col) -> substr(col, 1, 7) on ISO date text
    sql = re.sub(r"strftime\('%Y-%m',\s*(MIN\([\w.]+\)|[\w.]+)\)",
                 r"substr(\1, 1, 7)", sql)
    # GROUP_CONCAT(x, ', ') -> string_agg(x, ', ')
    sql = re.sub(r"(?i)\bGROUP_CONCAT\b", "string_agg", sql)
    # LIKE is case-sensitive in PostgreSQL, insensitive in SQLite
    sql = re.sub(r"\bLIKE\b", "ILIKE", sql)
    # Placeholders: ? -> %s, but only outside '...' string literals
    # (a seeded question like 'fast before my echo?' keeps its ?).
    # Literal % anywhere must be doubled for psycopg2.
    out, in_quote = [], False
    for ch in sql:
        if ch == "'":
            in_quote = not in_quote
            out.append(ch)
        elif ch == "%":
            out.append("%%")
        elif ch == "?" and not in_quote:
            out.append("%s")
        else:
            out.append(ch)
    return "".join(out)


def schema_for_postgres(schema):
    """Convert the SQLite schema.sql to PostgreSQL DDL.
    Date/time columns become TEXT holding ISO strings, exactly like
    SQLite stores them, so application code sees identical values."""
    sql = re.sub(r"(?im)^PRAGMA[^;]*;", "", schema)
    sql = sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT",
                      "SERIAL PRIMARY KEY")
    sql = re.sub(r"\bDATETIME\b", "TEXT", sql)
    sql = re.sub(r"\bDATE\b", "TEXT", sql)
    sql = re.sub(r"\bTIME\b", "TEXT", sql)
    sql = sql.replace("DEFAULT CURRENT_TIMESTAMP",
                      "DEFAULT (CURRENT_TIMESTAMP::text)")
    return sql


class PgCursor:
    """Wraps a psycopg2 cursor with the sqlite3 cursor interface
    the app uses: fetchall/fetchone, iteration, rowcount, lastrowid."""

    def __init__(self, cursor, returning_row=None):
        self._cursor = cursor
        self._returning_row = returning_row
        self.rowcount = cursor.rowcount
        if returning_row is not None:
            self.lastrowid = returning_row[0]
        else:
            self.lastrowid = None

    def _wrap(self, row):
        if row is None:
            return None
        columns = [d.name for d in self._cursor.description]
        return Row(columns, row)

    def fetchone(self):
        if self._returning_row is not None:
            row, self._returning_row = self._returning_row, None
            return row
        return self._wrap(self._cursor.fetchone())

    def fetchall(self):
        return [self._wrap(r) for r in self._cursor.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class PgConnection:
    """sqlite3-connection lookalike backed by psycopg2."""

    def __init__(self, url):
        if psycopg2 is None:
            raise RuntimeError(
                "DATABASE_URL is set but psycopg2 is not installed; "
                "run: pip install psycopg2-binary")
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        # Supabase requires SSL; add it unless the URL already says.
        if "sslmode=" not in url and "localhost" not in url \
                and "127.0.0.1" not in url:
            url += ("&" if "?" in url else "?") + "sslmode=require"
        self._conn = psycopg2.connect(url)

    def execute(self, sql, params=()):
        translated = translate_sql(sql)
        is_insert = bool(re.match(r"(?i)INSERT\b", translated))
        if is_insert and "RETURNING" not in translated.upper():
            translated += " RETURNING *"
        cursor = self._conn.cursor()
        try:
            cursor.execute(translated, tuple(params))
        except Exception:
            self._conn.rollback()   # PG aborts the txn on any error
            raise
        returning_row = None
        if is_insert:
            row = cursor.fetchone()
            if row is not None:
                columns = [d.name for d in cursor.description]
                returning_row = Row(columns, row)
        return PgCursor(cursor, returning_row)

    def executemany(self, sql, seq_of_params):
        cursor = self._conn.cursor()
        try:
            cursor.executemany(translate_sql(sql),
                               [tuple(p) for p in seq_of_params])
        except Exception:
            self._conn.rollback()
            raise
        return PgCursor(cursor)

    def executescript(self, script):
        cursor = self._conn.cursor()
        try:
            for statement in script.split(";"):
                # Skip empty / comment-only fragments (a ';' inside
                # a comment must not crash cold start on Postgres).
                lines = [ln for ln in statement.splitlines()
                         if ln.strip() and not ln.strip().startswith("--")]
                if lines:
                    cursor.execute(statement)
        except Exception:
            self._conn.rollback()
            raise
        return PgCursor(cursor)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


def get_db():
    if "db" not in g:
        if USE_POSTGRES:
            g.db = PgConnection(DATABASE_URL)
        else:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, params=()):
    return get_db().execute(sql, params).fetchall()


def query_one(sql, params=()):
    return get_db().execute(sql, params).fetchone()


def execute(sql, params=()):
    db = get_db()
    cursor = db.execute(sql, params)
    db.commit()
    return cursor


def _add_column_if_missing(db, table, column, definition):
    """Tiny migration: add a column to an existing (v2) database."""
    if USE_POSTGRES:
        cols = [r[0] for r in db.execute(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = lower(?)", (table,))]
        # information_schema stores unquoted names lower-cased; our
        # columns were created quoted-by-case in DDL? No: unquoted,
        # so compare case-insensitively.
        if column.lower() not in [c.lower() for c in cols]:
            definition = definition.replace("INTEGER REFERENCES",
                                            "INTEGER REFERENCES")
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        return
    cols = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
    if column not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    """Create tables (schema.sql), migrate v2 databases, seed demo data."""
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    for _scan in SEED_SCAN_FILES:
        _src = os.path.join(BASE_DIR, "static", "scans", _scan)
        _dst = os.path.join(app.config["UPLOAD_FOLDER"], _scan)
        if os.path.exists(_src) and not os.path.exists(_dst):
            shutil.copyfile(_src, _dst)
    schema_path = os.path.join(BASE_DIR, "database", "schema.sql")
    with app.app_context():
        db = get_db()
        if USE_POSTGRES:
            # Parallel cold starts (page + favicon) must not seed at
            # the same time: serialize init with an advisory lock held
            # until the seed commit at the end of seed_demo_data().
            db.execute("SELECT pg_advisory_xact_lock(4250184)")
        with open(schema_path, encoding="utf-8") as f:
            schema = f.read()
        if USE_POSTGRES:
            schema = schema_for_postgres(schema)
        db.executescript(schema.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS"))
        # v3 migrations for databases created by earlier versions:
        _add_column_if_missing(db, "APPOINTMENT", "ServiceID",
                               "INTEGER REFERENCES SERVICE(ServiceID)")
        _add_column_if_missing(db, "PAYMENT", "AppointmentID",
                               "INTEGER REFERENCES APPOINTMENT(AppointmentID)")
        _add_column_if_missing(db, "APPOINTMENT", "QueueStatus",
                               "TEXT NOT NULL DEFAULT 'Waiting'")
        # Online consultation: existing appointments are in-person.
        # (REFERRAL itself is created by schema.sql IF NOT EXISTS
        # above, which also migrates older databases.)
        _add_column_if_missing(db, "APPOINTMENT", "Mode",
                               "TEXT NOT NULL DEFAULT 'In-person'")
        _add_column_if_missing(db, "NOTIFICATION", "DedupeKey", "TEXT")
        _add_column_if_missing(db, "DOCTOR", "IsOnlineOnly",
                               "INTEGER NOT NULL DEFAULT 0")
        # Friday online opt-in: Friday is the doctors' day off, so a
        # regular doctor is bookable online on Friday ONLY if they
        # switched this on themselves (default off). Separate from
        # the online-only emergency doctor who covers all week.
        _add_column_if_missing(db, "DOCTOR", "FridayOnline",
                               "INTEGER NOT NULL DEFAULT 0")
        # Emergency online doctors rotate in 8-hour shifts (Cairo
        # time): ShiftStart/ShiftEnd are hours 0-24, e.g. 0-8, 8-16,
        # 16-24, so nobody is on duty 24 hours.
        _add_column_if_missing(db, "DOCTOR", "ShiftStart", "INTEGER")
        _add_column_if_missing(db, "DOCTOR", "ShiftEnd", "INTEGER")
        # Clinics are closed on Friday: drop any Friday clinic
        # workdays left from earlier seeds (online-only doctor keeps
        # hers — she covers the whole week online).
        db.execute(
            "DELETE FROM DOCTOR_WORKDAY WHERE WorkDay = 'Friday'"
            " AND DoctorID IN (SELECT DoctorID FROM DOCTOR"
            " WHERE COALESCE(IsOnlineOnly, 0) = 0)")
        for col in ("Allergies", "Conditions", "EmergencyContactName",
                    "EmergencyContactPhone", "InsuranceCompany",
                    "InsuranceMemberNo"):
            _add_column_if_missing(db, "PATIENT", col, "TEXT")
        _add_column_if_missing(db, "PATIENT", "InsuranceCoverage", "REAL")
        for col, definition in (("InsuranceCompany", "TEXT"),
                                ("InsuranceMemberNo", "TEXT"),
                                ("CoveragePercent", "REAL"),
                                ("CoveredAmount", "REAL")):
            _add_column_if_missing(db, "PAYMENT", col, definition)
        # Reminder notifications carry a DedupeKey so the same reminder
        # (e.g. today's morning dose) is only ever created once.
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_notification_dedupe"
            " ON NOTIFICATION (Role, UserID, DedupeKey)"
            " WHERE DedupeKey IS NOT NULL")
        db.commit()
        seed_demo_data(db)


def next_weekday(weekday_name, start=None):
    day = start or date.today()
    while day.strftime("%A") != weekday_name:
        day += timedelta(days=1)
    return day


def seed_demo_data(db):
    """Seed rich demo data. Idempotent: safe on every start-up."""
    if USE_POSTGRES:
        db.execute("SELECT pg_advisory_xact_lock(4250184)")
    # --- services price list (seed any that are missing) ---
    # Insert by name so a partially-seeded database (e.g. a first
    # deploy that crashed half-way) is completed, not skipped.
    existing_services = {r[0] for r in db.execute("SELECT Name FROM SERVICE")}
    # Realistic Cairo price update (Dec 2026): move rows still at the
    # old seed price to the new one; admin-edited prices are kept.
    _old_prices = {"Cardiology Consultation": 600,
                   "ECG (Electrocardiogram)": 250,
                   "Echocardiography (Echo)": 1200,
                   "Stress ECG (Exercise Test)": 900,
                   "24-Hour Holter Monitor": 1100,
                   "24-Hour Blood Pressure Monitor": 800,
                   "Coronary CT Angiography": 4500,
                   "Cardiac MRI": 6000,
                   "Lipid Profile Blood Test": 350,
                   "Troponin Blood Test": 500,
                   "BNP Blood Test": 700,
                   "Online Consultation": 400}
    for service in SERVICES_SEED:
        if service[0] in _old_prices:
            db.execute("UPDATE SERVICE SET Price = ?"
                       " WHERE Name = ? AND Price = ?",
                       (service[3], service[0], _old_prices[service[0]]))
        if service[0] == "Online Consultation":
            # Friday-only rule: refresh the old seed description
            # (admin-written descriptions without the old wording stay).
            db.execute("UPDATE SERVICE SET Description = ?"
                       " WHERE Name = ? AND Description LIKE"
                       " '%working days%'", (service[2], service[0]))
        if service[0] not in existing_services:
            db.execute(
                "INSERT INTO SERVICE (Name, Category, Description, Price,"
                " DurationMinutes, Preparation) VALUES (?, ?, ?, ?, ?, ?)",
                service)

    # Demo admin: insert if absent, then read back the REAL AdminID.
    # Never assume it is 1: on PostgreSQL a rolled-back first attempt
    # still consumes sequence values, so the surviving admin row can
    # have any ID, and DOCTOR.AdminID must reference that row.
    db.execute(
        "INSERT OR IGNORE INTO ADMIN (FullName, Email, Password)"
        " VALUES (?, ?, ?)",
        ("System Admin", "admin@cardio.his",
         generate_password_hash("admin123")))
    admin_row = db.execute(
        "SELECT AdminID FROM ADMIN WHERE Email = ?",
        ("admin@cardio.his",)).fetchone() or db.execute(
        "SELECT MIN(AdminID) FROM ADMIN").fetchone()
    admin_id = admin_row[0] if admin_row else None

    doctors = [
        ("Dr. Sara Adel", "Interventional Cardiology", "01000000001",
         "sara@cardio.his", "Room 201", ["Saturday", "Monday", "Wednesday"]),
        ("Dr. Karim Nasser", "Electrophysiology", "01000000002",
         "karim@cardio.his", "Room 202", ["Sunday", "Tuesday", "Thursday"]),
        ("Dr. Heba Samir", "Echocardiography & Imaging", "01000000003",
         "heba@cardio.his", "Room 203", ["Saturday", "Tuesday", "Thursday"]),
        ("Dr. Omar Farouk", "Heart Failure", "01000000004",
         "omar.farouk@cardio.his", "Room 204", ["Sunday", "Wednesday"]),
        ("Dr. Nour ElDin", "Preventive Cardiology", "01000000005",
         "nour@cardio.his", "Room 205", ["Monday", "Wednesday"]),
    ]
    doctor_ids = {}
    for name, specialty, phone, email, room, workdays in doctors:
        # OR IGNORE + read back: safe if a parallel cold start or a
        # crashed earlier run already created this doctor.
        db.execute(
            "INSERT OR IGNORE INTO DOCTOR (FullName, SubSpecialty, Phone,"
            " Email, Password, ClinicRoom, AdminID)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, specialty, phone, email,
             generate_password_hash("doctor123"), room, admin_id))
        row = db.execute("SELECT DoctorID FROM DOCTOR WHERE Email = ?",
                         (email,)).fetchone()
        doctor_ids[email] = row[0]
        # Always ensure workdays exist, even for pre-existing doctors
        # left behind by a partially-seeded database.
        for day in workdays:
            db.execute("INSERT OR IGNORE INTO DOCTOR_WORKDAY VALUES (?, ?)",
                       (row[0], day))

    # Online-only emergency doctors: THREE doctors rotating in
    # 8-hour shifts covering 24 hours (Cairo time), all week, so no
    # single doctor is on duty around the clock. Admin-created like
    # every doctor account; no clinic room.
    emergency_doctors = [
        # name, phone, email, shift start hour, shift end hour
        ("Dr. Adam Khalil", "01000000007", "online.night@cardio.his", 0, 8),
        ("Dr. Mariam Adel", "01000000006", "online@cardio.his", 8, 16),
        ("Dr. Laila Hassan", "01000000008", "online.evening@cardio.his", 16, 24),
    ]
    for name, phone, email, shift_start, shift_end in emergency_doctors:
        db.execute(
            "INSERT OR IGNORE INTO DOCTOR (FullName, SubSpecialty, Phone,"
            " Email, Password, ClinicRoom, IsOnlineOnly, ShiftStart,"
            " ShiftEnd, AdminID) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (name, "Online Emergency Cardiology", phone, email,
             generate_password_hash("doctor123"), "Online only",
             shift_start, shift_end, admin_id))
        row = db.execute("SELECT DoctorID FROM DOCTOR WHERE Email = ?",
                         (email,)).fetchone()
        if row:
            db.execute(
                "UPDATE DOCTOR SET IsOnlineOnly = 1,"
                " SubSpecialty = 'Online Emergency Cardiology',"
                " ClinicRoom = 'Online only', ShiftStart = ?,"
                " ShiftEnd = ? WHERE DoctorID = ?",
                (shift_start, shift_end, row[0]))
            for day in WEEKDAYS:
                db.execute("INSERT OR IGNORE INTO DOCTOR_WORKDAY"
                           " VALUES (?, ?)", (row[0], day))
            doctor_ids[email] = row[0]

    patients = [
        ("Ahmed Ali", "1990-05-14", "Male", "O+", "01100000001", "ahmed@patient.his"),
        ("Mona Hassan", "1985-09-02", "Female", "A+", "01100000002", "mona@patient.his"),
        ("Youssef Ibrahim", "1978-11-30", "Male", "B+", "01100000003", "youssef@patient.his"),
        ("Fatma Khalil", "1969-03-21", "Female", "AB+", "01100000004", "fatma@patient.his"),
        ("Mahmoud Reda", "2001-07-08", "Male", "A-", "01100000005", "mahmoud@patient.his"),
        ("Salma Adel", "1995-12-01", "Female", "O-", "01100000006", "salma@patient.his"),
        ("Tarek Aziz", "1960-06-17", "Male", "B-", "01100000007", "tarek@patient.his"),
        ("Dina Sherif", "1988-04-25", "Female", "AB-", "01100000008", "dina@patient.his"),
    ]
    patient_ids = {}
    for name, dob, gender, blood, phone, email in patients:
        db.execute(
            "INSERT OR IGNORE INTO PATIENT (FullName, DateOfBirth, Gender,"
            " BloodType, Phone, Email, Password)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, dob, gender, blood, phone, email,
             generate_password_hash("patient123")))
        row = db.execute("SELECT PatientID FROM PATIENT WHERE Email = ?",
                         (email,)).fetchone()
        patient_ids[email] = row[0]

    # --- sample clinical activity (only on a fresh/small database) ---
    if db.execute("SELECT COUNT(*) FROM APPOINTMENT").fetchone()[0] < 10:
        service_ids = {r[1]: r[0] for r in db.execute(
            "SELECT ServiceID, Name FROM SERVICE")}
        sara = doctor_ids["sara@cardio.his"]
        karim = doctor_ids["karim@cardio.his"]
        heba = doctor_ids["heba@cardio.his"]
        ahmed = patient_ids["ahmed@patient.his"]
        mona = patient_ids["mona@patient.his"]
        youssef = patient_ids["youssef@patient.his"]
        fatma = patient_ids["fatma@patient.his"]

        def add_appointment(day, time, reason, status, patient, doctor, service):
            cur = db.execute(
                "INSERT OR IGNORE INTO APPOINTMENT (ApptDate, ApptTime, Reason,"
                " Status, PatientID, DoctorID, ServiceID)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (day.isoformat(), time, reason, status, patient, doctor,
                 service_ids.get(service)))
            return cur.lastrowid

        # completed visit for Ahmed with test, prescription, payment
        past = next_weekday("Saturday", date.today() - timedelta(days=7))
        appt = add_appointment(past, "10:00", "Chest pain follow-up",
                               "Completed", ahmed, sara, "Cardiology Consultation")
        if appt and not db.execute(
                "SELECT 1 FROM VISIT WHERE AppointmentID = ?", (appt,)).fetchone():
            cur = db.execute(
                "INSERT INTO VISIT (VisitDate, Diagnosis, BPSystolic,"
                " BPDiastolic, HeartRate, Notes, AppointmentID) VALUES"
                " (?, 'Stable angina', 130, 85, 78,"
                " 'Continue medication, review in one month.', ?)",
                (past.isoformat(), appt))
            visit = cur.lastrowid
            db.execute(
                "INSERT INTO TEST (TestType, OrderDate, ResultDate,"
                " ResultSummary, ScanFilePath, VisitID) VALUES ('ECG', ?, ?,"
                " 'Normal sinus rhythm, no ischaemic changes.',"
                " 'uploads/seed_ecg_ahmed.svg', ?)",
                (past.isoformat(), past.isoformat(), visit))
            db.execute(
                "INSERT INTO TEST (TestType, OrderDate, ResultDate,"
                " ResultSummary, ScanFilePath, VisitID)"
                " VALUES ('Echocardiography', ?, ?,"
                " 'EF 55%, mild LVH, valves normal.',"
                " 'uploads/seed_echo_ahmed.svg', ?)",
                (past.isoformat(), past.isoformat(), visit))
            db.execute(
                "INSERT INTO PRESCRIPTION (Medication, Dosage, Frequency,"
                " DurationDays, VisitID) VALUES ('Aspirin', '75 mg',"
                " 'Once daily', 30, ?)", (visit,))
            db.execute(
                "INSERT INTO PRESCRIPTION (Medication, Dosage, Frequency,"
                " DurationDays, VisitID) VALUES ('Atorvastatin', '40 mg',"
                " 'Once at night', 30, ?)", (visit,))
            db.execute(
                "INSERT INTO PAYMENT (Amount, Method, PaymentDate, Status,"
                " PatientID, AppointmentID) VALUES (600, 'Card', ?, 'Paid', ?, ?)",
                (past.isoformat(), ahmed, appt))

        # a second completed visit (Fatma, heart failure follow-up)
        past2 = next_weekday("Sunday", date.today() - timedelta(days=5))
        appt2 = add_appointment(past2, "11:00", "Shortness of breath",
                                "Completed", fatma, karim, "Echocardiography (Echo)")
        if appt2 and not db.execute(
                "SELECT 1 FROM VISIT WHERE AppointmentID = ?", (appt2,)).fetchone():
            cur = db.execute(
                "INSERT INTO VISIT (VisitDate, Diagnosis, BPSystolic,"
                " BPDiastolic, HeartRate, Notes, AppointmentID) VALUES"
                " (?, 'Heart failure, NYHA class II', 140, 90, 88,"
                " 'Start diuretic, low-salt diet, BNP in 2 weeks.', ?)",
                (past2.isoformat(), appt2))
            visit2 = cur.lastrowid
            db.execute(
                "INSERT INTO TEST (TestType, OrderDate, ResultDate,"
                " ResultSummary, VisitID) VALUES ('BNP Blood Test', ?, ?,"
                " 'BNP 420 pg/mL (elevated).', ?)",
                (past2.isoformat(), past2.isoformat(), visit2))
            db.execute(
                "INSERT INTO PRESCRIPTION (Medication, Dosage, Frequency,"
                " DurationDays, VisitID) VALUES ('Furosemide', '40 mg',"
                " 'Once daily', 14, ?)", (visit2,))
            db.execute(
                "INSERT INTO PAYMENT (Amount, Method, PaymentDate, Status,"
                " PatientID, AppointmentID) VALUES (1200, 'Cash', ?, 'Paid', ?, ?)",
                (past2.isoformat(), fatma, appt2))

        # upcoming booked appointments across the week
        upcoming = [
            ("Monday", "11:00", "Regular check-up", mona, sara, "ECG (Electrocardiogram)"),
            ("Saturday", "09:30", "Palpitations", youssef, sara, "24-Hour Holter Monitor"),
            ("Tuesday", "12:00", "Echo follow-up", ahmed, heba, "Echocardiography (Echo)"),
            ("Sunday", "10:30", "Blood pressure review", fatma, karim,
             "24-Hour Blood Pressure Monitor"),
            ("Wednesday", "13:00", "Chest discomfort on exertion", mona, sara,
             "Stress ECG (Exercise Test)"),
        ]
        for weekday, time, reason, patient, doctor, service in upcoming:
            day = next_weekday(weekday, date.today() + timedelta(days=1))
            add_appointment(day, time, reason, "Booked", patient, doctor, service)

        # one cancelled appointment so admin charts show all statuses
        cancelled_day = next_weekday("Monday", date.today() + timedelta(days=2))
        add_appointment(cancelled_day, "15:00", "Annual screening", "Cancelled",
                        youssef, sara, "Lipid Profile Blood Test")

        # a pending payment for the admin/patient payment screens
        if not db.execute("SELECT 1 FROM PAYMENT WHERE Status = 'Pending'").fetchone():
            db.execute(
                "INSERT INTO PAYMENT (Amount, Method, PaymentDate, Status,"
                " PatientID) VALUES (250, 'Cash', ?, 'Pending', ?)",
                (date.today().isoformat(), mona))

        if db.execute("SELECT COUNT(*) FROM CONTACT_MESSAGE").fetchone()[0] == 0:
            db.execute(
                "INSERT INTO CONTACT_MESSAGE (SenderName, SenderEmail, Subject,"
                " MessageBody) VALUES ('Visitor', 'visitor@example.com',"
                " 'Clinic hours', 'What are the cardiology clinic working hours?')")
            db.execute(
                "INSERT INTO CONTACT_MESSAGE (SenderName, SenderEmail, Subject,"
                " MessageBody, PatientID) VALUES ('Ahmed Ali',"
                " 'ahmed@patient.his', 'Echo preparation',"
                " 'Do I need to fast before my echocardiography?', ?)", (ahmed,))
    # Backfill scan images on Ahmed's already-seeded ECG/echo rows
    # (databases seeded before the scan files existed show a dash in
    # the Scan column). Only empty paths are touched.
    for _type, _summary, _file in (
            ("ECG", "Normal sinus rhythm%", "uploads/seed_ecg_ahmed.svg"),
            ("Echocardiography", "EF 55%%", "uploads/seed_echo_ahmed.svg")):
        db.execute(
            "UPDATE TEST SET ScanFilePath = ?"
            " WHERE (ScanFilePath IS NULL OR ScanFilePath = '')"
            " AND TestType = ? AND ResultSummary LIKE ?"
            " AND VisitID IN (SELECT v.VisitID FROM VISIT v"
            " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
            " JOIN PATIENT p ON p.PatientID = a.PatientID"
            " WHERE p.Email = 'ahmed@patient.his')",
            (_file, _type, _summary))
    # sample health readings + welcome notification for Ahmed
    ahmed_row = db.execute(
        "SELECT PatientID FROM PATIENT WHERE Email = 'ahmed@patient.his'"
    ).fetchone()
    if ahmed_row:
        ahmed_id = ahmed_row[0]
        if db.execute("SELECT COUNT(*) FROM HEALTH_READING"
                      " WHERE PatientID = ?", (ahmed_id,)).fetchone()[0] == 0:
            for days_ago, sys_bp, dia_bp, hr in [
                    (21, 138, 88, 82), (14, 134, 86, 80), (7, 142, 90, 85),
                    (3, 128, 82, 76), (0, 124, 80, 74)]:
                db.execute(
                    "INSERT INTO HEALTH_READING (PatientID, ReadingDate,"
                    " BPSystolic, BPDiastolic, HeartRate) VALUES (?,?,?,?,?)",
                    (ahmed_id,
                     (date.today() - timedelta(days=days_ago)).isoformat(),
                     sys_bp, dia_bp, hr))
        if db.execute("SELECT COUNT(*) FROM NOTIFICATION WHERE Role='patient'"
                      " AND UserID = ?", (ahmed_id,)).fetchone()[0] == 0:
            db.execute(
                "INSERT INTO NOTIFICATION (Role, UserID, Title, Body, Link)"
                " VALUES ('patient', ?, 'Welcome to CardioCare HIS',"
                " 'Your appointments, results and payments live here.',"
                " '/dashboard')", (ahmed_id,))
        # Active twice-daily medicine so Ahmed's medication schedule and
        # dose reminders are visible immediately in the demo.
        latest_visit = db.execute(
            "SELECT v.VisitID, v.VisitDate FROM VISIT v"
            " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
            " WHERE a.PatientID = ? ORDER BY v.VisitDate DESC LIMIT 1",
            (ahmed_id,)).fetchone()
        if latest_visit and not db.execute(
                "SELECT 1 FROM PRESCRIPTION WHERE VisitID = ?"
                " AND Medication = 'Bisoprolol'",
                (latest_visit[0],)).fetchone():
            db.execute(
                "INSERT INTO PRESCRIPTION (Medication, Dosage, Frequency,"
                " DurationDays, VisitID) VALUES ('Bisoprolol', '5 mg',"
                " 'Twice daily', 30, ?)", (latest_visit[0],))
        # Emergency-card details + sample doctor reviews for the demo.
        db.execute(
            "UPDATE PATIENT SET Allergies = COALESCE(Allergies, 'Penicillin'),"
            " Conditions = COALESCE(Conditions, 'Stable angina, hypertension'),"
            " EmergencyContactName = COALESCE(EmergencyContactName, 'Mona Ali'),"
            " InsuranceCompany = COALESCE(InsuranceCompany, 'Misr Insurance'), InsuranceMemberNo = COALESCE(InsuranceMemberNo, 'AH-1001'), InsuranceCoverage = COALESCE(InsuranceCoverage, 80), EmergencyContactPhone = COALESCE(EmergencyContactPhone,"
            " '01000000099') WHERE PatientID = ?", (ahmed_id,))
        if db.execute("SELECT COUNT(*) FROM DOCTOR_REVIEW").fetchone()[0] == 0:
            for rating, comment in [(5, "Very clear explanation and kind follow-up."),
                                    (4, "Good visit, short waiting time.")]:
                visit_row = db.execute(
                    "SELECT v.VisitID, a.DoctorID, a.PatientID FROM VISIT v"
                    " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
                    " WHERE v.VisitID NOT IN (SELECT VisitID FROM DOCTOR_REVIEW)"
                    " ORDER BY v.VisitID LIMIT 1").fetchone()
                if visit_row:
                    db.execute(
                        "INSERT INTO DOCTOR_REVIEW (PatientID, DoctorID,"
                        " VisitID, Rating, Comment) VALUES (?, ?, ?, ?, ?)",
                        (visit_row[2], visit_row[1], visit_row[0], rating,
                         comment))
        # One appointment tomorrow so the day-before reminder + dashboard
        # banner can be demonstrated. Pick a doctor who works that day.
        tomorrow = date.today() + timedelta(days=1)
        if not db.execute(
                "SELECT 1 FROM APPOINTMENT WHERE PatientID = ?"
                " AND ApptDate = ? AND Status = 'Booked'",
                (ahmed_id, tomorrow.isoformat())).fetchone():
            doc = db.execute(
                "SELECT d.DoctorID FROM DOCTOR d"
                " JOIN DOCTOR_WORKDAY w ON w.DoctorID = d.DoctorID"
                " WHERE w.WorkDay = ? ORDER BY d.DoctorID LIMIT 1",
                (tomorrow.strftime("%A"),)).fetchone()
            if doc:
                # Clinics close on Friday: a Friday demo appointment
                # is an online consultation, never in-person.
                mode = "Online" if tomorrow.strftime("%A") == "Friday" \
                    else "In-person"
                for slot in ("10:00", "11:00", "12:00", "13:00"):
                    cur = db.execute(
                        "INSERT OR IGNORE INTO APPOINTMENT (ApptDate,"
                        " ApptTime, Reason, Status, Mode, PatientID,"
                        " DoctorID) VALUES (?, ?, 'Medication review',"
                        " 'Booked', ?, ?, ?)",
                        (tomorrow.isoformat(), slot, mode, ahmed_id,
                         doc[0]))
                    if cur.rowcount:
                        break
        # Example hospital referral for Ahmed (Sara -> National Heart
        # Institute), so My Treatment / doctor / admin lists are not
        # empty in the demo. Idempotent + repairs a partial seed.
        sara_row = db.execute(
            "SELECT DoctorID FROM DOCTOR WHERE Email = 'sara@cardio.his'"
        ).fetchone()
        if sara_row:
            if not db.execute(
                    "SELECT 1 FROM REFERRAL WHERE PatientID = ?"
                    " AND HospitalName = 'National Heart Institute'",
                    (ahmed_id,)).fetchone():
                db.execute(
                    "INSERT INTO REFERRAL (PatientID, DoctorID,"
                    " HospitalName, Reason, Urgency, Status, Notes,"
                    " ReferralDate) VALUES (?, ?,"
                    " 'National Heart Institute',"
                    " 'Advanced heart failure assessment and possible"
                    " catheterisation review.', 'Urgent', 'Pending',"
                    " 'Please review echo and BNP results before the"
                    " transfer.', ?)",
                    (ahmed_id, sara_row[0], date.today().isoformat()))
            db.execute(
                "INSERT OR IGNORE INTO NOTIFICATION"
                " (Role, UserID, Title, Body, Link, DedupeKey) VALUES"
                " ('patient', ?, 'Hospital referral created',"
                " 'referral_body|National Heart Institute|Urgent',"
                " '/my-treatment#referrals', 'seed-referral-ahmed')",
                (ahmed_id,))
            # Example online consultation next Friday (clinics closed)
            # so the Online badge + join page are visible immediately.
            online_row = db.execute(
                "SELECT ServiceID FROM SERVICE WHERE Name = ?",
                (ONLINE_SERVICE_NAME,)).fetchone()
            has_online = db.execute(
                "SELECT 1 FROM APPOINTMENT WHERE PatientID = ?"
                " AND Mode = 'Online' AND Status = 'Booked'"
                " AND ApptDate >= ?",
                (ahmed_id, date.today().isoformat())).fetchone()
            if online_row and not has_online:
                friday = next_weekday(
                    "Friday", date.today() + timedelta(days=1))
                for slot in ("11:00", "12:00", "10:00", "13:00",
                             "09:30", "14:00"):
                    cur = db.execute(
                        "INSERT OR IGNORE INTO APPOINTMENT (ApptDate,"
                        " ApptTime, Reason, Status, Mode, PatientID,"
                        " DoctorID, ServiceID) VALUES (?, ?,"
                        " 'Online follow-up: medication and symptoms"
                        " review', 'Booked', 'Online', ?, ?, ?)",
                        (friday.isoformat(), slot, ahmed_id,
                         (doctor_ids.get('online@cardio.his') or sara_row[0]),
                         online_row[0]))
                    if cur.rowcount:
                        break
    db.commit()


# ----------------------------------------------------------------------
# 3. Login helpers
# ----------------------------------------------------------------------
def current_user():
    if "user_id" in session:
        return {"id": session["user_id"], "role": session["role"],
                "name": session["name"]}
    return None


def current_language():
    """Chosen language: session first, then cookie, default English."""
    lang = session.get("lang") or request.cookies.get("lang", "en")
    return lang if lang in ("en", "ar") else "en"


def tr(text, **values):
    """Translate UI text. English text is the key; Arabic comes from
    the AR dictionary in translations.py. Unknown text (names, data
    typed by users) is shown unchanged."""
    if text is None:
        return ""
    if current_language() == "ar" and ", " in str(text):
        parts = [p.strip() for p in str(text).split(",")]
        if all(p in AR for p in parts):
            return "، ".join(AR[p] for p in parts)
    result = AR.get(str(text), str(text)) if current_language() == "ar" else str(text)
    return result.format(**values) if values else result


def notify(role, user_id, title, body="", link=None, dedupe_key=None):
    """Create an in-app notification for one user. With a dedupe_key the
    same reminder is created only once (unique index + OR IGNORE)."""
    try:
        execute("INSERT OR IGNORE INTO NOTIFICATION"
                " (Role, UserID, Title, Body, Link, DedupeKey)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (role, user_id, title, body, link, dedupe_key))
    except DB_ERRORS:
        pass  # notifications must never break the main action


def notify_admins(title, body="", link=None):
    for row in query("SELECT AdminID FROM ADMIN"):
        notify("admin", row["AdminID"], title, body, link)


def online_service():
    """The Online Consultation service row (fee shown before booking)."""
    return query_one(
        "SELECT * FROM SERVICE WHERE Name = ? AND IsActive = 1",
        (ONLINE_SERVICE_NAME,))


def next_friday(start=None):
    return next_weekday("Friday", start or date.today() + timedelta(days=1))


def referrals_query(where="", params=()):
    """Referrals with patient + referring-doctor names, newest first."""
    return query(
        "SELECT r.*, p.FullName AS PatientName, p.Phone AS PatientPhone,"
        " d.FullName AS DoctorName FROM REFERRAL r"
        " JOIN PATIENT p ON p.PatientID = r.PatientID"
        " JOIN DOCTOR d ON d.DoctorID = r.DoctorID"
        f" {where} ORDER BY r.ReferralID DESC", params)


def doctor_patients_list(doctor_id):
    """Patients this doctor has appointments with (referral choices)."""
    return query(
        "SELECT DISTINCT p.PatientID, p.FullName FROM PATIENT p"
        " JOIN APPOINTMENT a ON a.PatientID = p.PatientID"
        " WHERE a.DoctorID = ? ORDER BY p.FullName", (doctor_id,))


# ----------------------------------------------------------------------
# Medication schedule helpers
# A prescription's Frequency text ("Once daily", "Twice daily",
# "Once at night"...) is turned into daily dose slots with clock times.
# The course runs from the visit date for DurationDays days.
# ----------------------------------------------------------------------
DOSE_SLOTS = {  # slot name -> scheduled clock time
    "Morning": "08:00", "Midday": "12:00", "Afternoon": "14:00",
    "Evening": "20:00", "Night": "21:00",
}


def dose_slots_for_frequency(frequency):
    """Map frequency text to [(slot, 'HH:MM'), ...] doses per day."""
    text = (frequency or "").strip().lower()
    if any(w in text for w in ("four", "4 times", "qid", "every 6",
                               "أربع", "4 مرات")):
        names = ["Morning", "Midday", "Afternoon", "Evening"]
    elif any(w in text for w in ("three", "3 times", "tid", "every 8",
                                 "ثلاث", "3 مرات")):
        names = ["Morning", "Afternoon", "Evening"]
    elif any(w in text for w in ("twice", "2 times", "bid", "every 12",
                                 "مرتين", "2 مرات")):
        names = ["Morning", "Evening"]
    elif any(w in text for w in ("night", "bedtime", "evening", "ليل",
                                 "قبل النوم", "مساء")):
        names = ["Night"]
    else:  # once daily / weekly / unknown: one morning dose
        names = ["Morning"]
    return [(name, DOSE_SLOTS[name]) for name in names]


def patient_prescriptions(pid):
    """All prescriptions of a patient with visit + doctor context."""
    return query(
        "SELECT p.*, v.VisitDate, v.Diagnosis, d.FullName AS DoctorName"
        " FROM PRESCRIPTION p JOIN VISIT v ON v.VisitID = p.VisitID"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " WHERE a.PatientID = ? ORDER BY v.VisitDate DESC,"
        " p.PrescriptionID DESC", (pid,))


def prescription_window(prescription):
    """(start_date, end_date) of a prescription course (inclusive)."""
    start = date.fromisoformat(str(prescription["VisitDate"]))
    try:
        duration = int(prescription["DurationDays"] or 30)
    except (ValueError, TypeError):
        duration = 30
    return start, start + timedelta(days=max(duration, 1) - 1)


def doses_for_day(pid, day):
    """Every dose scheduled for a patient on one day, with taken state."""
    taken = {(r["PrescriptionID"], r["DoseSlot"]) for r in query(
        "SELECT PrescriptionID, DoseSlot FROM MEDICATION_LOG"
        " WHERE PatientID = ? AND DoseDate = ?", (pid, day.isoformat()))}
    doses = []
    for rx in patient_prescriptions(pid):
        start, end = prescription_window(rx)
        if not (start <= day <= end):
            continue
        # Weekly medicines are only due on the visit weekday.
        if "week" in (rx["Frequency"] or "").lower() \
                and day.weekday() != start.weekday():
            continue
        for slot, clock in dose_slots_for_frequency(rx["Frequency"]):
            doses.append({
                "prescription_id": rx["PrescriptionID"],
                "medication": rx["Medication"], "dosage": rx["Dosage"],
                "frequency": rx["Frequency"], "slot": slot, "time": clock,
                "date": day.isoformat(), "doctor": rx["DoctorName"],
                "taken": (rx["PrescriptionID"], slot) in taken,
            })
    return sorted(doses, key=lambda d: (d["time"], d["medication"]))


def active_prescriptions(pid, day=None):
    """Prescriptions whose course includes today (or the given day)."""
    day = day or date.today()
    active = []
    for rx in patient_prescriptions(pid):
        start, end = prescription_window(rx)
        if start <= day <= end:
            item = dict(rx)
            item["start"] = start.isoformat()
            item["end"] = end.isoformat()
            item["days_left"] = (end - day).days + 1
            item["slots"] = dose_slots_for_frequency(rx["Frequency"])
            active.append(item)
    return active


def generate_patient_reminders(pid, now=None):
    """Create due-dose + tomorrow-appointment reminders (deduped).

    Runs on page loads for a logged-in patient, so no background job
    is needed: opening the site surfaces anything due."""
    now = now or datetime.now()
    today = now.date()
    try:
        for dose in doses_for_day(pid, today):
            due_at = datetime.combine(
                today, time.fromisoformat(dose["time"]))
            if not dose["taken"] and due_at <= now:
                notify(
                    "patient", pid, "Medication reminder",
                    "medication_reminder_body|{med}|{dosage}|{slot}".format(
                        med=dose["medication"],
                        dosage=dose["dosage"] or "", slot=dose["slot"]),
                    "/medications",
                    dedupe_key="med:{}:{}:{}".format(
                        dose["prescription_id"], dose["date"], dose["slot"]))
        tomorrow = today + timedelta(days=1)
        for appt in query(
                "SELECT a.*, d.FullName AS DoctorName FROM APPOINTMENT a"
                " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
                " WHERE a.PatientID = ? AND a.Status = 'Booked'"
                " AND a.ApptDate = ?", (pid, tomorrow.isoformat())):
            notify(
                "patient", pid, "Appointment tomorrow",
                "appointment_reminder_body|{doctor}|{date}|{time}".format(
                    doctor=appt["DoctorName"], date=appt["ApptDate"],
                    time=appt["ApptTime"]),
                "/my-appointments",
                dedupe_key="appt-reminder:{}:{}".format(
                    appt["AppointmentID"], appt["ApptDate"]))
    except DB_ERRORS:
        pass  # reminders must never break the page being loaded


@app.before_request
def _patient_reminders_hook():
    user = current_user()
    if user and user["role"] == "patient" \
            and request.endpoint not in (None, "static", "set_language"):
        generate_patient_reminders(user["id"])


def clean_doctor_name(name):
    """Strip a leading Dr./د. title so 'Dr. ' + name never doubles.

    Seeded doctor names already carry the title ("Dr. Sara Adel")
    while templates add tr('Dr.') in front — that produced
    "Dr. Dr. Sara Adel" / "د. Dr. Sara Adel".
    """
    text = str(name or "").strip()
    for prefix in ("Dr.", "Dr ", "د.", "د "):
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return text


@app.template_filter("clean_dr")
def _clean_dr_filter(name):
    return clean_doctor_name(name)


@app.template_filter("pretty_datetime")
def _pretty_datetime(value):
    """'2026-12-25 11:00' -> 'Fri 25 Dec 2026 · 11:00 AM'."""
    try:
        day = date.fromisoformat(str(value)[:10])
        clock = datetime.strptime(str(value)[11:16], "%H:%M")
    except (ValueError, TypeError):
        return str(value or "")
    return "{} {} {} {} · {}".format(
        tr(day.strftime("%a")), day.day, tr(day.strftime("%b")),
        day.year, clock.strftime("%I:%M %p").lstrip("0"))


@app.context_processor
def inject_user():
    lang = current_language()
    user = current_user()
    unread = 0
    if user:
        user["is_emergency_doctor"] = False
        try:
            unread = query_one(
                "SELECT COUNT(*) n FROM NOTIFICATION WHERE Role = ?"
                " AND UserID = ? AND IsRead = 0",
                (user["role"], user["id"]))["n"]
            if user["role"] == "doctor":
                row = query_one(
                    "SELECT COALESCE(IsOnlineOnly, 0) AS IsOnlineOnly"
                    " FROM DOCTOR WHERE DoctorID = ?", (user["id"],))
                user["is_emergency_doctor"] = bool(
                    row and row["IsOnlineOnly"])
        except DB_ERRORS:
            unread = 0
    return {"user": user, "lang": lang, "unread_notifications": unread,
            "dir": "rtl" if lang == "ar" else "ltr", "tr": tr}


@app.route("/language/<lang>")
def set_language(lang):
    """Navbar EN | عربي switch: remember choice, return to same page."""
    if lang in ("en", "ar"):
        session["lang"] = lang
    response = redirect(request.referrer or url_for("home"))
    response.set_cookie("lang", session.get("lang", "en"),
                        max_age=60 * 60 * 24 * 365)
    return response


def login_required(role=None):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                flash("Please log in first.", "warning")
                return redirect(url_for("login"))
            if role is not None and user["role"] != role:
                flash("You do not have access to this page.", "danger")
                return redirect(url_for("home"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


def email_already_used(email):
    for table in ("ADMIN", "DOCTOR", "PATIENT"):
        if query_one(f"SELECT 1 FROM {table} WHERE Email = ?", (email,)):
            return True
    return False


def calculate_age(date_of_birth):
    """Age is a derived attribute: computed, never stored."""
    try:
        dob = date.fromisoformat(str(date_of_birth))
    except (ValueError, TypeError):
        return 0
    today = date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def doctors_with_workdays(clinic_only=False):
    where = " WHERE COALESCE(d.IsOnlineOnly, 0) = 0" if clinic_only else ""
    return query(
        "SELECT d.*, GROUP_CONCAT(w.WorkDay, ', ') AS WorkDays,"
        " (SELECT ROUND(AVG(Rating), 1) FROM DOCTOR_REVIEW r"
        "  WHERE r.DoctorID = d.DoctorID) AS AvgRating,"
        " (SELECT COUNT(*) FROM DOCTOR_REVIEW r"
        "  WHERE r.DoctorID = d.DoctorID) AS ReviewCount"
        " FROM DOCTOR d LEFT JOIN DOCTOR_WORKDAY w ON w.DoctorID = d.DoctorID"
        + where +
        " GROUP BY d.DoctorID ORDER BY d.FullName")


# Bilingual heart-health tips; one rotates in by day of year.
HEALTH_TIPS = [
    ("Walk 30 minutes a day",
     "A brisk daily walk lowers blood pressure and strengthens the heart."),
    ("Cut the salt",
     "Aim for less than 5 g of salt a day to protect your blood pressure."),
    ("Know your numbers",
     "Check blood pressure, cholesterol and blood sugar at least once a year."),
    ("Sleep well",
     "7-8 hours of sleep helps control blood pressure and appetite hormones."),
    ("Quit smoking",
     "Within a year of quitting, heart-disease risk drops by about half."),
    ("Eat more vegetables",
     "Fill half your plate with vegetables and choose whole grains."),
    ("Take medicines on time",
     "Use your medication schedule and tick each dose as you take it."),
]


def daily_health_tip(day=None):
    day = day or date.today()
    title, body = HEALTH_TIPS[day.timetuple().tm_yday % len(HEALTH_TIPS)]
    return {"title": title, "body": body}


# ----------------------------------------------------------------------
# 4. Public pages: home, services, doctors, contact
# ----------------------------------------------------------------------
def staff_home_redirect():
    """Doctor/admin accounts get their work area, not public marketing."""
    user = current_user()
    if user and user["role"] == "doctor":
        return redirect(url_for("doctor_dashboard"))
    if user and user["role"] == "admin":
        return redirect(url_for("admin_dashboard"))
    return None


@app.route("/")
@app.route("/home")
def home():
    staff = staff_home_redirect()
    if staff:
        return staff
    stats = {
        "doctors": query_one("SELECT COUNT(*) n FROM DOCTOR")["n"],
        "patients": query_one("SELECT COUNT(*) n FROM PATIENT")["n"],
        "appointments": query_one("SELECT COUNT(*) n FROM APPOINTMENT")["n"],
        "services": query_one(
            "SELECT COUNT(*) n FROM SERVICE WHERE IsActive = 1")["n"],
        "visits": query_one("SELECT COUNT(*) n FROM VISIT")["n"],
    }
    services = query(
        "SELECT * FROM SERVICE WHERE IsActive = 1 ORDER BY Price LIMIT 6")
    categories = query(
        "SELECT Category, COUNT(*) AS Total FROM SERVICE WHERE IsActive = 1"
        " GROUP BY Category ORDER BY Category")
    return render_template("home.html", stats=stats, services=services,
                           doctors=doctors_with_workdays(clinic_only=True)[:4],
                           categories=categories,
                           health_tip=daily_health_tip(),
                           health_tips=HEALTH_TIPS,
                           online_service=online_service(),
                           next_friday=next_friday().isoformat())


@app.route("/services")
def services():
    staff = staff_home_redirect()
    if staff:
        return staff
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "All")
    sort = request.args.get("sort", "name")
    order = {"name": "Name", "price_low": "Price ASC",
             "price_high": "Price DESC",
             "duration": "DurationMinutes ASC"}.get(sort, "Name")
    user = current_user()
    patient_id = user["id"] if user and user["role"] == "patient" else -1
    sql = ("SELECT s.*, EXISTS(SELECT 1 FROM FAVOURITE f"
           " WHERE f.ServiceID = s.ServiceID AND f.PatientID = ?)"
           " AS IsFavourite FROM SERVICE s WHERE s.IsActive = 1")
    params = [patient_id]
    if q:
        sql += " AND (s.Name LIKE ? OR s.Description LIKE ? OR s.Category LIKE ?)"
        params += [f"%{q}%"] * 3
    if category != "All":
        sql += " AND s.Category = ?"
        params.append(category)
    sql += f" ORDER BY {order}"
    categories = [r["Category"] for r in query(
        "SELECT DISTINCT Category FROM SERVICE WHERE IsActive = 1"
        " ORDER BY Category")]
    return render_template("services.html", services=query(sql, params),
                           categories=categories, q=q, category=category,
                           sort=sort, online_service=online_service(),
                           next_friday=next_friday().isoformat())


@app.route("/services/<int:service_id>/favourite", methods=["POST"])
@login_required("patient")
def toggle_favourite(service_id):
    if not query_one("SELECT 1 FROM SERVICE WHERE ServiceID = ?",
                     (service_id,)):
        abort(404)
    patient_id = current_user()["id"]
    existing = query_one(
        "SELECT 1 FROM FAVOURITE WHERE PatientID = ? AND ServiceID = ?",
        (patient_id, service_id))
    if existing:
        execute("DELETE FROM FAVOURITE WHERE PatientID = ? AND ServiceID = ?",
                (patient_id, service_id))
        flash("Removed from your favourites.", "success")
    else:
        execute("INSERT OR IGNORE INTO FAVOURITE (PatientID, ServiceID)"
                " VALUES (?, ?)", (patient_id, service_id))
        flash("Saved to your favourites.", "success")
    return redirect(request.referrer or url_for("services"))


@app.route("/doctors")
def doctors():
    staff = staff_home_redirect()
    if staff:
        return staff
    return render_template("doctors.html", doctors=doctors_with_workdays(clinic_only=True))


@app.route("/contact", methods=["GET", "POST"])
def contact():
    staff = staff_home_redirect()
    if staff:
        return staff
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip()
        subject = request.form.get("subject", "").strip()
        body = request.form["message"].strip()
        if not name or not email or not body:
            flash("Please fill in your name, email and message.", "danger")
        else:
            user = current_user()
            patient_id = user["id"] if user and user["role"] == "patient" else None
            execute(
                "INSERT INTO CONTACT_MESSAGE"
                " (SenderName, SenderEmail, Subject, MessageBody, PatientID)"
                " VALUES (?, ?, ?, ?, ?)",
                (name, email, subject, body, patient_id))
            flash("Thank you, your message has been sent.", "success")
            return redirect(url_for("contact"))
    return render_template("contact.html")


# ----------------------------------------------------------------------
# 5. Registration, login, logout, profile
# ----------------------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    """Public registration is for PATIENTS only.

    Doctor accounts are created by the admin only, so nobody can
    register themselves as a doctor (fraud prevention). A forged
    role=doctor/admin submission is rejected here on the server,
    not only hidden in the form.
    """
    if request.method == "POST":
        role = request.form.get("role", "patient")
        if role != "patient":
            flash("Doctor accounts are created by the hospital admin only. "
                  "Patients can register here.", "danger")
            return render_template("register.html", weekdays=WEEKDAYS,
                                   blood_types=BLOOD_TYPES), 403
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form["password"]
        if not name or not email or len(password) < 6:
            flash("Please enter a name, email and a password of 6+ characters.",
                  "danger")
            return render_template("register.html", weekdays=WEEKDAYS,
                                   blood_types=BLOOD_TYPES)
        if email_already_used(email):
            flash("This email is already registered. Please log in.", "danger")
            return redirect(url_for("login"))
        hashed = generate_password_hash(password)
        dob_raw = request.form.get("date_of_birth", "")
        gender = request.form.get("gender", "")
        blood = request.form.get("blood_type", "")
        try:
            dob = date.fromisoformat(dob_raw)
            valid = dob < date.today() and gender in ("Male", "Female") \
                and blood in BLOOD_TYPES
        except ValueError:
            valid = False
        if not valid:
            flash("Please enter a valid date of birth, gender and "
                  "blood type.", "danger")
            return render_template("register.html", weekdays=WEEKDAYS,
                                   blood_types=BLOOD_TYPES)
        execute(
            "INSERT INTO PATIENT (FullName, DateOfBirth, Gender, BloodType,"
            " Phone, Email, Password) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, dob_raw, gender, blood, phone, email, hashed))
        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("register.html", weekdays=WEEKDAYS,
                           blood_types=BLOOD_TYPES)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        tables = [("admin", "ADMIN", "AdminID"),
                  ("doctor", "DOCTOR", "DoctorID"),
                  ("patient", "PATIENT", "PatientID")]
        for role, table, id_column in tables:
            row = query_one(f"SELECT * FROM {table} WHERE Email = ?", (email,))
            if row and check_password_hash(row["Password"], password):
                session.clear()
                session.update(user_id=row[id_column], role=role,
                               name=row["FullName"])
                flash(tr("Welcome, {name}.", name=row["FullName"]), "success")
                target = {"admin": "admin_dashboard",
                          "doctor": "doctor_dashboard",
                          "patient": "patient_dashboard"}[role]
                return redirect(url_for(target))
        flash("Wrong email or password.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("home"))


@app.route("/profile")
@login_required()
def profile():
    user = current_user()
    age, workdays = None, []
    if user["role"] == "patient":
        row = query_one("SELECT * FROM PATIENT WHERE PatientID = ?", (user["id"],))
        age = calculate_age(row["DateOfBirth"])
    elif user["role"] == "doctor":
        row = query_one("SELECT * FROM DOCTOR WHERE DoctorID = ?", (user["id"],))
        workdays = [r["WorkDay"] for r in query(
            "SELECT WorkDay FROM DOCTOR_WORKDAY WHERE DoctorID = ?", (user["id"],))]
    else:
        row = query_one("SELECT * FROM ADMIN WHERE AdminID = ?", (user["id"],))
    return render_template("profile.html", row=row, age=age, workdays=workdays)



ACCOUNT_TABLES = {"admin": ("ADMIN", "AdminID"),
                  "doctor": ("DOCTOR", "DoctorID"),
                  "patient": ("PATIENT", "PatientID")}


def _find_account(identifier):
    """Find an account (any role) by email only.
    Returns (role, row) or (None, None)."""
    ident = (identifier or "").strip().lower()
    if not ident:
        return None, None
    for role, (table, _id) in ACCOUNT_TABLES.items():
        row = query_one(f"SELECT * FROM {table} WHERE Email = ?",
                        (ident,))
        if row:
            return role, row
    return None, None


@app.route("/profile/insurance", methods=["POST"])
@login_required("patient")
def profile_insurance():
    try:
        coverage = float(request.form.get("insurance_coverage") or 0)
    except ValueError:
        coverage = -1
    if not 0 <= coverage <= 100:
        flash("Insurance coverage must be between 0 and 100%.", "danger")
    else:
        execute("UPDATE PATIENT SET InsuranceCompany = ?,"
                " InsuranceMemberNo = ?, InsuranceCoverage = ?"
                " WHERE PatientID = ?",
                (request.form.get("insurance_company", "").strip() or None,
                 request.form.get("insurance_member_no", "").strip() or None,
                 coverage or None, current_user()["id"]))
        flash("Medical insurance information saved.", "success")
    return redirect(url_for("profile"))


@app.route("/profile/change-password", methods=["POST"])
@login_required()
def change_password():
    """Change your own password (all roles): current + new."""
    user = current_user()
    table, id_column = ACCOUNT_TABLES[user["role"]]
    row = query_one(f"SELECT * FROM {table} WHERE {id_column} = ?",
                    (user["id"],))
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    if not row or not check_password_hash(row["Password"], current):
        flash("Current password is wrong.", "danger")
    elif len(new) < 6:
        flash("New password must be 6+ characters.", "danger")
    elif new != confirm:
        flash("New password and confirmation do not match.", "danger")
    elif new == current:
        flash("New password must be different from the current one.",
              "danger")
    else:
        execute(f"UPDATE {table} SET Password = ?"
                f" WHERE {id_column} = ?",
                (generate_password_hash(new), user["id"]))
        notify(user["role"], user["id"], "Password changed",
               "Your password was changed from your profile.", "/profile")
        flash("Password changed successfully.", "success")
    return redirect(url_for("profile"))



def _smtp_env(name, default=""):
    """Read an SMTP env var, trimming stray spaces/quotes pasted
    into Vercel (a common cause of Gmail auth failures)."""
    return (os.environ.get(name) or default).strip().strip('"').strip("'")


def smtp_configured():
    """True when real email sending is set up via environment.

    Set in Vercel (Project -> Settings -> Environment Variables):
      SMTP_USER      the Gmail address that sends the code
      SMTP_PASSWORD  a Gmail App Password (NOT the account password;
                     needs 2-Step Verification on that Google account)
    Optional: SMTP_HOST (default smtp.gmail.com), SMTP_PORT
    (default 587). Without these, no reset email can be sent.
    """
    return bool(_smtp_env("SMTP_USER") and _smtp_env("SMTP_PASSWORD"))


def send_reset_email(to_email, code, name=""):
    """Email the reset code for real via Gmail SMTP. True/False.

    Robust to how the App Password is pasted: Google displays it
    as four groups separated by spaces (xxxx xxxx xxxx xxxx), so
    all whitespace is removed before login. The From address is
    always the authenticated Gmail account (Gmail rejects/rewrites
    mismatched senders). Failures log only the error type/code —
    never credentials or the reset code.
    """
    if not smtp_configured() or not to_email:
        return False
    host = _smtp_env("SMTP_HOST", "smtp.gmail.com") or "smtp.gmail.com"
    try:
        port = int(_smtp_env("SMTP_PORT", "587") or "587")
    except ValueError:
        port = 587
    user = _smtp_env("SMTP_USER")
    password = "".join(_smtp_env("SMTP_PASSWORD").split())
    msg = EmailMessage()
    msg["Subject"] = "Cardiology HIS - your password reset code"
    msg["From"] = user
    msg["To"] = to_email.strip()
    msg.set_content(
        f"Hello {name or 'there'},\n\n"
        f"Your Cardiology HIS password reset code is: {code}\n\n"
        "It expires in 15 minutes. Enter it on the reset-password "
        "page to choose a new password.\n"
        "If you did not request this, ignore this email.\n")
    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(user, password)
            server.send_message(msg)
        return True
    except smtplib.SMTPAuthenticationError as exc:
        app.logger.error(
            "Reset email auth failed (SMTP %s): check SMTP_USER is "
            "the Gmail address and SMTP_PASSWORD is its 16-character "
            "App Password", exc.smtp_code)
        return False
    except Exception as exc:
        app.logger.error("Reset email failed to send: %s",
                         type(exc).__name__)
        return False


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Forgot password (email only): email a 6-digit reset code.

    The code is sent by real email via SMTP (SMTP_USER /
    SMTP_PASSWORD in Vercel env vars) to the account's email
    address and is never shown on screen. Code stored hashed,
    expires in 15 minutes.
    """
    email_sent = False
    identifier = ""
    if request.method == "POST":
        identifier = (request.form.get("email")
                      or request.form.get("identifier", "")).strip()
        role, row = _find_account(identifier)
        if row:
            table, id_column = ACCOUNT_TABLES[role]
            user_id = row[id_column]
            code = f"{secrets.randbelow(1000000):06d}"
            execute("UPDATE PASSWORD_RESET SET Used = 1"
                    " WHERE Role = ? AND UserID = ? AND Used = 0",
                    (role, user_id))
            execute(
                "INSERT INTO PASSWORD_RESET"
                " (Role, UserID, Email, Channel, Destination,"
                "  CodeHash, ExpiresAt) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (role, user_id, row["Email"], "email", row["Email"],
                 generate_password_hash(code),
                 (datetime.now() + timedelta(minutes=15)).isoformat(
                     timespec="seconds")))
            email_sent = send_reset_email(
                row["Email"], code, row["FullName"])
            if email_sent:
                notify(role, user_id, "Password reset code",
                       "A password reset code was emailed to you. "
                       "It expires in 15 minutes.", "/reset-password")
                session["reset_identifier"] = row["Email"]
            else:
                # Never show the code on screen: invalidate it.
                execute("UPDATE PASSWORD_RESET SET Used = 1"
                        " WHERE Role = ? AND UserID = ? AND Used = 0",
                        (role, user_id))
        if email_sent:
            flash("A reset code has been emailed to your email "
                  "address. Check your inbox (and spam folder), "
                  "then enter the code to set a new password.",
                  "success")
        elif row:
            flash("We could not send the reset email right now. "
                  "Please try again in a few minutes.", "warning")
        else:
            flash("If an account matches that email, a reset code "
                  "has been sent to it. Check your inbox (and spam "
                  "folder).", "info")
    return render_template("forgot_password.html",
                           identifier=identifier,
                           email_sent=email_sent)


@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    """Reset password with the 6-digit code (expires, max 5 tries)."""
    identifier = session.get("reset_identifier", "")
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        code = request.form.get("code", "").strip()
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        role, row = _find_account(identifier)
        error = None
        if not row:
            error = "No account matches that email."
        elif len(new) < 6:
            error = "New password must be 6+ characters."
        elif new != confirm:
            error = "New password and confirmation do not match."
        else:
            table, id_column = ACCOUNT_TABLES[role]
            user_id = row[id_column]
            reset = query_one(
                "SELECT * FROM PASSWORD_RESET WHERE Role = ?"
                " AND UserID = ? AND Used = 0"
                " ORDER BY ResetID DESC LIMIT 1", (role, user_id))
            if reset is None:
                error = ("No active reset code. Please request a new "
                         "code first.")
            elif reset["Attempts"] >= 5:
                execute("UPDATE PASSWORD_RESET SET Used = 1"
                        " WHERE ResetID = ?", (reset["ResetID"],))
                error = ("Too many wrong tries. Please request a new "
                         "code.")
            elif datetime.now() > datetime.fromisoformat(
                    reset["ExpiresAt"]):
                execute("UPDATE PASSWORD_RESET SET Used = 1"
                        " WHERE ResetID = ?", (reset["ResetID"],))
                error = ("This code has expired. Please request a new "
                         "code.")
            elif not check_password_hash(reset["CodeHash"], code):
                execute("UPDATE PASSWORD_RESET"
                        " SET Attempts = Attempts + 1"
                        " WHERE ResetID = ?", (reset["ResetID"],))
                error = "Wrong code. Please check and try again."
            else:
                execute(f"UPDATE {table} SET Password = ?"
                        f" WHERE {id_column} = ?",
                        (generate_password_hash(new), user_id))
                execute("UPDATE PASSWORD_RESET SET Used = 1"
                        " WHERE ResetID = ?", (reset["ResetID"],))
                notify(role, user_id, "Password reset",
                       "Your password was reset with a code.",
                       "/profile")
                session.pop("reset_identifier", None)
                flash("Password reset successfully. "
                      "Please log in with your new password.", "success")
                return redirect(url_for("login"))
        flash(error, "danger")
    return render_template("reset_password.html", identifier=identifier)


@app.route("/profile/friday-online", methods=["POST"])
@login_required("doctor")
def toggle_friday_online():
    """Doctor opt-in/out of Friday online consultations.

    Friday is the doctors' day off: nobody is bookable online on
    Friday unless they switch this on themselves. The online-only
    emergency doctor covers all week separately and needs no toggle.
    Existing Friday bookings are never cancelled by switching off —
    they stay valid; only new Friday bookings stop.
    """
    doctor = query_one("SELECT IsOnlineOnly FROM DOCTOR"
                       " WHERE DoctorID = ?", (current_user()["id"],))
    if doctor and doctor["IsOnlineOnly"]:
        flash("Emergency doctors work through the emergency chat only.",
              "info")
        return redirect(url_for("profile"))
    opted = 1 if request.form.get("friday_online") else 0
    execute("UPDATE DOCTOR SET FridayOnline = ? WHERE DoctorID = ?",
            (opted, current_user()["id"]))
    flash("Friday online consultations are now ON for you. Patients "
          "can book you online on Fridays." if opted else
          "Friday online consultations are now OFF. Friday stays "
          "your day off; existing Friday bookings are unchanged.",
          "success")
    return redirect(url_for("profile"))


# ----------------------------------------------------------------------
# 6. Patient area
# ----------------------------------------------------------------------
@app.route("/dashboard")
@login_required("patient")
def patient_dashboard():
    pid = current_user()["id"]
    patient = query_one("SELECT * FROM PATIENT WHERE PatientID = ?", (pid,))
    upcoming = query(
        "SELECT a.*, d.FullName AS DoctorName, s.Name AS ServiceName"
        " FROM APPOINTMENT a JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
        " WHERE a.PatientID = ? AND a.Status = 'Booked'"
        " AND a.ApptDate >= date('now') ORDER BY a.ApptDate, a.ApptTime",
        (pid,))
    counts = {
        "upcoming": len(upcoming),
        "visits": query_one(
            "SELECT COUNT(*) n FROM VISIT v JOIN APPOINTMENT a"
            " ON a.AppointmentID = v.AppointmentID WHERE a.PatientID = ?",
            (pid,))["n"],
        "tests": query_one(
            "SELECT COUNT(*) n FROM TEST t JOIN VISIT v ON v.VisitID = t.VisitID"
            " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
            " WHERE a.PatientID = ?", (pid,))["n"],
        "prescriptions": query_one(
            "SELECT COUNT(*) n FROM PRESCRIPTION p JOIN VISIT v"
            " ON v.VisitID = p.VisitID JOIN APPOINTMENT a"
            " ON a.AppointmentID = v.AppointmentID WHERE a.PatientID = ?",
            (pid,))["n"],
        "unpaid": query_one(
            "SELECT COUNT(*) n FROM PAYMENT WHERE PatientID = ?"
            " AND Status = 'Pending'", (pid,))["n"],
    }
    recent_visits = query(
        "SELECT v.*, d.FullName AS DoctorName FROM VISIT v"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " WHERE a.PatientID = ? ORDER BY v.VisitDate DESC LIMIT 3", (pid,))
    favourites = query(
        "SELECT s.* FROM SERVICE s JOIN FAVOURITE f"
        " ON f.ServiceID = s.ServiceID WHERE f.PatientID = ? ORDER BY s.Name",
        (pid,))
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    tomorrow_appts = [a for a in upcoming if a["ApptDate"] == tomorrow]
    today_doses = doses_for_day(pid, date.today())
    med_progress = {"taken": sum(1 for d in today_doses if d["taken"]),
                    "total": len(today_doses)}
    due_doses = [d for d in today_doses if not d["taken"]
                 and d["time"] <= datetime.now().strftime("%H:%M")]
    # Waiting-time estimate for today's appointment: patients booked
    # earlier with the same doctor today and not yet done x ~15 min.
    waiting = None
    today_iso = date.today().isoformat()
    for appt in upcoming:
        if appt["ApptDate"] == today_iso:
            ahead = query_one(
                "SELECT COUNT(*) n FROM APPOINTMENT WHERE DoctorID = ?"
                " AND ApptDate = ? AND ApptTime < ?"
                " AND Status = 'Booked'"
                " AND COALESCE(QueueStatus, 'Waiting') != 'Done'",
                (appt["DoctorID"], today_iso, appt["ApptTime"]))["n"]
            waiting = {"appointment": appt, "ahead": ahead,
                       "minutes": ahead * 15}
            break
    return render_template("patient_dashboard.html", patient=patient,
                           age=calculate_age(patient["DateOfBirth"]),
                           upcoming=upcoming, counts=counts,
                           recent_visits=recent_visits, favourites=favourites,
                           tomorrow_appts=tomorrow_appts,
                           med_progress=med_progress, due_doses=due_doses,
                           waiting=waiting, health_tip=daily_health_tip())


def _booking_error(doctor_id, appt_date, appt_time=None,
                   mode="In-person"):
    """Return an error message if the slot breaks a booking rule.

    Regular clinic doctors: in-person only on their working days
    (never Friday — clinics closed), and online (video) ONLY on
    Friday and only if they opted in to Friday online clinics
    (Friday is their day off — never automatic). No online option
    with a regular doctor on any other day. Emergency doctors are
    never bookable here — emergency chat only, for urgent cases.
    Either way a doctor cannot have two appointments at one time
    (the UNIQUE rule on APPOINTMENT enforces that).
    """
    if mode not in APPOINTMENT_MODES:
        return "Please choose in-person or online."
    doctor = query_one("SELECT IsOnlineOnly, FridayOnline,"
                       " ShiftStart, ShiftEnd FROM DOCTOR"
                       " WHERE DoctorID = ?",
                       (doctor_id,))
    if not doctor:
        return "Please choose a valid doctor."
    if doctor["IsOnlineOnly"]:
        # Emergency doctors are never bookable in normal booking;
        # they appear only in the emergency chat for urgent cases.
        return ("Emergency doctors are not bookable here. Please use "
                "the emergency chat if it is urgent, or choose a "
                "clinic doctor.")
    try:
        chosen = date.fromisoformat(appt_date)
    except (ValueError, TypeError):
        return "Please choose a valid date."
    if appt_time is not None and appt_time not in TIME_SLOTS:
        return "Please choose a valid appointment time."
    now = cairo_now()
    if chosen < now.date():
        return "Please choose a date in the future."
    if appt_time is not None and slot_has_passed(chosen, appt_time, now):
        return PAST_SLOT_MESSAGE
    weekday = chosen.strftime("%A")
    if weekday == "Friday":
        if mode == "Online" and doctor["FridayOnline"]:
            return None  # this doctor opted in to Friday online
        if mode == "Online":
            return ("Friday is this doctor's day off, and they have "
                    "not opted in to Friday online consultations. "
                    "Please pick a doctor who offers Friday online.")
        return ("The clinics are closed on Friday. Friday online "
                "is only with doctors who opted in.")
    if mode == "Online":
        return ("Online consultations with clinic doctors are only "
                "on Friday, and only with doctors who opted in to "
                "Friday online. On other days please book an "
                "in-person clinic appointment.")
    if not query_one("SELECT 1 FROM DOCTOR_WORKDAY"
                     " WHERE DoctorID = ? AND WorkDay = ?",
                     (doctor_id, weekday)):
        return (f"This doctor does not work on {weekday}. "
                "Please pick one of their working days.")
    return None


@app.route("/book", methods=["GET", "POST"])
@login_required("patient")
def book_appointment():
    doctors = doctors_with_workdays(clinic_only=True)
    service_list = query(
        "SELECT * FROM SERVICE WHERE IsActive = 1 ORDER BY Category, Name")
    if request.method == "POST":
        doctor_id = request.form["doctor_id"]
        service_id = request.form.get("service_id") or None
        appt_date = request.form["appt_date"]
        appt_time = request.form["appt_time"]
        reason = request.form.get("reason", "").strip()
        mode = request.form.get("mode", "In-person")
        if mode not in APPOINTMENT_MODES:
            mode = "In-person"
        service = query_one(
            "SELECT * FROM SERVICE WHERE ServiceID = ? AND IsActive = 1",
            (service_id,)) if service_id else None
        if service_id and service is None:
            service_id = None
        # Mode and service must agree: the Online Consultation
        # service is always a video appointment (so its fee is the
        # amount payable), and an online booking always carries
        # that service.
        online = online_service()
        if service is not None and service["Name"] == ONLINE_SERVICE_NAME:
            mode = "Online"
        elif mode == "Online" and online is not None:
            service_id = online["ServiceID"]
        error = _booking_error(doctor_id, appt_date, appt_time, mode)
        doc_files = []
        if not error and mode == "Online":
            error, doc_files = _consultation_documents_error()
        if error:
            flash(error, "danger")
        else:
            try:
                cursor = execute(
                    "INSERT INTO APPOINTMENT (ApptDate, ApptTime, Reason,"
                    " Mode, PatientID, DoctorID, ServiceID)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (appt_date, appt_time, reason, mode,
                     current_user()["id"], doctor_id, service_id))
                if mode == "Online":
                    _save_consultation_documents(
                        current_user()["id"], cursor.lastrowid, doc_files)
                    doctor = query_one(
                        "SELECT FullName FROM DOCTOR WHERE DoctorID = ?",
                        (doctor_id,))
                    notify("patient", current_user()["id"],
                           "Online consultation confirmed",
                           "online_consult_body|{}|{}|{}".format(
                               doctor["FullName"] if doctor else "",
                               appt_date, appt_time),
                           "/my-appointments")
                    notify("doctor", doctor_id,
                           "New online consultation booked",
                           f"{appt_date} {appt_time}",
                           "/doctor/appointments")
                    notify_admins("New online consultation booked",
                                  f"{appt_date} {appt_time}", "/admin")
                    flash("Online consultation booked successfully.",
                          "success")
                    return redirect(url_for(
                        "online_confirmation",
                        appointment_id=cursor.lastrowid))
                notify("patient", current_user()["id"],
                       "Appointment confirmed",
                       f"{appt_date} {appt_time}", "/my-appointments")
                notify("doctor", doctor_id, "New appointment booked",
                       f"{appt_date} {appt_time}", "/doctor/appointments")
                notify_admins("New appointment booked",
                              f"{appt_date} {appt_time}", "/admin")
                flash("Appointment booked successfully.", "success")
                return redirect(url_for("my_appointments"))
            except DB_INTEGRITY_ERRORS:
                flash("That time slot is already booked for this doctor. "
                      "Please choose another time.", "danger")
    # Smart suggestions: next free slots for every doctor (14 days ahead)
    suggestions = []
    for doc in doctors:
        workdays = {r["WorkDay"] for r in query(
            "SELECT WorkDay FROM DOCTOR_WORKDAY WHERE DoctorID = ?",
            (doc["DoctorID"],))}
        taken = {(r["ApptDate"], r["ApptTime"]) for r in query(
            "SELECT ApptDate, ApptTime FROM APPOINTMENT"
            " WHERE DoctorID = ? AND Status = 'Booked'", (doc["DoctorID"],))}
        slots = []
        for offset in range(14):
            day = cairo_now().date() + timedelta(days=offset)
            # In-person suggestions only: never Friday (clinics closed).
            if day.strftime("%A") == "Friday" \
                    or day.strftime("%A") not in workdays:
                continue
            for slot in future_time_slots(day):
                if (day.isoformat(), slot) not in taken:
                    slots.append({"date": day.isoformat(),
                                  "weekday": day.strftime("%A"),
                                  "time": slot})
                    break
            if len(slots) >= 3:
                break
        if slots:
            suggestions.append({"doctor": doc, "slots": slots})
    return render_template(
        "book.html", doctors=doctors, services=service_list,
        today=cairo_now().date().isoformat(), time_slots=TIME_SLOTS,
        cairo_now_time=cairo_now().strftime("%H:%M"),
        suggestions=suggestions,
        selected_date=request.args.get("date") or cairo_now().date().isoformat(),
        selected_time=request.args.get("time", ""),
        selected_doctor=request.args.get("doctor_id", type=int),
        selected_service=request.args.get("service_id", type=int),
        selected_mode=("Online" if request.args.get("mode") == "online"
                       else "In-person"),
        online_service=online_service(),
        next_friday=next_friday().isoformat())


@app.route("/my-appointments")
@login_required("patient")
def my_appointments():
    appointments = query(
        "SELECT a.*, d.FullName AS DoctorName, s.Name AS ServiceName,"
        " v.VisitID, (SELECT p.Status FROM PAYMENT p"
        "  WHERE p.AppointmentID = a.AppointmentID"
        "  ORDER BY p.PaymentID DESC LIMIT 1) AS PaymentStatus"
        " FROM APPOINTMENT a JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
        " LEFT JOIN VISIT v ON v.AppointmentID = a.AppointmentID"
        " WHERE a.PatientID = ? ORDER BY a.ApptDate DESC, a.ApptTime",
        (current_user()["id"],))
    return render_template("my_appointments.html", appointments=appointments)


@app.route("/appointments/<int:appointment_id>/cancel", methods=["POST"])
@login_required("patient")
def cancel_appointment(appointment_id):
    execute(
        "UPDATE APPOINTMENT SET Status = 'Cancelled'"
        " WHERE AppointmentID = ? AND PatientID = ? AND Status = 'Booked'",
        (appointment_id, current_user()["id"]))
    flash("Appointment cancelled.", "success")
    return redirect(url_for("my_appointments"))


@app.route("/appointments/<int:appointment_id>/reschedule",
           methods=["GET", "POST"])
@login_required("patient")
def reschedule_appointment(appointment_id):
    appointment = query_one(
        "SELECT a.*, d.FullName AS DoctorName,"
        " GROUP_CONCAT(w.WorkDay, ', ') AS WorkDays"
        " FROM APPOINTMENT a JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " LEFT JOIN DOCTOR_WORKDAY w ON w.DoctorID = d.DoctorID"
        " WHERE a.AppointmentID = ? AND a.PatientID = ?"
        " AND a.Status = 'Booked' GROUP BY a.AppointmentID, d.FullName",
        (appointment_id, current_user()["id"]))
    if appointment is None:
        abort(404)
    if request.method == "POST":
        new_date = request.form["appt_date"]
        new_time = request.form["appt_time"]
        error = _booking_error(appointment["DoctorID"], new_date, new_time,
                               appointment["Mode"] or "In-person")
        if error:
            flash(error, "danger")
        else:
            try:
                execute(
                    "UPDATE APPOINTMENT SET ApptDate = ?, ApptTime = ?"
                    " WHERE AppointmentID = ?",
                    (new_date, new_time, appointment_id))
                flash("Appointment rescheduled.", "success")
                return redirect(url_for("my_appointments"))
            except DB_INTEGRITY_ERRORS:
                flash("That time slot is already booked for this doctor.",
                      "danger")
    return render_template("reschedule.html", appointment=appointment,
                           today=cairo_now().date().isoformat(),
                           cairo_now_time=cairo_now().strftime("%H:%M"),
                           time_slots=TIME_SLOTS)


@app.route("/my-records")
@login_required("patient")
def my_records():
    pid = current_user()["id"]
    visits = query(
        "SELECT v.*, d.FullName AS DoctorName FROM VISIT v"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " WHERE a.PatientID = ? ORDER BY v.VisitDate DESC", (pid,))
    tests = query(
        "SELECT t.* FROM TEST t JOIN VISIT v ON v.VisitID = t.VisitID"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " WHERE a.PatientID = ? ORDER BY t.OrderDate DESC", (pid,))
    prescriptions = query(
        "SELECT p.* FROM PRESCRIPTION p JOIN VISIT v ON v.VisitID = p.VisitID"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " WHERE a.PatientID = ? ORDER BY p.PrescriptionID DESC", (pid,))
    payments = query(
        "SELECT * FROM PAYMENT WHERE PatientID = ? ORDER BY PaymentDate DESC",
        (pid,))
    return render_template("my_records.html", visits=visits, tests=tests,
                           prescriptions=prescriptions, payments=payments)


@app.route("/medications")
@login_required("patient")
def medications():
    """Daily medication checklist generated from prescriptions."""
    pid = current_user()["id"]
    try:
        day = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        day = date.today()
    doses = doses_for_day(pid, day)
    now_clock = datetime.now().strftime("%H:%M")
    for dose in doses:
        if dose["taken"]:
            dose["state"] = "Taken"
        elif day < date.today() or (day == date.today()
                                    and dose["time"] < now_clock):
            dose["state"] = "Overdue"
        elif day == date.today() and dose["time"] == now_clock:
            dose["state"] = "Due now"
        else:
            dose["state"] = "Upcoming"
    today_doses = doses_for_day(pid, date.today())
    # Last 7 days adherence history (taken / scheduled per day).
    history = []
    for offset in range(6, -1, -1):
        past = date.today() - timedelta(days=offset)
        past_doses = doses_for_day(pid, past)
        taken = sum(1 for d in past_doses if d["taken"])
        history.append({"date": past.isoformat(), "taken": taken,
                        "total": len(past_doses),
                        "pct": round(100 * taken / len(past_doses))
                        if past_doses else 0})
    return render_template(
        "medications.html", doses=doses, day=day.isoformat(),
        today=date.today().isoformat(),
        prev_day=(day - timedelta(days=1)).isoformat(),
        next_day=(day + timedelta(days=1)).isoformat(),
        taken_count=sum(1 for d in doses if d["taken"]),
        today_taken=sum(1 for d in today_doses if d["taken"]),
        today_total=len(today_doses),
        active=active_prescriptions(pid), history=history,
        due_doses=[d for d in today_doses if not d["taken"]
                   and d["time"] <= now_clock])


@app.route("/medications/toggle", methods=["POST"])
@login_required("patient")
def toggle_dose():
    """Mark one dose as taken / not taken (checkbox on the schedule)."""
    pid = current_user()["id"]
    prescription_id = request.form.get("prescription_id", type=int)
    slot = request.form.get("dose_slot", "")
    try:
        day = date.fromisoformat(request.form.get("dose_date", ""))
    except ValueError:
        abort(400)
    if day > date.today():
        flash("You cannot mark a future dose as taken.", "warning")
        return redirect(url_for("medications", date=day.isoformat()))
    # Only a real scheduled dose of this patient may be toggled.
    valid = [d for d in doses_for_day(pid, day)
             if d["prescription_id"] == prescription_id
             and d["slot"] == slot]
    if not valid:
        abort(404)
    existing = query_one(
        "SELECT LogID FROM MEDICATION_LOG WHERE PrescriptionID = ?"
        " AND DoseDate = ? AND DoseSlot = ?",
        (prescription_id, day.isoformat(), slot))
    if existing:
        execute("DELETE FROM MEDICATION_LOG WHERE LogID = ?",
                (existing["LogID"],))
        flash("Dose marked as not taken.", "info")
    else:
        execute(
            "INSERT OR IGNORE INTO MEDICATION_LOG"
            " (PatientID, PrescriptionID, DoseDate, DoseSlot)"
            " VALUES (?, ?, ?, ?)",
            (pid, prescription_id, day.isoformat(), slot))
        flash("Well done, dose marked as taken.", "success")
    return redirect(url_for("medications", date=day.isoformat()))


@app.route("/my-treatment")
@login_required("patient")
def my_treatment():
    """Unified treatment file: visits, results, prescriptions, doses."""
    pid = current_user()["id"]
    visits = query(
        "SELECT v.*, d.FullName AS DoctorName, a.DoctorID,"
        " r.Rating AS MyRating, r.Comment AS MyComment FROM VISIT v"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " LEFT JOIN DOCTOR_REVIEW r ON r.VisitID = v.VisitID"
        " WHERE a.PatientID = ? ORDER BY v.VisitDate DESC", (pid,))
    tests = query(
        "SELECT t.* FROM TEST t JOIN VISIT v ON v.VisitID = t.VisitID"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " WHERE a.PatientID = ? ORDER BY t.OrderDate DESC", (pid,))
    today_doses = doses_for_day(pid, date.today())
    next_dose = next((d for d in today_doses if not d["taken"]), None)
    return render_template(
        "my_treatment.html", visits=visits, tests=tests,
        prescriptions=patient_prescriptions(pid),
        active=active_prescriptions(pid), today_doses=today_doses,
        next_dose=next_dose,
        today_taken=sum(1 for d in today_doses if d["taken"]),
        health_tip=daily_health_tip(),
        referrals=referrals_query("WHERE r.PatientID = ?", (pid,)))


@app.route("/emergency-card", methods=["GET", "POST"])
@login_required("patient")
def emergency_card():
    """Printable wallet card: blood type, allergies, conditions, contact."""
    pid = current_user()["id"]
    if request.method == "POST":
        execute(
            "UPDATE PATIENT SET Allergies = ?, Conditions = ?,"
            " EmergencyContactName = ?, EmergencyContactPhone = ?"
            " WHERE PatientID = ?",
            (request.form.get("allergies", "").strip() or None,
             request.form.get("conditions", "").strip() or None,
             request.form.get("emergency_name", "").strip() or None,
             request.form.get("emergency_phone", "").strip() or None, pid))
        flash("Emergency card updated.", "success")
        return redirect(url_for("emergency_card"))
    patient = query_one("SELECT * FROM PATIENT WHERE PatientID = ?", (pid,))
    code = f"EMERGENCY-{pid:05d}-{patient['BloodType']}"
    meds = ", ".join(p["Medication"] for p in active_prescriptions(pid))
    payload = (
        "CardioCare HIS - Emergency Card\n"
        f"Name: {patient['FullName']}\n"
        f"Blood type: {patient['BloodType'] or '-'}\n"
        f"Allergies: {patient['Allergies'] or 'None recorded'}\n"
        f"Conditions: {patient['Conditions'] or 'None recorded'}\n"
        f"Medicines: {meds or 'None'}\n"
        f"Emergency contact: {patient['EmergencyContactName'] or '-'} "
        f"{patient['EmergencyContactPhone'] or ''}\n"
        f"Code: {code}")
    return render_template(
        "emergency_card.html", patient=patient,
        age=calculate_age(patient["DateOfBirth"]), code=code,
        qr_svg=_qr_svg(payload),
        active=active_prescriptions(pid))


@app.route("/visits/<int:visit_id>/review", methods=["POST"])
@login_required("patient")
def review_visit(visit_id):
    """Patient rates the doctor of a completed visit (1-5 stars)."""
    pid = current_user()["id"]
    visit = query_one(
        "SELECT v.VisitID, a.DoctorID FROM VISIT v"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " WHERE v.VisitID = ? AND a.PatientID = ?", (visit_id, pid))
    if visit is None:
        abort(404)
    try:
        rating = int(request.form.get("rating", ""))
    except ValueError:
        rating = 0
    if rating not in (1, 2, 3, 4, 5):
        flash("Please choose a rating from 1 to 5 stars.", "warning")
        return redirect(url_for("my_treatment"))
    execute(
        "INSERT INTO DOCTOR_REVIEW (PatientID, DoctorID, VisitID, Rating,"
        " Comment) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(VisitID) DO UPDATE SET Rating = excluded.Rating,"
        " Comment = excluded.Comment",
        (pid, visit["DoctorID"], visit_id, rating,
         request.form.get("comment", "").strip() or None))
    notify("doctor", visit["DoctorID"], "New patient review",
           f"{rating} / 5", "/doctor")
    flash("Thank you, your review was saved.", "success")
    return redirect(url_for("my_treatment"))


@app.route("/payments", methods=["GET", "POST"])
@login_required("patient")
def payments():
    pid = current_user()["id"]
    if request.method == "POST":
        appointment_id = request.form.get("appointment_id", type=int)
        # A patient may only pay for their own appointment, once.
        appointment = query_one(
            "SELECT a.*, s.Price FROM APPOINTMENT a"
            " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
            " WHERE a.AppointmentID = ? AND a.PatientID = ?",
            (appointment_id, pid))
        if appointment is None:
            flash("Appointment not found.", "danger")
        elif appointment["Mode"] == "Online" and not _online_documents_uploaded(appointment_id):
            flash("Before paying for an online consultation, please upload "
                  "the essential tests / X-rays / reports first from the "
                  "online consultation page.", "danger")
        elif query_one("SELECT 1 FROM PAYMENT WHERE AppointmentID = ?"
                       " AND Status = 'Paid'", (appointment_id,)):
            flash("This appointment is already paid.", "warning")
        else:
            try:
                amount = float(request.form.get("amount") or
                               appointment["Price"] or 600)
            except ValueError:
                amount = 0
            method = request.form.get("method", "Cash")
            if method not in ("Cash", "Card", "Insurance"):
                method = "Cash"
            company = member_no = None
            coverage = covered = None
            patient_share = amount
            if method == "Insurance":
                patient = query_one(
                    "SELECT InsuranceCompany, InsuranceMemberNo,"
                    " InsuranceCoverage FROM PATIENT WHERE PatientID = ?",
                    (pid,))
                company = (request.form.get("insurance_company", "").strip()
                           or (patient["InsuranceCompany"] if patient else None))
                member_no = (request.form.get("insurance_member_no", "").strip()
                             or (patient["InsuranceMemberNo"] if patient else None))
                try:
                    coverage = float(request.form.get("insurance_coverage")
                                     or (patient["InsuranceCoverage"]
                                         if patient else 0) or 0)
                except ValueError:
                    coverage = -1
                if not company or not member_no or not 0 < coverage <= 100:
                    flash("For insurance payment, please enter the insurance "
                          "company, member number and coverage percentage.",
                          "danger")
                    return redirect(url_for("payments"))
                covered = round(amount * coverage / 100, 2)
                patient_share = round(amount - covered, 2)
                execute("UPDATE PATIENT SET InsuranceCompany = ?,"
                        " InsuranceMemberNo = ?, InsuranceCoverage = ?"
                        " WHERE PatientID = ?",
                        (company, member_no, coverage, pid))
            if amount <= 0:
                flash("Please enter a valid amount.", "danger")
            else:
                execute(
                    "INSERT INTO PAYMENT (Amount, Method, PaymentDate, Status,"
                    " PatientID, AppointmentID, InsuranceCompany,"
                    " InsuranceMemberNo, CoveragePercent, CoveredAmount)"
                    " VALUES (?, ?, ?, 'Paid', ?, ?, ?, ?, ?, ?)",
                    (patient_share, method, date.today().isoformat(), pid,
                     appointment_id, company, member_no, coverage, covered))
                notify("patient", pid, "Payment completed",
                       f"{patient_share:.0f} EGP", "/payments")
                notify_admins("Payment received", f"{patient_share:.0f} EGP",
                              "/admin/payments")
                if method == "Insurance":
                    flash("Insurance payment recorded. Insurance covers "
                          f"{covered:.2f} EGP ({coverage:.0f}%), you pay "
                          f"{patient_share:.2f} EGP.", "success")
                else:
                    flash("Payment recorded. Thank you!", "success")
        return redirect(url_for("payments"))

    history = query(
        "SELECT p.*, a.ApptDate, d.FullName AS DoctorName FROM PAYMENT p"
        " LEFT JOIN APPOINTMENT a ON a.AppointmentID = p.AppointmentID"
        " LEFT JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " WHERE p.PatientID = ? ORDER BY p.PaymentDate DESC, p.PaymentID DESC",
        (pid,))
    payable = query(
        "SELECT a.AppointmentID, a.ApptDate, a.ApptTime, a.Mode,"
        " d.FullName AS DoctorName, s.Name AS ServiceName,"
        " COALESCE(s.Price, 600) AS Price"
        " FROM APPOINTMENT a JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
        " WHERE a.PatientID = ? AND a.Status != 'Cancelled'"
        " AND NOT EXISTS (SELECT 1 FROM PAYMENT p"
        "   WHERE p.AppointmentID = a.AppointmentID AND p.Status = 'Paid')"
        " ORDER BY a.ApptDate", (pid,))
    total_paid = query_one(
        "SELECT COALESCE(SUM(Amount),0) t FROM PAYMENT"
        " WHERE PatientID = ? AND Status = 'Paid'", (pid,))["t"]
    total_pending = query_one(
        "SELECT COALESCE(SUM(Amount),0) t FROM PAYMENT"
        " WHERE PatientID = ? AND Status = 'Pending'", (pid,))["t"]
    patient = query_one(
        "SELECT InsuranceCompany, InsuranceMemberNo, InsuranceCoverage"
        " FROM PATIENT WHERE PatientID = ?", (pid,))
    return render_template("payments.html", payments=history, payable=payable,
                           total_paid=total_paid, total_pending=total_pending,
                           patient=patient)


@app.route("/favourites")
@login_required("patient")
def favourites():
    services = query(
        "SELECT s.* FROM SERVICE s JOIN FAVOURITE f"
        " ON f.ServiceID = s.ServiceID WHERE f.PatientID = ? ORDER BY s.Name",
        (current_user()["id"],))
    return render_template("favourites.html", services=services)


# ----------------------------------------------------------------------
# 7. Doctor area
# ----------------------------------------------------------------------
def _doctor_appointments(doctor_id, extra_where=""):
    return query(
        "SELECT a.*, p.FullName AS PatientName, p.Phone AS PatientPhone,"
        " s.Name AS ServiceName, v.VisitID"
        " FROM APPOINTMENT a JOIN PATIENT p ON p.PatientID = a.PatientID"
        " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
        " LEFT JOIN VISIT v ON v.AppointmentID = a.AppointmentID"
        f" WHERE a.DoctorID = ? {extra_where}"
        " ORDER BY a.ApptDate, a.ApptTime", (doctor_id,))


@app.route("/doctor")
@login_required("doctor")
def doctor_dashboard():
    did = current_user()["id"]
    doctor = query_one("SELECT * FROM DOCTOR WHERE DoctorID = ?", (did,))
    workdays = [r["WorkDay"] for r in query(
        "SELECT WorkDay FROM DOCTOR_WORKDAY WHERE DoctorID = ?", (did,))]
    today_appts = _doctor_appointments(
        did, "AND a.ApptDate = date('now') AND a.Status != 'Cancelled'")
    upcoming = _doctor_appointments(
        did, "AND a.ApptDate > date('now') AND a.Status = 'Booked'")[:8]
    counts = {
        "today": len(today_appts),
        "upcoming": query_one(
            "SELECT COUNT(*) n FROM APPOINTMENT WHERE DoctorID = ?"
            " AND Status = 'Booked' AND ApptDate >= date('now')", (did,))["n"],
        "patients": query_one(
            "SELECT COUNT(DISTINCT PatientID) n FROM APPOINTMENT"
            " WHERE DoctorID = ?", (did,))["n"],
        "visits": query_one(
            "SELECT COUNT(*) n FROM VISIT v JOIN APPOINTMENT a"
            " ON a.AppointmentID = v.AppointmentID WHERE a.DoctorID = ?",
            (did,))["n"],
        "referrals": query_one(
            "SELECT COUNT(*) n FROM REFERRAL WHERE DoctorID = ?"
            " AND Status IN ('Pending', 'Accepted')", (did,))["n"],
        "online": query_one(
            "SELECT COUNT(*) n FROM APPOINTMENT WHERE DoctorID = ?"
            " AND Mode = 'Online' AND Status = 'Booked'"
            " AND ApptDate >= date('now')", (did,))["n"],
    }
    rating = query_one(
        "SELECT ROUND(AVG(Rating), 1) AS AvgRating, COUNT(*) AS ReviewCount"
        " FROM DOCTOR_REVIEW WHERE DoctorID = ?", (did,))
    recent_reviews = query(
        "SELECT r.*, p.FullName AS PatientName FROM DOCTOR_REVIEW r"
        " JOIN PATIENT p ON p.PatientID = r.PatientID"
        " WHERE r.DoctorID = ? ORDER BY r.ReviewID DESC LIMIT 5", (did,))
    return render_template("doctor_dashboard.html", doctor=doctor,
                           workdays=workdays, today_appointments=today_appts,
                           upcoming=upcoming, counts=counts, rating=rating,
                           recent_reviews=recent_reviews)


@app.route("/doctor/appointments")
@login_required("doctor")
def doctor_appointments():
    filt = request.args.get("filter", "all")
    extra = {"today": "AND a.ApptDate = date('now')",
             "upcoming": "AND a.ApptDate >= date('now') AND a.Status = 'Booked'",
             "completed": "AND a.Status = 'Completed'"}.get(filt, "")
    return render_template(
        "doctor_appointments.html", filter=filt,
        appointments=_doctor_appointments(current_user()["id"], extra))


@app.route("/doctor/patients")
@login_required("doctor")
def doctor_patients():
    patients = query(
        "SELECT p.*, COUNT(a.AppointmentID) AS TotalAppointments,"
        " MAX(v.VisitDate) AS LastVisit"
        " FROM PATIENT p JOIN APPOINTMENT a ON a.PatientID = p.PatientID"
        " LEFT JOIN VISIT v ON v.AppointmentID = a.AppointmentID"
        " WHERE a.DoctorID = ? GROUP BY p.PatientID ORDER BY p.FullName",
        (current_user()["id"],))
    return render_template("doctor_patients.html", patients=patients)


@app.route("/doctor/appointments/<int:appointment_id>/visit",
           methods=["GET", "POST"])
@login_required("doctor")
def create_visit(appointment_id):
    appointment = query_one(
        "SELECT a.*, p.FullName AS PatientName, s.Name AS ServiceName"
        " FROM APPOINTMENT a JOIN PATIENT p ON p.PatientID = a.PatientID"
        " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
        " WHERE a.AppointmentID = ? AND a.DoctorID = ?",
        (appointment_id, current_user()["id"]))
    if appointment is None:
        abort(404)
    existing = query_one("SELECT VisitID FROM VISIT WHERE AppointmentID = ?",
                         (appointment_id,))
    if existing:  # RESULTS_IN is 1:1
        return redirect(url_for("visit_detail", visit_id=existing["VisitID"]))
    if request.method == "POST":
        diagnosis = request.form.get("diagnosis", "").strip()
        def _vital(name, lo, hi):
            raw = request.form.get(name, "").strip()
            if not raw:
                return None
            value = int(raw)
            if not lo <= value <= hi:
                raise ValueError(name)
            return value
        try:
            bp_sys = _vital("bp_systolic", 50, 300)
            bp_dia = _vital("bp_diastolic", 30, 200)
            heart = _vital("heart_rate", 20, 250)
        except ValueError:
            flash("Please enter valid vital signs.", "danger")
            return render_template("create_visit.html",
                                   appointment=appointment)
        if not diagnosis:
            flash("Please enter a diagnosis.", "danger")
            return render_template("create_visit.html",
                                   appointment=appointment)
        cursor = execute(
            "INSERT INTO VISIT (VisitDate, Diagnosis, BPSystolic, BPDiastolic,"
            " HeartRate, Notes, AppointmentID) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (date.today().isoformat(), diagnosis, bp_sys, bp_dia, heart,
             request.form.get("notes", "").strip(), appointment_id))
        execute("UPDATE APPOINTMENT SET Status = 'Completed',"
                " QueueStatus = 'Done' WHERE AppointmentID = ?",
                (appointment_id,))
        notify("patient", appointment["PatientID"], "Visit completed",
               "Your visit summary is ready.", "/my-records")
        flash("Visit recorded and appointment marked as Completed.", "success")
        return redirect(url_for("visit_detail", visit_id=cursor.lastrowid))
    return render_template("create_visit.html", appointment=appointment)


def get_visit_or_404(visit_id, token_ok=False):
    visit = query_one(
        "SELECT v.*, a.PatientID, a.DoctorID, a.ApptDate,"
        " p.FullName AS PatientName, d.FullName AS DoctorName"
        " FROM VISIT v JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " JOIN PATIENT p ON p.PatientID = a.PatientID"
        " JOIN DOCTOR d ON d.DoctorID = a.DoctorID WHERE v.VisitID = ?",
        (visit_id,))
    if visit is None:
        abort(404)
    user = current_user()
    allowed = (token_ok
               or (user is not None and (
                   user["role"] == "admin"
                   or (user["role"] == "doctor"
                       and user["id"] == visit["DoctorID"])
                   or (user["role"] == "patient"
                       and user["id"] == visit["PatientID"]))))
    if not allowed:
        abort(403)
    return visit


@app.route("/visits/<int:visit_id>")
@login_required()
def visit_detail(visit_id):
    visit = get_visit_or_404(visit_id)
    tests = query("SELECT * FROM TEST WHERE VisitID = ? ORDER BY OrderDate",
                  (visit_id,))
    prescriptions = query(
        "SELECT * FROM PRESCRIPTION WHERE VisitID = ? ORDER BY PrescriptionID",
        (visit_id,))
    return render_template("visit_detail.html", visit=visit, tests=tests,
                           prescriptions=prescriptions,
                           today=date.today().isoformat())


@app.route("/visits/<int:visit_id>/tests", methods=["POST"])
@login_required("doctor")
def add_test(visit_id):
    get_visit_or_404(visit_id)
    scan_path = None
    uploaded = request.files.get("scan")
    if uploaded and uploaded.filename:
        extension = uploaded.filename.rsplit(".", 1)[-1].lower()
        if extension not in ALLOWED_UPLOAD_EXTENSIONS:
            flash("Scan must be a PNG, JPG or PDF file.", "danger")
            return redirect(url_for("visit_detail", visit_id=visit_id))
        filename = f"visit{visit_id}_{secure_filename(uploaded.filename)}"
        os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
        uploaded.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        scan_path = f"uploads/{filename}"
    test_type = request.form.get("test_type", "").strip()
    order_date = request.form.get("order_date") or date.today().isoformat()
    result_date = request.form.get("result_date") or None
    try:
        date.fromisoformat(order_date)
        if result_date:
            date.fromisoformat(result_date)
    except ValueError:
        flash("Please enter valid dates.", "danger")
        return redirect(url_for("visit_detail", visit_id=visit_id))
    if not test_type:
        flash("Please enter the test type.", "danger")
        return redirect(url_for("visit_detail", visit_id=visit_id))
    try:
        execute(
            "INSERT INTO TEST (TestType, OrderDate, ResultDate, ResultSummary,"
            " ScanFilePath, VisitID) VALUES (?, ?, ?, ?, ?, ?)",
            (test_type, order_date, result_date,
             request.form.get("result_summary", "").strip(), scan_path, visit_id))
    except DB_INTEGRITY_ERRORS:
        flash("Result date cannot be before the order date.", "danger")
        return redirect(url_for("visit_detail", visit_id=visit_id))
    visit_row = get_visit_or_404(visit_id)
    notify("patient", visit_row["PatientID"], "Test result ready",
           test_type, f"/visits/{visit_id}")
    flash("Test added.", "success")
    return redirect(url_for("visit_detail", visit_id=visit_id))


@app.route("/visits/<int:visit_id>/prescriptions", methods=["POST"])
@login_required("doctor")
def add_prescription(visit_id):
    get_visit_or_404(visit_id)
    medication = request.form.get("medication", "").strip()
    try:
        duration = int(request.form.get("duration_days") or 30)
        if not 1 <= duration <= 365:
            raise ValueError
    except ValueError:
        flash("Please enter a valid duration in days.", "danger")
        return redirect(url_for("visit_detail", visit_id=visit_id))
    if not medication:
        flash("Please enter the medication name.", "danger")
        return redirect(url_for("visit_detail", visit_id=visit_id))
    execute(
        "INSERT INTO PRESCRIPTION (Medication, Dosage, Frequency, DurationDays,"
        " VisitID) VALUES (?, ?, ?, ?, ?)",
        (medication,
         request.form.get("dosage", "").strip(),
         request.form.get("frequency", "").strip(),
         duration, visit_id))
    flash("Prescription added.", "success")
    return redirect(url_for("visit_detail", visit_id=visit_id))


# ----------------------------------------------------------------------
# 8. Admin area: dashboard + charts, users, services, payments, messages
# ----------------------------------------------------------------------
@app.route("/admin")
@login_required("admin")
def admin_dashboard():
    counts = {
        "patients": query_one("SELECT COUNT(*) n FROM PATIENT")["n"],
        "doctors": query_one("SELECT COUNT(*) n FROM DOCTOR")["n"],
        "appointments": query_one("SELECT COUNT(*) n FROM APPOINTMENT")["n"],
        "visits": query_one("SELECT COUNT(*) n FROM VISIT")["n"],
        "tests": query_one("SELECT COUNT(*) n FROM TEST")["n"],
        "messages": query_one("SELECT COUNT(*) n FROM CONTACT_MESSAGE")["n"],
        "services": query_one("SELECT COUNT(*) n FROM SERVICE")["n"],
        "revenue": query_one(
            "SELECT COALESCE(SUM(Amount),0) t FROM PAYMENT"
            " WHERE Status = 'Paid'")["t"],
        "referrals": query_one(
            "SELECT COUNT(*) n FROM REFERRAL"
            " WHERE Status IN ('Pending', 'Accepted')")["n"],
        "online": query_one(
            "SELECT COUNT(*) n FROM APPOINTMENT WHERE Mode = 'Online'"
            " AND Status = 'Booked' AND ApptDate >= date('now')")["n"],
    }
    status_rows = query(
        "SELECT Status, COUNT(*) Total FROM APPOINTMENT GROUP BY Status")
    day_rows = query(
        "SELECT ApptDate, COUNT(*) Total FROM APPOINTMENT"
        " GROUP BY ApptDate ORDER BY ApptDate")
    doctor_rows = query(
        "SELECT d.FullName, COUNT(a.AppointmentID) AS Total FROM DOCTOR d"
        " LEFT JOIN APPOINTMENT a ON a.DoctorID = d.DoctorID"
        " GROUP BY d.DoctorID ORDER BY Total DESC")
    revenue_rows = query(
        "SELECT strftime('%Y-%m', PaymentDate) AS Month, SUM(Amount) AS Total"
        " FROM PAYMENT WHERE Status = 'Paid' GROUP BY Month ORDER BY Month")
    chart_data = {
        "status_labels": [tr(r["Status"]) for r in status_rows],
        "status_values": [r["Total"] for r in status_rows],
        "day_labels": [r["ApptDate"] for r in day_rows],
        "day_values": [r["Total"] for r in day_rows],
        "doctor_labels": [r["FullName"] for r in doctor_rows],
        "doctor_values": [r["Total"] for r in doctor_rows],
        "revenue_labels": [r["Month"] for r in revenue_rows],
        "revenue_values": [r["Total"] for r in revenue_rows],
    }
    tests_per_type = query(
        "SELECT TestType, COUNT(*) AS Total FROM TEST"
        " GROUP BY TestType ORDER BY Total DESC")
    payments_per_month = query(
        "SELECT strftime('%Y-%m', PaymentDate) AS Month,"
        " COUNT(*) AS Payments, SUM(Amount) AS TotalAmount"
        " FROM PAYMENT GROUP BY Month ORDER BY Month")
    recent_messages = query(
        "SELECT * FROM CONTACT_MESSAGE ORDER BY SentAt DESC LIMIT 5")
    # Extra analytics: busiest hours (heatmap-style table) + patient
    # growth approximated by first-appointment month per patient.
    hour_rows = query(
        "SELECT substr(ApptTime, 1, 2) AS Hour, COUNT(*) AS Total"
        " FROM APPOINTMENT GROUP BY Hour ORDER BY Hour")
    max_hour = max([r["Total"] for r in hour_rows], default=1)
    busiest_hours = [{"hour": r["Hour"] + ":00", "total": r["Total"],
                      "pct": round(100 * r["Total"] / max_hour)}
                     for r in hour_rows]
    growth_rows = query(
        "SELECT strftime('%Y-%m', MIN(ApptDate)) AS Month,"
        " COUNT(DISTINCT PatientID) AS Total FROM APPOINTMENT"
        " GROUP BY PatientID")
    growth = {}
    for r in growth_rows:
        if r["Month"]:
            growth[r["Month"]] = growth.get(r["Month"], 0) + 1
    growth_labels = sorted(growth)
    chart_data["growth_labels"] = growth_labels
    chart_data["growth_values"] = [growth[m] for m in growth_labels]
    return render_template(
        "admin_dashboard.html", counts=counts, chart_data=chart_data,
        appointments_per_doctor=doctor_rows, tests_per_type=tests_per_type,
        payments_per_month=payments_per_month, recent_messages=recent_messages,
        busiest_hours=busiest_hours)


@app.route("/admin/users", methods=["GET", "POST"])
@login_required("admin")
def admin_users():
    if request.method == "POST":
        role = request.form.get("role", "doctor")
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if not name or not email or len(password) < 6:
            flash("Enter a name, email and password of 6+ characters.", "danger")
        elif email_already_used(email):
            flash("This email is already registered.", "danger")
        elif role == "admin":
            execute("INSERT INTO ADMIN (FullName, Email, Password)"
                    " VALUES (?, ?, ?)",
                    (name, email, generate_password_hash(password)))
            flash("Admin account created.", "success")
        else:
            workdays = [d for d in request.form.getlist("workdays")
                        if d in WEEKDAYS]
            if not workdays:
                flash("Choose at least one working day for the doctor.", "danger")
            else:
                cursor = execute(
                    "INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email,"
                    " Password, ClinicRoom, AdminID) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (name, request.form.get("subspecialty", "").strip(),
                     request.form.get("phone", "").strip(), email,
                     generate_password_hash(password),
                     request.form.get("clinic_room", "").strip(),
                     current_user()["id"]))
                for day in workdays:
                    execute("INSERT INTO DOCTOR_WORKDAY VALUES (?, ?)",
                            (cursor.lastrowid, day))
                flash("Doctor account created.", "success")
        return redirect(url_for("admin_users"))
    return render_template(
        "admin_users.html", weekdays=WEEKDAYS,
        patients=query("SELECT * FROM PATIENT ORDER BY FullName"),
        doctors=doctors_with_workdays(),
        admins=query("SELECT * FROM ADMIN ORDER BY FullName"))


@app.route("/admin/users/<role>/<int:user_id>/delete", methods=["POST"])
@login_required("admin")
def admin_delete_user(role, user_id):
    """Safe delete: refuse when clinical/financial history exists."""
    if role == "admin":
        if user_id == current_user()["id"]:
            flash("You cannot delete your own admin account.", "danger")
        elif query_one("SELECT COUNT(*) n FROM ADMIN")["n"] <= 1:
            flash("At least one admin must remain.", "danger")
        else:
            execute("UPDATE DOCTOR SET AdminID = NULL WHERE AdminID = ?",
                    (user_id,))
            execute("DELETE FROM ADMIN WHERE AdminID = ?", (user_id,))
            flash("Admin deleted.", "success")
    elif role == "doctor":
        if query_one("SELECT 1 FROM APPOINTMENT WHERE DoctorID = ?", (user_id,)) \
                or query_one("SELECT 1 FROM REFERRAL WHERE DoctorID = ?",
                             (user_id,)):
            flash("This doctor has appointments and cannot be deleted. "
                  "History must be kept.", "danger")
        else:
            execute("DELETE FROM DOCTOR_WORKDAY WHERE DoctorID = ?", (user_id,))
            execute("DELETE FROM DOCTOR WHERE DoctorID = ?", (user_id,))
            flash("Doctor deleted.", "success")
    elif role == "patient":
        if query_one("SELECT 1 FROM APPOINTMENT WHERE PatientID = ?", (user_id,)) \
                or query_one("SELECT 1 FROM PAYMENT WHERE PatientID = ?",
                             (user_id,)) \
                or query_one("SELECT 1 FROM REFERRAL WHERE PatientID = ?",
                             (user_id,)):
            flash("This patient has appointments/payments and cannot be "
                  "deleted. History must be kept.", "danger")
        else:
            execute("DELETE FROM FAVOURITE WHERE PatientID = ?", (user_id,))
            execute("UPDATE CONTACT_MESSAGE SET PatientID = NULL"
                    " WHERE PatientID = ?", (user_id,))
            execute("DELETE FROM PATIENT WHERE PatientID = ?", (user_id,))
            flash("Patient deleted.", "success")
    else:
        abort(404)
    return redirect(url_for("admin_users"))


def _service_form_values():
    return (request.form["name"].strip(),
            request.form.get("category", "Consultation").strip(),
            request.form.get("description", "").strip(),
            float(request.form.get("price") or 0),
            int(request.form.get("duration") or 30),
            request.form.get("preparation", "").strip())


@app.route("/admin/services", methods=["GET", "POST"])
@login_required("admin")
def admin_services():
    if request.method == "POST":
        try:
            execute(
                "INSERT INTO SERVICE (Name, Category, Description, Price,"
                " DurationMinutes, Preparation) VALUES (?, ?, ?, ?, ?, ?)",
                _service_form_values())
            flash("Service added.", "success")
        except (ValueError,) + DB_INTEGRITY_ERRORS:
            flash("Please check the service details (price/duration numbers).",
                  "danger")
        return redirect(url_for("admin_services"))
    categories = [r["Category"] for r in query(
        "SELECT DISTINCT Category FROM SERVICE ORDER BY Category")]
    return render_template(
        "admin_services.html", categories=categories,
        services=query("SELECT * FROM SERVICE ORDER BY Category, Name"))


@app.route("/admin/services/<int:service_id>/edit", methods=["POST"])
@login_required("admin")
def admin_edit_service(service_id):
    try:
        name, category, description, price, duration, preparation = \
            _service_form_values()
        execute(
            "UPDATE SERVICE SET Name = ?, Category = ?, Description = ?,"
            " Price = ?, DurationMinutes = ?, Preparation = ?, IsActive = ?"
            " WHERE ServiceID = ?",
            (name, category, description, price, duration, preparation,
             1 if request.form.get("is_active") else 0, service_id))
        flash("Service updated.", "success")
    except ValueError:
        flash("Please check the price/duration numbers.", "danger")
    return redirect(url_for("admin_services"))


@app.route("/admin/services/<int:service_id>/delete", methods=["POST"])
@login_required("admin")
def admin_delete_service(service_id):
    if query_one("SELECT 1 FROM APPOINTMENT WHERE ServiceID = ?", (service_id,)):
        execute("UPDATE SERVICE SET IsActive = 0 WHERE ServiceID = ?",
                (service_id,))
        flash("Service is used by appointments, so it was deactivated "
              "instead of deleted.", "warning")
    else:
        execute("DELETE FROM FAVOURITE WHERE ServiceID = ?", (service_id,))
        execute("DELETE FROM SERVICE WHERE ServiceID = ?", (service_id,))
        flash("Service deleted.", "success")
    return redirect(url_for("admin_services"))


@app.route("/admin/payments")
@login_required("admin")
def admin_payments():
    payments = query(
        "SELECT p.*, pt.FullName AS PatientName FROM PAYMENT p"
        " JOIN PATIENT pt ON pt.PatientID = p.PatientID"
        " ORDER BY p.PaymentDate DESC, p.PaymentID DESC")
    total_paid = query_one(
        "SELECT COALESCE(SUM(Amount),0) t FROM PAYMENT WHERE Status = 'Paid'"
    )["t"]
    total_pending = query_one(
        "SELECT COALESCE(SUM(Amount),0) t FROM PAYMENT"
        " WHERE Status = 'Pending'")["t"]
    return render_template("admin_payments.html", payments=payments,
                           total_paid=total_paid, total_pending=total_pending)


@app.route("/admin/payments/<int:payment_id>/status", methods=["POST"])
@login_required("admin")
def admin_update_payment(payment_id):
    status = request.form.get("status")
    if status not in ("Paid", "Pending", "Refunded"):
        flash("Invalid payment status.", "danger")
    else:
        execute("UPDATE PAYMENT SET Status = ? WHERE PaymentID = ?",
                (status, payment_id))
        flash("Payment status updated.", "success")
    return redirect(url_for("admin_payments"))


@app.route("/admin/messages")
@login_required("admin")
def admin_messages():
    messages = query(
        "SELECT m.*, p.FullName AS PatientName FROM CONTACT_MESSAGE m"
        " LEFT JOIN PATIENT p ON p.PatientID = m.PatientID"
        " ORDER BY m.SentAt DESC")
    return render_template("admin_messages.html", messages=messages)


@app.route("/admin/messages/<int:message_id>/delete", methods=["POST"])
@login_required("admin")
def admin_delete_message(message_id):
    execute("DELETE FROM CONTACT_MESSAGE WHERE MessageID = ?", (message_id,))
    flash("Message deleted.", "success")
    return redirect(url_for("admin_messages"))


@app.errorhandler(404)
def page_not_found(error):
    return render_template("404.html"), 404


@app.errorhandler(403)
def forbidden(error):
    return render_template("404.html"), 403


@app.errorhandler(400)
def bad_request(error):
    return render_template("404.html"), 400



# ----------------------------------------------------------------------
# 9. Inside features: risk calculator, health tracker, notifications,
#    printable ticket/summary, global search, doctor daily queue
# ----------------------------------------------------------------------
@app.route("/risk-calculator", methods=["GET", "POST"])
def risk_calculator():
    """Educational heart-risk estimate (not a diagnosis)."""
    staff = staff_home_redirect()
    if staff:
        return staff
    result = None
    if request.method == "POST":
        try:
            age = int(request.form["age"])
            systolic = int(request.form["systolic"])
            cholesterol = int(request.form["cholesterol"])
        except (ValueError, KeyError):
            flash("Please enter valid numbers.", "danger")
            return redirect(url_for("risk_calculator"))
        if not (1 <= age <= 120 and 50 <= systolic <= 300
                and 50 <= cholesterol <= 600):
            flash("Please enter valid numbers.", "danger")
            return redirect(url_for("risk_calculator"))
        # Simple transparent points model, easy to explain in the viva.
        points = 0
        points += 0 if age < 40 else 2 if age < 50 else 4 if age < 60 else 6 if age < 70 else 8
        if request.form.get("gender") == "Male":
            points += 2
        points += 0 if systolic < 120 else 2 if systolic < 130 else 4 if systolic < 140 else 6 if systolic < 160 else 8
        points += 0 if cholesterol < 180 else 2 if cholesterol < 200 else 4 if cholesterol < 240 else 6
        if request.form.get("smoking"):
            points += 4
        if request.form.get("diabetes"):
            points += 4
        percent = min(60, max(1, round(points * 1.6)))
        if percent < 5:
            category, advice = "Low risk", [
                "Keep up regular exercise and a balanced diet.",
                "Check your blood pressure once a year."]
        elif percent < 10:
            category, advice = "Moderate risk", [
                "Reduce salt, walk 30 minutes most days.",
                "Book a cardiology consultation and lipid test."]
        elif percent < 20:
            category, advice = "High risk", [
                "Book a cardiology consultation soon.",
                "Ask about ECG, echo and cholesterol treatment."]
        else:
            category, advice = "Very high risk", [
                "See a cardiologist as soon as possible.",
                "Do not ignore chest pain: call 123 in an emergency."]
        result = {"percent": percent, "category": category,
                  "advice": advice, "points": points}
    return render_template("risk.html", result=result)


@app.route("/health-tracker", methods=["GET", "POST"])
@login_required("patient")
def health_tracker():
    pid = current_user()["id"]
    if request.method == "POST":
        try:
            systolic = int(request.form["systolic"])
            diastolic = int(request.form["diastolic"])
            heart = request.form.get("heart_rate") or None
            heart = int(heart) if heart else None
            if not (50 <= systolic <= 300 and 30 <= diastolic <= 200
                    and (heart is None or 20 <= heart <= 250)):
                raise ValueError("range")
            execute(
                "INSERT INTO HEALTH_READING (PatientID, ReadingDate,"
                " BPSystolic, BPDiastolic, HeartRate, Note)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (pid, request.form.get("reading_date")
                 or date.today().isoformat(), systolic, diastolic, heart,
                 request.form.get("note", "").strip()))
            flash("Reading saved.", "success")
        except (ValueError, KeyError):
            flash("Please enter valid numbers.", "danger")
        return redirect(url_for("health_tracker"))
    readings = query(
        "SELECT * FROM HEALTH_READING WHERE PatientID = ?"
        " ORDER BY ReadingDate, ReadingID", (pid,))
    return render_template(
        "tracker.html", readings=readings,
        today=date.today().isoformat(),
        chart_labels=[r["ReadingDate"] for r in readings],
        chart_systolic=[r["BPSystolic"] for r in readings],
        chart_diastolic=[r["BPDiastolic"] for r in readings],
        chart_hr=[r["HeartRate"] for r in readings])


@app.route("/notifications")
@login_required()
def notifications():
    user = current_user()
    rows = query(
        "SELECT * FROM NOTIFICATION WHERE Role = ? AND UserID = ?"
        " ORDER BY NotificationID DESC LIMIT 50", (user["role"], user["id"]))
    items = []
    for row in rows:
        item = dict(row)
        body = item["Body"] or ""
        # Reminder bodies are stored as key|value|value so they can be
        # shown in the reader's language.
        if body.startswith("medication_reminder_body|"):
            _, med, dosage, slot = (body.split("|") + ["", "", ""])[:4]
            item["Body"] = tr("Time to take {med} {dosage} ({slot} dose).",
                              med=med, dosage=dosage, slot=tr(slot))
        elif body.startswith("appointment_reminder_body|"):
            _, doctor, appt_date, appt_time = \
                (body.split("|") + ["", "", ""])[:4]
            item["Body"] = tr(
                "You have an appointment tomorrow with {doctor} "
                "on {date} at {time}.",
                doctor=doctor, date=appt_date, time=appt_time)
        elif body.startswith("referral_body|"):
            _, hospital, urgency = (body.split("|") + ["", ""])[:3]
            item["Body"] = tr(
                "You have been referred to {hospital} ({urgency}). "
                "See My Treatment for the details.",
                hospital=tr(hospital), urgency=tr(urgency))
        elif body.startswith("referral_status_body|"):
            _, hospital, status = (body.split("|") + ["", ""])[:3]
            item["Body"] = tr(
                "Your referral to {hospital} is now: {status}.",
                hospital=tr(hospital), status=tr(status))
        elif body.startswith("online_consult_body|"):
            _, doctor, appt_date, appt_time = \
                (body.split("|") + ["", "", ""])[:4]
            item["Body"] = tr(
                "Video consultation with {doctor} on {date} at {time}. "
                "Open My Appointments to join.",
                doctor=doctor, date=appt_date, time=appt_time)
        else:
            item["Body"] = tr(body)
        items.append(item)
    execute("UPDATE NOTIFICATION SET IsRead = 1"
            " WHERE Role = ? AND UserID = ?", (user["role"], user["id"]))
    return render_template("notifications.html", items=items)


def _qr_token(kind, object_id):
    """Signed access token embedded in ticket / visit-summary QR codes.

    Scanning the QR on a phone (where the patient is usually not logged
    in) opens the ticket directly: the URL carries ?t=<token>, an HMAC
    of "<kind>:<id>" keyed with SECRET_KEY. The token only ever unlocks
    that one appointment/visit, cannot be guessed or reused for another
    record, and does not expire, so a printed ticket keeps working.
    Set a private SECRET_KEY environment variable in production so the
    tokens cannot be forged from the source code.
    """
    message = f"{kind}:{object_id}".encode("utf-8")
    key = str(app.config["SECRET_KEY"]).encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()[:32]


def _qr_token_valid(kind, object_id):
    token = request.args.get("t", "")
    return bool(token) and hmac.compare_digest(
        token, _qr_token(kind, object_id))


def _qr_svg(payload):
    """Real, scannable QR code as inline SVG (black on white, quiet zone).

    Uses the pure-Python `qrcode` library with its SVG image factory, so
    no Pillow is needed. The payload is meaningful text/URL that any phone
    camera can scan and read.
    """
    import io

    import qrcode
    import qrcode.image.svg

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        border=2,  # quiet zone around the code
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(
        image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode("utf-8")
    # Strip XML declaration; keep a clean inline <svg> sized for the card.
    svg = svg[svg.index("<svg"):]
    import re
    svg = re.sub(r'\s(width|height)="[^"]*"', "", svg, count=2)
    svg = svg.replace("<svg ", '<svg width="170" height="170" '
                      'role="img" aria-label="QR code" ', 1)
    # SvgPathImage draws black modules on transparent; add white backdrop.
    # class="qr-bg" so CSS can target the backdrop without touching modules.
    svg = svg.replace(">", '><rect class="qr-bg" width="100%" height="100%" '
                      'fill="#ffffff"/>', 1)
    return svg


@app.route("/appointments/<int:appointment_id>/ticket")
def appointment_ticket(appointment_id):
    # No @login_required: a valid QR token (?t=...) opens this one
    # ticket on a phone without login; otherwise the usual
    # logged-in owner/doctor/admin rules apply (see _ticket_data).
    data = _ticket_data(appointment_id)
    if not isinstance(data, tuple):
        return data  # redirect to login
    appt, code, payload = data
    pdf_url = url_for("appointment_ticket_pdf",
                      appointment_id=appointment_id)
    if _qr_token_valid("ticket", appointment_id):
        pdf_url += f"?t={_qr_token('ticket', appointment_id)}"
    return render_template("ticket.html", appt=appt, code=code,
                           qr_svg=_qr_svg(payload), pdf_url=pdf_url)


@app.route("/visits/<int:visit_id>/print")
def visit_print(visit_id):
    # Same QR-token access as the ticket (see _visit_data).
    data = _visit_data(visit_id)
    if not isinstance(data, tuple):
        return data  # redirect to login
    visit, tests, prescriptions, code, payload = data
    pdf_url = url_for("visit_print_pdf", visit_id=visit_id)
    if _qr_token_valid("visit", visit_id):
        pdf_url += f"?t={_qr_token('visit', visit_id)}"
    return render_template("visit_print.html", visit=visit, tests=tests,
                           prescriptions=prescriptions, code=code,
                           qr_svg=_qr_svg(payload), pdf_url=pdf_url)
# ----------------------------------------------------------------------
# PDF downloads (ticket / visit summary / emergency card)
#
# Phones often cannot use the browser's Print / Save as PDF, so these
# routes generate a real PDF file on the server with reportlab and
# send it as a download. Access rules are exactly the same as the
# HTML pages, including the signed QR token (?t=...) for the ticket
# and visit summary, so scanning the QR on a phone and tapping
# "Download PDF" works without login.
# ----------------------------------------------------------------------

_PDF_FONTS_READY = False


def _register_pdf_fonts():
    """Register the bundled DejaVu fonts (Latin + Arabic glyphs).

    The font files are subsetted copies in static/fonts/, bundled
    with the project because the server (Vercel) has no Arabic font
    installed. If they are missing we fall back to Helvetica and
    Arabic text simply will not render - the PDF still generates.
    """
    global _PDF_FONTS_READY
    if _PDF_FONTS_READY:
        return True
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        fonts_dir = os.path.join(BASE_DIR, "static", "fonts")
        pdfmetrics.registerFont(TTFont(
            "DejaVu", os.path.join(fonts_dir, "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont(
            "DejaVu-Bold", os.path.join(fonts_dir, "DejaVuSans-Bold.ttf")))
        _PDF_FONTS_READY = True
    except Exception:
        _PDF_FONTS_READY = False
    return _PDF_FONTS_READY


def _has_arabic(text):
    return any("\u0600" <= ch <= "\u06ff" or "\ufb50" <= ch <= "\ufeff"
               for ch in str(text))


def _pdf_prepare(text):
    """Return (display_text, is_arabic) ready to draw in the PDF.

    Arabic letters must be reshaped (joined) and reordered
    right-to-left before reportlab draws them; Latin text passes
    through unchanged.
    """
    text = "" if text is None else str(text)
    if not _has_arabic(text):
        return text, False
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text)), True
    except Exception:
        return text, True


def _pdf_font(text, bold=False):
    """Pick a font that actually has the glyphs for this text."""
    if _has_arabic(text) and _register_pdf_fonts():
        return "DejaVu-Bold" if bold else "DejaVu"
    return "Helvetica-Bold" if bold else "Helvetica"


def _qr_png(payload):
    """Real, scannable QR code as PNG bytes (for embedding in PDFs).

    Uses qrcode with the pure-Python pypng image factory, so no
    Pillow is needed on the server.
    """
    import io

    import qrcode
    from qrcode.image.pure import PyPNGImage

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    buf = io.BytesIO()
    qr.make_image(image_factory=PyPNGImage).save(buf)
    return buf.getvalue()


def _pdf_wrap(text, font, size, max_width):
    """Split text into lines that fit max_width (word wrap)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    words = str(text).split()
    if not words:
        return [""]
    lines, line = [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if line and stringWidth(trial, font, size) > max_width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


def _make_card_pdf(title, subtitle, fields, sections, qr_payload,
                   code, footnote, highlight=None):
    """Build an elegant one-card PDF and return its bytes.

    fields:   [(label, value), ...] shown in a two-column grid
    sections: [(heading, [line, ...]), ...] full-width lists
    highlight: optional (label, value) shown as a big crimson badge
    """
    import io

    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    crimson = HexColor("#8E2434")
    dark_crimson = HexColor("#6E1B29")
    gold = HexColor("#E8C47C")
    ink = HexColor("#2B2B2B")
    muted = HexColor("#6B7280")
    cream = HexColor("#FBF3EC")
    line_colour = HexColor("#E5D5D8")

    page_w, page_h = A4
    margin = 42
    card_x, card_w = margin, page_w - 2 * margin
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    pdf.setTitle(f"{title} - CardioCare HIS")

    def draw_text(text, x, y, size=11, bold=False, colour=ink,
                  max_width=None, rtl_align=False):
        """Draw one (possibly wrapped) string; return lines drawn.

        Wrapping happens on the logical text first, then each line
        is reshaped for Arabic, so line order stays correct.
        """
        font = _pdf_font(text, bold=bold)
        pdf.setFont(font, size)
        pdf.setFillColor(colour)
        raw_lines = (_pdf_wrap(text, font, size, max_width)
                     if max_width else [str(text)])
        for i, raw in enumerate(raw_lines):
            display, is_arabic = _pdf_prepare(raw)
            if is_arabic and rtl_align and max_width:
                pdf.drawRightString(x + max_width,
                                    y - i * (size + 4), display)
            else:
                pdf.drawString(x, y - i * (size + 4), display)
        return len(raw_lines)

    def header():
        """Crimson header band; returns y below it."""
        top = page_h - margin
        band_h = 74
        pdf.setFillColor(crimson)
        pdf.roundRect(card_x, top - band_h, card_w, band_h, 14,
                      stroke=0, fill=1)
        # square off the band's bottom corners
        pdf.rect(card_x, top - band_h, card_w, 14, stroke=0, fill=1)
        pdf.setFillColor(gold)
        pdf.rect(card_x, top - band_h - 3, card_w, 3, stroke=0, fill=1)
        # heart mark in a gold-ringed circle
        cx, cy = card_x + 38, top - band_h / 2
        pdf.setStrokeColor(gold)
        pdf.setLineWidth(1.6)
        pdf.circle(cx, cy, 19, stroke=1, fill=0)
        pdf.setFillColor(white)
        pdf.setFont("Helvetica-Bold", 17)
        pdf.drawCentredString(cx, cy - 6, "+")
        pdf.setFillColor(white)
        pdf.setFont("Helvetica-Bold", 19)
        pdf.drawString(card_x + 68, top - 34, "CardioCare HIS")
        draw_text(subtitle, card_x + 68, top - 54, size=10.5,
                  colour=HexColor("#F3D9DE"))
        # title on the right of the band
        display, is_arabic = _pdf_prepare(title)
        pdf.setFont(_pdf_font(title, bold=True), 13)
        pdf.setFillColor(gold)
        pdf.drawRightString(card_x + card_w - 20, top - 42, display)
        return top - band_h - 26

    y = header()

    if highlight:
        label, value = highlight
        pdf.setFillColor(crimson)
        pdf.roundRect(card_x + card_w - 118, y - 46, 118, 52, 10,
                      stroke=0, fill=1)
        pdf.setFillColor(white)
        pdf.setFont("Helvetica-Bold", 24)
        pdf.drawCentredString(card_x + card_w - 59, y - 24, str(value))
        pdf.setFont(_pdf_font(label), 8.5)
        pdf.setFillColor(HexColor("#F3D9DE"))
        pdf.drawCentredString(card_x + card_w - 59, y - 40,
                              _pdf_prepare(label)[0])
        y -= 66

    # two-column details grid
    col_w = (card_w - 24) / 2
    for i in range(0, len(fields), 2):
        row = fields[i:i + 2]
        row_lines = 1
        for j, (label, value) in enumerate(row):
            x = card_x + j * (col_w + 24)
            draw_text(str(label).upper(), x, y, size=8, bold=True,
                      colour=crimson, max_width=col_w)
            n = draw_text(value if value not in (None, "") else "-",
                          x, y - 16, size=12, bold=True,
                          max_width=col_w)
            row_lines = max(row_lines, n)
        y -= 16 + row_lines * 16 + 14
        if y < 240:  # keep room for the QR stub; continue on new page
            pdf.showPage()
            y = header()

    for heading, lines in sections:
        if y < 260:
            pdf.showPage()
            y = header()
        draw_text(heading, card_x, y, size=12, bold=True,
                  colour=dark_crimson, max_width=card_w)
        y -= 8
        pdf.setStrokeColor(line_colour)
        pdf.setLineWidth(1)
        pdf.line(card_x, y, card_x + card_w, y)
        y -= 18
        for line in lines or ["-"]:
            n = draw_text(f"-  {line}", card_x + 6, y, size=11,
                          max_width=card_w - 12, rtl_align=True)
            y -= n * 15 + 3
            if y < 240:
                pdf.showPage()
                y = header()
        y -= 10

    # perforated stub: QR + card code + footnote
    if y < 215:
        pdf.showPage()
        y = header()
    pdf.setStrokeColor(HexColor("#C9A3AB"))
    pdf.setLineWidth(1.2)
    pdf.setDash(5, 4)
    pdf.line(card_x, y, card_x + card_w, y)
    pdf.setDash()
    stub_top = y - 14
    stub_h = 148
    pdf.setFillColor(cream)
    pdf.roundRect(card_x, stub_top - stub_h, card_w, stub_h, 12,
                  stroke=0, fill=1)
    qr_size = 126
    qr_x, qr_y = card_x + 16, stub_top - stub_h + 11
    pdf.setFillColor(white)
    pdf.roundRect(qr_x - 5, qr_y - 5, qr_size + 10, qr_size + 10, 8,
                  stroke=0, fill=1)
    pdf.drawImage(ImageReader(io.BytesIO(_qr_png(qr_payload))),
                  qr_x, qr_y, qr_size, qr_size,
                  preserveAspectRatio=True, mask="auto")
    text_x = qr_x + qr_size + 26
    text_w = card_x + card_w - text_x - 16
    draw_text("Card code", text_x, stub_top - 26, size=8, bold=True,
              colour=crimson, max_width=text_w)
    pdf.setFont("Helvetica-Bold", 14)
    pdf.setFillColor(ink)
    pdf.drawString(text_x, stub_top - 46, code)
    draw_text(footnote, text_x, stub_top - 72, size=10.5,
              colour=muted, max_width=text_w, rtl_align=True)

    pdf.setFont("Helvetica", 8.5)
    pdf.setFillColor(muted)
    pdf.drawCentredString(
        page_w / 2, margin - 8,
        "CardioCare HIS - Cardiology Department - SBES150 student project")
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _pdf_response(pdf_bytes, filename):
    return Response(
        pdf_bytes, mimetype="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="{filename}"'})


def _ticket_data(appointment_id):
    """Fetch a ticket with the HTML page's access rules.

    Returns (appt, code, qr_payload), or a redirect Response when a
    logged-out visitor has no valid QR token. Aborts 403/404 exactly
    like the ticket page.
    """
    token_ok = _qr_token_valid("ticket", appointment_id)
    appt = query_one(
        "SELECT a.*, p.FullName AS PatientName, d.FullName AS DoctorName,"
        " d.ClinicRoom, s.Name AS ServiceName FROM APPOINTMENT a"
        " JOIN PATIENT p ON p.PatientID = a.PatientID"
        " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
        " WHERE a.AppointmentID = ?", (appointment_id,))
    if appt is None:
        abort(404)
    user = current_user()
    if not token_ok:
        if user is None:
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))
        if not (user["role"] == "admin"
                or (user["role"] == "patient"
                    and user["id"] == appt["PatientID"])
                or (user["role"] == "doctor"
                    and user["id"] == appt["DoctorID"])):
            abort(403)
    code = f"CARDIO-{appointment_id:05d}-{appt['ApptDate']}"
    base = os.environ.get("BASE_URL", "https://cardiology-his.vercel.app")
    payload = (
        f"{base}/appointments/{appointment_id}/ticket"
        f"?t={_qr_token('ticket', appointment_id)}\n"
        f"Ticket: {code}\n"
        f"Patient: {appt['PatientName']}\n"
        f"Doctor: {appt['DoctorName']}\n"
        f"Date: {appt['ApptDate']} {appt['ApptTime']}\n"
        f"Mode: {appt['Mode'] or 'In-person'}\n"
        f"Service: {appt['ServiceName'] or 'Cardiology Consultation'}")
    return appt, code, payload


def _visit_data(visit_id):
    """Fetch a visit summary with the HTML page's access rules."""
    token_ok = _qr_token_valid("visit", visit_id)
    if not token_ok and current_user() is None:
        flash("Please log in first.", "warning")
        return redirect(url_for("login"))
    visit = get_visit_or_404(visit_id, token_ok=token_ok)
    tests = query("SELECT * FROM TEST WHERE VisitID = ?", (visit_id,))
    prescriptions = query(
        "SELECT * FROM PRESCRIPTION WHERE VisitID = ?", (visit_id,))
    code = f"VISIT-{visit_id:05d}-{visit['VisitDate']}"
    base = os.environ.get("BASE_URL", "https://cardiology-his.vercel.app")
    payload = (
        f"{base}/visits/{visit_id}/print?t={_qr_token('visit', visit_id)}\n"
        f"Visit summary: {code}\n"
        f"Patient: {visit['PatientName']}\n"
        f"Doctor: {visit['DoctorName']}\n"
        f"Date: {visit['VisitDate']}")
    return visit, tests, prescriptions, code, payload


@app.route("/appointments/<int:appointment_id>/ticket.pdf")
def appointment_ticket_pdf(appointment_id):
    data = _ticket_data(appointment_id)
    if not isinstance(data, tuple):
        return data  # redirect to login
    appt, code, payload = data
    fields = [
        (tr("Patient"), appt["PatientName"]),
        (tr("Doctor"), appt["DoctorName"]),
        (tr("Date"), appt["ApptDate"]),
        (tr("Time"), appt["ApptTime"]),
        (tr("Service"),
         tr(appt["ServiceName"] or "Cardiology Consultation")),
        (tr("Mode"), tr(appt["Mode"] or "In-person")),
        (tr("Clinic room"),
         tr("Online video call") if appt["Mode"] == "Online"
         else (appt["ClinicRoom"] or "-")),
        (tr("Status"), tr(appt["Status"])),
        (tr("Reason"), appt["Reason"] or "-"),
    ]
    pdf = _make_card_pdf(
        tr("Appointment Ticket"), tr("Cardiology Department"),
        fields, [], payload, code,
        tr("Join the video call from My Appointments a few minutes "
           "before your time, with your reports beside you.")
        if appt["Mode"] == "Online" else
        tr("Please arrive 15 minutes early and bring this ticket "
           "and your previous reports."))
    return _pdf_response(pdf, f"ticket-{code}.pdf")


@app.route("/visits/<int:visit_id>/print.pdf")
def visit_print_pdf(visit_id):
    data = _visit_data(visit_id)
    if not isinstance(data, tuple):
        return data  # redirect to login
    visit, tests, prescriptions, code, payload = data
    fields = [
        (tr("Patient"), visit["PatientName"]),
        (tr("Doctor"), visit["DoctorName"]),
        (tr("Date"), visit["VisitDate"]),
        (tr("Diagnosis"), visit["Diagnosis"] or "-"),
        (tr("Blood Pressure"),
         f"{visit['BPSystolic'] or '-'}/{visit['BPDiastolic'] or '-'} "
         f"{tr('mmHg')}"),
        (tr("Heart Rate"), f"{visit['HeartRate'] or '-'} {tr('bpm')}"),
    ]
    if visit["Notes"]:
        fields.append((tr("Notes"), visit["Notes"]))
    sections = [
        (tr("Tests & Scans"),
         [f"{tr(t['TestType'])} - {t['ResultSummary'] or tr('Pending')}"
          for t in tests] or [tr("No tests for this visit.")]),
        (tr("Prescriptions"),
         [" ".join(str(x) for x in (
             p["Medication"], p["Dosage"] or "", p["Frequency"] or "",
             f"{p['DurationDays']} {tr('days')}"
             if p["DurationDays"] else "") if x)
          for p in prescriptions]
         or [tr("No prescriptions for this visit.")]),
    ]
    pdf = _make_card_pdf(
        tr("Visit Summary"), tr("Cardiology Department"),
        fields, sections, payload, code,
        tr("Keep this summary with your medical records."))
    return _pdf_response(pdf, f"visit-summary-{code}.pdf")


@app.route("/emergency-card.pdf")
@login_required("patient")
def emergency_card_pdf():
    pid = current_user()["id"]
    patient = query_one("SELECT * FROM PATIENT WHERE PatientID = ?", (pid,))
    code = f"EMERGENCY-{pid:05d}-{patient['BloodType']}"
    active = active_prescriptions(pid)
    meds = ", ".join(
        f"{p['Medication']} {p['Dosage'] or ''}".strip() for p in active)
    payload = (
        "CardioCare HIS - Emergency Card\n"
        f"Name: {patient['FullName']}\n"
        f"Blood type: {patient['BloodType'] or '-'}\n"
        f"Allergies: {patient['Allergies'] or 'None recorded'}\n"
        f"Conditions: {patient['Conditions'] or 'None recorded'}\n"
        f"Medicines: {meds or 'None'}\n"
        f"Emergency contact: {patient['EmergencyContactName'] or '-'} "
        f"{patient['EmergencyContactPhone'] or ''}\n"
        f"Code: {code}")
    fields = [
        (tr("Patient"), patient["FullName"]),
        (tr("Age"), f"{calculate_age(patient['DateOfBirth'])}"
                    f" - {tr(patient['Gender'])}"),
        (tr("Allergies"), patient["Allergies"] or tr("None recorded")),
        (tr("Conditions"), patient["Conditions"] or tr("None recorded")),
        (tr("Current medicines"), meds or tr("None recorded")),
        (tr("Emergency contact"),
         " ".join(x for x in (patient["EmergencyContactName"],
                              patient["EmergencyContactPhone"]) if x)
         or tr("None recorded")),
        (tr("Phone"), patient["Phone"] or "-"),
    ]
    pdf = _make_card_pdf(
        tr("Emergency Card"), tr("Cardiology Department"),
        fields, [], payload, code,
        f"{tr('Emergency? Call')} 123",
        highlight=(tr("Blood type"), patient["BloodType"] or "-"))
    return _pdf_response(pdf, f"emergency-card-{code}.pdf")


@app.route("/search")
@login_required()
def global_search():
    user = current_user()
    term = request.args.get("q", "").strip()
    like = f"%{term}%"
    results = {"patients": [], "doctors": [], "appointments": [],
               "records": []}
    if term:
        if user["role"] in ("admin", "doctor"):
            results["patients"] = query(
                "SELECT * FROM PATIENT WHERE FullName LIKE ? OR Email LIKE ?"
                " OR Phone LIKE ? LIMIT 20", (like, like, like))
            results["doctors"] = query(
                "SELECT * FROM DOCTOR WHERE FullName LIKE ?"
                " OR SubSpecialty LIKE ? LIMIT 20", (like, like))
            results["appointments"] = query(
                "SELECT a.*, p.FullName AS PatientName,"
                " d.FullName AS DoctorName FROM APPOINTMENT a"
                " JOIN PATIENT p ON p.PatientID = a.PatientID"
                " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
                " WHERE p.FullName LIKE ? OR d.FullName LIKE ?"
                " OR a.Reason LIKE ? OR a.ApptDate LIKE ?"
                " ORDER BY a.ApptDate DESC LIMIT 20",
                (like, like, like, like))
        else:  # patient searches only their own records
            results["records"] = query(
                "SELECT a.*, d.FullName AS DoctorName,"
                " s.Name AS ServiceName, v.Diagnosis FROM APPOINTMENT a"
                " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
                " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
                " LEFT JOIN VISIT v ON v.AppointmentID = a.AppointmentID"
                " WHERE a.PatientID = ? AND (d.FullName LIKE ?"
                " OR s.Name LIKE ? OR a.Reason LIKE ?"
                " OR v.Diagnosis LIKE ? OR a.ApptDate LIKE ?)"
                " ORDER BY a.ApptDate DESC LIMIT 20",
                (user["id"], like, like, like, like, like))
    return render_template("search.html", term=term, results=results)


@app.route("/doctor/queue")
@login_required("doctor")
def doctor_queue():
    queue = query(
        "SELECT a.*, p.FullName AS PatientName, s.Name AS ServiceName"
        " FROM APPOINTMENT a JOIN PATIENT p ON p.PatientID = a.PatientID"
        " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
        " WHERE a.DoctorID = ? AND a.ApptDate = date('now')"
        " AND a.Status != 'Cancelled' ORDER BY a.ApptTime",
        (current_user()["id"],))
    return render_template("doctor_queue.html", queue=queue,
                           today=date.today().isoformat())


@app.route("/doctor/queue/<int:appointment_id>/<status>", methods=["POST"])
@login_required("doctor")
def doctor_queue_update(appointment_id, status):
    mapping = {"waiting": "Waiting", "in-visit": "In Visit", "done": "Done"}
    if status not in mapping:
        abort(404)
    execute("UPDATE APPOINTMENT SET QueueStatus = ?"
            " WHERE AppointmentID = ? AND DoctorID = ?",
            (mapping[status], appointment_id, current_user()["id"]))
    flash("Queue updated.", "success")
    return redirect(url_for("doctor_queue"))


# ----------------------------------------------------------------------
# 10. Hospital transfer / referral + online consultation
# (teammate suggestions)
# ----------------------------------------------------------------------
def _update_referral_status(referral, status):
    """Change a referral status and notify the patient."""
    execute("UPDATE REFERRAL SET Status = ?, UpdatedAt = ?"
            " WHERE ReferralID = ?",
            (status, datetime.now().isoformat(timespec="seconds"),
             referral["ReferralID"]))
    notify("patient", referral["PatientID"],
           "Referral status updated",
           "referral_status_body|{}|{}".format(
               referral["HospitalName"], status),
           "/my-treatment#referrals")


@app.route("/doctor/referrals", methods=["GET", "POST"])
@login_required("doctor")
def doctor_referrals():
    """Doctor refers/transfers a patient case to another hospital."""
    did = current_user()["id"]
    if request.method == "POST":
        patient_id = request.form.get("patient_id", type=int)
        hospital = request.form.get("hospital", "").strip()
        reason = request.form.get("reason", "").strip()
        urgency = request.form.get("urgency", "Routine")
        notes = request.form.get("notes", "").strip()
        visit_id = request.form.get("visit_id", type=int)
        # Only this doctor's own patients can be referred, and only
        # to a hospital from the list.
        own_patient = patient_id and query_one(
            "SELECT 1 FROM APPOINTMENT WHERE DoctorID = ?"
            " AND PatientID = ?", (did, patient_id))
        if visit_id and not query_one(
                "SELECT 1 FROM VISIT v JOIN APPOINTMENT a"
                " ON a.AppointmentID = v.AppointmentID"
                " WHERE v.VisitID = ? AND a.DoctorID = ?"
                " AND a.PatientID = ?", (visit_id, did, patient_id)):
            visit_id = None
        if not own_patient:
            flash("Please choose one of your patients.", "danger")
        elif hospital not in [h[0] for h in REFERRAL_HOSPITALS]:
            flash("Please choose a hospital from the list.", "danger")
        elif not reason:
            flash("Please write the reason for the referral.", "danger")
        elif urgency not in REFERRAL_URGENCIES:
            flash("Please choose the urgency.", "danger")
        else:
            execute(
                "INSERT INTO REFERRAL (PatientID, DoctorID, VisitID,"
                " HospitalName, Reason, Urgency, Status, Notes,"
                " ReferralDate) VALUES (?, ?, ?, ?, ?, ?, 'Pending',"
                " ?, ?)",
                (patient_id, did, visit_id, hospital, reason, urgency,
                 notes or None, date.today().isoformat()))
            notify("patient", patient_id, "Hospital referral created",
                   f"referral_body|{hospital}|{urgency}",
                   "/my-treatment#referrals")
            notify_admins("New hospital referral",
                          f"referral_body|{hospital}|{urgency}",
                          "/admin/referrals")
            flash("Referral created. The patient has been notified.",
                  "success")
            return redirect(url_for("doctor_referrals"))
    status_filter = request.args.get("status", "All")
    where, params = "WHERE r.DoctorID = ?", (did,)
    if status_filter in REFERRAL_STATUSES:
        where += " AND r.Status = ?"
        params = (did, status_filter)
    return render_template(
        "doctor_referrals.html",
        referrals=referrals_query(where, params),
        patients=doctor_patients_list(did),
        hospitals=REFERRAL_HOSPITALS, urgencies=REFERRAL_URGENCIES,
        statuses=REFERRAL_STATUSES, status_filter=status_filter,
        selected_patient=request.args.get("patient_id", type=int),
        selected_visit=request.args.get("visit_id", type=int))


@app.route("/doctor/referrals/<int:referral_id>/status", methods=["POST"])
@login_required("doctor")
def doctor_referral_status(referral_id):
    referral = query_one(
        "SELECT * FROM REFERRAL WHERE ReferralID = ? AND DoctorID = ?",
        (referral_id, current_user()["id"]))
    if referral is None:
        abort(404)
    status = request.form.get("status", "")
    if status not in REFERRAL_STATUSES:
        flash("Invalid referral status.", "danger")
    else:
        _update_referral_status(referral, status)
        flash("Referral status updated.", "success")
    return redirect(url_for("doctor_referrals"))


@app.route("/admin/referrals")
@login_required("admin")
def admin_referrals():
    """Admin sees every hospital referral and can update its status."""
    status_filter = request.args.get("status", "All")
    where, params = "", ()
    if status_filter in REFERRAL_STATUSES:
        where, params = "WHERE r.Status = ?", (status_filter,)
    counts = {s: query_one(
        "SELECT COUNT(*) n FROM REFERRAL WHERE Status = ?", (s,))["n"]
        for s in REFERRAL_STATUSES}
    return render_template(
        "admin_referrals.html",
        referrals=referrals_query(where, params),
        statuses=REFERRAL_STATUSES, status_filter=status_filter,
        counts=counts)


@app.route("/admin/referrals/<int:referral_id>/status", methods=["POST"])
@login_required("admin")
def admin_referral_status(referral_id):
    referral = query_one("SELECT * FROM REFERRAL WHERE ReferralID = ?",
                         (referral_id,))
    if referral is None:
        abort(404)
    status = request.form.get("status", "")
    if status not in REFERRAL_STATUSES:
        flash("Invalid referral status.", "danger")
    else:
        _update_referral_status(referral, status)
        notify("doctor", referral["DoctorID"],
               "Referral status updated",
               "referral_status_body|{}|{}".format(
                   referral["HospitalName"], status),
               "/doctor/referrals")
        flash("Referral status updated.", "success")
    return redirect(url_for("admin_referrals"))



# --- Online consultation prerequisites + emergency chat helpers ---
CONSULTATION_CHECKLIST = [
    ("ecg_report", "Latest ECG / test report"),
    ("labs_xray", "Essential lab tests or X-ray / echo images"),
    ("medication_list", "Current medication list"),
]

def _consultation_documents_error():
    """Validate the before-payment checklist + uploaded files.

    Returns (error_message, [(doc_type, file), ...]). At least one
    real file (PDF/image) and the essential checklist confirmations
    are required before an online consultation can be booked/paid.
    """
    checked = set(request.form.getlist("prereq"))
    required = {key for key, _ in CONSULTATION_CHECKLIST}
    files = [f for f in request.files.getlist("documents")
             if f and f.filename]
    if not required.issubset(checked):
        return ("Before paying, please confirm the essential tests, "
                "X-rays/reports and medication list checklist."), []
    if not files:
        return ("Before paying, please upload at least one essential "
                "test, X-ray or report file (PDF or image)."), []
    for f in files:
        ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
        if ext not in ALLOWED_UPLOAD_EXTENSIONS:
            return ("Uploaded files must be PDF or image files "
                    "(png, jpg, jpeg, pdf)."), []
    return None, files


def _save_consultation_documents(patient_id, appointment_id, files):
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    for f in files:
        safe = secure_filename(f.filename)
        stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        stored = f"consult_{patient_id}_{appointment_id}_{stamp}_{safe}"
        f.save(os.path.join(app.config["UPLOAD_FOLDER"], stored))
        execute(
            "INSERT INTO CONSULTATION_DOCUMENT (PatientID, AppointmentID,"
            " DocType, FileName, FilePath) VALUES (?, ?, ?, ?, ?)",
            (patient_id, appointment_id, "Essential test / X-ray / report",
             safe, f"uploads/{stored}"))


def _online_documents_uploaded(appointment_id):
    return query_one(
        "SELECT COUNT(*) n FROM CONSULTATION_DOCUMENT"
        " WHERE AppointmentID = ?", (appointment_id,))["n"] > 0


URGENT_KEYWORDS = [
    "chest pain", "chest pressure", "shortness of breath",
    "cannot breathe", "can't breathe", "difficulty breathing",
    "faint", "fainted", "collapse", "severe palpitation",
    "pain radiating", "sweating", "emergency", "urgent",
    "ألم في الصدر", "الم في الصدر", "وجع صدر", "ضيق تنفس",
    "مش قادر اتنفس", "إغماء", "اغماء", "دوخة شديدة", "طوارئ",
]
CRITICAL_KEYWORDS = [
    "crushing chest", "cannot breathe", "can't breathe", "collapse",
    "fainted", "unconscious", "ألم شديد في الصدر", "مش قادر اتنفس",
    "إغماء",
]

def ai_triage(text):
    """Rule-based AI triage demo (not a diagnosis).

    Returns (urgency, ai_reply). Urgent/critical wording routes the
    chat straight to the online-only doctor; otherwise the patient
    is advised to book in-person (or Friday online if a doctor
    opted in), and can still
    keep chatting / ask for the doctor.
    """
    low = (text or "").lower()
    if any(k in low for k in CRITICAL_KEYWORDS):
        return "Critical", (
            "AI triage: your symptoms sound critical. I am routing you "
            "now to our online emergency doctor in this chat. If this "
            "is life-threatening, call 123 immediately.")
    if any(k in low for k in URGENT_KEYWORDS):
        return "Urgent", (
            "AI triage: this sounds urgent, so I am routing you now to "
            "our online emergency doctor in this same chat. Please stay "
            "here and describe when it started.")
    return "Routine", (
        "AI triage: this does not sound immediately urgent from what "
        "you wrote. You can book an in-person clinic appointment "
        "(online with clinic doctors is Friday only, with doctors "
        "who opted in), or keep "
        "describing your symptoms here and I will re-check urgency. "
        "This is triage only, not a diagnosis.")


def emergency_doctors():
    """The 3 online-only emergency doctors, in shift order."""
    return query(
        "SELECT * FROM DOCTOR WHERE IsOnlineOnly = 1"
        " ORDER BY COALESCE(ShiftStart, 99), DoctorID")


def on_duty_doctor(now=None):
    """Emergency doctor whose 8-hour shift covers the current
    Cairo hour (00-08, 08-16 or 16-24). Falls back to the first
    emergency doctor if shift data is missing."""
    hour = (now or cairo_now()).hour
    docs = emergency_doctors()
    for doc in docs:
        start, end = doc["ShiftStart"], doc["ShiftEnd"]
        if start is not None and end is not None and start <= hour < end:
            return doc
    return docs[0] if docs else None


def online_doctor():
    return on_duty_doctor()


def _chat_or_404(chat_id):
    chat = query_one(
        "SELECT c.*, p.FullName AS PatientName, d.FullName AS DoctorName"
        " FROM EMERGENCY_CHAT c JOIN PATIENT p ON p.PatientID = c.PatientID"
        " LEFT JOIN DOCTOR d ON d.DoctorID = c.DoctorID"
        " WHERE c.ChatID = ?", (chat_id,))
    if chat is None:
        abort(404)
    user = current_user()
    if not (user["role"] == "admin"
            or (user["role"] == "patient" and user["id"] == chat["PatientID"])
            or (user["role"] == "doctor" and user["id"] == chat["DoctorID"])):
        abort(403)
    return chat


def _add_chat_message(chat_id, sender_role, sender_name, body):
    cur = execute(
        "INSERT INTO CHAT_MESSAGE (ChatID, SenderRole, SenderName, Body)"
        " VALUES (?, ?, ?, ?)", (chat_id, sender_role, sender_name, body))
    execute("UPDATE EMERGENCY_CHAT SET UpdatedAt = ? WHERE ChatID = ?",
            (datetime.now().isoformat(timespec="seconds"), chat_id))
    return cur.lastrowid

@app.route("/online-consultation", methods=["GET", "POST"])
@login_required("patient")
def online_consultation():
    """Book a video consultation: clinic doctors Friday-only and
    only if opted in. Emergency doctors never appear here."""
    service = online_service()
    doctors = doctors_with_workdays(clinic_only=True)
    if request.method == "POST":
        doctor_id = request.form.get("doctor_id", type=int)
        appt_date = request.form.get("appt_date", "")
        appt_time = request.form.get("appt_time", "")
        reason = request.form.get("reason", "").strip()
        error = _booking_error(doctor_id, appt_date, appt_time, "Online")
        doc_error, doc_files = _consultation_documents_error()
        if not error and doc_error:
            error = doc_error
        if error:
            flash(error, "danger")
        elif service is None:
            flash("Online consultation is not available right now.",
                  "danger")
        else:
            try:
                cursor = execute(
                    "INSERT INTO APPOINTMENT (ApptDate, ApptTime,"
                    " Reason, Mode, PatientID, DoctorID, ServiceID)"
                    " VALUES (?, ?, ?, 'Online', ?, ?, ?)",
                    (appt_date, appt_time, reason,
                     current_user()["id"], doctor_id,
                     service["ServiceID"]))
                _save_consultation_documents(
                    current_user()["id"], cursor.lastrowid, doc_files)
                doctor = query_one(
                    "SELECT FullName FROM DOCTOR WHERE DoctorID = ?",
                    (doctor_id,))
                notify("patient", current_user()["id"],
                       "Online consultation confirmed",
                       "online_consult_body|{}|{}|{}".format(
                           doctor["FullName"] if doctor else "",
                           appt_date, appt_time), "/my-appointments")
                notify("doctor", doctor_id,
                       "New online consultation booked",
                       f"{appt_date} {appt_time}",
                       "/doctor/appointments")
                notify_admins("New online consultation booked",
                              f"{appt_date} {appt_time}", "/admin")
                flash("Online consultation booked successfully.",
                      "success")
                return redirect(url_for(
                    "online_confirmation",
                    appointment_id=cursor.lastrowid))
            except DB_INTEGRITY_ERRORS:
                flash("That time slot is already booked for this doctor. "
                      "Please choose another time.", "danger")
    # Next-Friday free slots per doctor (the headline use case).
    friday = next_friday()
    friday_slots = []
    for doc in doctors:
        # Friday slots only for clinic doctors who opted in.
        if not doc["FridayOnline"]:
            continue
        taken = {r["ApptTime"] for r in query(
            "SELECT ApptTime FROM APPOINTMENT WHERE DoctorID = ?"
            " AND ApptDate = ? AND Status = 'Booked'",
            (doc["DoctorID"], friday.isoformat()))}
        free = [s for s in future_time_slots(friday)
                if s not in taken][:4]
        if free:
            friday_slots.append({"doctor": doc, "slots": free})
    eligible = [d for d in doctors if d["FridayOnline"]]
    return render_template(
        "online_consultation.html", doctors=eligible, service=service,
        checklist=CONSULTATION_CHECKLIST,
        today=cairo_now().date().isoformat(), time_slots=TIME_SLOTS,
        cairo_now_time=cairo_now().strftime("%H:%M"),
        friday=friday.isoformat(), friday_slots=friday_slots,
        selected_date=request.args.get("date") or friday.isoformat(),
        selected_time=request.args.get("time", ""),
        selected_doctor=request.args.get("doctor_id", type=int))


def _online_appointment_or_404(appointment_id):
    """Fetch an online appointment the current user may see."""
    appt = query_one(
        "SELECT a.*, p.FullName AS PatientName,"
        " d.FullName AS DoctorName, d.SubSpecialty,"
        " s.Name AS ServiceName, s.Price AS ServicePrice,"
        " (SELECT pay.Status FROM PAYMENT pay"
        "  WHERE pay.AppointmentID = a.AppointmentID"
        "  ORDER BY pay.PaymentID DESC LIMIT 1) AS PaymentStatus"
        " FROM APPOINTMENT a JOIN PATIENT p ON p.PatientID = a.PatientID"
        " JOIN DOCTOR d ON d.DoctorID = a.DoctorID"
        " LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID"
        " WHERE a.AppointmentID = ? AND a.Mode = 'Online'",
        (appointment_id,))
    if appt is None:
        abort(404)
    user = current_user()
    if not (user["role"] == "admin"
            or (user["role"] == "patient"
                and user["id"] == appt["PatientID"])
            or (user["role"] == "doctor"
                and user["id"] == appt["DoctorID"])):
        abort(403)
    return appt


@app.route("/online-consultation/<int:appointment_id>/confirmation")
@login_required()
def online_confirmation(appointment_id):
    """Video-call style confirmation with the join link."""
    appt = _online_appointment_or_404(appointment_id)
    join_path = url_for("online_join", appointment_id=appointment_id)
    return render_template(
        "online_confirmation.html", appt=appt, join_path=join_path,
        join_link=request.host_url.rstrip("/") + join_path)


@app.route("/online-consultation/<int:appointment_id>/join")
@login_required()
def online_join(appointment_id):
    """Waiting-room placeholder for the video call (demo join link)."""
    appt = _online_appointment_or_404(appointment_id)
    return render_template("online_join.html", appt=appt)



@app.route("/emergency-chat", methods=["GET", "POST"])
@login_required("patient")
def emergency_chat():
    """Start an online emergency chat: patient + AI triage + doctor.

    Realtime note: Vercel serverless Flask cannot hold a persistent
    websocket, so messages are delivered by short polling every few
    seconds (websocket-style live chat). The UI says this honestly.
    """
    pid = current_user()["id"]
    doc = online_doctor()
    if request.method == "POST":
        symptoms = request.form.get("symptoms", "").strip()
        if not symptoms:
            flash("Please describe your symptoms first.", "danger")
        elif doc is None:
            flash("The online emergency doctor is not available right now.",
                  "danger")
        else:
            urgency, ai_reply = ai_triage(symptoms)
            status = "WithDoctor" if urgency in ("Urgent", "Critical") else "Triage"
            cur = execute(
                "INSERT INTO EMERGENCY_CHAT (PatientID, DoctorID, Status,"
                " Urgency) VALUES (?, ?, ?, ?)",
                (pid, doc["DoctorID"], status, urgency))
            chat_id = cur.lastrowid
            _add_chat_message(chat_id, "patient", current_user()["name"],
                              symptoms)
            _add_chat_message(chat_id, "ai", "AI Triage", ai_reply)
            if status == "WithDoctor":
                _add_chat_message(
                    chat_id, "ai", "AI Triage",
                    f"{doc['FullName']} (online emergency doctor) has "
                    "joined this chat and can reply here.")
                notify("doctor", doc["DoctorID"],
                       "Urgent emergency chat waiting",
                       f"{current_user()['name']}: {symptoms[:120]}",
                       f"/emergency-chat/{chat_id}")
            return redirect(url_for("emergency_chat_room", chat_id=chat_id))
    chats = query(
        "SELECT c.*, d.FullName AS DoctorName FROM EMERGENCY_CHAT c"
        " LEFT JOIN DOCTOR d ON d.DoctorID = c.DoctorID"
        " WHERE c.PatientID = ? ORDER BY c.ChatID DESC", (pid,))
    return render_template("emergency_chat.html", chats=chats,
                           doctor=doc, schedule=emergency_doctors(),
                           cairo_hour=cairo_now().hour)


@app.route("/emergency-chat/<int:chat_id>", methods=["GET", "POST"])
@login_required()
def emergency_chat_room(chat_id):
    chat = _chat_or_404(chat_id)
    user = current_user()
    if request.method == "POST":
        body = request.form.get("body", "").strip()
        if body:
            role = user["role"] if user["role"] in ("patient", "doctor") else "doctor"
            _add_chat_message(chat_id, role, user["name"], body)
            if role == "patient" and chat["Status"] == "Triage":
                urgency, ai_reply = ai_triage(body)
                if urgency in ("Urgent", "Critical"):
                    execute(
                        "UPDATE EMERGENCY_CHAT SET Status = 'WithDoctor',"
                        " Urgency = ? WHERE ChatID = ?", (urgency, chat_id))
                    _add_chat_message(chat_id, "ai", "AI Triage", ai_reply)
                    if chat["DoctorID"]:
                        notify("doctor", chat["DoctorID"],
                               "Urgent emergency chat waiting",
                               f"{user['name']}: {body[:120]}",
                               f"/emergency-chat/{chat_id}")
                else:
                    _add_chat_message(chat_id, "ai", "AI Triage", ai_reply)
            elif role == "doctor":
                notify("patient", chat["PatientID"],
                       "Online doctor replied in emergency chat",
                       body[:120], f"/emergency-chat/{chat_id}")
            elif role == "patient" and chat["DoctorID"]:
                notify("doctor", chat["DoctorID"],
                       "Patient replied in emergency chat",
                       body[:120], f"/emergency-chat/{chat_id}")
        return redirect(url_for("emergency_chat_room", chat_id=chat_id))
    messages = query(
        "SELECT * FROM CHAT_MESSAGE WHERE ChatID = ? ORDER BY MessageID",
        (chat_id,))
    return render_template("emergency_chat_room.html", chat=chat,
                           messages=messages)


@app.route("/emergency-chat/<int:chat_id>/messages")
@login_required()
def emergency_chat_messages(chat_id):
    """Polling endpoint for live messages (websocket-style realtime)."""
    _chat_or_404(chat_id)
    after = request.args.get("after", 0, type=int)
    rows = query(
        "SELECT * FROM CHAT_MESSAGE WHERE ChatID = ? AND MessageID > ?"
        " ORDER BY MessageID", (chat_id, after))
    return jsonify(messages=[{
        "id": r["MessageID"], "role": r["SenderRole"],
        "name": r["SenderName"], "body": r["Body"],
        "at": str(r["CreatedAt"] or "")} for r in rows])


@app.route("/doctor/emergency-chats")
@login_required("doctor")
def doctor_emergency_chats():
    row = query_one(
        "SELECT COALESCE(IsOnlineOnly, 0) AS IsOnlineOnly FROM DOCTOR"
        " WHERE DoctorID = ?", (current_user()["id"],))
    if not (row and row["IsOnlineOnly"]):
        abort(403)
    chats = query(
        "SELECT c.*, p.FullName AS PatientName FROM EMERGENCY_CHAT c"
        " JOIN PATIENT p ON p.PatientID = c.PatientID"
        " WHERE c.DoctorID = ? ORDER BY c.ChatID DESC",
        (current_user()["id"],))
    return render_template("doctor_emergency_chats.html", chats=chats)

@app.route("/uploads/<path:filename>")
@login_required()
def uploaded_file(filename):
    """Serve an uploaded scan to its owner/doctor/admin only."""
    name = os.path.basename(filename)
    row = query_one(
        "SELECT a.PatientID, a.DoctorID FROM TEST t"
        " JOIN VISIT v ON v.VisitID = t.VisitID"
        " JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID"
        " WHERE t.ScanFilePath = ?", (f"uploads/{name}",))
    user = current_user()
    if row is not None and not (
            user["role"] == "admin"
            or (user["role"] == "patient" and user["id"] == row["PatientID"])
            or (user["role"] == "doctor" and user["id"] == row["DoctorID"])):
        abort(403)
    if os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], name)):
        return send_from_directory(app.config["UPLOAD_FOLDER"], name)
    # Bundled seeded scans (static/scans) if the /tmp copy is gone.
    return send_from_directory(
        os.path.join(BASE_DIR, "static", "scans"), name)


if IS_VERCEL:
    init_db()  # cold start: create tables in /tmp and seed demo data

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
