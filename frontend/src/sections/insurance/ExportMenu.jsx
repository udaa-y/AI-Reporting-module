import { useState } from "react";
import { FileSpreadsheet, FileText, Loader2 } from "lucide-react";

import echarts from "../../lib/echarts.js";

/** PNG of every chart on screen marked data-export="<name>" (for the PDF / Excel report). */
export function chartImages(root = document) {
  const images = {};
  root.querySelectorAll("[data-export]").forEach((el) => {
    const instance = echarts.getInstanceByDom(el.querySelector("[role='img']"));
    if (instance) {
      images[el.dataset.export] = instance.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#ffffff" });
    }
  });
  return images;
}

/** Excel / PDF buttons. `onExport(format)` returns a promise. */
export default function ExportMenu({ onExport }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  const run = async (format) => {
    setBusy(format);
    setError(null);
    try {
      await onExport(format);
    } catch (e) {
      console.error("[Insurance] Export failed:", e);
      setError(e.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="ins-export">
      {error && <span className="ins-export__error" role="alert">{error}</span>}
      <button type="button" className="ins-export__btn" onClick={() => run("xlsx")} disabled={Boolean(busy)}>
        {busy === "xlsx" ? <Loader2 size={15} className="ins-spin" /> : <FileSpreadsheet size={15} />} Excel
      </button>
      <button type="button" className="ins-export__btn" onClick={() => run("pdf")} disabled={Boolean(busy)}>
        {busy === "pdf" ? <Loader2 size={15} className="ins-spin" /> : <FileText size={15} />} PDF
      </button>
    </div>
  );
}
