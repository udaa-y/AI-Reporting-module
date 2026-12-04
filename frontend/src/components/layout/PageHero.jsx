import { useBranch } from "../../branch/BranchContext.jsx";
import "./PageHero.css";

/**
 * Dark banner at the top of every module page: "<MODULE> · <branch>", title, subtitle, and
 * controls on the right (date filter…). Content placed in .page-content overlaps it.
 */
export default function PageHero({ module, title, subtitle, children }) {
  const { branchId, current } = useBranch();
  return (
    <section className="page-hero">
      <div className="page-hero__inner">
        <div>
          <p className="page-hero__eyebrow">
            {module} · {branchId === null ? "All branches" : current?.name ?? "Your branch"}
          </p>
          <h1 className="page-hero__title">{title}</h1>
          {subtitle && <p className="page-hero__subtitle">{subtitle}</p>}
        </div>
        {children}
      </div>
    </section>
  );
}
