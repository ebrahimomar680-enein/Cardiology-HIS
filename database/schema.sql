-- Cardiology Department HIS — Phase 2 database schema (SQLite)
PRAGMA foreign_keys = ON;

CREATE TABLE ADMIN (
    AdminID INTEGER PRIMARY KEY AUTOINCREMENT,
    FullName TEXT NOT NULL,
    Email TEXT NOT NULL UNIQUE,
    Password TEXT NOT NULL
);

CREATE TABLE PATIENT (
    PatientID INTEGER PRIMARY KEY AUTOINCREMENT,
    FullName TEXT NOT NULL,
    DateOfBirth DATE NOT NULL,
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

CREATE TABLE DOCTOR (
    DoctorID INTEGER PRIMARY KEY AUTOINCREMENT,
    FullName TEXT NOT NULL,
    SubSpecialty TEXT,
    Phone TEXT,
    Email TEXT NOT NULL UNIQUE,
    Password TEXT NOT NULL,
    ClinicRoom TEXT,
    -- 1 = online-only doctor (emergency chat / video, no clinic room)
    IsOnlineOnly INTEGER NOT NULL DEFAULT 0,
    -- 1 = doctor opted in to Friday online consultations (day off otherwise)
    FridayOnline INTEGER NOT NULL DEFAULT 0,
    -- Emergency shift (Cairo hours 0-24): 0-8, 8-16, 16-24 rotation
    ShiftStart INTEGER,
    ShiftEnd INTEGER,
    AdminID INTEGER REFERENCES ADMIN(AdminID)
);

CREATE TABLE DOCTOR_WORKDAY (
    DoctorID INTEGER NOT NULL REFERENCES DOCTOR(DoctorID),
    WorkDay TEXT NOT NULL CHECK (WorkDay IN ('Saturday','Sunday','Monday','Tuesday','Wednesday','Thursday','Friday')),
    PRIMARY KEY (DoctorID, WorkDay)
);

-- v3 additions -------------------------------------------------------
CREATE TABLE SERVICE (
    ServiceID INTEGER PRIMARY KEY AUTOINCREMENT,
    Name TEXT NOT NULL,
    Category TEXT NOT NULL,
    Description TEXT,
    Price REAL NOT NULL CHECK (Price >= 0),
    DurationMinutes INTEGER NOT NULL DEFAULT 30,
    Preparation TEXT,
    IsActive INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE APPOINTMENT (
    AppointmentID INTEGER PRIMARY KEY AUTOINCREMENT,
    ApptDate DATE NOT NULL,
    ApptTime TIME NOT NULL,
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

CREATE TABLE VISIT (
    VisitID INTEGER PRIMARY KEY AUTOINCREMENT,
    VisitDate DATE NOT NULL,
    Diagnosis TEXT,
    BPSystolic INTEGER,
    BPDiastolic INTEGER,
    HeartRate INTEGER,
    Notes TEXT,
    AppointmentID INTEGER NOT NULL UNIQUE REFERENCES APPOINTMENT(AppointmentID)
);

CREATE TABLE TEST (
    TestID INTEGER PRIMARY KEY AUTOINCREMENT,
    TestType TEXT NOT NULL,
    OrderDate DATE NOT NULL,
    ResultDate DATE CHECK (ResultDate IS NULL OR ResultDate >= OrderDate),
    ResultSummary TEXT,
    ScanFilePath TEXT,
    VisitID INTEGER NOT NULL REFERENCES VISIT(VisitID)
);

CREATE TABLE PRESCRIPTION (
    PrescriptionID INTEGER PRIMARY KEY AUTOINCREMENT,
    Medication TEXT NOT NULL,
    Dosage TEXT,
    Frequency TEXT,
    DurationDays INTEGER,
    VisitID INTEGER NOT NULL REFERENCES VISIT(VisitID)
);

CREATE TABLE PAYMENT (
    PaymentID INTEGER PRIMARY KEY AUTOINCREMENT,
    Amount REAL NOT NULL CHECK (Amount >= 0),
    Method TEXT,
    PaymentDate DATE NOT NULL,
    Status TEXT NOT NULL DEFAULT 'Pending' CHECK (Status IN ('Paid','Pending','Refunded')),
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PATIENTID),
    AppointmentID INTEGER REFERENCES APPOINTMENT(AppointmentID),
    InsuranceCompany TEXT,
    InsuranceMemberNo TEXT,
    CoveragePercent REAL,
    CoveredAmount REAL
);

CREATE TABLE CONTACT_MESSAGE (
    MessageID INTEGER PRIMARY KEY AUTOINCREMENT,
    SenderName TEXT NOT NULL,
    SenderEmail TEXT NOT NULL,
    Subject TEXT,
    MessageBody TEXT NOT NULL,
    SentAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PatientID INTEGER REFERENCES PATIENT(PatientID)
);


CREATE TABLE FAVOURITE (
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    ServiceID INTEGER NOT NULL REFERENCES SERVICE(ServiceID),
    PRIMARY KEY (PatientID, ServiceID)
);

-- v3+ inside features ---------------------------------------------------
CREATE TABLE HEALTH_READING (
    ReadingID INTEGER PRIMARY KEY AUTOINCREMENT,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    ReadingDate DATE NOT NULL,
    BPSystolic INTEGER NOT NULL,
    BPDiastolic INTEGER NOT NULL,
    HeartRate INTEGER,
    Note TEXT
);

CREATE TABLE NOTIFICATION (
    NotificationID INTEGER PRIMARY KEY AUTOINCREMENT,
    Role TEXT NOT NULL CHECK (Role IN ('patient','doctor','admin')),
    UserID INTEGER NOT NULL,
    Title TEXT NOT NULL,
    Body TEXT,
    Link TEXT,
    IsRead INTEGER NOT NULL DEFAULT 0,
    CreatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    DedupeKey TEXT
);

-- Patient medication checklist: one row = one dose marked as taken.
-- The UNIQUE rule stops the same dose being logged twice.
CREATE TABLE MEDICATION_LOG (
    LogID INTEGER PRIMARY KEY AUTOINCREMENT,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    PrescriptionID INTEGER NOT NULL REFERENCES PRESCRIPTION(PrescriptionID),
    DoseDate DATE NOT NULL,
    DoseSlot TEXT NOT NULL CHECK (DoseSlot IN
        ('Morning','Midday','Afternoon','Evening','Night')),
    TakenAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (PrescriptionID, DoseDate, DoseSlot)
);

-- Patient rating of a completed visit (one review per visit).
CREATE TABLE DOCTOR_REVIEW (
    ReviewID INTEGER PRIMARY KEY AUTOINCREMENT,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    DoctorID INTEGER NOT NULL REFERENCES DOCTOR(DoctorID),
    VisitID INTEGER NOT NULL UNIQUE REFERENCES VISIT(VisitID),
    Rating INTEGER NOT NULL CHECK (Rating BETWEEN 1 AND 5),
    Comment TEXT,
    CreatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Hospital transfer / referral: a doctor refers a patient case to
-- another hospital. Status is tracked until the transfer completes.
CREATE TABLE REFERRAL (
    ReferralID INTEGER PRIMARY KEY AUTOINCREMENT,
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
    ReferralDate DATE NOT NULL,
    CreatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UpdatedAt DATETIME
);

-- Documents the patient must upload BEFORE paying for an online
-- consultation (essential tests / X-rays / reports for remote diagnosis).
CREATE TABLE CONSULTATION_DOCUMENT (
    DocumentID INTEGER PRIMARY KEY AUTOINCREMENT,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    AppointmentID INTEGER REFERENCES APPOINTMENT(AppointmentID),
    DocType TEXT NOT NULL,
    FileName TEXT NOT NULL,
    FilePath TEXT NOT NULL,
    UploadedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Online emergency chat: patient + AI triage + online-only doctor.
-- Realtime delivery is polling (serverless-friendly websocket-style).
CREATE TABLE EMERGENCY_CHAT (
    ChatID INTEGER PRIMARY KEY AUTOINCREMENT,
    PatientID INTEGER NOT NULL REFERENCES PATIENT(PatientID),
    DoctorID INTEGER REFERENCES DOCTOR(DoctorID),
    Status TEXT NOT NULL DEFAULT 'Triage'
        CHECK (Status IN ('Triage','WithDoctor','Closed')),
    Urgency TEXT NOT NULL DEFAULT 'Unknown'
        CHECK (Urgency IN ('Unknown','Routine','Urgent','Critical')),
    CreatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UpdatedAt DATETIME
);

CREATE TABLE CHAT_MESSAGE (
    MessageID INTEGER PRIMARY KEY AUTOINCREMENT,
    ChatID INTEGER NOT NULL REFERENCES EMERGENCY_CHAT(ChatID),
    SenderRole TEXT NOT NULL CHECK (SenderRole IN ('patient','ai','doctor')),
    SenderName TEXT NOT NULL,
    Body TEXT NOT NULL,
    CreatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Password reset codes (forgot password). Code stored hashed,
-- expires in 15 minutes, single use, max 5 tries. Demo delivery:
-- real email via SMTP env vars when configured, demo inbox fallback.
CREATE TABLE PASSWORD_RESET (
    ResetID INTEGER PRIMARY KEY AUTOINCREMENT,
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
