import { RotateCcw } from "lucide-react";

import MultiSelect from "../../components/common/MultiSelect.jsx";

const NULL_TOKEN = "__null__";

/**
 * Options of a filter that depends on another one (f.depends_on, e.g. Network → Insurance
 * Company): only those whose `parent` is picked there. A value shared by several picked
 * parents is listed once, with their names ("Gold · Daman, ADNIC").
 */
function dependentOptions(f, parentFilter, parentValues) {
  const picked = new Set(parentValues.map(String));
  const parentName = (v) => parentFilter?.options.find((o) => String(o.value) === String(v))?.label ?? String(v);
  const byValue = new Map();
  for (const o of f.options) {
    if (o.value === NULL_TOKEN) continue;
    if (!picked.has(String(o.parent))) continue;
    const entry = byValue.get(o.value) ?? { value: o.value, label: o.label, parents: [] };
    entry.parents.push(parentName(o.parent));
    byValue.set(o.value, entry);
  }
  const many = parentValues.length > 1;
  const list = [...byValue.values()].map((e) => ({
    value: e.value, label: many ? `${e.label} · ${e.parents.join(", ")}` : e.label,
  }));
  return [...list, ...f.options.filter((o) => o.value === NULL_TOKEN)];
}

const article = (label) => `${/^[aeiou]/i.test(label) ? "an" : "a"} ${label.toLowerCase()}`;

/** One dropdown per filter the backend offers (app/dashboard/dimensions.py, app/insurance/trend_queries.py). */
export default function AppointmentFilters({ meta, value, onChange }) {
  if (!meta) return <div className="appt-filters is-loading" aria-hidden="true" />;
  const active = Object.values(value).some((v) => v.length);
  const byKey = Object.fromEntries(meta.filters.map((f) => [f.key, f]));

  // Changing a filter drops picks of filters that depend on it and are no longer listed.
  const change = (key, selected) => {
    const next = { ...value, [key]: selected };
    for (const f of meta.filters) {
      if (f.depends_on !== key || !next[f.key]?.length) continue;
      const allowed = new Set(dependentOptions(f, byKey[key], selected).map((o) => String(o.value)));
      next[f.key] = selected.length ? next[f.key].filter((v) => allowed.has(String(v))) : [];
    }
    onChange(next);
  };

  return (
    <div className="appt-filters">
      {meta.filters.map((f) => {
        const parentValues = f.depends_on ? (value[f.depends_on] ?? []).filter((v) => v !== NULL_TOKEN) : null;
        const waiting = f.depends_on && !parentValues.length;
        return (
          <MultiSelect
            key={f.key}
            label={f.label}
            options={f.depends_on ? (waiting ? [] : dependentOptions(f, byKey[f.depends_on], parentValues)) : f.options}
            value={value[f.key] ?? []}
            disabled={Boolean(waiting)}
            hint={waiting ? `Pick ${article(byKey[f.depends_on]?.label ?? "filter")} first` : undefined}
            onChange={(selected) => change(f.key, selected)}
          />
        );
      })}
      {active && (
        <button type="button" className="appt-filters__reset" onClick={() => onChange({})}>
          <RotateCcw size={13} aria-hidden="true" /> Reset filters
        </button>
      )}
    </div>
  );
}
