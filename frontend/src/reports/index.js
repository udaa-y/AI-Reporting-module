import AgeingReport from "./AgeingReport.jsx";

/**
 * Reports page: one view file per report, keyed like the backend
 * (app/report_controller/__init__.py → REPORTS). The report menu comes from
 * GET /api/reports, so a report only shows up when it is in BOTH lists and the
 * login may open it (ROLES in its backend file).
 *
 * Each view gets { report, picker } and draws the whole page (hero, filters,
 * drill-down, export). `picker` is the report dropdown to place in its hero.
 *
 * `compare` (or null): Compare Branches, shared by all reports (ReportsPage.jsx). Put
 * {compare?.button} next to the main heading and {compare?.panel({ from, to, params })}
 * under it; from/to are the report's dates, params any other filters its backend needs.
 *
 * To add a report: create <Name>Report.jsx here and add it below.
 */
export const REPORT_VIEWS = {
  ageing: AgeingReport,
};
