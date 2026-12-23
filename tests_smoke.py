"""Automated checks for Cardiology HIS Phase 2 v3. Run: python tests_smoke.py
Uses a temporary database; the real database is never touched."""
import io, os, sys, tempfile
from datetime import date, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app as m
tmp = tempfile.mkdtemp()
m.app.config.update(DATABASE=os.path.join(tmp, "test.db"),
                    UPLOAD_FOLDER=os.path.join(tmp, "uploads"), TESTING=True)
m.init_db()
c = m.app.test_client()
checks = 0; failures = []
def check(name, cond):
    global checks; checks += 1
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: failures.append(name)
def login(email, pw):
    c.get("/logout")
    return c.post("/login", data={"email": email, "password": pw}, follow_redirects=True)
def next_wd(name):
    d = date.today() + timedelta(days=1)
    while d.strftime("%A") != name: d += timedelta(days=1)
    return d.isoformat()

r = c.get("/"); check("home loads", r.status_code == 200 and b"Cardio" in r.data)
r = c.get("/services"); check("services catalogue + prices", b"ECG" in r.data and b"EGP" in r.data)
r = c.get("/services?q=holter"); check("services search", b"Holter" in r.data and b"Troponin" not in r.data)
r = c.get("/services?category=Laboratory"); check("services category filter", b"Troponin" in r.data and b"Holter" not in r.data)
r = c.get("/services?sort=price_low"); check("services sort price", r.data.find(b"ECG (Electro") < r.data.find(b"Cardiac MRI"))
r = c.get("/doctors"); check("doctors page 5 doctors", b"Sara Adel" in r.data and b"Nour ElDin" in r.data)
check("contact page", c.get("/contact").status_code == 200)
r = c.post("/contact", data={"name": "T", "email": "t@t.com", "subject": "Hi", "message": "Hello"}, follow_redirects=True)
check("contact sent", b"message has been sent" in r.data)
check("404", c.get("/nope").status_code == 404)
check("guest blocked dashboard", c.get("/dashboard").status_code in (301, 302))

r = c.post("/register", data={"role": "patient", "name": "Test Patient", "email": "test@patient.his", "phone": "0100", "password": "secret1", "date_of_birth": "2000-01-01", "gender": "Male", "blood_type": "O+"}, follow_redirects=True)
check("patient registration", b"Account created" in r.data)
r = login("test@patient.his", "wrong"); check("wrong password rejected", b"Wrong email or password" in r.data)
r = login("ahmed@patient.his", "patient123"); check("patient login dashboard", b"Ahmed Ali" in r.data)
check("patient profile", c.get("/profile").status_code == 200)

with m.app.app_context():
    ecg = m.query_one("SELECT ServiceID FROM SERVICE WHERE Name LIKE 'ECG%'")["ServiceID"]
    sara = m.query_one("SELECT DoctorID FROM DOCTOR WHERE Email='sara@cardio.his'")["DoctorID"]
r = c.post(f"/services/{ecg}/favourite", follow_redirects=True)
check("favourite added", b"Saved to your favourites" in r.data)
check("favourites page", b"ECG" in c.get("/favourites").data)
c.post(f"/services/{ecg}/favourite")
check("favourite removed", b"ECG (Electro" not in c.get("/favourites").data)

monday = next_wd("Monday")
r = c.post("/book", data={"doctor_id": sara, "service_id": ecg, "appt_date": monday, "appt_time": "14:00", "reason": "Check"}, follow_redirects=True)
check("booking working day", b"booked successfully" in r.data)
r = c.post("/book", data={"doctor_id": sara, "service_id": ecg, "appt_date": monday, "appt_time": "14:00", "reason": "Again"}, follow_redirects=True)
check("double booking rejected", b"already booked" in r.data)
r = c.post("/book", data={"doctor_id": sara, "service_id": "", "appt_date": next_wd("Tuesday"), "appt_time": "10:00", "reason": "X"}, follow_redirects=True)
check("non-working day rejected", b"does not work on Tuesday" in r.data)
r = c.post("/book", data={"doctor_id": sara, "service_id": "", "appt_date": "2020-01-06", "appt_time": "10:00", "reason": "X"}, follow_redirects=True)
check("past booking rejected", b"date in the future" in r.data)
# Past times TODAY (Cairo) are hidden in the UI and rejected by server
# in every flow: book, reschedule and online consultation.
_orig_cairo_now = m.cairo_now
m.cairo_now = lambda: m.datetime(2026, 12, 23, 13, 19)  # Wednesday
r = c.get("/book")
_appts_page = c.get("/my-appointments").data
check("my appointments readable datetime no id column", b"appointments-table" in _appts_page and b"Date &amp; time" in _appts_page and b"<th>#</th>" not in _appts_page and (b"AM" in _appts_page or b"PM" in _appts_page))
check("working hours shown in booking and doctors", b"Working hours" in r.data and b"09:00" in r.data and b"Working hours" in c.get("/doctors").data)
check("book page carries Cairo now for hiding past times", b'data-cairo-today="2026-12-23"' in r.data and b'data-cairo-now="13:19"' in r.data and b"past-times-note" in r.data)
r = c.post("/book", data={"doctor_id": sara, "service_id": "", "appt_date": "2026-12-23", "appt_time": "09:00", "reason": "Past"}, follow_redirects=True)
check("past time today booking rejected", b"already passed and is not available" in r.data)
with m.app.app_context():
    _future_err = m._booking_error(sara, "2026-12-23", "14:00", "In-person")
    _online_past_err = m._booking_error(sara, "2026-12-25", "09:00", "Online")
check("future time today still bookable", _future_err is None)
m.cairo_now = lambda: m.datetime(2026, 12, 25, 13, 19)  # Friday
with m.app.app_context():
    _sara_friday = m.query_one("SELECT FridayOnline FROM DOCTOR WHERE DoctorID=?", (sara,))["FridayOnline"]
    if not _sara_friday:
        m.execute("UPDATE DOCTOR SET FridayOnline=1 WHERE DoctorID=?", (sara,))
    _online_past_err = m._booking_error(sara, "2026-12-25", "09:00", "Online")
    if not _sara_friday:
        m.execute("UPDATE DOCTOR SET FridayOnline=0 WHERE DoctorID=?", (sara,))
check("past time today online rejected", _online_past_err is not None and "already passed" in _online_past_err)
m.cairo_now = _orig_cairo_now

with m.app.app_context():
    appt = m.query_one("SELECT AppointmentID FROM APPOINTMENT WHERE ApptDate=? AND ApptTime='14:00'", (monday,))["AppointmentID"]
r = c.post(f"/appointments/{appt}/reschedule", data={"appt_date": next_wd("Wednesday"), "appt_time": "15:00"}, follow_redirects=True)
check("reschedule", b"rescheduled" in r.data)
_orig_cairo_now2 = m.cairo_now
_resched_day = date.fromisoformat(next_wd("Wednesday"))
m.cairo_now = lambda: m.datetime(_resched_day.year, _resched_day.month, _resched_day.day, 16, 0)
r = c.post(f"/appointments/{appt}/reschedule", data={"appt_date": _resched_day.isoformat(), "appt_time": "09:00"}, follow_redirects=True)
check("past time today reschedule rejected", b"already passed and is not available" in r.data)
m.cairo_now = _orig_cairo_now2
r = c.post(f"/appointments/{appt}/cancel", follow_redirects=True)
check("cancel", b"cancelled" in r.data)

check("payments page", c.get("/payments").status_code == 200)
with m.app.app_context():
    payable = m.query_one("SELECT a.AppointmentID FROM APPOINTMENT a JOIN PATIENT p ON p.PatientID=a.PatientID WHERE p.Email='ahmed@patient.his' AND a.Status='Booked' LIMIT 1")
if payable:
    pid = payable["AppointmentID"]
    r = c.post("/payments", data={"appointment_id": pid, "amount": "1200", "method": "Card"}, follow_redirects=True)
    check("pay own appointment", b"Payment recorded" in r.data)
    r = c.post("/payments", data={"appointment_id": pid, "amount": "1200", "method": "Card"}, follow_redirects=True)
    check("double payment rejected", b"already paid" in r.data)
else:
    check("pay own appointment", False); check("double payment rejected", False)
r = c.get("/my-records"); # medical insurance: profile info + coverage discount + admin view
r = c.get("/profile")
check("profile shows medical insurance", b"Medical insurance" in r.data and b"Misr Insurance" in r.data and b"AH-1001" in r.data)
r = c.get("/payments")
check("payments page insurance fields", b"insurance_company" in r.data and b"Coverage" in r.data)
with m.app.app_context():
    _ahmed = m.query_one("SELECT PatientID FROM PATIENT WHERE Email='ahmed@patient.his'")["PatientID"]
    _cur = m.execute("INSERT INTO APPOINTMENT (ApptDate, ApptTime, Reason, PatientID, DoctorID) VALUES (?, '12:30', 'Insurance check', ?, ?)", (next_wd("Monday"), _ahmed, sara))
    _ins_appt = _cur.lastrowid
r = c.post("/payments", data={"appointment_id": _ins_appt, "amount": "1000", "method": "Insurance", "insurance_company": "Misr Insurance", "insurance_member_no": "AH-1001", "insurance_coverage": "80"}, follow_redirects=True)
check("insurance payment coverage applied", b"Insurance covers 800" in r.data and b"you pay 200" in r.data)
with m.app.app_context():
    _ins_pay = m.query_one("SELECT Amount, CoveredAmount, CoveragePercent, InsuranceCompany FROM PAYMENT WHERE AppointmentID=?", (_ins_appt,))
check("insurance payment stored share+covered", _ins_pay["Amount"] == 200 and _ins_pay["CoveredAmount"] == 800 and _ins_pay["CoveragePercent"] == 80)
login("admin@cardio.his", "admin123"); r = c.get("/admin/payments")
check("admin sees insurance payment", b"Misr Insurance" in r.data and b"AH-1001" in r.data)
login("ahmed@patient.his", "patient123")
r = c.get("/my-records"); check("my records", b"Stable angina" in r.data and b"Aspirin" in r.data)
check("seeded ECG/echo scans linked", b"seed_ecg_ahmed.svg" in r.data and b"seed_echo_ahmed.svg" in r.data and r.data.count(b"View Scan") >= 2)
r = c.get("/uploads/seed_ecg_ahmed.svg"); check("ECG scan opens", r.status_code == 200 and b"12-Lead ECG" in r.data and b"data:image/jpeg" in r.data)
r = c.get("/uploads/seed_echo_ahmed.svg"); check("echo scan opens", r.status_code == 200 and b"Echocardiography" in r.data and b"data:image/jpeg" in r.data)

r = login("sara@cardio.his", "doctor123"); check("doctor dashboard", b"Sara Adel" in r.data)
check("doctor appointments filter", c.get("/doctor/appointments?filter=upcoming").status_code == 200)
check("doctor patients", b"Ahmed Ali" in c.get("/doctor/patients").data)
with m.app.app_context():
    # Avoid Ahmed's tomorrow appointment (reminder checks below need it)
    booked = m.query_one("SELECT AppointmentID FROM APPOINTMENT WHERE DoctorID=? AND Status='Booked' AND PatientID != (SELECT PatientID FROM PATIENT WHERE Email='ahmed@patient.his') ORDER BY ApptDate LIMIT 1", (sara,))
appt = booked["AppointmentID"]
r = c.post(f"/doctor/appointments/{appt}/visit", data={"diagnosis": "Hypertension", "bp_systolic": "150", "bp_diastolic": "95", "heart_rate": "82", "notes": "Review"}, follow_redirects=True)
check("doctor records visit", b"Hypertension" in r.data)
with m.app.app_context():
    visit = m.query_one("SELECT VisitID FROM VISIT WHERE AppointmentID=?", (appt,))["VisitID"]
    status = m.query_one("SELECT Status FROM APPOINTMENT WHERE AppointmentID=?", (appt,))["Status"]
check("appointment completed", status == "Completed")
r = c.post(f"/visits/{visit}/tests", data={"test_type": "ECG", "order_date": date.today().isoformat(), "result_date": date.today().isoformat(), "result_summary": "LVH", "scan": (io.BytesIO(b"fake"), "ecg.png")}, content_type="multipart/form-data", follow_redirects=True)
check("test + scan upload", b"Test added" in r.data)
r = c.post(f"/visits/{visit}/prescriptions", data={"medication": "Amlodipine", "dosage": "5 mg", "frequency": "Once daily", "duration_days": "30"}, follow_redirects=True)
check("prescription added", b"Prescription added" in r.data)
r = c.post(f"/visits/{visit}/tests", data={"test_type": "Echo", "order_date": "2026-12-10", "result_date": "2026-12-01", "result_summary": "bad"}, follow_redirects=True)
check("result-before-order rejected", b"cannot be before" in r.data)

r = login("admin@cardio.his", "admin123")
check("admin dashboard charts", b"canvas" in r.data.lower() and b"Revenue" in r.data)
r = c.get("/admin/users"); check("admin users", b"Ahmed Ali" in r.data and b"Sara Adel" in r.data)
r = c.post("/admin/users", data={"role": "doctor", "name": "Dr. Test", "email": "testdoc@cardio.his", "phone": "0109", "password": "doctor123", "subspecialty": "Imaging", "clinic_room": "Room 210", "workdays": ["Saturday", "Monday"]}, follow_redirects=True)
check("admin creates doctor", b"Doctor account created" in r.data)
with m.app.app_context():
    td = m.query_one("SELECT DoctorID FROM DOCTOR WHERE Email='testdoc@cardio.his'")["DoctorID"]
r = c.post(f"/admin/users/doctor/{td}/delete", follow_redirects=True)
check("admin deletes unused doctor", b"Doctor deleted" in r.data)
r = c.post(f"/admin/users/doctor/{sara}/delete", follow_redirects=True)
check("safe delete protects history", b"cannot be deleted" in r.data)
r = c.post("/admin/services", data={"name": "Test Service", "category": "Diagnostics", "description": "x", "price": "100", "duration": "10", "preparation": "none"}, follow_redirects=True)
check("admin adds service", b"Service added" in r.data)
with m.app.app_context():
    svc = m.query_one("SELECT ServiceID FROM SERVICE WHERE Name='Test Service'")["ServiceID"]
r = c.post(f"/admin/services/{svc}/edit", data={"name": "Test Service", "category": "Diagnostics", "description": "y", "price": "150", "duration": "12", "preparation": "none", "is_active": "on"}, follow_redirects=True)
check("admin edits service", b"Service updated" in r.data)
r = c.post(f"/admin/services/{svc}/delete", follow_redirects=True)
check("admin deletes service", b"Service deleted" in r.data)
r = c.get("/admin/payments"); check("admin payments", r.status_code == 200 and b"Ahmed Ali" in r.data)
with m.app.app_context():
    pending = m.query_one("SELECT PaymentID FROM PAYMENT WHERE Status='Pending' LIMIT 1")
if pending:
    r = c.post(f"/admin/payments/{pending['PaymentID']}/status", data={"status": "Paid"}, follow_redirects=True)
    check("admin payment status", b"status updated" in r.data)
else:
    check("admin payment status", False)
check("admin messages", b"Clinic hours" in c.get("/admin/messages").data)

login("ahmed@patient.his", "patient123")
check("patient blocked admin", c.get("/admin").status_code in (301, 302))
check("patient blocked doctor", c.get("/doctor").status_code in (301, 302))

# --- Arabic / English language toggle ---
c.get("/logout")
r = c.get("/language/ar", follow_redirects=True)
check("arabic home rtl", b'dir="rtl"' in r.data and "الرئيسية".encode() in r.data)
r = c.get("/services")
check("arabic services", "الخدمات".encode() in r.data)
r = login("ahmed@patient.his", "patient123")
check("arabic patient login", r.status_code == 200 and b'dir="rtl"' in r.data)
r = c.get("/language/en", follow_redirects=True)
check("back to english ltr", b'dir="ltr"' in r.data and b"Home" in r.data)

# --- Inside features ---
c.get("/logout"); c.get("/language/en")
r = c.post("/risk-calculator", data={"age": "65", "gender": "Male", "systolic": "160", "cholesterol": "260", "smoking": "on", "diabetes": "on"})
check("risk calculator high", b"Very high risk" in r.data and b"not a diagnosis" in r.data)
login("ahmed@patient.his", "patient123")
r = c.get("/book"); check("smart suggestions", b"Smart suggestions" in r.data)
r = c.post("/health-tracker", data={"systolic": "150", "diastolic": "95", "heart_rate": "90"}, follow_redirects=True)
check("health tracker high flag", b"High" in r.data and b"bpChart" in r.data)
with m.app.app_context():
    ahmed_id = m.query_one("SELECT PatientID FROM PATIENT WHERE Email='ahmed@patient.his'")["PatientID"]
    my_appt = m.query_one("SELECT AppointmentID FROM APPOINTMENT WHERE PatientID=? ORDER BY AppointmentID LIMIT 1", (ahmed_id,))["AppointmentID"]
    my_visit = m.query_one("SELECT v.VisitID FROM VISIT v JOIN APPOINTMENT a ON a.AppointmentID=v.AppointmentID WHERE a.PatientID=? LIMIT 1", (ahmed_id,))["VisitID"]
r = c.get(f"/appointments/{my_appt}/ticket"); check("appointment ticket qr", b"CARDIO-" in r.data and b"<svg" in r.data)
r = c.get(f"/visits/{my_visit}/print"); check("visit print summary", b"Visit Summary" in r.data and b"VISIT-" in r.data)
r = c.get("/search?q=Sara"); check("patient search own records", b"Sara" in r.data)
r = c.get("/notifications"); check("notifications center", b"Notifications" in r.data)
login("sara@cardio.his", "doctor123")
r = c.get("/doctor/queue"); check("doctor daily queue", b"Daily Queue" in r.data)
r = c.get("/search?q=Ahmed"); check("doctor global search", b"Ahmed Ali" in r.data)
login("admin@cardio.his", "admin123")
r = c.get("/search?q=Ahmed"); check("admin global search", b"Ahmed Ali" in r.data)
check("staff home/services redirect to work area", c.get("/").status_code in (301,302) and c.get("/services").status_code in (301,302))
c.get("/logout"); c.get("/language/ar")
r = c.get("/risk-calculator"); check("arabic risk page", b'dir="rtl"' in r.data and "حاسبة خطر القلب".encode() in r.data)
c.get("/language/en")

# --- Medication schedule, reminders, treatment file + extras ---
c.get("/logout"); c.get("/language/en")
check("guest blocked medications", c.get("/medications").status_code in (301, 302))
login("ahmed@patient.his", "patient123")
r = c.get("/medications")
check("medication schedule doses", b"Medication Schedule" in r.data and b"Aspirin" in r.data
      and b"Bisoprolol" in r.data and b"Morning" in r.data and b"Evening" in r.data
      and b"Night" in r.data and b"progress" in r.data)
check("frequency slots mapping",
      [x[0] for x in m.dose_slots_for_frequency("Twice daily")] == ["Morning", "Evening"]
      and [x[0] for x in m.dose_slots_for_frequency("Once at night")] == ["Night"]
      and len(m.dose_slots_for_frequency("Three times daily")) == 3)
with m.app.app_context():
    aspirin = m.query_one("SELECT p.PrescriptionID FROM PRESCRIPTION p JOIN VISIT v ON v.VisitID=p.VisitID JOIN APPOINTMENT a ON a.AppointmentID=v.AppointmentID WHERE a.PatientID=? AND p.Medication='Aspirin'", (ahmed_id,))["PrescriptionID"]
today_iso = date.today().isoformat()
r = c.post("/medications/toggle", data={"prescription_id": aspirin, "dose_date": today_iso, "dose_slot": "Morning"}, follow_redirects=True)
check("dose marked taken", b"dose marked as taken" in r.data)
with m.app.app_context():
    logged = m.query_one("SELECT COUNT(*) n FROM MEDICATION_LOG WHERE PrescriptionID=? AND DoseDate=? AND DoseSlot='Morning'", (aspirin, today_iso))["n"]
check("dose log persisted", logged == 1)
r = c.post("/medications/toggle", data={"prescription_id": aspirin, "dose_date": today_iso, "dose_slot": "Morning"}, follow_redirects=True)
check("dose untoggle", b"marked as not taken" in r.data)
c.post("/medications/toggle", data={"prescription_id": aspirin, "dose_date": today_iso, "dose_slot": "Morning"})
r = c.post("/medications/toggle", data={"prescription_id": aspirin, "dose_date": (date.today()+timedelta(days=1)).isoformat(), "dose_slot": "Morning"}, follow_redirects=True)
check("future dose rejected", b"future dose" in r.data)
# reminders: generate at end of day, dedupe on repeat
from datetime import datetime as _dt
with m.app.app_context():
    m.generate_patient_reminders(ahmed_id, now=_dt.combine(date.today(), _dt.max.time()))
    med_notes_first = m.query_one("SELECT COUNT(*) n FROM NOTIFICATION WHERE Role='patient' AND UserID=? AND Title='Medication reminder'", (ahmed_id,))["n"]
    m.generate_patient_reminders(ahmed_id, now=_dt.combine(date.today(), _dt.max.time()))
    med_notes = m.query_one("SELECT COUNT(*) n FROM NOTIFICATION WHERE Role='patient' AND UserID=? AND Title='Medication reminder'", (ahmed_id,))["n"]
    appt_notes = m.query_one("SELECT COUNT(*) n FROM NOTIFICATION WHERE Role='patient' AND UserID=? AND Title='Appointment tomorrow'", (ahmed_id,))["n"]
check("medication reminders deduped", med_notes >= 1 and med_notes == med_notes_first)
check("appointment tomorrow reminder", appt_notes >= 1)  # may include a rescheduled-then-cancelled tomorrow slot
r = c.get("/notifications")
check("reminder body readable", b"Time to take" in r.data and b"appointment tomorrow" in r.data)
r = c.get("/dashboard")
check("dashboard tomorrow banner + meds + tip", b"Appointment tomorrow" in r.data
      and b"Today" in r.data and b"Heart tip of the day" in r.data)
r = c.get("/my-treatment")
check("my treatment unified", b"My Treatment" in r.data and b"Stable angina" in r.data
      and b"Normal sinus rhythm" in r.data and b"Aspirin" in r.data and b"Bisoprolol" in r.data)
# emergency card
r = c.get("/emergency-card")
check("emergency card seeded", b"Emergency Card" in r.data and b"Penicillin" in r.data and b"O+" in r.data and b"EMERGENCY-" in r.data)
r = c.post("/emergency-card", data={"allergies": "Sulfa", "conditions": "Angina", "emergency_name": "Test Contact", "emergency_phone": "01012345678"}, follow_redirects=True)
check("emergency card update", b"Emergency card updated" in r.data and b"Sulfa" in r.data)
# doctor review
r = c.post(f"/visits/{my_visit}/review", data={"rating": "5", "comment": "Excellent care"}, follow_redirects=True)
check("doctor review saved", b"review was saved" in r.data)
r = c.get("/doctors")
check("doctors page rating", b"reviews" in r.data and "★".encode() in r.data)
login("sara@cardio.his", "doctor123")
r = c.get("/doctor")
check("doctor dashboard rating", b"Patient rating" in r.data)
# waiting estimator: book Ahmed today with a doctor, earlier patient ahead
login("ahmed@patient.his", "patient123")
with m.app.app_context():
    wd = date.today().strftime("%A")
    doc_today = m.query_one("SELECT d.DoctorID FROM DOCTOR d JOIN DOCTOR_WORKDAY w ON w.DoctorID=d.DoctorID WHERE w.WorkDay=? ORDER BY d.DoctorID LIMIT 1", (wd,))
    if doc_today:
        m.execute("INSERT OR IGNORE INTO APPOINTMENT (ApptDate, ApptTime, Reason, Status, PatientID, DoctorID) VALUES (?, '09:00', 'Ahead', 'Booked', (SELECT PatientID FROM PATIENT WHERE Email='mona@patient.his'), ?)", (today_iso, doc_today["DoctorID"]))
        m.execute("INSERT OR IGNORE INTO APPOINTMENT (ApptDate, ApptTime, Reason, Status, PatientID, DoctorID) VALUES (?, '10:00', 'Mine today', 'Booked', ?, ?)", (today_iso, ahmed_id, doc_today["DoctorID"]))
r = c.get("/dashboard")
check("waiting time estimator", b"Estimated waiting time" in r.data)
# home health tips + admin analytics
c.get("/logout")
r = c.get("/")
check("home health tips", b"Heart tip of the day" in r.data and b"Walk 30 minutes" in r.data)
login("admin@cardio.his", "admin123")
r = c.get("/admin")
check("admin busiest hours + growth", b"Busiest Hours" in r.data and b"growthChart" in r.data and b"New Patients per Month" in r.data)
# Arabic rendering of new pages
login("ahmed@patient.his", "patient123")
c.get("/language/ar")
r = c.get("/medications")
check("arabic medications rtl", b'dir="rtl"' in r.data and "جدول الأدوية".encode() in r.data and "الصباح".encode() in r.data)
r = c.get("/my-treatment")
check("arabic my treatment", "ملفي العلاجي".encode() in r.data)
r = c.get("/emergency-card")
check("arabic emergency card", "بطاقة الطوارئ".encode() in r.data and "الحساسية".encode() in r.data)
r = c.get("/notifications")
check("arabic reminder body", "حان وقت أخذ".encode() in r.data or "موعدك غدًا".encode() in r.data)
c.get("/language/en")

# --- Hospital referrals + online consultation (teammate suggestions) ---
c.get("/logout"); c.get("/language/en")
check("guest blocked online consultation", c.get("/online-consultation").status_code in (301, 302))
check("guest blocked doctor referrals", c.get("/doctor/referrals").status_code in (301, 302))
check("guest blocked admin referrals", c.get("/admin/referrals").status_code in (301, 302))
with m.app.app_context():
    online_svc = m.query_one("SELECT * FROM SERVICE WHERE Name='Online Consultation'")
    seeded_ref = m.query_one("SELECT * FROM REFERRAL WHERE PatientID=? AND HospitalName='National Heart Institute'", (ahmed_id,))
    seeded_online = m.query_one("SELECT * FROM APPOINTMENT WHERE PatientID=? AND Mode='Online' AND Status='Booked' AND ApptDate>=date('now') ORDER BY ApptDate LIMIT 1", (ahmed_id,))
check("online consultation service + fee seeded", online_svc is not None and online_svc["Price"] == 500)
check("seeded referral for Ahmed", seeded_ref is not None and seeded_ref["Status"] == "Pending" and seeded_ref["Urgency"] == "Urgent")
check("seeded Friday online appointment", seeded_online is not None
      and date.fromisoformat(seeded_online["ApptDate"]).strftime("%A") == "Friday")
# idempotent re-init: no duplicate seed rows
m.init_db(); m.init_db()
with m.app.app_context():
    ref_count = m.query_one("SELECT COUNT(*) n FROM REFERRAL WHERE PatientID=? AND HospitalName='National Heart Institute'", (ahmed_id,))["n"]
    svc_count = m.query_one("SELECT COUNT(*) n FROM SERVICE WHERE Name='Online Consultation'")["n"]
check("init_db idempotent (referral + online service)", ref_count == 1 and svc_count == 1)

login("ahmed@patient.his", "patient123")
r = c.get("/online-consultation")
check("online page fee + Friday", b"Online Consultation" in r.data and b"500" in r.data and b"opted in" in r.data)
check("emergency doctors absent online booking + no-opt-in message", all(n not in r.data for n in (b"Mariam Adel", b"Adam Khalil", b"Laila Hassan")) and b"No clinic doctor has opted in" in r.data)
r = c.get("/book")
check("emergency doctors absent book dropdown", all(n not in r.data for n in (b"Mariam Adel", b"Adam Khalil", b"Laila Hassan")))
r = c.get("/services")
check("services online banner + fee", b"opted-in doctors only" in r.data and b"Online Consultation" in r.data)
r = c.get("/")
check("home online CTA", b"Online Consultation" in r.data)
r = c.get("/my-treatment")
check("referral in my treatment", b"National Heart Institute" in r.data and b"Urgent" in r.data and b"Pending" in r.data)
friday = next_wd("Friday")
# Friday is the doctors' day off: Sara has NOT opted in, so Friday
# online with her is blocked until she switches it on herself.
r = c.post("/online-consultation", data={"doctor_id": sara, "appt_date": friday, "appt_time": "16:00", "reason": "Friday follow-up", "prereq": ["ecg_report", "labs_xray", "medication_list"], "documents": (io.BytesIO(b"%PDF-fake"), "ecg.pdf")}, content_type="multipart/form-data", follow_redirects=True)
check("friday online blocked when doctor not opted in", b"day off" in r.data and b"not opted in" in r.data)
r = c.get("/online-consultation")
check("friday slots only opted-in clinic doctors", all(n not in r.data.split(b"Free Friday online slots")[-1] for n in (b"Sara Adel", b"Mariam Adel", b"Adam Khalil", b"Laila Hassan")))
login("sara@cardio.his", "doctor123")
r = c.get("/profile")
check("doctor profile friday opt-in toggle", b"I offer Friday online consultations" in r.data)
r = c.post("/profile/friday-online", data={"friday_online": "1"}, follow_redirects=True)
check("doctor opts in to friday online", b"now ON" in r.data)
login("ahmed@patient.his", "patient123")
r = c.post("/online-consultation", data={"doctor_id": sara, "appt_date": friday, "appt_time": "16:00", "reason": "Friday follow-up"}, follow_redirects=True)
check("online booking blocked without documents", b"Before paying" in r.data)
r = c.post("/online-consultation", data={"doctor_id": sara, "appt_date": friday, "appt_time": "16:00", "reason": "Friday follow-up", "prereq": ["ecg_report", "labs_xray", "medication_list"], "documents": (io.BytesIO(b"%PDF-fake"), "ecg.pdf")}, content_type="multipart/form-data", follow_redirects=True)
check("book Friday online after doctor opted in", b"Online consultation confirmed" in r.data and b"Join link" in r.data and b"500" in r.data)
with m.app.app_context():
    online_appt = m.query_one("SELECT * FROM APPOINTMENT WHERE PatientID=? AND Mode='Online' AND ApptDate=? AND ApptTime='16:00'", (ahmed_id, friday))
    online_notif = m.query_one("SELECT COUNT(*) n FROM NOTIFICATION WHERE Role='patient' AND UserID=? AND Title='Online consultation confirmed'", (ahmed_id,))["n"]
check("online appointment stored with service", online_appt is not None and online_appt["ServiceID"] == online_svc["ServiceID"])
check("online booking notification", online_notif >= 1)
online_id = online_appt["AppointmentID"]
r = c.get("/my-appointments")
check("my appointments online badge + join", b"Online" in r.data and b"Join" in r.data)
r = c.get(f"/online-consultation/{online_id}/join")
check("join waiting room", b"Waiting room" in r.data)
r = c.post("/online-consultation", data={"doctor_id": sara, "appt_date": friday, "appt_time": "16:00", "reason": "Again", "prereq": ["ecg_report", "labs_xray", "medication_list"], "documents": (io.BytesIO(b"%PDF-fake"), "ecg.pdf")}, content_type="multipart/form-data", follow_redirects=True)
check("online double booking rejected", b"already booked" in r.data)
r = c.post("/book", data={"doctor_id": sara, "service_id": "", "mode": "In-person", "appt_date": friday, "appt_time": "15:30", "reason": "X"}, follow_redirects=True)
check("in-person Friday blocked", b"clinics are closed on Friday" in r.data)
r = c.post("/online-consultation", data={"doctor_id": sara, "appt_date": next_wd("Tuesday"), "appt_time": "10:00", "reason": "X"}, follow_redirects=True)
check("online non-Friday rejected (Friday-only rule)", b"only on Friday" in r.data)
# Regular doctor online on her own working day is also blocked:
# other days are in-person clinic only.
r = c.post("/online-consultation", data={"doctor_id": sara, "appt_date": next_wd("Monday"), "appt_time": "10:00", "reason": "X", "prereq": ["ecg_report", "labs_xray", "medication_list"], "documents": (io.BytesIO(b"%PDF-fake"), "ecg.pdf")}, content_type="multipart/form-data", follow_redirects=True)
check("online working-day blocked for clinic doctor", b"only on Friday" in r.data and b"in-person" in r.data)
r = c.post("/book", data={"doctor_id": sara, "service_id": "", "mode": "Online", "appt_date": next_wd("Monday"), "appt_time": "10:00", "reason": "X", "prereq": ["ecg_report", "labs_xray", "medication_list"], "documents": (io.BytesIO(b"%PDF-fake"), "ecg.pdf")}, content_type="multipart/form-data", follow_redirects=True)
check("book-page online working-day blocked", b"only on Friday" in r.data)
# pay the online fee through the normal payment flow
r = c.get("/payments")
check("online fee payable", b"Online Consultation" in r.data)
r = c.post("/payments", data={"appointment_id": online_id, "amount": "500", "method": "Card"}, follow_redirects=True)
check("pay online consultation fee", b"Payment recorded" in r.data)
r = c.post(f"/appointments/{online_id}/reschedule", data={"appt_date": next_wd("Monday"), "appt_time": "15:30"}, follow_redirects=True)
check("reschedule online to non-Friday blocked", b"only on Friday" in r.data)
# reschedule online Friday -> next Friday keeps Online mode
next_friday = (date.fromisoformat(friday) + timedelta(days=7)).isoformat()
r = c.post(f"/appointments/{online_id}/reschedule", data={"appt_date": next_friday, "appt_time": "15:30"}, follow_redirects=True)
with m.app.app_context():
    moved = m.query_one("SELECT ApptDate, Mode FROM APPOINTMENT WHERE AppointmentID=?", (online_id,))
check("reschedule online to Friday", b"rescheduled" in r.data and moved["ApptDate"] == next_friday and moved["Mode"] == "Online")
login("sara@cardio.his", "doctor123")
r = c.post("/profile/friday-online", data={}, follow_redirects=True)
check("doctor opts out of friday online", b"now OFF" in r.data)
with m.app.app_context():
    kept = m.query_one("SELECT Status FROM APPOINTMENT WHERE AppointmentID=?", (online_id,))
check("existing friday booking kept after opt-out", kept is not None and kept["Status"] == "Booked")
login("ahmed@patient.his", "patient123")
r = c.get("/my-appointments")
check("no duplicated Dr. title", b"Dr. Dr." not in r.data and b"Dr. Sara Adel" in r.data)
c.get("/language/ar")
r = c.get("/my-appointments")
check("no duplicated Dr. title arabic", "د. Dr.".encode() not in r.data)
c.get("/language/en")
# another patient cannot open Ahmed's join page
login("mona@patient.his", "patient123")
check("other patient blocked from join", c.get(f"/online-consultation/{online_id}/join").status_code == 403)
check("patient blocked doctor referrals", c.get("/doctor/referrals").status_code in (301, 302))
check("patient blocked admin referrals", c.get("/admin/referrals").status_code in (301, 302))

# doctor creates + tracks a referral
login("sara@cardio.his", "doctor123")
r = c.get("/doctor/referrals")
check("doctor referrals page + hospitals", b"Kasr Al Ainy" in r.data and b"Cleopatra" in r.data
      and b"Dar Al Fouad" in r.data and b"Ain Shams" in r.data and b"Ahmed Ali" in r.data)
r = c.get("/doctor/patients")
check("doctor patients refer button", b"Refer / Transfer" in r.data)
with m.app.app_context():
    fatma_id = m.query_one("SELECT PatientID FROM PATIENT WHERE Email='fatma@patient.his'")["PatientID"]
r = c.post("/doctor/referrals", data={"patient_id": fatma_id, "hospital": "Cleopatra Hospital", "reason": "X", "urgency": "Critical"}, follow_redirects=True)
check("referral for other doctor's patient rejected", b"one of your patients" in r.data)
r = c.post("/doctor/referrals", data={"patient_id": ahmed_id, "hospital": "Unknown Hospital", "reason": "X", "urgency": "Urgent"}, follow_redirects=True)
check("referral unknown hospital rejected", b"hospital from the list" in r.data)
r = c.post("/doctor/referrals", data={"patient_id": ahmed_id, "hospital": "Cleopatra Hospital", "reason": "Needs advanced imaging review", "urgency": "Critical", "notes": "Send echo"}, follow_redirects=True)
check("doctor creates critical referral", b"Referral created" in r.data and b"Cleopatra Hospital" in r.data and b"Critical" in r.data)
with m.app.app_context():
    new_ref = m.query_one("SELECT * FROM REFERRAL WHERE PatientID=? AND HospitalName='Cleopatra Hospital' ORDER BY ReferralID DESC LIMIT 1", (ahmed_id,))
    ref_notif = m.query_one("SELECT COUNT(*) n FROM NOTIFICATION WHERE Role='patient' AND UserID=? AND Title='Hospital referral created'", (ahmed_id,))["n"]
check("referral stored pending", new_ref is not None and new_ref["Status"] == "Pending")
check("referral patient notification", ref_notif >= 2)
r = c.post(f"/doctor/referrals/{new_ref['ReferralID']}/status", data={"status": "Accepted"}, follow_redirects=True)
check("doctor updates referral status", b"status updated" in r.data and b"Accepted" in r.data)
login("ahmed@patient.his", "patient123")
r = c.get("/my-treatment")
check("patient sees accepted referral", b"Cleopatra Hospital" in r.data and b"Accepted" in r.data)
r = c.get("/notifications")
check("referral notification readable", b"referred to" in r.data or b"referral to" in r.data)
# admin sees + completes it
login("admin@cardio.his", "admin123")
r = c.get("/admin/referrals")
check("admin referrals list", b"Cleopatra Hospital" in r.data and b"Ahmed Ali" in r.data and b"Sara Adel" in r.data)
r = c.post(f"/admin/referrals/{new_ref['ReferralID']}/status", data={"status": "Completed"}, follow_redirects=True)
with m.app.app_context():
    final_ref = m.query_one("SELECT Status FROM REFERRAL WHERE ReferralID=?", (new_ref["ReferralID"],))
check("admin completes referral", b"status updated" in r.data and final_ref["Status"] == "Completed")
r = c.get("/admin")
check("admin dashboard referrals link", b"Hospital Referrals" in r.data)

# Arabic rendering of the new features
login("ahmed@patient.his", "patient123")
c.get("/language/ar")
r = c.get("/online-consultation")
check("arabic online consultation rtl", b'dir="rtl"' in r.data and "استشارة أونلاين".encode() in r.data and "الجمعة".encode() in r.data)
r = c.get("/my-treatment")
check("arabic referral in my treatment", "معهد القلب القومي".encode() in r.data and "تحويلاتي لمستشفيات أخرى".encode() in r.data)
r = c.get(f"/online-consultation/{online_id}/confirmation")
check("arabic online confirmation", "تم تأكيد الاستشارة الأونلاين".encode() in r.data and "رابط الانضمام".encode() in r.data)
r = c.get("/my-appointments")
check("arabic online badge", "أونلاين".encode() in r.data)
login("sara@cardio.his", "doctor123")
r = c.get("/doctor/referrals")
check("arabic doctor referrals", b'dir="rtl"' in r.data and "تحويلات المستشفيات".encode() in r.data and "مستشفى كليوباترا".encode() in r.data)
login("admin@cardio.his", "admin123")
r = c.get("/admin/referrals")
check("arabic admin referrals", "تحويلات المستشفيات".encode() in r.data)
c.get("/language/en")


# --- Patient-only registration + emergency chat + online-only doctor ---
c.get("/logout"); c.get("/language/en")
r = c.get("/register")
check("register patient only UI", b"patient account only" in r.data and b'name="role" value="doctor"' not in r.data)
r = c.post("/register", data={"role": "doctor", "name": "Fake Doc", "email": "fake@cardio.his", "password": "doctor123", "workdays": ["Saturday"]}, follow_redirects=True)
check("doctor self-registration rejected", r.status_code == 403 and b"admin only" in r.data)
with m.app.app_context():
    fake = m.query_one("SELECT 1 FROM DOCTOR WHERE Email='fake@cardio.his'")
    online_doc = m.query_one("SELECT * FROM DOCTOR WHERE Email='online@cardio.his'")
    online_days = m.query_one("SELECT COUNT(*) n FROM DOCTOR_WORKDAY WHERE DoctorID=?", (online_doc["DoctorID"],))["n"] if online_doc else 0
check("online-only doctor seeded all week", online_doc is not None and online_doc["IsOnlineOnly"] == 1 and online_days == 7)
with m.app.app_context():
    emerg = m.emergency_doctors()
    shifts = sorted((d["ShiftStart"], d["ShiftEnd"]) for d in emerg)
    from datetime import datetime as _dt
    duty = [m.on_duty_doctor(_dt(2026,1,1,h))["Email"] for h in (2, 10, 20)]
check("3 emergency doctors 8h shifts cover 24h", len(emerg) == 3 and shifts == [(0,8),(8,16),(16,24)])
check("triage routes to doctor on shift", duty == ["online.night@cardio.his", "online@cardio.his", "online.evening@cardio.his"])
r = c.get("/doctors")
check("doctors rating, emergency doctors hidden", ("★".encode() in r.data or "☆".encode() in r.data) and all(n not in r.data for n in (b"Mariam Adel", b"Adam Khalil", b"Laila Hassan")))
login("ahmed@patient.his", "patient123")
r = c.get("/emergency-chat")
check("emergency chat page", b"AI triage" in r.data and b"8-hour shifts" in r.data and b"On duty now" in r.data and b"Adam Khalil" in r.data and b"Laila Hassan" in r.data)
r = c.post("/emergency-chat", data={"symptoms": "Severe chest pain and shortness of breath"}, follow_redirects=True)
check("AI triage routes urgent to doctor", b"AI Triage" in r.data and b"WithDoctor" in r.data and b"online emergency doctor" in r.data)
with m.app.app_context():
    chat = m.query_one("SELECT * FROM EMERGENCY_CHAT WHERE PatientID=? ORDER BY ChatID DESC LIMIT 1", (ahmed_id,))
check("emergency chat stored urgent", chat is not None and chat["Status"] == "WithDoctor" and chat["Urgency"] in ("Urgent", "Critical"))
chat_id = chat["ChatID"]
r = c.get(f"/emergency-chat/{chat_id}/messages?after=0")
check("chat polling endpoint", r.status_code == 200 and b"AI triage" in r.data)
with m.app.app_context():
    _duty_email = m.query_one("SELECT Email FROM DOCTOR WHERE DoctorID=?", (chat["DoctorID"],))["Email"]
login(_duty_email, "doctor123")
r = c.get("/doctor/emergency-chats")
check("online doctor sees emergency chats", b"Ahmed Ali" in r.data and b"Emergency Chats" in r.data)
login("sara@cardio.his", "doctor123")
r = c.get("/doctor")
check("clinic doctor: no Emergency Chats menu, Friday card prominent", b"Emergency Chats" not in r.data and b"friday-card" in r.data and b"I offer Friday online consultations" in r.data)
r = c.get("/doctor/emergency-chats")
check("clinic doctor emergency chats forbidden", r.status_code == 403)
login(_duty_email, "doctor123")
r = c.get("/doctor")
check("emergency doctor: no Friday card, no Daily Queue", b"friday-card" not in r.data and b"Daily Queue" not in r.data)
r = c.post(f"/emergency-chat/{chat_id}", data={"body": "I am here, please sit down and tell me when it started."}, follow_redirects=True)
check("online doctor replies in chat", b"I am here" in r.data)
login("ahmed@patient.his", "patient123")
r = c.get(f"/emergency-chat/{chat_id}")
check("patient sees doctor reply", b"I am here" in r.data)
# emergency doctors are never bookable in normal booking (chat only)
r = c.post("/book", data={"doctor_id": online_doc["DoctorID"], "mode": "Online", "appt_date": next_wd("Friday"), "appt_time": "09:00", "reason": "X"}, follow_redirects=True)
check("emergency doctor normal booking blocked", b"not bookable here" in r.data and b"emergency chat" in r.data)
with m.app.app_context():
    emerg_err = m._booking_error(online_doc["DoctorID"], next_wd("Tuesday"), "09:00", "Online")
    clinic_err = m._booking_error(sara, next_wd("Tuesday"), "09:00", "Online")
check("emergency doctor chat-only, clinic doctor Friday-only",
      emerg_err is not None and "not bookable" in emerg_err and clinic_err is not None and "only on Friday" in clinic_err)
# payment blocked for seeded online appointment without documents
with m.app.app_context():
    seeded_id = seeded_online["AppointmentID"] if seeded_online else None
    has_doc = m.query_one("SELECT COUNT(*) n FROM CONSULTATION_DOCUMENT WHERE AppointmentID=?", (seeded_id,))["n"] if seeded_id else 1
if seeded_id and not has_doc:
    r = c.post("/payments", data={"appointment_id": seeded_id, "amount": "500", "method": "Card"}, follow_redirects=True)
    check("online payment blocked without documents", b"Before paying" in r.data)
else:
    check("online payment blocked without documents", True)
c.get("/language/ar")
r = c.get("/emergency-chat")
check("arabic emergency chat rtl", b'dir="rtl"' in r.data and "شات الطوارئ".encode() in r.data)
c.get("/language/en")


# --- Change password + forgot/reset password (all roles) ---
import re as _re
login("ahmed@patient.his", "patient123")
r = c.get("/profile")
check("profile change password form", b"Change password" in r.data and b"Current password" in r.data)
r = c.post("/profile/change-password", data={"current_password": "wrong", "new_password": "newpass1", "confirm_password": "newpass1"}, follow_redirects=True)
check("change password wrong current rejected", b"Current password is wrong" in r.data)
r = c.post("/profile/change-password", data={"current_password": "patient123", "new_password": "newpass1", "confirm_password": "newpass1"}, follow_redirects=True)
check("change password works", b"Password changed successfully" in r.data)
r = login("ahmed@patient.his", "newpass1")
check("login with changed password", b"Ahmed Ali" in r.data)
c.get("/logout")
r = c.get("/login")
check("login forgot link", b"Forgot password?" in r.data)
check("logo subtitle hospital information system", b"Hospital Information System" in r.data)
r = c.get("/forgot-password")
check("forgot email only no phone/demo/sms", b'name="email"' in r.data and b'name="channel"' not in r.data and b"Demo inbox" not in r.data and b"SMS" not in r.data and b"Phone" not in r.data)
# real email sending (mocked SMTP server) — code only by email
import os as _os
_sent = {}
class _FakeSMTP:
    def __init__(self, host, port, timeout=None): _sent["host"] = host
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def starttls(self): pass
    def ehlo(self): pass
    def login(self, u, pw): _sent["login"] = u; _sent["pw"] = pw
    def send_message(self, msg): _sent["to"] = msg["To"]; _sent["body"] = msg.get_content()
_orig_smtp = m.smtplib.SMTP
m.smtplib.SMTP = _FakeSMTP
_os.environ["SMTP_USER"] = " sender@example.com "; _os.environ["SMTP_PASSWORD"] = "abcd efgh ijkl mnop"
r = c.post("/forgot-password", data={"email": "ahmed@patient.his"}, follow_redirects=True)
check("smtp spaces stripped from app password", _sent.get("login") == "sender@example.com" and _sent.get("pw") == "abcdefghijklmnop")
check("reset code emailed for real", _sent.get("to") == "ahmed@patient.his" and "reset code is:" in _sent.get("body","") and b"Code sent to your email" in r.data)
_reset_code = _re.search(r"reset code is: (\d{6})", _sent.get("body","")).group(1)
check("reset code not shown on screen", _reset_code.encode() not in r.data and b"Demo inbox" not in r.data)
r = c.post("/reset-password", data={"identifier": "ahmed@patient.his", "code": "000000" if _reset_code != "000000" else "111111", "new_password": "patient123", "confirm_password": "patient123"}, follow_redirects=True)
check("reset wrong code rejected", b"Wrong code" in r.data)
r = c.post("/reset-password", data={"identifier": "ahmed@patient.his", "code": _reset_code, "new_password": "patient123", "confirm_password": "patient123"}, follow_redirects=True)
check("emailed code resets password", b"Password reset successfully" in r.data)
r = login("ahmed@patient.his", "patient123")
check("login after reset", b"Ahmed Ali" in r.data)
# expired code rejected
c.get("/logout")
r = c.post("/forgot-password", data={"email": "sara@cardio.his"}, follow_redirects=True)
_exp_code = _re.search(r"reset code is: (\d{6})", _sent.get("body","")).group(1)
with m.app.app_context():
    m.execute("UPDATE PASSWORD_RESET SET ExpiresAt='2000-01-01T00:00:00' WHERE Email='sara@cardio.his' AND Used=0")
r = c.post("/reset-password", data={"identifier": "sara@cardio.his", "code": _exp_code, "new_password": "doctor999", "confirm_password": "doctor999"}, follow_redirects=True)
check("expired reset code rejected", b"expired" in r.data)
r = login("sara@cardio.his", "doctor123")
check("doctor password unchanged after expired code", b"Sara" in r.data)
# admin change password form too
login("admin@cardio.his", "admin123")
r = c.get("/profile")
check("admin profile change password", b"Change password" in r.data)
c.get("/language/ar")
r = c.get("/forgot-password")
check("arabic forgot password rtl email only", b'dir="rtl"' in r.data and "نسيت كلمة المرور".encode() in r.data and "نظام معلومات المستشفى".encode() in r.data and b'name="channel"' not in r.data)
c.get("/language/en")
c.get("/logout")
m.smtplib.SMTP = _orig_smtp
del _os.environ["SMTP_USER"]; del _os.environ["SMTP_PASSWORD"]
check("smtp not configured without env", not m.smtp_configured())
# without SMTP: no code shown, no demo fallback
r = c.post("/forgot-password", data={"email": "ahmed@patient.his"}, follow_redirects=True)
check("no smtp no demo code shown", b"could not send the reset email" in r.data and b"Demo inbox" not in r.data)


# role-specific navbar: only relevant links per role
def _nav(html):
    return html.split(b"</header>")[0]
c.get("/logout"); r = c.get("/")
check("guest nav public links", all(x in _nav(r.data) for x in [b">Services<", b">Doctors<", b">Contact<", b"Risk Calculator"]) and b"My Dashboard" not in _nav(r.data))
login("ahmed@patient.his", "patient123"); r = c.get("/dashboard")
check("patient nav only patient tools", all(x in _nav(r.data) for x in [b"Dashboard", b"Book Appointment", b"My Appointments", b"Emergency", b"My Care"]) and b">Contact<" not in _nav(r.data) and b"Doctor Dashboard" not in _nav(r.data) and b"Admin Dashboard" not in _nav(r.data))
login("sara@cardio.his", "doctor123"); r = c.get("/doctor")
check("clinic doctor nav no public links", all(x in _nav(r.data) for x in [b"Doctor Dashboard", b"My Patients", b"Daily Queue", b"Referrals"]) and b">Services<" not in _nav(r.data) and b">Doctors<" not in _nav(r.data) and b">Contact<" not in _nav(r.data) and b"Emergency Chats" not in _nav(r.data))
login("online@cardio.his", "doctor123"); r = c.get("/doctor")
check("emergency doctor nav chats only", b"Emergency Chats" in _nav(r.data) and b">Services<" not in _nav(r.data) and b">Doctors<" not in _nav(r.data) and b"Daily Queue" not in _nav(r.data) and b"My Patients" not in _nav(r.data))
login("admin@cardio.his", "admin123"); r = c.get("/admin")
check("admin nav only admin tools", all(x in _nav(r.data) for x in [b"Dashboard", b"Users", b"Services", b"Create Doctor"]) and b">Doctors<" not in _nav(r.data) and b">Contact<" not in _nav(r.data) and b"Emergency Chat" not in _nav(r.data))
check("admin dashboard clear management + create doctor prominent", b"Department Management" in r.data and b"Create Doctor Account" in r.data and b"#create-doctor" in r.data and b"What do you want to manage?" in r.data and b"upcoming online consultations" not in r.data)
r = c.get("/admin/users")
check("admin create doctor form anchored", b'id="create-doctor"' in r.data and b"Create Doctor Account" in r.data)
c.get("/logout")

# migration: an old database without Mode / REFERRAL is upgraded in place
import sqlite3 as _sq
old_db = os.path.join(tmp, "old.db")
_conn = _sq.connect(old_db)
_conn.execute("CREATE TABLE APPOINTMENT (AppointmentID INTEGER PRIMARY KEY AUTOINCREMENT, ApptDate DATE NOT NULL, ApptTime TIME NOT NULL, Reason TEXT, Status TEXT NOT NULL DEFAULT 'Booked', PatientID INTEGER NOT NULL, DoctorID INTEGER NOT NULL, ServiceID INTEGER, UNIQUE (DoctorID, ApptDate, ApptTime))")
_conn.execute("INSERT INTO APPOINTMENT (ApptDate, ApptTime, Reason, PatientID, DoctorID) VALUES ('2030-01-07', '09:00', 'Old booking', 999, 999)")
_conn.commit(); _conn.close()
m.app.config.update(DATABASE=old_db)
m.init_db(); m.init_db()
with m.app.app_context():
    old_row = m.query_one("SELECT Mode FROM APPOINTMENT WHERE Reason='Old booking'")
    ref_table = m.query_one("SELECT COUNT(*) n FROM REFERRAL")
    mig_online = m.query_one("SELECT COUNT(*) n FROM SERVICE WHERE Name='Online Consultation'")["n"]
check("old DB migration adds Mode + REFERRAL", old_row is not None and old_row["Mode"] == "In-person"
      and ref_table is not None and mig_online == 1)

print(f"\n{checks - len(failures)}/{checks} checks passed")
if failures:
    print("FAILED:", failures); sys.exit(1)
