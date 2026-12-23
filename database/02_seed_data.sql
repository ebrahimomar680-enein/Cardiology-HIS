-- ============================================================
-- Cardiology HIS - 02_seed_data.sql
-- Demo data INSERTs, taken from seed_demo_data() in the app.
-- The app runs the same inserts automatically on start-up
-- (idempotent: ON CONFLICT DO NOTHING = insert only if absent,
-- the PostgreSQL form of SQLite's INSERT OR IGNORE).
-- Passwords below are placeholders: the app stores a secure
-- HASH of the password, never the plain text.
-- Run after 01_schema.sql.
-- ============================================================

-- Services price list (13 services) --------------------------
INSERT INTO SERVICE (Name, Category, Description, Price, DurationMinutes, Preparation) VALUES
('Cardiology Consultation', 'Consultation', 'Full assessment by a consultant cardiologist with ECG review.', 750, 30, 'Bring previous reports and your medication list.'),
('ECG (Electrocardiogram)', 'Diagnostics', '12-lead resting ECG recording and interpretation.', 300, 15, 'No preparation needed. Wear a loose top.'),
('Echocardiography (Echo)', 'Imaging', 'Ultrasound of the heart: chambers, valves and pumping function.', 1000, 40, 'No fasting needed.'),
('Stress ECG (Exercise Test)', 'Diagnostics', 'ECG and blood pressure monitored while walking on a treadmill.', 1100, 45, 'Light meal only; wear sports shoes. Ask us about beta-blockers.'),
('24-Hour Holter Monitor', 'Monitoring', 'Continuous ECG recording for 24 hours to catch rhythm problems.', 1200, 20, 'Shower before fitting; keep a symptom diary.'),
('24-Hour Blood Pressure Monitor', 'Monitoring', 'Automatic blood pressure readings day and night (ABPM).', 900, 15, 'Wear a short-sleeved top; keep your arm still during readings.'),
('Coronary CT Angiography', 'Imaging', 'CT scan of the coronary arteries with contrast dye.', 3500, 30, 'Fast 4 hours. Tell us about kidney problems or dye allergy.'),
('Cardiac MRI', 'Imaging', 'Detailed magnetic resonance imaging of heart muscle and valves.', 5500, 60, 'Remove all metal. Tell us about pacemakers or implants.'),
('Lipid Profile Blood Test', 'Laboratory', 'Cholesterol, LDL, HDL and triglycerides.', 300, 10, 'Fast 9-12 hours (water is allowed).'),
('Troponin Blood Test', 'Laboratory', 'Heart-muscle injury marker used in chest-pain assessment.', 450, 10, 'No preparation needed.'),
('BNP Blood Test', 'Laboratory', 'B-type natriuretic peptide, a heart-failure marker.', 900, 10, 'No preparation needed.'),
('Pacemaker / ICD Check', 'Monitoring', 'Device interrogation, battery and lead check, reprogramming if needed.', 750, 30, 'Bring your device ID card.'),
('Online Consultation', 'Consultation', 'Video consultation with a cardiologist from home on Friday only, with doctors who opted in to Friday online clinics. On all other days, clinic doctors are in-person only.', 500, 30, 'You need a phone or computer with a camera and internet.')
ON CONFLICT DO NOTHING;

-- Demo admin --------------------------------------------------
INSERT INTO ADMIN (FullName, Email, Password)
VALUES ('System Admin', 'admin@cardio.his', '<hashed password>')
ON CONFLICT (Email) DO NOTHING;

-- Doctors (AdminID = the admin who created them) -------------
INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email, Password, ClinicRoom, AdminID)
SELECT 'Dr. Sara Adel', 'Interventional Cardiology', '01000000001', 'sara@cardio.his', '<hashed password>', 'Room 201', AdminID FROM ADMIN WHERE Email = 'admin@cardio.his'
ON CONFLICT (Email) DO NOTHING;
INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email, Password, ClinicRoom, AdminID)
SELECT 'Dr. Karim Nasser', 'Electrophysiology', '01000000002', 'karim@cardio.his', '<hashed password>', 'Room 202', AdminID FROM ADMIN WHERE Email = 'admin@cardio.his'
ON CONFLICT (Email) DO NOTHING;
INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email, Password, ClinicRoom, AdminID)
SELECT 'Dr. Heba Samir', 'Echocardiography & Imaging', '01000000003', 'heba@cardio.his', '<hashed password>', 'Room 203', AdminID FROM ADMIN WHERE Email = 'admin@cardio.his'
ON CONFLICT (Email) DO NOTHING;
INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email, Password, ClinicRoom, AdminID)
SELECT 'Dr. Omar Farouk', 'Heart Failure', '01000000004', 'omar.farouk@cardio.his', '<hashed password>', 'Room 204', AdminID FROM ADMIN WHERE Email = 'admin@cardio.his'
ON CONFLICT (Email) DO NOTHING;
INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email, Password, ClinicRoom, AdminID)
SELECT 'Dr. Nour ElDin', 'Preventive Cardiology', '01000000005', 'nour@cardio.his', '<hashed password>', 'Room 205', AdminID FROM ADMIN WHERE Email = 'admin@cardio.his'
ON CONFLICT (Email) DO NOTHING;

-- Emergency online doctors: 3 doctors, 8-hour shifts, 24h cover --
INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email, Password, ClinicRoom, IsOnlineOnly, ShiftStart, ShiftEnd, AdminID)
SELECT 'Dr. Adam Khalil', 'Online Emergency Cardiology', '01000000007', 'online.night@cardio.his', '<hashed password>', 'Online only', 1, 0, 8, AdminID FROM ADMIN WHERE Email = 'admin@cardio.his'
ON CONFLICT (Email) DO NOTHING;
INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email, Password, ClinicRoom, IsOnlineOnly, ShiftStart, ShiftEnd, AdminID)
SELECT 'Dr. Mariam Adel', 'Online Emergency Cardiology', '01000000006', 'online@cardio.his', '<hashed password>', 'Online only', 1, 8, 16, AdminID FROM ADMIN WHERE Email = 'admin@cardio.his'
ON CONFLICT (Email) DO NOTHING;
INSERT INTO DOCTOR (FullName, SubSpecialty, Phone, Email, Password, ClinicRoom, IsOnlineOnly, ShiftStart, ShiftEnd, AdminID)
SELECT 'Dr. Laila Hassan', 'Online Emergency Cardiology', '01000000008', 'online.evening@cardio.his', '<hashed password>', 'Online only', 1, 16, 24, AdminID FROM ADMIN WHERE Email = 'admin@cardio.his'
ON CONFLICT (Email) DO NOTHING;

-- Doctor working days (multivalued attribute -> own table) ---
INSERT INTO DOCTOR_WORKDAY (DoctorID, WorkDay)
SELECT DoctorID, 'Saturday' FROM DOCTOR WHERE Email = 'sara@cardio.his' ON CONFLICT DO NOTHING;
INSERT INTO DOCTOR_WORKDAY (DoctorID, WorkDay)
SELECT DoctorID, 'Monday' FROM DOCTOR WHERE Email = 'sara@cardio.his' ON CONFLICT DO NOTHING;
INSERT INTO DOCTOR_WORKDAY (DoctorID, WorkDay)
SELECT DoctorID, 'Wednesday' FROM DOCTOR WHERE Email = 'sara@cardio.his' ON CONFLICT DO NOTHING;
INSERT INTO DOCTOR_WORKDAY (DoctorID, WorkDay)
SELECT DoctorID, 'Sunday' FROM DOCTOR WHERE Email = 'karim@cardio.his' ON CONFLICT DO NOTHING;
INSERT INTO DOCTOR_WORKDAY (DoctorID, WorkDay)
SELECT DoctorID, 'Tuesday' FROM DOCTOR WHERE Email = 'karim@cardio.his' ON CONFLICT DO NOTHING;
INSERT INTO DOCTOR_WORKDAY (DoctorID, WorkDay)
SELECT DoctorID, 'Thursday' FROM DOCTOR WHERE Email = 'karim@cardio.his' ON CONFLICT DO NOTHING;

-- Patients (8 demo patients) ---------------------------------
INSERT INTO PATIENT (FullName, DateOfBirth, Gender, BloodType, Phone, Email, Password) VALUES
('Ahmed Ali', '1990-05-14', 'Male', 'O+', '01100000001', 'ahmed@patient.his', '<hashed password>'),
('Mona Hassan', '1985-09-02', 'Female', 'A+', '01100000002', 'mona@patient.his', '<hashed password>'),
('Youssef Ibrahim', '1978-11-30', 'Male', 'B+', '01100000003', 'youssef@patient.his', '<hashed password>'),
('Fatma Khalil', '1969-03-21', 'Female', 'AB+', '01100000004', 'fatma@patient.his', '<hashed password>'),
('Mahmoud Reda', '2001-07-08', 'Male', 'A-', '01100000005', 'mahmoud@patient.his', '<hashed password>'),
('Salma Adel', '1995-12-01', 'Female', 'O-', '01100000006', 'salma@patient.his', '<hashed password>'),
('Tarek Aziz', '1960-06-17', 'Male', 'B-', '01100000007', 'tarek@patient.his', '<hashed password>'),
('Dina Sherif', '1988-04-25', 'Female', 'AB-', '01100000008', 'dina@patient.his', '<hashed password>')
ON CONFLICT (Email) DO NOTHING;

-- Sample clinical activity (dates are relative in the app;
-- fixed example dates are used here) -------------------------
-- Completed appointment: Ahmed with Dr. Sara
INSERT INTO APPOINTMENT (ApptDate, ApptTime, Reason, Status, PatientID, DoctorID, ServiceID)
SELECT '2026-12-12', '10:00', 'Chest pain follow-up', 'Completed', p.PatientID, d.DoctorID, s.ServiceID
FROM PATIENT p, DOCTOR d, SERVICE s
WHERE p.Email = 'ahmed@patient.his' AND d.Email = 'sara@cardio.his' AND s.Name = 'Cardiology Consultation'
ON CONFLICT (DoctorID, ApptDate, ApptTime) DO NOTHING;

-- Its visit (diagnosis + vitals), tests, prescriptions, payment
INSERT INTO VISIT (VisitDate, Diagnosis, BPSystolic, BPDiastolic, HeartRate, Notes, AppointmentID)
SELECT '2026-12-12', 'Stable angina', 130, 85, 78, 'Continue medication, review in one month.', a.AppointmentID
FROM APPOINTMENT a JOIN PATIENT p ON p.PatientID = a.PatientID
WHERE p.Email = 'ahmed@patient.his' AND a.Status = 'Completed'
ON CONFLICT (AppointmentID) DO NOTHING;

INSERT INTO TEST (TestType, OrderDate, ResultDate, ResultSummary, ScanFilePath, VisitID)
SELECT 'ECG', '2026-12-12', '2026-12-12', 'Normal sinus rhythm, no ischaemic changes.', 'uploads/seed_ecg_ahmed.svg', v.VisitID
FROM VISIT v JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID
JOIN PATIENT p ON p.PatientID = a.PatientID WHERE p.Email = 'ahmed@patient.his';

INSERT INTO PRESCRIPTION (Medication, Dosage, Frequency, DurationDays, VisitID)
SELECT 'Aspirin', '75 mg', 'Once daily', 30, v.VisitID
FROM VISIT v JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID
JOIN PATIENT p ON p.PatientID = a.PatientID WHERE p.Email = 'ahmed@patient.his';

INSERT INTO PAYMENT (Amount, Method, PaymentDate, Status, PatientID, AppointmentID)
SELECT 600, 'Card', '2026-12-12', 'Paid', p.PatientID, a.AppointmentID
FROM APPOINTMENT a JOIN PATIENT p ON p.PatientID = a.PatientID
WHERE p.Email = 'ahmed@patient.his' AND a.Status = 'Completed';

-- Example hospital referral: Ahmed -> National Heart Institute
INSERT INTO REFERRAL (PatientID, DoctorID, HospitalName, Reason, Urgency, Status, Notes, ReferralDate)
SELECT p.PatientID, d.DoctorID, 'National Heart Institute',
       'Advanced heart failure assessment and possible catheterisation review.',
       'Urgent', 'Pending', 'Please review echo and BNP results before the transfer.', '2026-12-19'
FROM PATIENT p, DOCTOR d
WHERE p.Email = 'ahmed@patient.his' AND d.Email = 'sara@cardio.his';
