/* ============================================================================
   006_insurance_ask_ai_views.sql
   Insurance views for Ask AI (and the Insurance page).  Run AFTER 005.
   If you ever re-run 005, run this file again afterwards: it replaces the views.

   Changes to the 005 views (existing columns unchanged, new ones added at the END):
     * vw_Ins_Remittance keeps only the LATEST record of each service line
       (RemittanceId + service Code). Older rows are earlier remittance checks or
       results before a resubmission, so they no longer count twice.
       A line is denied when its LATEST record carries a denial code.
     * every view gains readable names: company_name, doctor_name, branch_name
       (+ service_name and line_status on remittance), so Ask AI needs no joins.
     * every view gains `network` (InsuranceCompany.Network; on remittance, Remittance.Network)
       for the Network filter / "Group by Network" of the Claims trend.
   New view:
     * vw_Ins_PendingClaims  claims submitted with no remittance yet, with age.
   ============================================================================ */

-- Lookups used below (one row per code, so a repeated code can never duplicate rows)
-- are written inline in each view.

/* ------------------------------------------------------- Submissions --- */
CREATE OR ALTER VIEW dbo.vw_Ins_Submissions AS
SELECT x.TransactionDate AS dt, x.ClaimId AS claim_id, x.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(bd.payer_share, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date,
       ic.Name AS company_name, e.Name AS doctor_name, br.BranchName AS branch_name,
       NULLIF(LTRIM(RTRIM(ic.Network)), '') AS network
FROM dbo.EClaim_Submission x
LEFT JOIN dbo.ServiceBill sb ON sb.Id = x.ServiceBillId
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
LEFT JOIN dbo.InsuranceCompany ic ON ic.Id = sb.InsuranceCompanyId
LEFT JOIN dbo.BranchMaster br ON br.BranchId = x.BranchId
OUTER APPLY (SELECT SUM(ISNULL(d.PayerShare, 0)) AS payer_share
             FROM dbo.ServiceBillDetails d
             WHERE d.BillId = sb.Id AND d.Active = 1) bd
WHERE x.Active = 1
  AND NOT EXISTS (SELECT 1 FROM dbo.EClaim_Submission p
                  WHERE p.ClaimId = x.ClaimId AND p.Active = 1
                    AND (p.TransactionDate < x.TransactionDate
                         OR (p.TransactionDate = x.TransactionDate AND p.Id < x.Id)));
GO

/* ----------------------------------------------------- Resubmissions --- */
CREATE OR ALTER VIEW dbo.vw_Ins_Resubmissions AS
SELECT ecr.TransactionDate AS dt, ecr.ClaimId AS claim_id, ecr.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(bd.payer_share, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date,
       ic.Name AS company_name, e.Name AS doctor_name, br.BranchName AS branch_name,
       NULLIF(LTRIM(RTRIM(ic.Network)), '') AS network
FROM dbo.EClaim_Resubmission ecr
LEFT JOIN dbo.ServiceBill sb ON sb.Id = ecr.ServiceBillId
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
LEFT JOIN dbo.InsuranceCompany ic ON ic.Id = sb.InsuranceCompanyId
LEFT JOIN dbo.BranchMaster br ON br.BranchId = ecr.BranchId
OUTER APPLY (SELECT SUM(ISNULL(d.PayerShare, 0)) AS payer_share
             FROM dbo.ServiceBillDetails d
             WHERE d.BillId = sb.Id AND d.Active = 1) bd
WHERE ecr.Active = 1;
GO

/* ------------------------------------------------------------- Bills --- */
-- Insurance bills only (PaymentMode questions use dbo.ServiceBill directly).
CREATE OR ALTER VIEW dbo.vw_Ins_Bills AS
SELECT sb.BillDate AS dt, CAST(sb.Id AS varchar(50)) AS claim_id, sb.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(sb.NetAmount, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date,
       ic.Name AS company_name, e.Name AS doctor_name, br.BranchName AS branch_name,
       NULLIF(LTRIM(RTRIM(ic.Network)), '') AS network
FROM dbo.ServiceBill sb
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
LEFT JOIN dbo.InsuranceCompany ic ON ic.Id = sb.InsuranceCompanyId
LEFT JOIN dbo.BranchMaster br ON br.BranchId = sb.BranchId
WHERE sb.Active = 1 AND sb.InsuranceCompanyId IS NOT NULL;
GO

/* -------------------------------------------------------- Remittance --- */
-- One row per service line of a claim = its LATEST remittance record.
-- amount = Net = the payer share of that service.
CREATE OR ALTER VIEW dbo.vw_Ins_Remittance AS
SELECT r.TransactionDate AS dt, r.RemittanceId AS claim_id, r.BranchId AS branch_id,
       ic.Id AS company_id, e.Id AS doctor_id, e.Department AS department,
       ISNULL(TRY_CAST(r.Net AS decimal(18, 2)), 0) AS amount, CAST(NULL AS int) AS patient_id,
       CASE WHEN NULLIF(LTRIM(RTRIM(r.DenialCode)), '') IS NULL THEN 0 ELSE 1 END AS denied,
       NULLIF(LTRIM(RTRIM(r.DenialCode)), '') AS denial_code, dm.DenialDescription AS denial_reason,
       r.Code AS service_code, r.SettlementDate AS settlement_date,
       icn.Name AS company_name, e.Name AS doctor_name, br.BranchName AS branch_name,
       svc.ServiceName AS service_name,
       CASE WHEN NULLIF(LTRIM(RTRIM(r.DenialCode)), '') IS NULL THEN 'Paid' ELSE 'Denied' END AS line_status,
       NULLIF(LTRIM(RTRIM(r.Network)), '') AS network
FROM dbo.Remittance r
LEFT JOIN (SELECT Code, MIN(Id) AS Id FROM dbo.InsuranceCompany
           WHERE Code IS NOT NULL GROUP BY Code) ic ON ic.Code = r.SenderId
LEFT JOIN dbo.InsuranceCompany icn ON icn.Id = ic.Id
LEFT JOIN (SELECT ClinicianLicense, MIN(Id) AS Id FROM dbo.Employee
           WHERE NULLIF(LTRIM(RTRIM(ClinicianLicense)), '') IS NOT NULL
           GROUP BY ClinicianLicense) el ON el.ClinicianLicense = r.ClinicianLicense
LEFT JOIN dbo.Employee e ON e.Id = el.Id
LEFT JOIN (SELECT DenialCode, MIN(DenialDescription) AS DenialDescription
           FROM dbo.DenialMaster GROUP BY DenialCode) dm ON dm.DenialCode = r.DenialCode
LEFT JOIN dbo.BranchMaster br ON br.BranchId = r.BranchId
LEFT JOIN (SELECT ServiceCode, MIN(ServiceName) AS ServiceName FROM dbo.ServicePrescription
           WHERE ServiceCode IS NOT NULL GROUP BY ServiceCode) svc ON svc.ServiceCode = r.Code
WHERE NOT EXISTS (SELECT 1 FROM dbo.Remittance n             -- a later record of the same line
                  WHERE n.RemittanceId = r.RemittanceId
                    AND (n.Code = r.Code OR (n.Code IS NULL AND r.Code IS NULL))
                    AND (n.TransactionDate > r.TransactionDate
                         OR (n.TransactionDate = r.TransactionDate AND n.Id > r.Id)));
GO

/* ---------------------------------------------------- Pending claims --- */
-- Claims submitted that have no remittance at all yet, with their age today.
CREATE OR ALTER VIEW dbo.vw_Ins_PendingClaims AS
SELECT s.dt AS submitted_on, s.claim_id, s.branch_id, s.branch_name,
       s.company_id, s.company_name, s.doctor_id, s.doctor_name, s.department, s.amount,
       DATEDIFF(day, s.dt, CAST(GETDATE() AS date)) AS days_pending,
       CASE WHEN DATEDIFF(day, s.dt, CAST(GETDATE() AS date)) <= 30 THEN '0-30 days'
            WHEN DATEDIFF(day, s.dt, CAST(GETDATE() AS date)) <= 60 THEN '31-60 days'
            WHEN DATEDIFF(day, s.dt, CAST(GETDATE() AS date)) <= 90 THEN '61-90 days'
            ELSE '90+ days' END AS ageing_bucket,
       CASE WHEN DATEDIFF(day, s.dt, CAST(GETDATE() AS date)) <= 30 THEN 1
            WHEN DATEDIFF(day, s.dt, CAST(GETDATE() AS date)) <= 60 THEN 2
            WHEN DATEDIFF(day, s.dt, CAST(GETDATE() AS date)) <= 90 THEN 3
            ELSE 4 END AS ageing_order
FROM dbo.vw_Ins_Submissions s
WHERE NOT EXISTS (SELECT 1 FROM dbo.Remittance r WHERE r.RemittanceId = s.claim_id);
GO

/* ----------------------------------------------------------- Index --- */
-- Finds "a later record of the same line" quickly (vw_Ins_Remittance).
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_Remittance_ClaimCode' AND object_id = OBJECT_ID(N'dbo.Remittance'))
    CREATE INDEX IX_Remittance_ClaimCode ON dbo.Remittance (RemittanceId, Code, TransactionDate);
GO

-- The app's database user needs to read the views (same as the tables):
-- GRANT SELECT ON SCHEMA::dbo TO [your_app_user];
