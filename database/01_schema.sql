-- ============================================================
-- Cardiology HIS - 01_schema.sql
-- Table definitions (DDL): 20 tables, primary keys, foreign
-- keys, UNIQUE and CHECK constraints.
-- This is the PostgreSQL version of schema.sql (the file the
-- app runs at start-up; SERIAL = auto-numbered primary key).
-- Run this first on an empty PostgreSQL / Supabase database.
-- ============================================================


CREATE TABLE IF NOT EXISTS ADMIN (
    AdminID SERIAL PRIMARY KEY,
    FullName TEXT NOT NULL,
    Email TEXT NOT NULL UNIQUE,
    Password TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS PATIENT (
    PatientID SERIAL PRIMARY KEY,
    FullName TEXT NOT NULL,
    DateOfBirth TEXT NOT NULL,
    Gender TEXT NOT NULL CHECK (Gender IN ('Male','Female')),
    BloodType TEXT NOT NULL CHECK (BloodType IN ('A+','A-','B+','B-','AB+','AB-','O+','O-')),
    Phone TEXT,
    Email TEXT NOT NULL UNIQUE,
    Password TEXT NOT NULL,
    Allergies TEXT,
    Conditions TEXT,
    EmergencyContactName TEXT,
    EmergencyContactPhone TEXT,
    InsuranceCompany TEXT,
    InsuranceMemberNo TEXT,
    InsuranceCoverage REAL
);

CREATE TABLE IF NOT EXISTS DOCTOR (
    DoctorID SERIAL PRIMARY KEY,
    FullName TEXT NOT NULL,
    SubSpecialty TEXT,
    Phone TEXT,
    Email TEXT NOT NULL UNIQUE,
    Password TEXT NOT NULL,
    ClinicRoom TEXT,
    IsOnlineOnly INTEGER NOT NULL DEFAULT 0,
    -- 1 = doctor opted in to Friday online consultations (Friday is their day off otherwise)
    FridayOnline INTEGER NOT NULL DEFAULT 0,
    -- Emergency shift (Cairo hours 0-24): 0-8, 8-16, 16-24 rotation
    ShiftStart INTEGER,
    ShiftEnd INTEGER,
    AdminID INTEGER REFERENCES ADMIN(AdminID)
);

CREATE TABLE IF NOT EXISTS DOCTOR_WORKDAY (
    DoctorID INTEGER NOT NULL REFERENCES DOCTOR(DoctorID),
    WorkDay TEXT NOT NULL CHECK (WorkDay IN ('Saturday','Sunday','Monday','Tuesday','Wednesday','Thursday','Friday')),
    PRIMARY KEY (DoctorID, WorkDay)
);

-- v3 additions -------------------------------------------------------
CREATE TABLE IF NOT EXISTS SERVICE (
    ServiceID SERIAL PRIMARY KEY,
    Name TEXT NOT NULL,
    Category TEXT NOT NULL,
    Description TEXT,
    Price REAL NOT NULL CHECK (Price >= 0),
    DurationMinutes INTEGER NOT NULL DEFAULT 30,
    Preparation TEXT,
    IsActive INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS APPOINTMENT (
    AppointmentID SERIAL PRIMARY KEY,
    ApptDate TEXT NOT NULL,
    ApptTime TEXT NOT NULL,
    Reason TEXT,
    Status TEXT NOT NULL DEFAULT 'Booked' CHECK (Status IN ('Booked','Completed','Cancelled')),
    -- 'In-person' = at the clinic, 'Online' = video consultation
    -- (online is the only way to book on Friday, when clinics close).
    Mode TEXT NOT NULL DEFAULT 'In-person'
        CHECK (Mode IN ('In-person','Online')),
    QueueStatus TEXT NOT NULL DEFAULT 'Waiting',
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    DoctorID INTEGER NOT NULL REFERENCES DOCTOR(DoctorID),
    ServiceID INTEGER REFERENCES SERVICE(ServiceID),
    UNIQUE (DoctorID, ApptDate, ApptTime)
);

CREATE TABLE IF NOT EXISTS VISIT (
    VisitID SERIAL PRIMARY KEY,
    VisitDate TEXT NOT NULL,
    Diagnosis TEXT,
    BPSystolic INTEGER,
    BPDiastolic INTEGER,
    HeartRate INTEGER,
    Notes TEXT,
    AppointmentID INTEGER NOT NULL UNIQUE REFERENCES APPOINTMENT(AppointmentID)
);

CREATE TABLE IF NOT EXISTS TEST (
    TestID SERIAL PRIMARY KEY,
    TestType TEXT NOT NULL,
    OrderDate TEXT NOT NULL,
    ResultDate TEXT CHECK (ResultDate IS NULL OR ResultDate >= OrderDate),
    ResultSummary TEXT,
    ScanFilePath TEXT,
    VisitID INTEGER NOT NULL REFERENCES VISIT(VisitID)
);

CREATE TABLE IF NOT EXISTS PRESCRIPTION (
    PrescriptionID SERIAL PRIMARY KEY,
    Medication TEXT NOT NULL,
    Dosage TEXT,
    Frequency TEXT,
    DurationDays INTEGER,
    VisitID INTEGER NOT NULL REFERENCES VISIT(VisitID)
);

CREATE TABLE IF NOT EXISTS PAYMENT (
    PaymentID SERIAL PRIMARY KEY,
    Amount REAL NOT NULL CHECK (Amount >= 0),
    Method TEXT,
    PaymentDate TEXT NOT NULL,
    Status TEXT NOT NULL DEFAULT 'Pending' CHECK (Status IN ('Paid','Pending','Refunded')),
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PATIENTID),
    AppointmentID INTEGER REFERENCES APPOINTMENT(AppointmentID),
    InsuranceCompany TEXT,
    InsuranceMemberNo TEXT,
    CoveragePercent REAL,
    CoveredAmount REAL
);

CREATE TABLE IF NOT EXISTS CONTACT_MESSAGE (
    MessageID SERIAL PRIMARY KEY,
    SenderName TEXT NOT NULL,
    SenderEmail TEXT NOT NULL,
    Subject TEXT,
    MessageBody TEXT NOT NULL,
    SentAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
    PatientID INTEGER REFERENCES PATIENT(PatientID)
);


CREATE TABLE IF NOT EXISTS FAVOURITE (
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    ServiceID INTEGER NOT NULL REFERENCES SERVICE(ServiceID),
    PRIMARY KEY (PatientID, ServiceID)
);

-- v3+ inside features ---------------------------------------------------
CREATE TABLE IF NOT EXISTS HEALTH_READING (
    ReadingID SERIAL PRIMARY KEY,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    ReadingDate TEXT NOT NULL,
    BPSystolic INTEGER NOT NULL,
    BPDiastolic INTEGER NOT NULL,
    HeartRate INTEGER,
    Note TEXT
);

CREATE TABLE IF NOT EXISTS NOTIFICATION (
    NotificationID SERIAL PRIMARY KEY,
    Role TEXT NOT NULL CHECK (Role IN ('patient','doctor','admin')),
    UserID INTEGER NOT NULL,
    Title TEXT NOT NULL,
    Body TEXT,
    Link TEXT,
    IsRead INTEGER NOT NULL DEFAULT 0,
    CreatedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
    DedupeKey TEXT
);

-- Patient medication checklist: one row = one dose marked as taken.
-- The UNIQUE rule stops the same dose being logged twice.
CREATE TABLE IF NOT EXISTS MEDICATION_LOG (
    LogID SERIAL PRIMARY KEY,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    PrescriptionID INTEGER NOT NULL REFERENCES PRESCRIPTION(PrescriptionID),
    DoseDate TEXT NOT NULL,
    DoseSlot TEXT NOT NULL CHECK (DoseSlot IN
        ('Morning','Midday','Afternoon','Evening','Night')),
    TakenAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
    UNIQUE (PrescriptionID, DoseDate, DoseSlot)
);

-- Patient rating of a completed visit (one review per visit).
CREATE TABLE IF NOT EXISTS DOCTOR_REVIEW (
    ReviewID SERIAL PRIMARY KEY,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    DoctorID INTEGER NOT NULL REFERENCES DOCTOR(DoctorID),
    VisitID INTEGER NOT NULL UNIQUE REFERENCES VISIT(VisitID),
    Rating INTEGER NOT NULL CHECK (Rating BETWEEN 1 AND 5),
    Comment TEXT,
    CreatedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text
);

-- Hospital transfer / referral: a doctor refers a patient case to
-- another hospital. Status is tracked until the transfer completes.
CREATE TABLE IF NOT EXISTS REFERRAL (
    ReferralID SERIAL PRIMARY KEY,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    DoctorID INTEGER NOT NULL REFERENCES DOCTOR(DoctorID),
    VisitID INTEGER REFERENCES VISIT(VisitID),
    HospitalName TEXT NOT NULL,
    Reason TEXT NOT NULL,
    Urgency TEXT NOT NULL DEFAULT 'Routine'
        CHECK (Urgency IN ('Routine','Urgent','Critical')),
    Status TEXT NOT NULL DEFAULT 'Pending'
        CHECK (Status IN ('Pending','Accepted','Completed','Cancelled')),
    Notes TEXT,
    ReferralDate TEXT NOT NULL,
    CreatedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
    UpdatedAt TEXT
);

CREATE TABLE IF NOT EXISTS CONSULTATION_DOCUMENT (
    DocumentID SERIAL PRIMARY KEY,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    AppointmentID INTEGER REFERENCES APPOINTMENT(AppointmentID),
    DocType TEXT NOT NULL,
    FileName TEXT NOT NULL,
    FilePath TEXT NOT NULL,
    UploadedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text
);

CREATE TABLE IF NOT EXISTS EMERGENCY_CHAT (
    ChatID SERIAL PRIMARY KEY,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    DoctorID INTEGER REFERENCES DOCTOR(DoctorID),
    Status TEXT NOT NULL DEFAULT 'Triage'
        CHECK (Status IN ('Triage','WithDoctor','Closed')),
    Urgency TEXT NOT NULL DEFAULT 'Unknown'
        CHECK (Urgency IN ('Unknown','Routine','Urgent','Critical')),
    CreatedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text,
    UpdatedAt TEXT
);

CREATE TABLE IF NOT EXISTS CHAT_MESSAGE (
    MessageID SERIAL PRIMARY KEY,
    ChatID INTEGER NOT NULL REFERENCES EMERGENCY_CHAT(ChatID),
    SenderRole TEXT NOT NULL CHECK (SenderRole IN ('patient','ai','doctor')),
    SenderName TEXT NOT NULL,
    Body TEXT NOT NULL,
    CreatedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP::text
);

-- Password reset codes (forgot password). Code stored hashed,
-- expires in 15 minutes, single use, max 5 tries. Demo delivery:
-- real email via SMTP env vars when configured, demo inbox fallback.
CREATE TABLE PASSWORD_RESET (
    ResetID SERIAL PRIMARY KEY,
    Role TEXT NOT NULL CHECK (Role IN ('admin','doctor','patient')),
    UserID INTEGER NOT NULL,
    Email TEXT NOT NULL,
    Channel TEXT NOT NULL DEFAULT 'email'
        CHECK (Channel IN ('email','phone')),
    Destination TEXT,
    CodeHash TEXT NOT NULL,
    ExpiresAt TEXT NOT NULL,
    Used INTEGER NOT NULL DEFAULT 0,
    Attempts INTEGER NOT NULL DEFAULT 0,
    CreatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
