-- ============================================================
-- Cardiology HIS - 03_queries.sql
-- The main SELECT queries the app really runs (copied from
-- app.py). ? in the app = a value sent safely as a parameter;
-- here example values are written in so each query can run
-- as-is in PostgreSQL / Supabase SQL Editor.
-- ============================================================

-- 1) Login: find the account by email -------------------------
SELECT * FROM PATIENT WHERE Email = 'ahmed@patient.his';
SELECT * FROM DOCTOR  WHERE Email = 'sara@cardio.his';
SELECT * FROM ADMIN   WHERE Email = 'admin@cardio.his';

-- 2) Doctors page: doctors + working days + average rating ---
SELECT d.*,
       string_agg(w.WorkDay, ', ') AS WorkDays,
       (SELECT ROUND(AVG(Rating), 1) FROM DOCTOR_REVIEW r
         WHERE r.DoctorID = d.DoctorID) AS AvgRating,
       (SELECT COUNT(*) FROM DOCTOR_REVIEW r
         WHERE r.DoctorID = d.DoctorID) AS ReviewCount
FROM DOCTOR d
LEFT JOIN DOCTOR_WORKDAY w ON w.DoctorID = d.DoctorID
GROUP BY d.DoctorID
ORDER BY d.FullName;

-- 3) Services catalogue + category counts ---------------------
SELECT * FROM SERVICE WHERE IsActive = 1 ORDER BY Category, Name;
SELECT Category, COUNT(*) AS Total FROM SERVICE
WHERE IsActive = 1 GROUP BY Category ORDER BY Category;

-- 4) Booking checks -------------------------------------------
-- Does this doctor work on that weekday?
SELECT 1 FROM DOCTOR_WORKDAY WHERE DoctorID = 1 AND WorkDay = 'Saturday';
-- Which slots are already taken for this doctor?
-- (together with UNIQUE(DoctorID, ApptDate, ApptTime) this
--  prevents double booking)
SELECT ApptDate, ApptTime FROM APPOINTMENT
WHERE DoctorID = 1 AND Status = 'Booked';

-- 5) Patient: my appointments with doctor + service names -----
SELECT a.*, d.FullName AS DoctorName, s.Name AS ServiceName
FROM APPOINTMENT a
JOIN DOCTOR d ON d.DoctorID = a.DoctorID
LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID
WHERE a.PatientID = 1
ORDER BY a.ApptDate DESC, a.ApptTime;

-- 6) Patient records: visits, tests, prescriptions, payments --
SELECT v.*, d.FullName AS DoctorName FROM VISIT v
JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID
JOIN DOCTOR d ON d.DoctorID = a.DoctorID
WHERE a.PatientID = 1 ORDER BY v.VisitDate DESC;

SELECT t.* FROM TEST t
JOIN VISIT v ON v.VisitID = t.VisitID
JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID
WHERE a.PatientID = 1 ORDER BY t.OrderDate DESC;

SELECT p.* FROM PRESCRIPTION p
JOIN VISIT v ON v.VisitID = p.VisitID
JOIN APPOINTMENT a ON a.AppointmentID = v.AppointmentID
WHERE a.PatientID = 1 ORDER BY p.PrescriptionID DESC;

SELECT * FROM PAYMENT WHERE PatientID = 1 ORDER BY PaymentDate DESC;

-- 7) Doctor daily queue: today's patients in time order -------
SELECT a.*, p.FullName AS PatientName, s.Name AS ServiceName
FROM APPOINTMENT a
JOIN PATIENT p ON p.PatientID = a.PatientID
LEFT JOIN SERVICE s ON s.ServiceID = a.ServiceID
WHERE a.DoctorID = 1 AND a.ApptDate = CURRENT_DATE::text
  AND a.Status <> 'Cancelled'
ORDER BY a.ApptTime;

-- 8) Doctor's patients with appointment counts ----------------
SELECT p.*, COUNT(a.AppointmentID) AS TotalAppointments
FROM PATIENT p
JOIN APPOINTMENT a ON a.PatientID = p.PatientID
WHERE a.DoctorID = 1
GROUP BY p.PatientID
ORDER BY p.FullName;

-- 9) Referrals list (doctor / admin) ---------------------------
SELECT r.*, p.FullName AS PatientName, d.FullName AS DoctorName
FROM REFERRAL r
JOIN PATIENT p ON p.PatientID = r.PatientID
JOIN DOCTOR d ON d.DoctorID = r.DoctorID
ORDER BY r.ReferralDate DESC;
SELECT COUNT(*) FROM REFERRAL WHERE Status IN ('Pending', 'Accepted');

-- 10) Admin dashboard statistics -------------------------------
SELECT COUNT(*) FROM PATIENT;
SELECT COUNT(*) FROM DOCTOR;
SELECT COUNT(*) FROM APPOINTMENT;
SELECT COUNT(*) FROM VISIT;
SELECT COALESCE(SUM(Amount), 0) AS Revenue FROM PAYMENT WHERE Status = 'Paid';

-- Charts: appointments by status / by day / per doctor
SELECT Status, COUNT(*) AS Total FROM APPOINTMENT GROUP BY Status;
SELECT ApptDate, COUNT(*) AS Total FROM APPOINTMENT
GROUP BY ApptDate ORDER BY ApptDate;
SELECT d.FullName, COUNT(a.AppointmentID) AS Total
FROM DOCTOR d LEFT JOIN APPOINTMENT a ON a.DoctorID = d.DoctorID
GROUP BY d.DoctorID ORDER BY Total DESC;

-- Revenue per month (substr = first 7 chars 'YYYY-MM')
SELECT substr(PaymentDate, 1, 7) AS Month, SUM(Amount) AS Total
FROM PAYMENT WHERE Status = 'Paid'
GROUP BY Month ORDER BY Month;

-- Tests per type + busiest appointment hours
SELECT TestType, COUNT(*) AS Total FROM TEST
GROUP BY TestType ORDER BY Total DESC;
SELECT substr(ApptTime, 1, 2) AS Hour, COUNT(*) AS Total
FROM APPOINTMENT GROUP BY Hour ORDER BY Hour;

-- 11) Notifications: unread count for the bell -----------------
SELECT COUNT(*) FROM NOTIFICATION
WHERE Role = 'patient' AND UserID = 1 AND IsRead = 0;
