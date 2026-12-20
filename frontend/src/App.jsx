import { useEffect, useState } from "react";
import { Flame, Activity } from "lucide-react";
import {
  exportBlueprint,
  fetchAuditLogs,
  fetchBlueprintDetail,
  fetchBlueprintPages,
  fetchBlueprintResults,
  fetchBlueprintTexts,
  fetchHazardClassification,
  fetchHealth,
  fetchParsedSummary,
  fetchSafetyZones,
  listBlueprints,
  patchCorrections,
  runHazardClassification,
  runSafetyZones,
  triggerProcessing,
  uploadBlueprint,
} from "./api/client";
import UploadPanel from "./components/UploadPanel";
import BlueprintList from "./components/BlueprintList";
import LayerControlPanel from "./components/LayerControlPanel";
import BlueprintViewer from "./components/BlueprintViewer";
import InspectorPanel from "./components/InspectorPanel";

export default function App() {
  const [health, setHealth] = useState(null);
  const [blueprints, setBlueprints] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [results, setResults] = useState(null);
  const [pagesInfo, setPagesInfo] = useState(null);
  const [parsedSummary, setParsedSummary] = useState(null);
  const [textsInfo, setTextsInfo] = useState(null);
  const [auditLogs, setAuditLogs] = useState([]);
  const [hazardReport, setHazardReport] = useState(null);
  const [safetyZoneReport, setSafetyZoneReport] = useState(null);
  const [isUploading, setIsUploading] = useState(false);
  const [toast, setToast] = useState("");

  // Stage 6 interactive editor & verification state
  const [selection, setSelection] = useState(null); // { kind: "room"|"equipment"|"safety_symbol"|"door"|"text", id }
  const [editorMode, setEditorMode] = useState("select"); // select | edit_boundary | move_object | add_equipment | add_safety | add_door | draw_room
  const [placementConfig, setPlacementConfig] = useState({
    equipmentType: "industrial_machine",
    safetyType: "fire_extinguisher",
    label: "",
    isEmergencyExit: false,
  });

  const [layers, setLayers] = useState({
    original: true,
    grid: false,
    walls: false,
    rooms: true,
    connections: true,
    equipment: true,
    fireSafety: true,
    safetyZones: true,
    text: true,
  });

  const refreshList = async () => {
    const data = await listBlueprints();
    setBlueprints(data.items || []);
    return data.items || [];
  };

  const loadBlueprintData = async (blueprintId) => {
    if (!blueprintId) return;
    const [detail, resData, pages, parsed, texts, audit, hazard, zones] = await Promise.all([
      fetchBlueprintDetail(blueprintId),
      fetchBlueprintResults(blueprintId),
      fetchBlueprintPages(blueprintId),
      fetchParsedSummary(blueprintId),
      fetchBlueprintTexts(blueprintId),
      fetchAuditLogs(blueprintId),
      fetchHazardClassification(blueprintId).catch(() => null),
      fetchSafetyZones(blueprintId).catch(() => null),
    ]);
    setSelectedDetail(detail);
    setResults(resData);
    setPagesInfo(pages);
    setParsedSummary(parsed);
    setTextsInfo(texts);
    setAuditLogs(audit.audit_logs || []);
    setHazardReport(hazard);
    setSafetyZoneReport(zones);
  };

  useEffect(() => {
    (async () => {
      try {
        const [h, items] = await Promise.all([fetchHealth(), refreshList()]);
        setHealth(h);
        if (items.length > 0) {
          setSelectedId(items[0].blueprint_id);
        }
      } catch (err) {
        setToast(`Backend connection error: ${err.message}`);
      }
    })();
  }, []);

  useEffect(() => {
    setSelection(null);
    setEditorMode("select");
    if (selectedId) {
      loadBlueprintData(selectedId).catch((err) => setToast(err.message));
    }
  }, [selectedId]);

  const handleUpload = async (payload) => {
    setIsUploading(true);
    try {
      const created = await uploadBlueprint(payload);
      await refreshList();
      setSelectedId(created.blueprint_id);
      setToast(`Uploaded ${created.original_filename} (${created.blueprint_id})`);
    } finally {
      setIsUploading(false);
    }
  };

  const handleProcess = async (blueprintId) => {
    await triggerProcessing(blueprintId);
    setSelection(null);
    setEditorMode("select");
    await Promise.all([refreshList(), loadBlueprintData(blueprintId)]);
    setToast("Stages 2-5 parsing, OCR, room reconstruction, equipment, and connectivity graph completed.");
  };

  const handleApplyCorrections = async (
    blueprintId,
    corrections,
    { markBlueprintVerified = null, toastMessage = "Correction saved to audit trail.", clearSelection = false } = {}
  ) => {
    await patchCorrections(blueprintId, {
      editor_id: "ui_operator",
      corrections,
      mark_blueprint_verified: markBlueprintVerified,
    });
    if (clearSelection) {
      setSelection(null);
      setEditorMode("select");
    }
    await Promise.all([refreshList(), loadBlueprintData(blueprintId)]);
    if (toastMessage) {
      setToast(toastMessage);
    }
  };

  const handleConfirmUnits = async (blueprintId, units) => {
    await handleApplyCorrections(
      blueprintId,
      [
        {
          target_type: "blueprint",
          target_id: blueprintId,
          action: "update",
          payload: { units },
          reason: "Confirmed units via Stage 6 inspector",
        },
      ],
      { toastMessage: `Units updated to '${units}' and logged to audit trail.` }
    );
  };

  const handleVerify = async (blueprintId) => {
    await handleApplyCorrections(
      blueprintId,
      [
        {
          target_type: "blueprint",
          target_id: blueprintId,
          action: "verify",
          payload: {},
          reason: "Verified blueprint layout & metadata",
        },
      ],
      { markBlueprintVerified: true, toastMessage: "Blueprint marked verified." }
    );
  };

  const handleRunHazard = async (blueprintId, payload = {}) => {
    const report = await runHazardClassification(blueprintId, payload);
    setHazardReport(report);
    const audit = await fetchAuditLogs(blueprintId);
    setAuditLogs(audit.audit_logs || []);
    setToast(`Stage 8 Hazard Assessment complete: overall risk '${report.overall_fire_risk}'.`);
  };

  const handleRunSafetyZones = async (blueprintId, payload = {}) => {
    const report = await runSafetyZones(blueprintId, payload);
    setSafetyZoneReport(report);
    const audit = await fetchAuditLogs(blueprintId);
    setAuditLogs(audit.audit_logs || []);
    setToast(`Stage 9 Safety Zone status: ${report.status}`);
  };

  const handleExport = async (blueprintId) => {
    const exported = await exportBlueprint(blueprintId);
    const blob = new Blob([JSON.stringify(exported, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${blueprintId}_export_v1.json`;
    link.click();
    URL.revokeObjectURL(url);
    setToast(`Exported ${blueprintId}_export_v1.json`);
  };

  const toggleLayer = (key) => {
    setLayers((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <div className="flex flex-col h-screen bg-slate-950 text-slate-100">
      {/* Top Header */}
      <header className="flex items-center justify-between border-b border-slate-800 bg-slate-900 px-4 py-2.5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-500/15 border border-sky-500/30">
            <Flame className="h-4 w-4 text-sky-400" />
          </div>
          <div>
            <h1 className="text-sm font-bold tracking-tight text-white">
              Industrial Blueprint AI
            </h1>
            <p className="text-[11px] text-slate-400">
              Fire Prevention &amp; Layout Understanding · Stage 6 Interactive Editor &amp; Verification
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3 text-xs">
          {toast && (
            <span className="hidden md:inline-block rounded bg-slate-800 border border-slate-700 px-2.5 py-1 text-[11px] text-sky-300">
              {toast}
            </span>
          )}
          <div className="flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px]">
            <Activity
              className={`h-3 w-3 ${health?.status === "ok" ? "text-emerald-400" : "text-rose-400"}`}
            />
            <span>
              {health?.status === "ok"
                ? `API Online (${health.database_driver})`
                : "API Offline"}
            </span>
          </div>
        </div>
      </header>

      {/* Main 3-Pane Workspace */}
      <div className="flex flex-1 overflow-hidden">
        {/* Left Sidebar: Upload & List */}
        <aside className="w-72 shrink-0 flex flex-col border-r border-slate-800 bg-slate-900/50">
          <UploadPanel onUpload={handleUpload} isUploading={isUploading} />
          <BlueprintList
            blueprints={blueprints}
            selectedId={selectedId}
            onSelect={setSelectedId}
          />
        </aside>

        {/* Center Canvas */}
        <main className="flex-1 flex flex-col overflow-hidden">
          <BlueprintViewer
            blueprint={selectedDetail}
            results={results}
            pagesInfo={pagesInfo}
            textsInfo={textsInfo}
            safetyZoneReport={safetyZoneReport}
            layers={layers}
            selection={selection}
            onSelectObject={setSelection}
            editorMode={editorMode}
            onChangeEditorMode={setEditorMode}
            placementConfig={placementConfig}
            onChangePlacementConfig={setPlacementConfig}
            onApplyCorrections={handleApplyCorrections}
            onToast={setToast}
          />
        </main>

        {/* Right Sidebar: Layers & Inspector */}
        <aside className="w-80 shrink-0 flex flex-col border-l border-slate-800 bg-slate-900/50">
          <LayerControlPanel layers={layers} onToggle={toggleLayer} />
          <InspectorPanel
            blueprint={selectedDetail}
            results={results}
            parsedSummary={parsedSummary}
            pagesInfo={pagesInfo}
            textsInfo={textsInfo}
            auditLogs={auditLogs}
            hazardReport={hazardReport}
            safetyZoneReport={safetyZoneReport}
            selection={selection}
            onSelectObject={setSelection}
            editorMode={editorMode}
            onChangeEditorMode={setEditorMode}
            onApplyCorrections={handleApplyCorrections}
            onRunHazard={handleRunHazard}
            onRunSafetyZones={handleRunSafetyZones}
            onProcess={handleProcess}
            onConfirmUnits={handleConfirmUnits}
            onVerify={handleVerify}
            onExport={handleExport}
          />
        </aside>
      </div>
    </div>
  );
}
