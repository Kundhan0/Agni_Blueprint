import { useEffect, useState } from "react";
import { CheckCircle2, Pentagon, Save, Trash2, X } from "lucide-react";
import { EQUIPMENT_TYPES, FIRE_SAFETY_TYPES, ROOM_TYPES } from "../utils/coordinates";

function confidenceBadge(conf) {
  if (conf == null) return { label: "N/A", cls: "bg-slate-800 text-slate-400" };
  const pct = Math.round(conf * 100);
  if (pct >= 85) return { label: `${pct}%`, cls: "bg-emerald-950/70 text-emerald-300 border border-emerald-700/60" };
  if (pct >= 65) return { label: `${pct}%`, cls: "bg-amber-950/70 text-amber-300 border border-amber-700/60" };
  return { label: `${pct}% (Low)`, cls: "bg-rose-950/70 text-rose-300 border border-rose-700/60" };
}

export default function SelectedObjectEditor({
  blueprintId,
  units,
  results,
  textsInfo,
  selection,
  editorMode,
  onChangeEditorMode,
  onClearSelection,
  onApplyCorrections,
}) {
  const [name, setName] = useState("");
  const [objType, setObjType] = useState("unknown");
  const [storedMaterial, setStoredMaterial] = useState("unknown");
  const [roomId, setRoomId] = useState("");
  const [isEmergencyExit, setIsEmergencyExit] = useState(false);
  const [busy, setBusy] = useState(false);

  const selectedObj = (() => {
    if (!selection?.kind || !selection?.id) return null;
    if (selection.kind === "room") {
      return (results?.rooms || []).find((r) => r.room_id === selection.id) || null;
    }
    if (selection.kind === "equipment") {
      return (results?.equipment || []).find((e) => e.equipment_id === selection.id) || null;
    }
    if (selection.kind === "safety_symbol") {
      return (results?.safety_symbols || []).find((s) => s.symbol_id === selection.id) || null;
    }
    if (selection.kind === "door") {
      return (results?.doors || []).find((d) => d.door_id === selection.id) || null;
    }
    if (selection.kind === "text") {
      return (textsInfo?.texts || []).find((t) => t.text_id === selection.id) || null;
    }
    return null;
  })();

  useEffect(() => {
    if (!selectedObj || !selection) return;
    if (selection.kind === "room") {
      setName(selectedObj.name || "");
      setObjType(selectedObj.room_type || "unknown");
      setStoredMaterial(selectedObj.stored_material || "unknown");
    } else if (selection.kind === "equipment" || selection.kind === "safety_symbol") {
      setName(selectedObj.label || selectedObj.name || "");
      setObjType(
        selectedObj.object_type ||
          selectedObj.symbol_type ||
          (selection.kind === "safety_symbol" ? "fire_extinguisher" : "industrial_machine")
      );
      setRoomId(selectedObj.room_id || "");
    } else if (selection.kind === "door") {
      setName(selectedObj.name || "");
      setIsEmergencyExit(Boolean(selectedObj.is_emergency_exit));
    } else if (selection.kind === "text") {
      setName(selectedObj.normalized_text || selectedObj.raw_text || "");
      setObjType(selectedObj.text_class || "technical_annotation");
      setRoomId(selectedObj.associated_object_id || "");
    }
  }, [selection?.kind, selection?.id, selectedObj]);

  if (!selection || !selectedObj) return null;

  const badge = confidenceBadge(selectedObj.confidence);
  const isVerified = selectedObj.verification_status === "verified";

  const runPatch = async (corrections, toastMessage, clearAfter = false) => {
    setBusy(true);
    try {
      await onApplyCorrections(blueprintId, corrections, {
        toastMessage,
        clearSelection: clearAfter,
      });
    } finally {
      setBusy(false);
    }
  };

  const handleSave = () => {
    if (selection.kind === "room") {
      return runPatch(
        [
          {
            target_type: "room",
            target_id: selection.id,
            action: "update",
            payload: {
              name: name.trim() || null,
              room_type: objType,
              stored_material: storedMaterial.trim() || "unknown",
            },
            reason: "Edited room attributes via Stage 6 inspector",
          },
        ],
        "Room attributes updated."
      );
    }
    if (selection.kind === "equipment" || selection.kind === "safety_symbol") {
      return runPatch(
        [
          {
            target_type: selection.kind,
            target_id: selection.id,
            action: "update",
            payload: {
              name: name.trim() || null,
              label: name.trim() || null,
              object_type: objType,
              room_id: roomId || null,
            },
            reason: `Edited ${selection.kind} details`,
          },
        ],
        "Object updated."
      );
    }
    if (selection.kind === "door") {
      return runPatch(
        [
          {
            target_type: "door",
            target_id: selection.id,
            action: "update",
            payload: {
              name: name.trim() || "Door",
              is_emergency_exit: isEmergencyExit,
            },
            reason: "Updated door / emergency exit properties",
          },
        ],
        "Door updated."
      );
    }
    if (selection.kind === "text") {
      return runPatch(
        [
          {
            target_type: "text",
            target_id: selection.id,
            action: "update",
            payload: {
              normalized_text: name.trim(),
              text_class: objType,
              associated_object_id: roomId || null,
            },
            reason: "Corrected OCR text classification/translation",
          },
        ],
        "OCR label updated."
      );
    }
  };

  const handleVerifyObject = () =>
    runPatch(
      [
        {
          target_type: selection.kind,
          target_id: selection.id,
          action: "verify",
          payload: {},
          reason: `Human verified ${selection.kind}`,
        },
      ],
      `${selection.kind.replace("_", " ")} marked verified.`
    );

  const handleDeleteObject = () =>
    runPatch(
      [
        {
          target_type: selection.kind,
          target_id: selection.id,
          action: "delete",
          payload: {},
          reason: `Deleted false-positive ${selection.kind}`,
        },
      ],
      `Deleted ${selection.kind.replace("_", " ")}.`,
      true
    );

  return (
    <section className="rounded-lg border border-sky-700/70 bg-slate-900 p-2.5 space-y-2 text-[11px]">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="rounded bg-sky-500/20 px-1.5 py-0.5 font-mono text-[10px] uppercase text-sky-300">
            {selection.kind.replace("_", " ")}
          </span>
          <span className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${badge.cls}`}>
            {badge.label}
          </span>
          <span
            className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
              isVerified ? "bg-emerald-950/80 text-emerald-300" : "bg-slate-800 text-amber-300"
            }`}
          >
            {selectedObj.verification_status || "pending"}
          </span>
        </div>
        <button
          type="button"
          onClick={onClearSelection}
          className="text-slate-400 hover:text-white"
          title="Close selection"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Name / Label */}
      <div>
        <label className="block text-[10px] text-slate-400 mb-0.5">
          {selection.kind === "text" ? "Normalized English Text" : "Name / Label"}
        </label>
        <input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1 text-xs text-slate-100"
        />
        {selection.kind === "text" && selectedObj.raw_text && (
          <div className="mt-0.5 text-[10px] text-slate-500 truncate">
            Raw source: {selectedObj.raw_text}
          </div>
        )}
      </div>

      {/* Type Dropdown */}
      {selection.kind === "room" && (
        <>
          <div className="grid grid-cols-2 gap-1.5">
            <div>
              <label className="block text-[10px] text-slate-400 mb-0.5">Room Type</label>
              <select
                value={objType}
                onChange={(e) => setObjType(e.target.value)}
                className="w-full rounded bg-slate-950 border border-slate-700 px-1.5 py-1 text-[11px] text-slate-100"
              >
                {ROOM_TYPES.map((rt) => (
                  <option key={rt} value={rt}>
                    {rt}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[10px] text-slate-400 mb-0.5">
                Area ({units === "unknown" ? "px/units²" : units})
              </label>
              <div className="rounded bg-slate-950/60 border border-slate-800 px-2 py-1 font-mono text-slate-300">
                {selectedObj.area != null ? selectedObj.area : "-"}
              </div>
            </div>
          </div>
          <div>
            <label className="block text-[10px] text-slate-400 mb-0.5">
              Stored Material / Hazard Input
            </label>
            <input
              type="text"
              value={storedMaterial}
              onChange={(e) => setStoredMaterial(e.target.value)}
              placeholder="unknown / solvent / diesel / electrical..."
              className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1 text-xs text-slate-100"
            />
          </div>
          <button
            type="button"
            onClick={() => onChangeEditorMode(editorMode === "edit_boundary" ? "select" : "edit_boundary")}
            className={`w-full flex items-center justify-center gap-1.5 rounded border px-2 py-1 text-[11px] font-medium ${
              editorMode === "edit_boundary"
                ? "border-amber-500 bg-amber-600 text-white"
                : "border-amber-700/70 bg-amber-950/40 text-amber-300 hover:bg-amber-900/50"
            }`}
          >
            <Pentagon className="h-3.5 w-3.5" />
            {editorMode === "edit_boundary" ? "Editing Vertices on Canvas..." : "Edit Boundary Vertices"}
          </button>
        </>
      )}

      {(selection.kind === "equipment" || selection.kind === "safety_symbol") && (
        <div className="grid grid-cols-2 gap-1.5">
          <div>
            <label className="block text-[10px] text-slate-400 mb-0.5">Taxonomy Class</label>
            <select
              value={objType}
              onChange={(e) => setObjType(e.target.value)}
              className="w-full rounded bg-slate-950 border border-slate-700 px-1.5 py-1 text-[11px] text-slate-100"
            >
              {(selection.kind === "safety_symbol" ? FIRE_SAFETY_TYPES : EQUIPMENT_TYPES).map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[10px] text-slate-400 mb-0.5">Assigned Room</label>
            <select
              value={roomId}
              onChange={(e) => setRoomId(e.target.value)}
              className="w-full rounded bg-slate-950 border border-slate-700 px-1.5 py-1 text-[11px] text-slate-100"
            >
              <option value="">Unassigned</option>
              {(results?.rooms || []).map((rm) => (
                <option key={rm.room_id} value={rm.room_id}>
                  {rm.name || rm.room_id}
                </option>
              ))}
            </select>
          </div>
        </div>
      )}

      {selection.kind === "door" && (
        <label className="flex items-center gap-2 text-slate-200 cursor-pointer pt-0.5">
          <input
            type="checkbox"
            checked={isEmergencyExit}
            onChange={(e) => setIsEmergencyExit(e.target.checked)}
            className="rounded border-slate-600 bg-slate-950 text-rose-500"
          />
          <span>Emergency Exit Door</span>
        </label>
      )}

      {selection.kind === "text" && (
        <div>
          <label className="block text-[10px] text-slate-400 mb-0.5">Text Class</label>
          <select
            value={objType}
            onChange={(e) => setObjType(e.target.value)}
            className="w-full rounded bg-slate-950 border border-slate-700 px-1.5 py-1 text-[11px] text-slate-100"
          >
            <option value="room_label">room_label</option>
            <option value="equipment_label">equipment_label</option>
            <option value="safety_annotation">safety_annotation</option>
            <option value="dimension">dimension</option>
            <option value="technical_annotation">technical_annotation</option>
          </select>
        </div>
      )}

      {/* Save / Verify / Delete action buttons */}
      <div className="flex items-center gap-1.5 pt-1">
        <button
          type="button"
          disabled={busy}
          onClick={handleSave}
          className="flex-1 flex items-center justify-center gap-1 rounded bg-sky-600 hover:bg-sky-500 px-2 py-1 text-[11px] font-medium text-white"
        >
          <Save className="h-3 w-3" /> Save
        </button>
        {!isVerified && (
          <button
            type="button"
            disabled={busy}
            onClick={handleVerifyObject}
            className="flex-1 flex items-center justify-center gap-1 rounded bg-emerald-700 hover:bg-emerald-600 px-2 py-1 text-[11px] font-medium text-white"
          >
            <CheckCircle2 className="h-3 w-3" /> Verify
          </button>
        )}
        {selection.kind !== "text" && (
          <button
            type="button"
            disabled={busy}
            onClick={handleDeleteObject}
            className="flex items-center justify-center rounded bg-rose-800/80 hover:bg-rose-700 px-2 py-1 text-white"
            title="Delete object"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </section>
  );
}
