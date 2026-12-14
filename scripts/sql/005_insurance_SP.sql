/* ============================================================================
   Insurance module: views + stored procedure

   Views    = the 4 "sources" used by the trend chart and drill-down (Python builds
              that SQL dynamically, so it reads these views).
   usp_Insurance = KPI cards + company performance. One result set per @Section.

   All upper date bounds are EXCLUSIVE (the route already passes to_date + 1 day).
   ============================================================================ */

/* ---------------------------------------------------------------- VIEWS --- */

CREATE OR ALTER VIEW dbo.vw_Ins_Submissions AS
SELECT x.TransactionDate AS dt, x.ClaimId AS claim_id, x.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(bd.payer_share, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date
FROM dbo.EClaim_Submission x
LEFT JOIN dbo.ServiceBill sb ON sb.Id = x.ServiceBillId
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
OUTER APPLY (SELECT SUM(ISNULL(d.PayerShare, 0)) AS payer_share
             FROM dbo.ServiceBillDetails d
             WHERE d.BillId = sb.Id AND d.Active = 1) bd
WHERE x.Active = 1
  AND NOT EXISTS (SELECT 1 FROM dbo.EClaim_Submission p
                  WHERE p.ClaimId = x.ClaimId AND p.Active = 1
                    AND (p.TransactionDate < x.TransactionDate
                         OR (p.TransactionDate = x.TransactionDate AND p.Id < x.Id)));
GO

CREATE OR ALTER VIEW dbo.vw_Ins_Resubmissions AS
SELECT ecr.TransactionDate AS dt, ecr.ClaimId AS claim_id, ecr.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(bd.payer_share, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date
FROM dbo.EClaim_Resubmission ecr
LEFT JOIN dbo.ServiceBill sb ON sb.Id = ecr.ServiceBillId
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
OUTER APPLY (SELECT SUM(ISNULL(d.PayerShare, 0)) AS payer_share
             FROM dbo.ServiceBillDetails d
             WHERE d.BillId = sb.Id AND d.Active = 1) bd
WHERE ecr.Active = 1;
GO

-- Insurance bills only. REVIEW: remove the last condition to include cash bills.
CREATE OR ALTER VIEW dbo.vw_Ins_Bills AS
SELECT sb.BillDate AS dt, CAST(sb.Id AS varchar(50)) AS claim_id, sb.BranchId AS branch_id,
       sb.InsuranceCompanyId AS company_id, sb.DoctorId AS doctor_id, e.Department AS department,
       ISNULL(sb.NetAmount, 0) AS amount, sb.PatientId AS patient_id,
       0 AS denied, CAST(NULL AS varchar(50)) AS denial_code, CAST(NULL AS varchar(500)) AS denial_reason,
       CAST(NULL AS varchar(50)) AS service_code, CAST(NULL AS date) AS settlement_date
FROM dbo.ServiceBill sb
LEFT JOIN dbo.Employee e ON e.Id = sb.DoctorId
WHERE sb.Active = 1 AND sb.InsuranceCompanyId IS NOT NULL;
GO

-- One row per remittance LINE. A line is DENIED when DenialCode is not blank.
-- Net is text: bad values count as 0.
CREATE OR ALTER VIEW dbo.vw_Ins_Remittance AS
SELECT r.TransactionDate AS dt, r.RemittanceId AS claim_id, r.BranchId AS branch_id,
       ic.Id AS company_id, e.Id AS doctor_id, e.Department AS department,
       ISNULL(TRY_CAST(r.Net AS decimal(18, 2)), 0) AS amount, CAST(NULL AS int) AS patient_id,
       CASE WHEN NULLIF(LTRIM(RTRIM(r.DenialCode)), '') IS NULL THEN 0 ELSE 1 END AS denied,
       r.DenialCode AS denial_code, dm.DenialDescription AS denial_reason,
       r.Code AS service_code, r.SettlementDate AS settlement_date
FROM dbo.Remittance r
LEFT JOIN (SELECT Code, MIN(Id) AS Id FROM dbo.InsuranceCompany
           WHERE Code IS NOT NULL GROUP BY Code) ic ON ic.Code = r.SenderId
LEFT JOIN (SELECT ClinicianLicense, MIN(Id) AS Id FROM dbo.Employee
           WHERE NULLIF(LTRIM(RTRIM(ClinicianLicense)), '') IS NOT NULL
           GROUP BY ClinicianLicense) el ON el.ClinicianLicense = r.ClinicianLicense
LEFT JOIN dbo.Employee e ON e.Id = el.Id
LEFT JOIN (SELECT DenialCode, MIN(DenialDescription) AS DenialDescription
           FROM dbo.DenialMaster GROUP BY DenialCode) dm ON dm.DenialCode = r.DenialCode;
GO

/* ------------------------------------------------------------ PROCEDURE --- */
/*
  @Section values and the parameters each one uses:

    kpi_submissions    @cur_from @cur_to @prev_from @prev_to @branch_id
    kpi_bills          @cur_from @cur_to @prev_from @prev_to @branch_id
    kpi_resubmissions  @cur_from @cur_to @prev_from @prev_to @branch_id
    kpi_outcomes       @date_from @date_to @branch_id
    kpi_pending        @date_from @date_to @branch_id
    company_performance @date_from @date_to @branch_id
                        + optional filters:
                        @doctor_ids  = '12,15,20'  (NULL = no doctor filter, '' = none selected)
                        @doctor_null = 1           (also include rows with no doctor)
                        @departments = 'Dental|ENT' ('|' separated; NULL = no filter)
                        @department_null = 1

  @branch_id NULL = all branches.
  
  Example:
    EXEC dbo.usp_Insurance @Section='kpi_pending', @date_from='2026-11-01', @date_to='2026-12-01', @branch_id=NULL;
*/

CREATE OR ALTER PROCEDURE dbo.usp_Insurance
    @Section         varchar(40),
    @branch_id       int           = NULL,
    @cur_from        date          = NULL,
    @cur_to          date          = NULL,
    @prev_from       date          = NULL,
    @prev_to         date          = NULL,
    @date_from       date          = NULL,
    @date_to         date          = NULL,
    @doctor_ids      nvarchar(max) = NULL,
    @doctor_null     bit           = 0,
    @departments     nvarchar(max) = NULL,
    @department_null bit           = 0
AS
BEGIN
    SET NOCOUNT ON;

    /* ---------------------------------------------------- KPI: submissions */
    IF @Section = 'kpi_submissions'
    BEGIN
        SELECT COUNT(DISTINCT CASE WHEN s.dt >= @cur_from  AND s.dt < @cur_to  THEN s.claim_id END) AS claims_submitted_cur,
               COUNT(DISTINCT CASE WHEN s.dt >= @prev_from AND s.dt < @prev_to THEN s.claim_id END) AS claims_submitted_prev,
               SUM(CASE WHEN s.dt >= @cur_from  AND s.dt < @cur_to  THEN s.amount ELSE 0 END) AS claimed_amount_cur,
               SUM(CASE WHEN s.dt >= @prev_from AND s.dt < @prev_to THEN s.amount ELSE 0 END) AS claimed_amount_prev
        FROM dbo.vw_Ins_Submissions s
        WHERE ((s.dt >= @cur_from AND s.dt < @cur_to) OR (s.dt >= @prev_from AND s.dt < @prev_to))
          AND (@branch_id IS NULL OR s.branch_id = @branch_id)
        OPTION (RECOMPILE);
        RETURN;
    END

    /* --------------------------------------------------------- KPI: bills */
    IF @Section = 'kpi_bills'
    BEGIN
        SELECT SUM(CASE WHEN s.dt >= @cur_from  AND s.dt < @cur_to  THEN s.amount ELSE 0 END) AS billed_amount_cur,
               SUM(CASE WHEN s.dt >= @prev_from AND s.dt < @prev_to THEN s.amount ELSE 0 END) AS billed_amount_prev
        FROM dbo.vw_Ins_Bills s
        WHERE ((s.dt >= @cur_from AND s.dt < @cur_to) OR (s.dt >= @prev_from AND s.dt < @prev_to))
          AND (@branch_id IS NULL OR s.branch_id = @branch_id)
        OPTION (RECOMPILE);
        RETURN;
    END

    /* -------------------------------------------------- KPI: resubmissions */
    IF @Section = 'kpi_resubmissions'
    BEGIN
        SELECT COUNT(DISTINCT CASE WHEN s.dt >= @cur_from  AND s.dt < @cur_to  THEN s.claim_id END) AS resubmitted_claims_cur,
               COUNT(DISTINCT CASE WHEN s.dt >= @prev_from AND s.dt < @prev_to THEN s.claim_id END) AS resubmitted_claims_prev
        FROM dbo.vw_Ins_Resubmissions s
        WHERE ((s.dt >= @cur_from AND s.dt < @cur_to) OR (s.dt >= @prev_from AND s.dt < @prev_to))
          AND (@branch_id IS NULL OR s.branch_id = @branch_id)
        OPTION (RECOMPILE);
        RETURN;
    END

    /* ----------------------------------------------------- KPI: outcomes
       Claims REMITTED in the range. Outcome = the claim's latest remittance date in range:
         accepted = no line denied | rejected = every line denied | partial = some denied
       received   = Net of lines WITHOUT a denial code (all dates in range)
       denied_amount = Net of lines WITH a denial code (all dates in range)               */
    IF @Section = 'kpi_outcomes'
    BEGIN
        ;WITH lines AS (
            SELECT r.RemittanceId AS claim_id, r.TransactionDate AS dt,
                   CASE WHEN v.is_denied = 0 THEN v.net_amt ELSE 0 END AS paid,
                   v.is_denied AS denied,
                   CASE WHEN v.is_denied = 1 THEN v.net_amt ELSE 0 END AS denied_net,
                   MAX(r.TransactionDate) OVER (PARTITION BY r.RemittanceId) AS last_dt
            FROM dbo.Remittance r
            CROSS APPLY (SELECT CASE WHEN NULLIF(LTRIM(RTRIM(r.DenialCode)), '') IS NULL THEN 0 ELSE 1 END AS is_denied,
                                ISNULL(TRY_CAST(r.Net AS decimal(18, 2)), 0) AS net_amt) v
            WHERE r.TransactionDate >= @date_from AND r.TransactionDate < @date_to
              AND (@branch_id IS NULL OR r.BranchId = @branch_id)
        ),
        outcome AS (
            SELECT claim_id, MAX(last_dt) AS last_dt, SUM(paid) AS received,
                   SUM(CASE WHEN dt = last_dt THEN 1 ELSE 0 END) AS n_lines,
                   SUM(CASE WHEN dt = last_dt THEN denied ELSE 0 END) AS n_denied,
                   SUM(denied_net) AS denied_net
            FROM lines
            GROUP BY claim_id
        ),
        claimed AS (
            -- Payer share of each remitted claim's first submitted bill.
            SELECT o.claim_id, ISNULL(bd.payer_share, 0) AS amount
            FROM outcome o
            OUTER APPLY (SELECT TOP 1 x.ServiceBillId FROM dbo.EClaim_Submission x
                         WHERE x.ClaimId = o.claim_id AND x.Active = 1
                         ORDER BY x.TransactionDate, x.Id) fs
            LEFT JOIN dbo.ServiceBill sb ON sb.Id = fs.ServiceBillId
            OUTER APPLY (SELECT SUM(ISNULL(d.PayerShare, 0)) AS payer_share
                         FROM dbo.ServiceBillDetails d
                         WHERE d.BillId = sb.Id AND d.Active = 1) bd
        ),
        flagged AS (
            SELECT o.*,
                   CASE WHEN o.n_denied = 0
                         AND NOT EXISTS (SELECT 1 FROM dbo.EClaim_Resubmission ecr
                                         WHERE ecr.ClaimId = o.claim_id AND ecr.Active = 1)
                         AND NOT EXISTS (SELECT 1 FROM dbo.Remittance r2
                                         WHERE r2.RemittanceId = o.claim_id AND r2.TransactionDate < o.last_dt)
                        THEN 1 ELSE 0 END AS first_pass
            FROM outcome o
        )
        SELECT COUNT(*) AS processed,
               SUM(CASE WHEN o.n_denied = 0 THEN 1 ELSE 0 END) AS accepted,
               SUM(CASE WHEN o.n_denied = o.n_lines THEN 1 ELSE 0 END) AS rejected,
               SUM(CASE WHEN o.n_denied > 0 AND o.n_denied < o.n_lines THEN 1 ELSE 0 END) AS partial,
               SUM(o.first_pass) AS first_pass,
               SUM(o.received) AS received,
               SUM(ISNULL(c.amount, 0)) AS claimed_processed,
               SUM(o.denied_net) AS denied_amount
        FROM flagged o
        LEFT JOIN claimed c ON c.claim_id = o.claim_id
        OPTION (RECOMPILE);
        RETURN;
    END

    /* ------------------------------------------------------- KPI: pending
       pending_claims  = claims submitted in range with no remittance before @date_to
       pending_amount  = their payer share + Net of denied lines remitted in range      */
    IF @Section = 'kpi_pending'
    BEGIN
        ;WITH unremitted AS (
            SELECT COUNT(*) AS pending_claims,
                   SUM(ISNULL(s.amount, 0)) AS unremitted_amount
            FROM dbo.vw_Ins_Submissions s
            WHERE s.dt >= @date_from AND s.dt < @date_to
              AND (@branch_id IS NULL OR s.branch_id = @branch_id)
              AND NOT EXISTS (SELECT 1 FROM dbo.Remittance r
                              WHERE r.RemittanceId = s.claim_id
                                AND r.TransactionDate < @date_to)
        ),
        denied AS (
            SELECT SUM(s.amount) AS denied_amount
            FROM dbo.vw_Ins_Remittance s
            WHERE s.dt >= @date_from AND s.dt < @date_to
              AND (@branch_id IS NULL OR s.branch_id = @branch_id)
              AND s.denied = 1
        )
        SELECT u.pending_claims AS pending,
               ISNULL(u.unremitted_amount, 0) + ISNULL(d.denied_amount, 0) AS pending_amount
        FROM unremitted u
        CROSS JOIN denied d
        OPTION (RECOMPILE);
        RETURN;
    END

    /* ------------------------------------------------ Company performance */
    IF @Section = 'company_performance'
    BEGIN
        DECLARE @doc_on bit = CASE WHEN @doctor_ids  IS NOT NULL OR @doctor_null     = 1 THEN 1 ELSE 0 END;
        DECLARE @dep_on bit = CASE WHEN @departments IS NOT NULL OR @department_null = 1 THEN 1 ELSE 0 END;

        DECLARE @doc TABLE (id   int PRIMARY KEY);
        DECLARE @dep TABLE (name nvarchar(200) PRIMARY KEY);

        INSERT @doc (id)
        SELECT DISTINCT TRY_CAST(value AS int)
        FROM STRING_SPLIT(ISNULL(@doctor_ids, ''), ',')
        WHERE value <> '' AND TRY_CAST(value AS int) IS NOT NULL;

        INSERT @dep (name)
        SELECT DISTINCT value
        FROM STRING_SPLIT(ISNULL(@departments, ''), '|')
        WHERE value <> '';

        -- Filtered rows are read ONCE per source (date + branch + doctor/department filters).
        SELECT s.* INTO #sub FROM dbo.vw_Ins_Submissions s
        WHERE s.dt >= @date_from AND s.dt < @date_to
          AND (@branch_id IS NULL OR s.branch_id = @branch_id)
          AND (@doc_on = 0 OR s.doctor_id IN (SELECT id FROM @doc) OR (@doctor_null = 1 AND s.doctor_id IS NULL))
          AND (@dep_on = 0 OR s.department IN (SELECT name FROM @dep) OR (@department_null = 1 AND s.department IS NULL))
        OPTION (RECOMPILE);

        SELECT s.* INTO #res FROM dbo.vw_Ins_Resubmissions s
        WHERE s.dt >= @date_from AND s.dt < @date_to
          AND (@branch_id IS NULL OR s.branch_id = @branch_id)
          AND (@doc_on = 0 OR s.doctor_id IN (SELECT id FROM @doc) OR (@doctor_null = 1 AND s.doctor_id IS NULL))
          AND (@dep_on = 0 OR s.department IN (SELECT name FROM @dep) OR (@department_null = 1 AND s.department IS NULL))
        OPTION (RECOMPILE);

        SELECT s.* INTO #rem FROM dbo.vw_Ins_Remittance s
        WHERE s.dt >= @date_from AND s.dt < @date_to
          AND (@branch_id IS NULL OR s.branch_id = @branch_id)
          AND (@doc_on = 0 OR s.doctor_id IN (SELECT id FROM @doc) OR (@doctor_null = 1 AND s.doctor_id IS NULL))
          AND (@dep_on = 0 OR s.department IN (SELECT name FROM @dep) OR (@department_null = 1 AND s.department IS NULL))
        OPTION (RECOMPILE);

        ;WITH sub AS (
            SELECT ISNULL(s.company_id, -1) AS company_id, COUNT(DISTINCT s.claim_id) AS claims_submitted,
                   SUM(s.amount) AS claimed_amount
            FROM #sub s
            GROUP BY ISNULL(s.company_id, -1)
        ),
        res AS (
            SELECT ISNULL(s.company_id, -1) AS company_id, COUNT(DISTINCT s.claim_id) AS resubmitted_claims
            FROM #res s
            GROUP BY ISNULL(s.company_id, -1)
        ),
        rem_claims AS (
            SELECT s.claim_id, MAX(s.company_id) AS company_id,
                   SUM(CASE WHEN s.denied = 0 THEN s.amount ELSE 0 END) AS received,
                   MAX(s.denied) AS any_denied, MIN(s.dt) AS first_remittance
            FROM #rem s
            GROUP BY s.claim_id
        ),
        rem AS (
            SELECT ISNULL(company_id, -1) AS company_id, COUNT(*) AS remitted_claims,
                   SUM(any_denied) AS denied_claims, SUM(received) AS received_amount
            FROM rem_claims
            GROUP BY ISNULL(company_id, -1)
        ),
                pend AS (
            SELECT x.company_id,
                   SUM(x.pending_claims) AS pending_claims,
                   SUM(x.pending_amount) AS pending_amount
            FROM (
                -- claims submitted in range with no remittance yet
                SELECT ISNULL(s.company_id, -1) AS company_id, COUNT(*) AS pending_claims, SUM(s.amount) AS pending_amount
                FROM #sub s
                WHERE NOT EXISTS (SELECT 1 FROM dbo.Remittance r
                                  WHERE r.RemittanceId = s.claim_id AND r.TransactionDate < @date_to)
                GROUP BY ISNULL(s.company_id, -1)
                UNION ALL
                -- denied lines remitted in range (amount only, not counted as pending claims)
                SELECT ISNULL(d.company_id, -1), 0, SUM(d.amount)
                FROM #rem d
                WHERE d.denied = 1
                GROUP BY ISNULL(d.company_id, -1)
            ) x
            GROUP BY x.company_id
        ),
        tat AS (
            SELECT ISNULL(x.company_id, -1) AS company_id,
                   AVG(CAST(DATEDIFF(day, fs.first_submitted, x.first_remittance) AS float)) AS avg_days_to_remittance
            FROM rem_claims x
            CROSS APPLY (SELECT MIN(p.TransactionDate) AS first_submitted FROM dbo.EClaim_Submission p
                         WHERE p.ClaimId = x.claim_id AND p.Active = 1) fs
            WHERE fs.first_submitted IS NOT NULL
            GROUP BY ISNULL(x.company_id, -1)
        ),
        k AS (
            SELECT company_id FROM sub UNION SELECT company_id FROM res
            UNION SELECT company_id FROM rem UNION SELECT company_id FROM pend
        )
        SELECT k.company_id, ic.Name AS company,
               ISNULL(sub.claims_submitted, 0) AS claims_submitted, ISNULL(sub.claimed_amount, 0) AS claimed_amount,
               ISNULL(rem.remitted_claims, 0) AS remitted_claims, ISNULL(rem.received_amount, 0) AS received_amount,
               ISNULL(rem.denied_claims, 0) AS denied_claims, ISNULL(res.resubmitted_claims, 0) AS resubmitted_claims,
               ISNULL(pend.pending_claims, 0) AS pending_claims, ISNULL(pend.pending_amount, 0) AS pending_amount,
               tat.avg_days_to_remittance
        FROM k
        LEFT JOIN dbo.InsuranceCompany ic ON ic.Id = k.company_id
        LEFT JOIN sub  ON sub.company_id  = k.company_id
        LEFT JOIN res  ON res.company_id  = k.company_id
        LEFT JOIN rem  ON rem.company_id  = k.company_id
        LEFT JOIN pend ON pend.company_id = k.company_id
        LEFT JOIN tat  ON tat.company_id  = k.company_id;

        DROP TABLE #sub, #res, #rem;
        RETURN;
    END

    RAISERROR('usp_Insurance: unknown @Section "%s"', 16, 1, @Section);
END
GO




USE SHIFADB_Analytical;
GO

GRANT EXECUTE ON OBJECT::dbo.usp_Insurance
TO [gpt_user];
GO
