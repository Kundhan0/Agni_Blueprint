import { FileText, CheckCircle2, Clock } from "lucide-react";

export default function BlueprintList({ blueprints, selectedId, onSelect }) {
  return (
    <div className="flex-1 overflow-y-auto p-3">
      <div className="flex items-center justify-between mb-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Uploaded Blueprints
        </h2>
        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
          {blueprints.length}
        </span>
      </div>

      {blueprints.length === 0 ? (
        <p className="text-xs text-slate-500 py-6 text-center">
          No blueprints uploaded yet. Upload a PDF, image, DXF, SVG, IFC, or DWG above.
        </p>
      ) : (
        <div className="space-y-1.5">
          {blueprints.map((bp) => {
            const isSelected = bp.blueprint_id === selectedId;
            return (
              <button
                key={bp.blueprint_id}
                type="button"
                onClick={() => onSelect(bp.blueprint_id)}
                className={`w-full text-left rounded-lg border p-2.5 transition ${
                  isSelected
                    ? "border-sky-500 bg-sky-950/40"
                    : "border-slate-800 bg-slate-900/50 hover:border-slate-700"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <FileText className="h-3.5 w-3.5 text-sky-400 shrink-0" />
                    <span className="text-xs font-medium text-slate-100 truncate">
                      {bp.original_filename}
                    </span>
                  </div>
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-mono uppercase text-sky-300 shrink-0">
                    {bp.file_format}
                  </span>
                </div>
                <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-400">
                  <span>
                    {bp.factory_id} / {bp.floor_id}
                  </span>
                  <span className="flex items-center gap-1">
                    {bp.verification_status === "verified" ? (
                      <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                    ) : (
                      <Clock className="h-3 w-3 text-amber-400" />
                    )}
                    {bp.verification_status}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
