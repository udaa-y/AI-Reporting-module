CREATE TABLE Employee
(
    Id int IDENTITY(1,1) PRIMARY KEY,
    Name VARCHAR(300),
    Department VARCHAR(100),
    Type VARCHAR(50),
    Gender VARCHAR(20),
    TPS_Id INT
);

CREATE TABLE Patient
(
    Id INT IDENTITY(1,1) PRIMARY KEY,
    Name VARCHAR(300),
    MRNNumber INT,
    RegisteredOn DATE,
    DateOfBirth DATE,
    Gender VARCHAR(20),
    Nationality VARCHAR(300),
    ResidencyType VARCHAR(50),
    TPS_Id INT
);

CREATE TABLE Appointment
(
    Id INT IDENTITY(1,1) PRIMARY KEY,
    VisitDate DATE,
    PatientId INT,
    DoctorId INT,
    VisitStatus VARCHAR(50),
    PatientType VARCHAR(50),
    ParentAppointment INT,
    eRxReferenceNumber VARCHAR(100),
    TPS_Id INT,
    FOREIGN KEY (PatientId) REFERENCES Patient(Id),
    FOREIGN KEY (DoctorId) REFERENCES Employee(Id),
    FOREIGN KEY (ParentAppointment) REFERENcES Appointment(Id)
);

CREATE TABLE Complaints
(
    Id INT IDENTITY(1,1) PRIMARY KEY,
    Complaint VARCHAR(50),
    Appointment INT,
    TPS_Id INT,
    FOREIGN KEY (Appointment) REFERENCES Appointment(Id)
);

CREATE TABLE ServicePrescription
(
    Id INT IDENTITY(1,1) PRIMARY KEY,
    ServiceCode VARCHAR(50),
    ServiceName VARCHAR(300),
    ServiceType VARCHAR(50),
    Quantity INT,
    Cost DECIMAL(18,2),
    Facility VARCHAR(50),
    Appointment INT,
    TPS_Id INT,
    FOREIGN KEY (Appointment) REFERENCES Appointment(Id)
);

CREATE TABLE MedicinePrescription
(
    Id INT IDENTITY(1,1) PRIMARY KEY,
    MedicineCode VARCHAR(50),
    MedicineName VARCHAR(300),
    MedicineType VARCHAR(50),
    Quantity INT,
    UseType VARCHAR(50),
    Facility VARCHAR(50),
    Status VARCHAR(100),
    Manufacturer VARCHAR(300),
    Appointment INT,
    TPS_Id INT,
    FOREIGN KEY (Appointment) REFERENCES Appointment(Id)
);




CREATE TABLE [dbo].[diagnosisPrescription] (
    [Id] INT IDENTITY(1,1) NOT NULL,
    [DiagnosisCode] VARCHAR(50) NULL,
    [DiagnosisName] VARCHAR(300) NULL,
    [DiagnosisType] VARCHAR(50) NULL,
    [AppointmentId] INT NULL,
    [TPS_Id] INT NULL,
    [BranchId] INT NULL,

    PRIMARY KEY CLUSTERED ([Id] ASC)
);
GO

ALTER TABLE [dbo].[diagnosisPrescription]
WITH CHECK ADD FOREIGN KEY ([AppointmentId])
REFERENCES [dbo].[Appointment] ([Id]);
GO

ALTER TABLE [dbo].[diagnosisPrescription]
WITH CHECK ADD CONSTRAINT [FK_Diag_Pres_Branch]
FOREIGN KEY ([BranchId])
REFERENCES [dbo].[BranchMaster] ([BranchId]);
GO


alter table Appointment add BranchId int;
alter table Appointment
add constraint FK_Appointment_Branch
foreign key (BranchId)
references BranchMaster(BranchId);

alter table Complaints add BranchId int;
alter table Complaints
add constraint FK_Complaints_Branch
foreign key (BranchId)
references BranchMaster(BranchId);

alter table Employee add BranchId int;
alter table Employee
add constraint FK_Employee_Branch
foreign key (BranchId)
references BranchMaster(BranchId);

alter table MedicinePrescription add BranchId int;
alter table MedicinePrescription
add constraint FK_Med_Pres_Branch
foreign key (BranchId)
references BranchMaster(BranchId);

alter table Patient add BranchId int;
alter table Patient
add constraint FK_Patient_Branch
foreign key (BranchId)
references BranchMaster(BranchId);

alter table ServicePrescription add BranchId int;
alter table ServicePrescription
add constraint FK_Ser_Pres_Branch
foreign key (BranchId)
references BranchMaster(BranchId);

create table BranchMaster (
BranchId int identity(1,1) primary key,
BranchName varchar(255),
BranchCode varchar(10),
BranchRegion varchar(100),
BranchAddress varchar (255),
HQ_Branch int
);


--procedure to get the appointment details by appointment id


 CREATE   PROCEDURE [dbo].[sp_GetAppointmentDetails]     @AppointmentId INT AS BEGIN     SET NOCOUNT ON;      SELECT         -- Patient and Appointment details         A.Id AS AppointmentId,         A.VisitDate,         A.PatientId,   P.Name as PatientNam
e,   P.FileNo,   P.DateOfBirth,   P.Gender,   P.Nationality,         A.DoctorId,   E.Name as DoctorName,   E.Department as DoctorDepartment,         A.VisitStatus,         A.PatientType,         A.ParentAppointment,         A.eRxReferenceNumber,         A
.TPS_Id AS Appointment_TPS_Id,         A.BranchId AS Appointment_BranchId,           -- Complaint details         C.Id AS ComplaintId,         C.Complaint,         C.TPS_Id AS Complaint_TPS_Id,         C.BranchId AS Complaint_BranchId,    -- Diagnosis det
ails   D.DiagnosisCode,    D.DiagnosisName,    D.DiagnosisType,    --Service details   S.ServiceCode,   S.ServiceName,   S.ServiceType,   S.Quantity,   S.Cost,    --Medicine details   M.MedicineCode,   M.MedicineName,   M.MedicineType,   M.Quantity,   M.U
seType       FROM dbo.Appointment A   LEFT JOIN Patient P   ON A.PatientId = P.Id      LEFT JOIN dbo.Complaints C         ON A.Id = C.Appointment    LEFT JOIN dbo.Employee E   ON A.DoctorId = E.Id   LEFT JOIN dbo.diagnosisPrescription D   ON A.Id = D.Appo
intmentId   LEFT JOIN dbo.ServicePrescription S   ON A.Id = S.Appointment   LEFT JOIN dbo.MedicinePrescription M   ON A.Id = M.Appointment      WHERE A.Id = @AppointmentId;  END 
