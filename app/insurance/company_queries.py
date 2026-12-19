"""
app/insurance/company_queries.py
─────────────────────────────────
INSURANCE COMPANY PERFORMANCE table and chart of the Insurance page.

COMPANY_PERFORMANCE_TABLE calls the stored procedure section
  dbo.usp_Insurance @Section = 'company_performance'      (scripts/sql/005_insurance_SP.sql)
which returns one row per insurance company. To change a column's calculation, edit that
section in SQL Server. The columns shown on the page are listed in COMPANY_COLUMNS in
app/api/routes/insurance.py.
"""

# ── Procedure call helper ─────────────────────────────────────────────────────
# The route calls COMPANY_PERFORMANCE_TABLE.format(where=...) with its filter text and binds
# :named parameters. _Proc.format() turns the branch / doctor / department filters into
# procedure arguments.

class _Proc(str):
    def format(self, *args, **kw) -> str:          # noqa: A003 (same name as str.format on purpose)
        where = kw.get("where", "") or ""
        has_branch = bool(kw.get("branch") or kw.get("branch_r") or ":branch_id" in where)
        sql = str(self).replace("@@BRANCH@@", ":branch_id" if has_branch else "NULL")
        if "@@DOCTORS@@" in sql:
            # Filter values arrive as expanding bind parameters (:f_doctor / :f_department).
            # They are turned into one text list that the procedure splits.
            if ":f_doctor" in where:
                doctors = ("(SELECT ISNULL(STRING_AGG(CAST(e.Id AS varchar(20)), ','), '') "
                           "FROM dbo.Employee e WHERE e.Id IN :f_doctor)")
            elif "s.doctor_id IS NULL" in where:
                doctors = "''"
            else:
                doctors = "NULL"
            if ":f_department" in where:
                departments = ("(SELECT ISNULL(STRING_AGG(d.Department, '|'), '') "
                               "FROM (SELECT DISTINCT Department FROM dbo.Employee "
                               "WHERE Department IN :f_department) d)")
            elif "s.department IS NULL" in where:
                departments = "''"
            else:
                departments = "NULL"
            sql = (sql.replace("@@DOCTORS@@", doctors)
                      .replace("@@DEPARTMENTS@@", departments)
                      .replace("@@DOCTOR_NULL@@", "1" if "s.doctor_id IS NULL" in where else "0")
                      .replace("@@DEPARTMENT_NULL@@", "1" if "s.department IS NULL" in where else "0"))
        return sql


# ── Insurance company performance (stored procedure section) ──────────────────
# The route passes {where} (date range + branch + doctor/department filters as bound
# parameters). _Proc.format() converts it into procedure arguments.
COMPANY_PERFORMANCE_TABLE = _Proc(
    "SET NOCOUNT ON;\n"
    "DECLARE @doc nvarchar(max) = @@DOCTORS@@,\n"
    "        @dep nvarchar(max) = @@DEPARTMENTS@@;\n"
    "EXEC dbo.usp_Insurance @Section = 'company_performance', "
    "@date_from = :date_from, @date_to = :date_to, @branch_id = @@BRANCH@@, "
    "@doctor_ids = @doc, @doctor_null = @@DOCTOR_NULL@@, "
    "@departments = @dep, @department_null = @@DEPARTMENT_NULL@@")
