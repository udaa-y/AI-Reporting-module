/* ============================================================================
   004_insurance_indexes.sql
   Indexes for the Insurance page (app/insurance/queries.py).

   Without them every request reads the whole claim / remittance / bill tables.
   With them a date range reads only its own rows, and the lookups (claim's
   first submission, a bill's payer share, a claim's remittances) are seeks.

   Safe to run more than once: each index is created only if it is missing.
   Run in SSMS against the clinic database (needs ALTER permission on dbo).
   Indexes speed up reads; they add a little time to inserts on these tables.
   ========================================================================== */

-- Claim submissions: by date (KPIs, trend) and by claim (first submission, days to remittance)
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_EClaimSubmission_Date' AND object_id = OBJECT_ID(N'dbo.EClaim_Submission'))
    CREATE INDEX IX_EClaimSubmission_Date ON dbo.EClaim_Submission (TransactionDate)
        INCLUDE (ClaimId, ServiceBillId, BranchId, Active);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_EClaimSubmission_Claim' AND object_id = OBJECT_ID(N'dbo.EClaim_Submission'))
    CREATE INDEX IX_EClaimSubmission_Claim ON dbo.EClaim_Submission (ClaimId, TransactionDate)
        INCLUDE (ServiceBillId, Active);
GO

-- Claim resubmissions
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_EClaimResubmission_Date' AND object_id = OBJECT_ID(N'dbo.EClaim_Resubmission'))
    CREATE INDEX IX_EClaimResubmission_Date ON dbo.EClaim_Resubmission (TransactionDate)
        INCLUDE (ClaimId, ServiceBillId, BranchId, Active);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_EClaimResubmission_Claim' AND object_id = OBJECT_ID(N'dbo.EClaim_Resubmission'))
    CREATE INDEX IX_EClaimResubmission_Claim ON dbo.EClaim_Resubmission (ClaimId)
        INCLUDE (Active);
GO

-- Remittance: by date (received, outcomes, trend) and by claim (pending, first pass)
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_Remittance_Date' AND object_id = OBJECT_ID(N'dbo.Remittance'))
    CREATE INDEX IX_Remittance_Date ON dbo.Remittance (TransactionDate)
        INCLUDE (RemittanceId, BranchId, SenderId, ClinicianLicense, DenialCode, Net, Code, SettlementDate);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_Remittance_Claim' AND object_id = OBJECT_ID(N'dbo.Remittance'))
    CREATE INDEX IX_Remittance_Claim ON dbo.Remittance (RemittanceId, TransactionDate);
GO

-- Bill lines: payer share of one bill
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_ServiceBillDetails_Bill' AND object_id = OBJECT_ID(N'dbo.ServiceBillDetails'))
    CREATE INDEX IX_ServiceBillDetails_Bill ON dbo.ServiceBillDetails (BillId)
        INCLUDE (PayerShare, Active);
GO

-- Bills: billed amount by bill date
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_ServiceBill_Date' AND object_id = OBJECT_ID(N'dbo.ServiceBill'))
    CREATE INDEX IX_ServiceBill_Date ON dbo.ServiceBill (BillDate)
        INCLUDE (NetAmount, InsuranceCompanyId, DoctorId, PatientId, BranchId, Active);
GO

-- Fresh statistics so SQL Server picks the new indexes straight away
UPDATE STATISTICS dbo.EClaim_Submission;
UPDATE STATISTICS dbo.EClaim_Resubmission;
UPDATE STATISTICS dbo.Remittance;
UPDATE STATISTICS dbo.ServiceBillDetails;
UPDATE STATISTICS dbo.ServiceBill;
GO

/* If an index fails with "column ... is of a type that is invalid for use as a key column":
   that column is varchar(max)/nvarchar(max) (e.g. ClaimId or RemittanceId). Change it to a
   sized type, e.g.  ALTER TABLE dbo.Remittance ALTER COLUMN RemittanceId varchar(100) NULL;
   (pick a length that fits your longest value), then run this script again. */
