

	CREATE OR ALTER PROCEDURE [dbo].[SP_Ageing_Report_V2]
(
   @SubmissionFromDate DATE
  ,@SubmissionToDate   DATE
  ,@RemittanceFromDate DATE = NULL     -- Part 1 only
  ,@RemittanceToDate   DATE = NULL     -- Part 1 only
  ,@PeriodDays         INT  = NULL     -- Part 1 only (10 / 30 / 60 / 90 / custom; NULL = all)
  ,@BranchId           INT  = -1
  ,@AsOfDate           DATE = NULL     -- Part 2 only; NULL = today

  )
 
AS
BEGIN
  SET NOCOUNT ON;

  SET @AsOfDate = ISNULL(@AsOfDate, CAST(GETDATE() AS DATE));

   /*
    PART 1 : SETTLED CLAIMS
    Settled = Claimed (bill PayerShare) - Paid (latest remittance per service)
              - Write-off (ServiceBill.WriteoffAmount) <= 0
    Age     = first submission date -> settlement date
    Returns RESULT SETS 1, 2, 3
*/

  -- 1.1 Claims whose FIRST submission date falls in the selected range.
  --     Resubmissions / remittances after @SubmissionToDate are still considered.
  SELECT S.ClaimId, S.BranchId, MIN(S.TransactionDate) AS SubmissionDate, MIN(S.ServiceBillId) AS ServiceBillId
  INTO #Claims
  FROM dbo.EClaim_Submission S
  WHERE ISNULL(S.Active, 1) = 1 AND S.ClaimId IS NOT NULL
    AND (@BranchId <= 0 OR S.BranchId = @BranchId)
  GROUP BY S.ClaimId, S.BranchId
  HAVING MIN(S.TransactionDate) BETWEEN @SubmissionFromDate AND @SubmissionToDate
  OPTION (RECOMPILE);
  CREATE CLUSTERED INDEX IX ON #Claims (ClaimId, BranchId);

  -- 1.2 Latest remittance row per service (ActivityId):
  --     latest TransactionDate, then highest Id (same rule as Part 2)
  SELECT R.RemittanceId AS ClaimId, R.BranchId, R.ActivityId, R.Net, R.PaymentAmount, R.SettlementDate,
         ROW_NUMBER() OVER (PARTITION BY R.RemittanceId, R.BranchId, R.ActivityId ORDER BY R.TransactionDate DESC, R.Id DESC) AS rn
  INTO #Rem
  FROM dbo.Remittance R
  JOIN #Claims C ON C.ClaimId = R.RemittanceId AND C.BranchId = R.BranchId
  WHERE R.TransactionDate <= @AsOfDate;



  SELECT C.ClaimId, C.BranchId
        ,ISNULL(CL.Claimed, 0)                  AS Claimed
        ,ISNULL(RM.Paid, 0)                     AS Paid
        ,ISNULL(SB.WriteoffAmount, 0)           AS WriteoffAmount
        ,RM.SettlementDate
  INTO #Settled
  FROM #Claims C
  CROSS APPLY (SELECT SUM(ISNULL(D.PayerShare, 0)) AS Claimed
                 FROM dbo.ServiceBillDetails D
                WHERE D.BillId = C.ServiceBillId AND ISNULL(D.Active, 1) = 1) CL
  LEFT JOIN (SELECT ClaimId, BranchId
                   ,SUM(ISNULL(PaymentAmount, 0)) AS Paid
                   ,MAX(SettlementDate)           AS SettlementDate
               FROM #Rem
              WHERE rn = 1
              GROUP BY ClaimId, BranchId) RM ON RM.ClaimId = C.ClaimId AND RM.BranchId = C.BranchId
  LEFT JOIN dbo.ServiceBill SB ON SB.Id = C.ServiceBillId AND ISNULL(SB.Active, 1) = 1
  WHERE ISNULL(CL.Claimed, 0) - ISNULL(RM.Paid, 0) - ISNULL(SB.WriteoffAmount, 0) <= 0
    AND (RM.ClaimId IS NOT NULL OR ISNULL(SB.WriteoffAmount, 0) > 0);   -- needs a remittance or a write-off

  -- 1.4 Claim-level settled rows (base for all settled outputs below)
  SELECT C.ClaimId, C.BranchId
        ,P.Name                                                            AS PatientName
        ,E.Name                                                            AS DoctorName
        ,ISNULL(IC.Name, 'Unknown')                                        AS InsuranceCompany
        ,ISNULL(IC.Network, 'Unknown')                                     AS Network
        ,(SELECT STRING_AGG(X.ServiceName, ', ') WITHIN GROUP (ORDER BY X.ServiceName)
            FROM (SELECT DISTINCT SP.ServiceName
                    FROM dbo.ServiceBillDetails D
                    JOIN dbo.ServicePrescription SP ON SP.Id = D.ServicePrescriptionId
                   WHERE D.BillId = C.ServiceBillId AND ISNULL(D.Active, 1) = 1 AND SP.ServiceName IS NOT NULL) X) AS Services
        ,C.SubmissionDate
        ,ST.SettlementDate
        ,ST.Paid                                                           AS PaymentAmount
        ,ST.WriteoffAmount                                                 AS WrittenOffAmount
        ,AG.AgeingDays
        ,CASE WHEN AG.AgeingDays > 120 THEN 120
              WHEN AG.AgeingDays > 90  THEN 90
              WHEN AG.AgeingDays > 60  THEN 60
              WHEN AG.AgeingDays > 30  THEN 30
              ELSE 0 END                                                   AS AgeBucket
        ,CASE WHEN AG.AgeingDays IS NULL THEN 'Unknown'
              WHEN AG.AgeingDays > 120 THEN 'Over 120'
              WHEN AG.AgeingDays > 90  THEN 'Over 90'
              WHEN AG.AgeingDays > 60  THEN 'Over 60'
              WHEN AG.AgeingDays > 30  THEN 'Over 30'
              ELSE 'Within 30' END                                         AS AGE
  INTO #PSettled
  FROM #Claims C
  JOIN #Settled ST ON ST.ClaimId = C.ClaimId AND ST.BranchId = C.BranchId
  LEFT JOIN dbo.ServiceBill SB ON SB.Id = C.ServiceBillId
  LEFT JOIN dbo.Patient P      ON P.Id = SB.PatientId
  LEFT JOIN dbo.Employee E     ON E.Id = SB.DoctorId
  LEFT JOIN dbo.InsuranceCompany IC ON IC.Id = SB.InsuranceCompanyId
  CROSS APPLY (SELECT DATEDIFF(DAY, C.SubmissionDate, ST.SettlementDate) AS AgeingDays) AG
  WHERE (@RemittanceFromDate IS NULL OR ST.SettlementDate >= @RemittanceFromDate)
    AND (@RemittanceToDate   IS NULL OR ST.SettlementDate <= @RemittanceToDate)
    AND (@PeriodDays IS NULL OR AG.AgeingDays <= @PeriodDays);

  

  -- 1.6 RESULT SET 1 : Settled - network breakdown
  SELECT InsuranceCompany                                                  AS [Insurance Company]
        ,Network                                                           AS [Network]
        ,COUNT(*)                                                          AS [Settled Claims]
        ,SUM(PaymentAmount)                                                AS [Total Amount]
        ,SUM(CASE WHEN AgeBucket = 30  THEN PaymentAmount ELSE 0 END)      AS [Over 30]
        ,SUM(CASE WHEN AgeBucket = 60  THEN PaymentAmount ELSE 0 END)      AS [Over 60]
        ,SUM(CASE WHEN AgeBucket = 90  THEN PaymentAmount ELSE 0 END)      AS [Over 90]
        ,SUM(CASE WHEN AgeBucket = 120 THEN PaymentAmount ELSE 0 END)      AS [Over 120]
  FROM #PSettled
  GROUP BY InsuranceCompany, Network
  ORDER BY InsuranceCompany, Network;

  -- 1.7 RESULT SET 2 : Settled - claim-level detail
  SELECT ROW_NUMBER() OVER (ORDER BY SubmissionDate, ClaimId)              AS [S.No.]
        ,ClaimId              AS [Claim Id]
        ,PatientName          AS [Patient Name]
        ,DoctorName           AS [Doctor Name]
        ,InsuranceCompany     AS [Insurance Company]
        ,Network              AS [Network]
        ,Services             AS [Service (s)]
        ,SubmissionDate       AS [Submission Date]
        ,SettlementDate       AS [Settlement Date]
        ,PaymentAmount        AS [Payment Amount]
        ,WrittenOffAmount     AS [Written Off Amount]
        ,AgeingDays           AS [Ageing Period (Days)]
        ,AGE                  AS [AGE]
  FROM #PSettled
  ORDER BY [S.No.];


  /*section 2 : pending claims */

  -- 2.1 Claims whose FIRST submission date falls in the selected range.
  --     Resubmissions / remittances after @SubmissionToDate are still considered.
  SELECT S.ClaimId, S.BranchId, MIN(S.TransactionDate) AS SubmissionDate, MIN(S.ServiceBillId) AS ServiceBillId
  INTO #PClaims
  FROM dbo.EClaim_Submission S
  WHERE ISNULL(S.Active, 1) = 1 AND S.ClaimId IS NOT NULL
    AND (@BranchId <= 0 OR S.BranchId = @BranchId)
  GROUP BY S.ClaimId, S.BranchId
  HAVING MIN(S.TransactionDate) BETWEEN @SubmissionFromDate AND @SubmissionToDate
  OPTION (RECOMPILE);
  CREATE CLUSTERED INDEX IXP ON #PClaims (ClaimId, BranchId);

  -- 2.2 Claimed amount = total PayerShare of active bill lines
  --     (works even when no remittance exists yet; resubmissions cannot inflate it)
  SELECT C.ClaimId, C.BranchId, SUM(ISNULL(D.PayerShare, 0)) AS Claimed
  INTO #PClaimed
  FROM #PClaims C
  LEFT JOIN dbo.ServiceBillDetails D ON D.BillId = C.ServiceBillId AND ISNULL(D.Active, 1) = 1
  GROUP BY C.ClaimId, C.BranchId;
  CREATE CLUSTERED INDEX IXPC ON #PClaimed (ClaimId, BranchId);

  -- 2.3 Latest remittance row per service (ActivityId):
  --     latest TransactionDate, then highest Id (removes same-day duplicate sets)
  SELECT R.RemittanceId AS ClaimId, R.BranchId, R.ActivityId, R.PaymentAmount, R.DenialCode, R.TransactionDate,
         ROW_NUMBER() OVER (PARTITION BY R.RemittanceId, R.BranchId, R.ActivityId
                            ORDER BY R.TransactionDate DESC, R.Id DESC) AS rn
  INTO #PRem
  FROM dbo.Remittance R
  JOIN #PClaims C ON C.ClaimId = R.RemittanceId AND C.BranchId = R.BranchId
  WHERE R.TransactionDate <= @AsOfDate;

  -- 2.4 Paid amount per claim from the latest row of each service
  SELECT ClaimId, BranchId
        ,SUM(ISNULL(PaymentAmount, 0))                                     AS Paid
        ,SUM(CASE WHEN ISNULL(DenialCode, '') <> '' THEN 1 ELSE 0 END)     AS DeniedServices
        ,MAX(TransactionDate)                                              AS LastRemittanceDate
  INTO #PPaid
  FROM #PRem
  WHERE rn = 1
  GROUP BY ClaimId, BranchId;
  CREATE CLUSTERED INDEX IXPP ON #PPaid (ClaimId, BranchId);


    -- 2.5 Claim-level pending rows (base for all pending outputs below)
  --     AgeBucket: 0 = within 30 days, 30 = over 30, 60 = over 60, 90 = over 90, 120 = over 120
  SELECT C.ClaimId, C.BranchId
        ,P.Name                                                            AS PatientName
        ,E.Name                                                            AS DoctorName
        ,ISNULL(IC.Name, 'Unknown')                                        AS InsuranceCompany
        ,ISNULL(IC.Network, 'Unknown')                                     AS Network
        ,(SELECT STRING_AGG(X.ServiceName, ', ') WITHIN GROUP (ORDER BY X.ServiceName)
            FROM (SELECT DISTINCT SP.ServiceName
                    FROM dbo.ServiceBillDetails D
                    JOIN dbo.ServicePrescription SP ON SP.Id = D.ServicePrescriptionId
                   WHERE D.BillId = C.ServiceBillId AND ISNULL(D.Active, 1) = 1 AND SP.ServiceName IS NOT NULL) X) AS Services
        ,C.SubmissionDate
        ,PD.LastRemittanceDate
        ,CL.Claimed                                                        AS ClaimedAmount
        ,ISNULL(PD.Paid, 0)                                                AS PaidAmount
        ,ISNULL(SB.WriteoffAmount, 0)                                      AS WrittenOffAmount
        ,AMT.Pending                                                       AS PendingAmount
        ,ISNULL(PD.DeniedServices, 0)                                      AS DeniedServices
        ,DAYS.PendingDays
        ,CASE WHEN DAYS.PendingDays > 120 THEN 120
              WHEN DAYS.PendingDays > 90  THEN 90
              WHEN DAYS.PendingDays > 60  THEN 60
              WHEN DAYS.PendingDays > 30  THEN 30
              ELSE 0 END                                                   AS AgeBucket
        ,CASE WHEN DAYS.PendingDays > 120 THEN 'Over 120'
              WHEN DAYS.PendingDays > 90  THEN 'Over 90'
              WHEN DAYS.PendingDays > 60  THEN 'Over 60'
              WHEN DAYS.PendingDays > 30  THEN 'Over 30'
              ELSE 'Within 30' END                                         AS AGE
  INTO #PPending
  FROM #PClaims C
  JOIN #PClaimed CL            ON CL.ClaimId = C.ClaimId AND CL.BranchId = C.BranchId
  LEFT JOIN #PPaid PD          ON PD.ClaimId = C.ClaimId AND PD.BranchId = C.BranchId
  LEFT JOIN dbo.ServiceBill SB ON SB.Id = C.ServiceBillId AND ISNULL(SB.Active, 1) = 1
  LEFT JOIN dbo.Patient P      ON P.Id = SB.PatientId
  LEFT JOIN dbo.Employee E     ON E.Id = SB.DoctorId
  LEFT JOIN dbo.InsuranceCompany IC ON IC.Id = SB.InsuranceCompanyId
  CROSS APPLY (SELECT CL.Claimed - ISNULL(PD.Paid, 0) - ISNULL(SB.WriteoffAmount, 0) AS Pending) AMT
  CROSS APPLY (SELECT DATEDIFF(DAY, C.SubmissionDate, @AsOfDate) AS PendingDays) DAYS
  WHERE AMT.Pending > 0;

  

  -- 2.7 RESULT SET 2 : Network breakdown under each insurance company (dropdown level)
  SELECT InsuranceCompany                                                  AS [Insurance Company]
        ,Network                                                           AS [Network]
        ,COUNT(*)                                                          AS [Pending Claims]
        ,SUM(PendingAmount)                                                AS [Total Amount]
        ,SUM(CASE WHEN AgeBucket = 30  THEN PendingAmount ELSE 0 END)      AS [Over 30]
        ,SUM(CASE WHEN AgeBucket = 60  THEN PendingAmount ELSE 0 END)      AS [Over 60]
        ,SUM(CASE WHEN AgeBucket = 90  THEN PendingAmount ELSE 0 END)      AS [Over 90]
        ,SUM(CASE WHEN AgeBucket = 120 THEN PendingAmount ELSE 0 END)      AS [Over 120]
  FROM #PPending
  GROUP BY InsuranceCompany, Network
  ORDER BY InsuranceCompany, Network;

  -- 2.8 RESULT SET 3 : Claim-level detail (with AGE column)
  SELECT ROW_NUMBER() OVER (ORDER BY InsuranceCompany, Network, SubmissionDate, ClaimId) AS [S.No.]
        ,ClaimId              AS [Claim Id]
        ,PatientName          AS [Patient Name]
        ,DoctorName           AS [Doctor Name]
        ,InsuranceCompany     AS [Insurance Company]
        ,Network              AS [Network]
        ,Services             AS [Service (s)]
        ,SubmissionDate       AS [Submission Date]
        ,LastRemittanceDate   AS [Last Remittance Date]
        ,ClaimedAmount        AS [Claimed Amount]
        ,PaidAmount           AS [Paid Amount]
        ,WrittenOffAmount     AS [Written Off Amount]
        ,PendingAmount        AS [Pending Amount]
        ,DeniedServices       AS [Denied Services]
        ,PendingDays          AS [Pending Days]
        ,AGE                  AS [AGE]
        ,BranchId             AS [Branch Id]
  FROM #PPending
  ORDER BY [S.No.];
END



