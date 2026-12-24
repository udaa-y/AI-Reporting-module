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
 * To add a report: create <Name>Report.jsx here and add it below.
 */
export const REPORT_VIEWS = {
  ageing: AgeingReport,
};
