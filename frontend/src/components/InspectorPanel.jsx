import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Flame,
  Play,
  ShieldCheck,
  History,
} from "lucide-react";
import SelectedObjectEditor from "./SelectedObjectEditor";

const RISK_BADGE_CLS = {
  critical: "bg-rose-950/80 text-rose-300 border border-rose-700",
  high: "bg-orange-950/80 text-orange-300 border border-orange-700",
  moderate: "bg-amber-950/80 text-amber-300 border border-amber-700",
  low: "bg-emerald-950/80 text-emerald-300 border border-emerald-700",
  unknown: "bg-slate-800 text-slate-300 border border-slate-700",
};

export default function InspectorPanel({
  blueprint,
  results,
  parsedSummary,
  pagesInfo,
  textsInfo,
  auditLogs,
  hazardReport,
  safetyZoneReport,
  selection,
  onSelectObject,
  editorMode,
  onChangeEditorMode,
  onApplyCorrections,
  onRunHazard,
  onRunSafetyZones,
  onProcess,
  onConfirmUnits,
  onVerify,
  onExport,
}) {
  const [selectedUnits, setSelectedUnits] = useState("metres");
  const [sdsMaterial, setSdsMaterial] = useState("");
  const [sdsFlammability, setSdsFlammability] = useState(3);
  const [hotWorkPermitted, setHotWorkPermitted] = useState(false);
  const [busy, setBusy] = useState(false);

  if (!blueprint) {
    return (
      <div className="p-4 text-xs text-slate-500">
        Select a blueprint to inspect metadata, edit rooms/equipment, verify layout data, and view audit logs.
      </div>
    );
  }

  const runAction = async (fn) => {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };

  const rooms = results?.rooms || [];
  const equipment = results?.equipment || [];
  const safetySymbols = results?.safety_symbols || [];
  const uncertainties = results?.uncertainties || [];

  const verifiedRooms = rooms.filter((r) => r.verification_status === "verified").length;
  const verifiedEqAndSym = [...equipment, ...safetySymbols].filter(
    (x) => x.verification_status === "verified"
  ).length;
  const totalEqAndSym = equipment.length + safetySymbols.length;
  const openUncertainties = uncertainties.filter((u) => !u.resolved).length;

  const verifyAllEntities = async () => {
    const corrections = [];
    for (const r of rooms) {
      if (r.verification_status !== "verified") {
        corrections.push({
          target_type: "room",
          target_id: r.room_id,
          action: "verify",
          payload: {},
          reason: "Batch human verification",
        });
      }
    }
    for (const eq of equipment) {
      if (eq.verification_status !== "verified") {
        corrections.push({
          target_type: "equipment",
          target_id: eq.equipment_id,
          action: "verify",
          payload: {},
          reason: "Batch human verification",
        });
      }
    }
    for (const sym of safetySymbols) {
      if (sym.verification_status !== "verified") {
        corrections.push({
          target_type: "safety_symbol",
          target_id: sym.symbol_id,
          action: "verify",
          payload: {},
          reason: "Batch human verification",
        });
      }
    }
    corrections.push({
      target_type: "blueprint",
      target_id: blueprint.blueprint_id,
      action: "verify",
      payload: {},
      reason: "Completed Stage 6 human layout review",
    });

    await onApplyCorrections(blueprint.blueprint_id, corrections, {
      markBlueprintVerified: true,
      toastMessage: "All reviewed objects and blueprint marked verified.",
    });
  };

  return (
    <div className="flex-1 overflow-y-auto p-3 space-y-4 text-xs">
      {/* Stage 6 Selected Object Editor */}
      <SelectedObjectEditor
        blueprintId={blueprint.blueprint_id}
        units={blueprint.units}
        results={results}
        textsInfo={textsInfo}
        selection={selection}
        editorMode={editorMode}
        onChangeEditorMode={onChangeEditorMode}
        onClearSelection={() => {
          onSelectObject(null);
          onChangeEditorMode("select");
        }}
        onApplyCorrections={onApplyCorrections}
      />

      {/* Human Verification Progress */}
      {results && (
        <section className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Human Verification Checklist
          </h3>
          <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 space-y-1.5 text-[11px]">
            <div className="flex justify-between">
              <span className="text-slate-400">Rooms Verified</span>
              <span className="font-mono text-emerald-300">
                {verifiedRooms} / {rooms.length}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Equipment &amp; Symbols Verified</span>
              <span className="font-mono text-amber-300">
                {verifiedEqAndSym} / {totalEqAndSym}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Open Uncertainties</span>
              <span className={`font-mono ${openUncertainties > 0 ? "text-amber-400" : "text-emerald-400"}`}>
                {openUncertainties}
              </span>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => runAction(verifyAllEntities)}
              className="mt-1 w-full flex items-center justify-center gap-1.5 rounded bg-emerald-700 hover:bg-emerald-600 disabled:bg-slate-800 px-2.5 py-1.5 text-[11px] font-medium text-white"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Verify All Items &amp; Certify Layout
            </button>
          </div>
        </section>
      )}

      {/* Metadata Summary */}
      <section className="space-y-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Blueprint Metadata
        </h3>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 space-y-1.5 text-[11px]">
          <div className="flex justify-between gap-2">
            <span className="text-slate-400">Status</span>
            <span className="font-mono text-sky-300">{blueprint.status}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-slate-400">Verification</span>
            <span
              className={`font-mono ${
                blueprint.verification_status === "verified" ? "text-emerald-400" : "text-amber-300"
              }`}
            >
              {blueprint.verification_status}
            </span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-slate-400">Units</span>
            <span
              className={`font-mono ${
                blueprint.units === "unknown" ? "text-amber-400" : "text-emerald-400"
              }`}
            >
              {blueprint.units} ({blueprint.unit_source})
            </span>
          </div>
          <div>
            <span className="text-slate-400 block">SHA-256 (Immutable Source)</span>
            <span className="font-mono text-[10px] text-slate-300 break-all">
              {blueprint.sha256}
            </span>
          </div>
        </div>
      </section>

      {/* Equipment & Fire Safety List (click to select & edit) */}
      {results && (
        <section className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Equipment &amp; Fire Safety ({totalEqAndSym})
          </h3>
          {(equipment.length > 0 || safetySymbols.length > 0) && (
            <div className="space-y-1 max-h-36 overflow-y-auto">
              {safetySymbols.map((sym) => {
                const active = selection?.kind === "safety_symbol" && selection?.id === sym.symbol_id;
                return (
                  <button
                    type="button"
                    key={sym.symbol_id}
                    onClick={() => onSelectObject({ kind: "safety_symbol", id: sym.symbol_id })}
                    className={`w-full flex items-center justify-between rounded border px-2 py-1 text-[10px] text-left transition ${
                      active
                        ? "border-yellow-400 bg-rose-950/60"
                        : "border-rose-900/60 bg-rose-950/30 hover:border-rose-700"
                    }`}
                  >
                    <span className="text-rose-300 truncate">
                      {sym.verification_status === "verified" ? "✓ " : ""}
                      {sym.symbol_type}: {sym.label || sym.symbol_id}
                    </span>
                    <span className="font-mono text-slate-400 shrink-0 ml-1">
                      {sym.confidence != null ? `${Math.round(sym.confidence * 100)}%` : "-"}
                    </span>
                  </button>
                );
              })}
              {equipment.map((eq) => {
                const active = selection?.kind === "equipment" && selection?.id === eq.equipment_id;
                return (
                  <button
                    type="button"
                    key={eq.equipment_id}
                    onClick={() => onSelectObject({ kind: "equipment", id: eq.equipment_id })}
                    className={`w-full flex items-center justify-between rounded border px-2 py-1 text-[10px] text-left transition ${
                      active
                        ? "border-yellow-400 bg-amber-950/60"
                        : "border-amber-900/60 bg-amber-950/30 hover:border-amber-700"
                    }`}
                  >
                    <span className="text-amber-300 truncate">
                      {eq.verification_status === "verified" ? "✓ " : ""}
                      {eq.object_type}: {eq.label || eq.name || eq.equipment_id}
                    </span>
                    <span className="font-mono text-slate-400 shrink-0 ml-1">
                      {eq.confidence != null ? `${Math.round(eq.confidence * 100)}%` : "-"}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* Structure & Rooms List (click to select & edit) */}
      {results && (
        <section className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Rooms &amp; Connectivity
          </h3>
          <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 space-y-1 text-[11px]">
            <div className="flex justify-between">
              <span className="text-slate-400">Detected Rooms</span>
              <span className="font-mono text-emerald-300">{rooms.length}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Doors / Exits</span>
              <span className="font-mono text-rose-300">{results.doors?.length || 0}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Room Connections</span>
              <span className="font-mono text-cyan-300">{results.connections?.length || 0}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Extracted Texts</span>
              <span className="font-mono text-purple-300">{textsInfo?.count || 0}</span>
            </div>
          </div>
          {rooms.length > 0 && (
            <div className="space-y-1 max-h-36 overflow-y-auto">
              {rooms.map((rm) => {
                const active = selection?.kind === "room" && selection?.id === rm.room_id;
                return (
                  <button
                    type="button"
                    key={rm.room_id}
                    onClick={() => onSelectObject({ kind: "room", id: rm.room_id })}
                    className={`w-full flex items-center justify-between rounded border px-2 py-1 text-[10px] text-left transition ${
                      active
                        ? "border-yellow-400 bg-slate-800"
                        : "border-slate-800 bg-slate-900/40 hover:border-slate-600"
                    }`}
                  >
                    <span className="text-emerald-300 truncate">
                      {rm.verification_status === "verified" ? "✓ " : ""}
                      {rm.name || "Unnamed Room"}
                    </span>
                    <span className="font-mono text-slate-400 shrink-0 ml-1">
                      {rm.confidence != null ? `${Math.round(rm.confidence * 100)}%` : "-"}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* Stage 2 Parsing Summary */}
      {parsedSummary?.parsed && (
        <section className="space-y-1.5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Source Geometry Stats
          </h3>
          <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 space-y-1 text-[11px]">
            <div className="flex justify-between">
              <span className="text-slate-400">Pages</span>
              <span className="font-mono text-slate-200">{pagesInfo?.page_count || 1}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Vector Entities / Texts</span>
              <span className="font-mono text-sky-300">
                {parsedSummary.vector_entity_count} / {parsedSummary.text_entity_count}
              </span>
            </div>
          </div>
        </section>
      )}

      {/* Pipeline & Export Actions */}
      <section className="space-y-2">
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => runAction(() => onProcess(blueprint.blueprint_id))}
            className="flex items-center justify-center gap-1.5 rounded bg-indigo-600 hover:bg-indigo-500 disabled:bg-slate-700 px-2.5 py-1.5 text-xs font-medium text-white"
          >
            <Play className="h-3.5 w-3.5" />
            {blueprint.status === "uploaded" ? "Process" : "Reprocess"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => runAction(() => onExport(blueprint.blueprint_id))}
            className="flex items-center justify-center gap-1.5 rounded border border-slate-700 bg-slate-800 hover:bg-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-100"
          >
            <Download className="h-3.5 w-3.5" />
            Export JSON
          </button>
        </div>

        {/* Unit Confirmation */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 space-y-2">
          <label className="block text-[11px] font-medium text-slate-300">
            Confirm / Update Drawing Units
          </label>
          <div className="flex gap-1.5">
            <select
              value={selectedUnits}
              onChange={(e) => setSelectedUnits(e.target.value)}
              className="flex-1 rounded bg-slate-950 border border-slate-700 px-2 py-1 text-xs text-slate-100"
            >
              <option value="metres">metres</option>
              <option value="millimetres">millimetres</option>
              <option value="centimetres">centimetres</option>
              <option value="feet">feet</option>
              <option value="inches">inches</option>
            </select>
            <button
              type="button"
              disabled={busy}
              onClick={() => runAction(() => onConfirmUnits(blueprint.blueprint_id, selectedUnits))}
              className="rounded bg-sky-600 hover:bg-sky-500 px-2.5 py-1 text-xs font-medium text-white"
            >
              Save
            </button>
          </div>
        </div>

        <button
          type="button"
          disabled={busy || blueprint.verification_status === "verified"}
          onClick={() => runAction(() => onVerify(blueprint.blueprint_id))}
          className="w-full flex items-center justify-center gap-1.5 rounded border border-emerald-700/70 bg-emerald-950/40 hover:bg-emerald-800/50 disabled:bg-slate-800 disabled:text-slate-500 px-3 py-1.5 text-xs font-medium text-emerald-300"
        >
          <ShieldCheck className="h-3.5 w-3.5" />
          {blueprint.verification_status === "verified" ? "Blueprint Verified" : "Mark Metadata Verified"}
        </button>
      </section>

      {/* Stage 8 Hazard Classification Interface */}
      {results && (
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
              <Flame className="h-3.5 w-3.5 text-orange-400" />
              Stage 8 Hazard AI
            </h3>
            {hazardReport && (
              <span
                className={`rounded px-1.5 py-0.5 text-[10px] font-mono uppercase ${
                  RISK_BADGE_CLS[hazardReport.overall_fire_risk] || RISK_BADGE_CLS.unknown
                }`}
              >
                {hazardReport.overall_fire_risk} risk
              </span>
            )}
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 space-y-2 text-[11px]">
            <div className="grid grid-cols-3 gap-1.5">
              <input
                type="text"
                placeholder="SDS Material (opt.)"
                value={sdsMaterial}
                onChange={(e) => setSdsMaterial(e.target.value)}
                className="col-span-2 rounded bg-slate-950 border border-slate-700 px-2 py-1 text-[11px] text-slate-100"
              />
              <select
                value={sdsFlammability}
                onChange={(e) => setSdsFlammability(Number(e.target.value))}
                title="NFPA Flammability Rating"
                className="rounded bg-slate-950 border border-slate-700 px-1.5 py-1 text-[11px] text-slate-100"
              >
                <option value={0}>F0</option>
                <option value={1}>F1</option>
                <option value={2}>F2</option>
                <option value={3}>F3</option>
                <option value={4}>F4</option>
              </select>
            </div>

            <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={hotWorkPermitted}
                onChange={(e) => setHotWorkPermitted(e.target.checked)}
                className="rounded border-slate-600 bg-slate-950"
              />
              <span>Hot-work operations permitted</span>
            </label>

            <button
              type="button"
              disabled={busy}
              onClick={() =>
                runAction(() =>
                  onRunHazard(blueprint.blueprint_id, {
                    sds_records: sdsMaterial.trim()
                      ? [{ material_name: sdsMaterial.trim(), nfpa_flammability: sdsFlammability }]
                      : [],
                    operational_context: { hot_work_permitted: hotWorkPermitted },
                  })
                )
              }
              className="w-full flex items-center justify-center gap-1.5 rounded bg-orange-600 hover:bg-orange-500 disabled:bg-slate-700 px-2.5 py-1.5 text-[11px] font-medium text-white"
            >
              <Flame className="h-3.5 w-3.5" />
              Run Hazard Classification
            </button>
          </div>

          {hazardReport?.room_assessments?.length > 0 && (
            <div className="space-y-1 max-h-40 overflow-y-auto">
              {hazardReport.room_assessments.map((ra) => (
                <button
                  type="button"
                  key={ra.room_id}
                  onClick={() => onSelectObject({ kind: "room", id: ra.room_id })}
                  className="w-full rounded border border-slate-800 bg-slate-900/50 hover:border-orange-700/70 p-2 text-left text-[10px] space-y-1"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-medium text-slate-200 truncate">
                      {ra.room_name || ra.room_id}
                    </span>
                    <span
                      className={`rounded px-1 py-0.5 font-mono uppercase ${
                        RISK_BADGE_CLS[ra.fire_risk_level] || RISK_BADGE_CLS.unknown
                      }`}
                    >
                      {ra.fire_risk_level} ({ra.risk_percentage ?? 0}%)
                    </span>
                  </div>
                  <div className="flex justify-between text-slate-400">
                    <span>{ra.hazard_class}</span>
                    <span>mat: {ra.stored_material}</span>
                  </div>
                  {ra.risk_details && (
                    <div className="text-[9px] text-slate-300 leading-snug">
                      {ra.risk_details}
                    </div>
                  )}
                  {ra.requires_clarification && ra.clarification_questions?.length > 0 && (
                    <div className="text-amber-300 truncate">
                      ? {ra.clarification_questions[0]}
                    </div>
                  )}
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Stage 9 Safety Zone Engine */}
      {results && (
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
              <ShieldCheck className="h-3.5 w-3.5 text-cyan-400" />
              Stage 9 Safety Zone Engine
            </h3>
            {safetyZoneReport && (
              <span
                className={`rounded px-1.5 py-0.5 text-[10px] font-mono ${
                  safetyZoneReport.status === "evaluated"
                    ? "bg-emerald-950/70 text-emerald-300 border border-emerald-700"
                    : safetyZoneReport.status === "provisional_unverified"
                      ? "bg-amber-950/70 text-amber-300 border border-amber-700"
                      : "bg-rose-950/70 text-rose-300 border border-rose-700"
                }`}
              >
                {safetyZoneReport.status === "evaluated"
                  ? "verified run"
                  : safetyZoneReport.status === "provisional_unverified"
                    ? "provisional"
                    : "blocked"}
              </span>
            )}
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            <button
              type="button"
              disabled={busy}
              onClick={() => runAction(() => onRunSafetyZones(blueprint.blueprint_id, { allow_provisional: false }))}
              className="flex items-center justify-center gap-1 rounded bg-cyan-700 hover:bg-cyan-600 disabled:bg-slate-700 px-2 py-1.5 text-[11px] font-medium text-white"
            >
              Run Verified
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => runAction(() => onRunSafetyZones(blueprint.blueprint_id, { allow_provisional: true }))}
              className="flex items-center justify-center gap-1 rounded border border-slate-700 bg-slate-800 hover:bg-slate-700 disabled:bg-slate-800 px-2 py-1.5 text-[11px] font-medium text-slate-200"
            >
              Provisional
            </button>
          </div>

          {safetyZoneReport?.blocking_reasons?.length > 0 && (
            <div className="rounded border border-rose-800/70 bg-rose-950/30 p-2 text-[10px] text-rose-200 space-y-1">
              {safetyZoneReport.blocking_reasons.map((msg, i) => (
                <div key={i}>• {msg}</div>
              ))}
            </div>
          )}

          {safetyZoneReport?.room_zones?.length > 0 && safetyZoneReport.status !== "blocked_unverified_or_unknown_units" && (
            <div className="space-y-1 max-h-36 overflow-y-auto">
              {safetyZoneReport.room_zones.map((rz) => (
                <button
                  type="button"
                  key={rz.room_id}
                  onClick={() => onSelectObject({ kind: "room", id: rz.room_id })}
                  className="w-full rounded border border-slate-800 bg-slate-900/50 hover:border-cyan-700/70 p-2 text-left text-[10px] space-y-0.5"
                >
                  <div className="flex justify-between gap-1">
                    <span className="font-medium text-slate-200 truncate">{rz.room_name || rz.room_id}</span>
                    <span className="font-mono text-cyan-300">
                      {rz.recommended_buffer_m != null ? `${rz.recommended_buffer_m}m buf` : "-"}
                    </span>
                  </div>
                  <div className="flex justify-between text-slate-400">
                    <span className="truncate">{rz.zone_category.replace(/_/g, " ")}</span>
                    <span className="font-mono">
                      {rz.egress_distance_m != null ? `exit ${rz.egress_distance_m}m` : "no exit path"}
                    </span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Uncertainties */}
      <section className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Uncertainties
          </h3>
          <span className="text-[10px] text-amber-400">{uncertainties.length}</span>
        </div>
        {uncertainties.length === 0 ? (
          <div className="flex items-center gap-1.5 text-[11px] text-emerald-400">
            <CheckCircle2 className="h-3.5 w-3.5" /> No active uncertainties
          </div>
        ) : (
          <div className="space-y-1.5">
            {uncertainties.map((u) => (
              <div
                key={u.uncertainty_id}
                className={`rounded border p-2 text-[11px] ${
                  u.resolved
                    ? "border-slate-800 bg-slate-900/40 text-slate-500"
                    : "border-amber-800/70 bg-amber-950/30 text-amber-200"
                }`}
              >
                <div className="flex items-center justify-between font-semibold">
                  <span className="flex items-center gap-1">
                    <AlertTriangle className="h-3 w-3" />
                    {u.category}
                  </span>
                  <span className="uppercase text-[9px]">{u.resolved ? "resolved" : u.severity}</span>
                </div>
                <p className="mt-1 leading-snug">{u.message}</p>
                {!u.resolved && (
                  <div className="mt-1.5 flex gap-1.5">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        runAction(() =>
                          onApplyCorrections(
                            blueprint.blueprint_id,
                            [
                              {
                                target_type: "uncertainty",
                                target_id: u.uncertainty_id,
                                action: "verify",
                                payload: { resolved: true },
                                reason: "Reviewed and resolved uncertainty in Stage 6 inspector",
                              },
                            ],
                            { toastMessage: `Resolved uncertainty: ${u.category}` }
                          )
                        )
                      }
                      className="rounded bg-amber-700/80 hover:bg-amber-600 px-2 py-0.5 text-[10px] font-medium text-white"
                    >
                      Mark Resolved
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Audit Trail */}
      <section className="space-y-2">
        <div className="flex items-center gap-1.5">
          <History className="h-3.5 w-3.5 text-slate-400" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Audit Log ({auditLogs?.length || 0})
          </h3>
        </div>
        <div className="space-y-1.5">
          {(auditLogs || []).slice(0, 8).map((log) => (
            <div
              key={log.id}
              className="rounded border border-slate-800 bg-slate-900/50 p-2 text-[10px] text-slate-300"
            >
              <div className="flex justify-between font-mono text-sky-300">
                <span>{log.action}</span>
                <span>{log.actor}</span>
              </div>
              {log.reason && <div className="mt-0.5 text-slate-400 truncate">{log.reason}</div>}
              <div className="mt-0.5 text-slate-500">
                {new Date(log.created_at).toLocaleString()}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
