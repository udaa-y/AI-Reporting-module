import { AlertTriangle, FileBarChart, RefreshCw } from "lucide-react";
import { useSearchParams } from "react-router-dom";

import { fetchReports } from "../api/insurance.js";
import PageHero from "../components/layout/PageHero.jsx";
import { useApi } from "../hooks/useApi.js";
import { REPORT_VIEWS } from "../reports/index.js";
import "../sections/appointments/AppointmentsSection.css";
import "../sections/insurance/Insurance.css";
import "../reports/Reports.css";
import "./HomePage.css";

/**
 * Reports page: picks a report (?report=<key>, default the first one) and shows
 * its view from frontend/src/reports/. Each view draws its own hero and content.
 */
export default function ReportsPage() {
  const [search, setSearch] = useSearchParams();
  const menu = useApi((signal) => fetchReports({ signal }), "reports");
  const reports = (menu.data?.reports ?? []).filter((r) => REPORT_VIEWS[r.key]);
  const report = reports.find((r) => r.key === search.get("report")) ?? reports[0];

  if (!report) {
    return (
      <div className="insurance-page">
        <PageHero module="Reports" title="Reports" />
        <div className="page-content">
          {menu.error ? (
            <div className="home-alert" role="alert">
              <AlertTriangle size={18} aria-hidden="true" />
              <span>{menu.error.message}</span>
              <button type="button" className="home-alert__retry" onClick={menu.reload}>
                <RefreshCw size={14} aria-hidden="true" /> Retry
              </button>
            </div>
          ) : (
            <section className="panel rep-empty">
              <FileBarChart size={22} aria-hidden="true" />
              {menu.loading ? "Loading reports…" : "No reports are available for your login."}
            </section>
          )}
        </div>
      </div>
    );
  }

   // Left-hand list of reports; the open report is highlighted.
  const sidebar = (
    <aside className="rep-sidenav" aria-label="Reports">
      <p className="rep-sidenav__title">Reports</p>
      <nav>
        {reports.map((r) => (
          <button
            key={r.key}
            type="button"
            className={`rep-sidenav__item${r.key === report.key ? " is-active" : ""}`}
            aria-current={r.key === report.key ? "page" : undefined}
            onClick={() => setSearch({ report: r.key })}
            title={r.description}
          >
            <FileBarChart size={16} aria-hidden="true" />
            <span>{r.title}</span>
          </button>
        ))}
      </nav>
    </aside>
  );

  const View = REPORT_VIEWS[report.key];
  return <View key={report.key} report={report} sidebar={sidebar} />;
}
