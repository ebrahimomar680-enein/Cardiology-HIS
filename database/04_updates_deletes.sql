-- ============================================================
-- Cardiology HIS - 04_updates_deletes.sql
-- INSERT / UPDATE / DELETE statements the app really runs
-- (copied from app.py; ? parameters replaced by examples).
-- NOTE: do not run this whole file on the live database -
-- it is a reference of the statements, each one is run by
-- the app only when the user does that action.
-- ============================================================

-- INSERT: new patient registration -----------------------------
INSERT INTO PATIENT (FullName, DateOfBirth, Gender, BloodType, Phone, Email, Password)
VALUES ('New Patient', '2000-01-01', 'Male', 'O+', '01000000000',
        'new@patient.his', '<hashed password>');

-- INSERT: book an appointment (UNIQUE rule stops double booking)
INSERT INTO APPOINTMENT (ApptDate, ApptTime, Reason, Mode, PatientID, DoctorID, ServiceID)
VALUES ('2026-12-21', '10:00', 'Regular check-up', 'In-person', 1, 1, 1);

-- INSERT: record a visit (completes the appointment) -----------
INSERT INTO VISIT (VisitDate, Diagnosis, BPSystolic, BPDiastolic, HeartRate, Notes, AppointmentID)
VALUES ('2026-12-21', 'Stable angina', 130, 85, 78, 'Review in one month.', 1);
UPDATE APPOINTMENT SET Status = 'Completed', QueueStatus = 'Done'
WHERE AppointmentID = 1;

-- INSERT: order a test / write a prescription ------------------
INSERT INTO TEST (TestType, OrderDate, VisitID) VALUES ('ECG', '2026-12-21', 1);
INSERT INTO PRESCRIPTION (Medication, Dosage, Frequency, DurationDays, VisitID)
VALUES ('Aspirin', '75 mg', 'Once daily', 30, 1);

-- INSERT: pay for an appointment --------------------------------
INSERT INTO PAYMENT (Amount, Method, PaymentDate, Status, PatientID, AppointmentID)
VALUES (600, 'Card', '2026-12-21', 'Paid', 1, 1);

-- INSERT: hospital referral / transfer --------------------------
INSERT INTO REFERRAL (PatientID, DoctorID, HospitalName, Reason, Urgency, Status, Notes, ReferralDate)
VALUES (1, 1, 'National Heart Institute', 'Advanced heart failure assessment.',
        'Urgent', 'Pending', 'Review echo first.', '2026-12-21');

-- INSERT: mark a medication dose as taken -----------------------
INSERT INTO MEDICATION_LOG (PatientID, PrescriptionID, DoseDate, DoseSlot)
VALUES (1, 1, '2026-12-21', 'Morning')
ON CONFLICT (PrescriptionID, DoseDate, DoseSlot) DO NOTHING;

-- INSERT: rate the doctor after a visit (one review per visit;
-- rating again updates the same row) ----------------------------
INSERT INTO DOCTOR_REVIEW (PatientID, DoctorID, VisitID, Rating, Comment)
VALUES (1, 1, 1, 5, 'Very clear explanation.')
ON CONFLICT (VisitID) DO UPDATE
SET Rating = EXCLUDED.Rating, Comment = EXCLUDED.Comment;

-- UPDATE: cancel / reschedule an appointment --------------------
UPDATE APPOINTMENT SET Status = 'Cancelled' WHERE AppointmentID = 1;
UPDATE APPOINTMENT SET ApptDate = '2026-12-22', ApptTime = '11:00'
WHERE AppointmentID = 1;

-- UPDATE: doctor queue (Waiting -> In Visit -> Done) ------------
UPDATE APPOINTMENT SET QueueStatus = 'In Visit'
WHERE AppointmentID = 1 AND DoctorID = 1;

-- UPDATE: referral status (Pending -> Accepted -> Completed) ----
UPDATE REFERRAL SET Status = 'Accepted', UpdatedAt = '2026-12-21 10:00:00'
WHERE ReferralID = 1;

-- UPDATE: admin changes a payment status ------------------------
UPDATE PAYMENT SET Status = 'Paid' WHERE PaymentID = 1;

-- UPDATE: deactivate a service instead of deleting it
-- (old appointments keep their history) --------------------------
UPDATE SERVICE SET IsActive = 0 WHERE ServiceID = 1;

-- UPDATE: mark notifications as read ----------------------------
UPDATE NOTIFICATION SET IsRead = 1 WHERE Role = 'patient' AND UserID = 1;

-- DELETE: un-mark a dose / remove a favourite -------------------
DELETE FROM MEDICATION_LOG WHERE LogID = 1;
DELETE FROM FAVOURITE WHERE PatientID = 1 AND ServiceID = 1;

-- DELETE: safe user deletion by admin (only when the user has
-- no clinical history; links are cleared first) ------------------
UPDATE CONTACT_MESSAGE SET PatientID = NULL WHERE PatientID = 1;
DELETE FROM FAVOURITE WHERE PatientID = 1;
DELETE FROM PATIENT WHERE PatientID = 1;
