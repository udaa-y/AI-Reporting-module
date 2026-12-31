CREATE  OR ALTER PROCEDURE [dbo].[SP_Denial_Analysis_Report_V2]  
(  
   @FromDate           DATE                 -- Remittance.SettlementDate  
  ,@ToDate             DATE  
  ,@BranchId           INT = -1  
  ,@InsuranceCompanyId INT = -1  
)  
AS  
BEGIN  
  SET NOCOUNT ON;  
  
  -- 1. Claim -> bill (first active submission of the claim, same as ageing report)  
  SELECT S.ClaimId, S.BranchId, MIN(S.ServiceBillId) AS ServiceBillId  
  INTO #ClaimBill  
  FROM dbo.EClaim_Submission S  
  WHERE ISNULL(S.Active, 1) = 1 AND S.ClaimId IS NOT NULL  
    AND (@BranchId <= 0 OR S.BranchId = @BranchId)  
  GROUP BY S.ClaimId, S.BranchId  
  OPTION (RECOMPILE);  
  CREATE CLUSTERED INDEX IXCB ON #ClaimBill (ClaimId, BranchId);  
  
  -- 2. Remittance lines settled in the range, ONE row per service:  
  --    latest TransactionDate, then highest Id (removes repeated fetches / same-day duplicate sets)  
  SELECT X.Id, X.RemittanceId AS ClaimId, X.BranchId, X.ActivityId, X.DenialCode, X.Net, X.PaymentAmount, X.SenderId  
        ,ISNULL(NULLIF(LTRIM(RTRIM(X.Network)), ''), 'Unknown') AS Network     -- network from Remittance  
  INTO #Lines  
  FROM (SELECT R.*,  
               ROW_NUMBER() OVER (PARTITION BY R.RemittanceId, R.BranchId, R.ActivityId  
                                  ORDER BY R.TransactionDate DESC, R.Id DESC) AS rn  
          FROM dbo.Remittance R  
         WHERE R.SettlementDate BETWEEN @FromDate AND @ToDate  
           AND (@BranchId <= 0 OR R.BranchId = @BranchId)) X  
  WHERE X.rn = 1  
  OPTION (RECOMPILE);  
  
  -- 3. Attach insurer and write-off; compute shortfall per line  
  SELECT L.ClaimId, L.BranchId, L.ActivityId, L.DenialCode, L.SenderId, L.Network  
        ,ISNULL(L.Net, 0)                                   AS Net  
        ,ISNULL(L.PaymentAmount, 0)                         AS Paid  
        ,CASE WHEN L.PaymentAmount IS NULL THEN 1 ELSE 0 END AS UnknownPaid  
        ,CASE WHEN ISNULL(L.DenialCode, '') <> '' THEN 1 ELSE 0 END AS IsDenied  
        ,SB.InsuranceCompanyId  
		,SB.VerifiedBy                                      AS VerifiedById
        ,CAST(ISNULL(SB.WriteoffAmount, 0) AS DECIMAL(18, 2)) AS ClaimWriteoff  
        ,CASE WHEN ISNULL(L.Net, 0) - ISNULL(L.PaymentAmount, 0) > 0  
              THEN ISNULL(L.Net, 0) - ISNULL(L.PaymentAmount, 0) ELSE 0 END AS Shortfall  
  INTO #Base  
  FROM #Lines L  
  LEFT JOIN #ClaimBill CB ON CB.ClaimId = L.ClaimId AND CB.BranchId = L.BranchId  
  LEFT JOIN dbo.ServiceBill SB ON SB.Id = CB.ServiceBillId AND ISNULL(SB.Active, 1) = 1;  
  
  DELETE FROM #Base WHERE @InsuranceCompanyId > 0 AND ISNULL(InsuranceCompanyId, -1) <> @InsuranceCompanyId;  
  
  -- 4. Spread the bill-level write-off over the claim's short-paid lines (proportional to shortfall)  
  SELECT B.*  
        ,IC.Name                                            AS InsurerName  
        ,CA.WriteoffAlloc  
        ,B.Shortfall - CA.WriteoffAlloc                     AS Remaining  
  INTO #Calc  
  FROM (SELECT *, SUM(Shortfall) OVER (PARTITION BY ClaimId, BranchId) AS ClaimShortfall FROM #Base) B  
  LEFT JOIN dbo.InsuranceCompany IC ON IC.Id = B.InsuranceCompanyId  
  CROSS APPLY (SELECT CAST(CASE WHEN B.ClaimShortfall > 0  
                                THEN B.Shortfall * (CASE WHEN B.ClaimWriteoff > B.ClaimShortfall THEN B.ClaimShortfall ELSE B.ClaimWriteoff END)  
                                     / B.ClaimShortfall  
                                ELSE 0 END AS DECIMAL(18, 2)) AS WriteoffAlloc) CA;  
  
  -- 5. Final line set with display names  
  SELECT ISNULL(InsurerName, 'Payer ' + ISNULL(SenderId, '?')) AS Insurer  
        ,Network, ClaimId, DenialCode, IsDenied, UnknownPaid  
        ,Net, Paid, Shortfall, WriteoffAlloc, Remaining, VerifiedById
  INTO #Final  
  FROM #Calc;  
  
  -- RESULT SET 1 : Insurer + network summary (one row per network under each insurer)  
  SELECT Insurer                                                                         AS [Insurance Company]  
        ,Network                                                                         AS [Network]  
        ,COUNT(*)                                        AS [Total Lines]  
        ,SUM(IsDenied)                                                                   AS [Denied Lines]  
        ,COUNT(DISTINCT CASE WHEN IsDenied = 1 THEN ClaimId END)                         AS [Claims Affected]  
        ,CAST(100.0 * SUM(IsDenied) / COUNT(*) AS DECIMAL(5, 2))                         AS [Denial Rate %]  
        ,SUM(CASE WHEN IsDenied = 1 THEN Net END)                                        AS [Claimed Amount (Denied Lines)]  
        ,SUM(CASE WHEN IsDenied = 1 THEN Shortfall ELSE 0 END)                           AS [Denied Amount]  
        ,SUM(CASE WHEN IsDenied = 1 THEN WriteoffAlloc ELSE 0 END)                       AS [Written Off Amount]  
        ,SUM(CASE WHEN IsDenied = 1 THEN Remaining ELSE 0 END)                           AS [Denied Amount After Write-off]  
        ,SUM(CASE WHEN IsDenied = 0 THEN Remaining ELSE 0 END)                           AS [Short Paid, No Code]  
        ,SUM(UnknownPaid)                                                                AS [Unknown Paid Lines]  
  FROM #Final  
  GROUP BY Insurer, Network  
  ORDER BY Insurer, Network;  
  
  -- RESULT SET 2 : Denial code detail per insurer + network (with reason)  
  WITH Tot AS (SELECT Insurer, Network, COUNT(*) AS AllLines FROM #Final GROUP BY Insurer, Network)  
  SELECT F.Insurer                                                                       AS [Insurance Company]  
        ,F.Network                                                                       AS [Network]  
        ,F.DenialCode                                                                    AS [Denial Code]  
        ,DM.DenialDescription                                                                       AS [Denial Reason]   -- verify DenialMaster column name  
        ,COUNT(*)                                                                        AS [Denied Lines]  
        ,COUNT(DISTINCT F.ClaimId)                                                       AS [Claims Affected]  
        ,SUM(F.Net)                                                                      AS [Claimed Amount]  
        ,SUM(F.Paid)                                                                     AS [Paid Amount]  
        ,SUM(F.Shortfall)                                                                AS [Denied Amount]  
        ,SUM(F.WriteoffAlloc)                                                            AS [Written Off Amount]  
        ,SUM(F.Remaining)                                                                AS [Denied Amount After Write-off]  
        ,SUM(F.UnknownPaid)                                                              AS [Unknown Paid Lines]  
        ,CAST(100.0 * COUNT(*) / T.AllLines AS DECIMAL(5, 2))                            AS [Denial Rate %]  
  FROM #Final F  
  JOIN Tot T ON T.Insurer = F.Insurer AND T.Network = F.Network  
  OUTER APPLY (SELECT TOP 1 M.DenialDescription FROM dbo.DenialMaster M WHERE M.DenialCode = F.DenialCode) DM  
  WHERE F.IsDenied = 1  
  GROUP BY F.Insurer, F.Network, F.DenialCode, DM.DenialDescription, T.AllLines  
  ORDER BY F.Insurer, F.Network, [Denied Lines] DESC;  

  -- RESULT SET 3 : Claim-level detail for each insurer + network + denial code
  SELECT F.Insurer                                                                       AS [Insurance Company]
        ,F.Network                                                                       AS [Network]
        ,F.DenialCode                                                                    AS [Denial Code]
        ,DM.DenialDescription                                                                       AS [Denial Reason]
        ,F.ClaimId                                                                       AS [Claim Id]
        ,ISNULL(E.Name, 'Not verified')                                                  AS [Verified By]
        ,COUNT(*)                                                                        AS [Denied Lines]
        ,SUM(F.Net)                                                                      AS [Claimed Amount]
        ,SUM(F.Paid)                                                                     AS [Paid Amount]
        ,SUM(F.Shortfall)                                                                AS [Denied Amount]
        ,SUM(F.WriteoffAlloc)                                                            AS [Written Off Amount]
        ,SUM(F.Remaining)                                                                AS [Denied Amount After Write-off]
  FROM #Final F
  OUTER APPLY (SELECT TOP 1 M.DenialDescription FROM dbo.DenialMaster M WHERE M.DenialCode = F.DenialCode) DM
  LEFT JOIN dbo.Employee E ON E.Id = F.VerifiedById
  WHERE F.IsDenied = 1
  GROUP BY F.Insurer, F.Network, F.DenialCode, DM.DenialDescription, F.ClaimId, E.Name
  ORDER BY F.Insurer, F.Network, F.DenialCode, F.ClaimId;

END
