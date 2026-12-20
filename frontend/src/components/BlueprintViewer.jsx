import { useEffect, useRef, useState } from "react";
import {
  ZoomIn,
  ZoomOut,
  RotateCcw,
  Move,
  FileCode2,
  Sparkles,
  MousePointer2,
  Pentagon,
  PlusCircle,
  Flame,
  DoorOpen,
  SplitSquareHorizontal,
  Columns2,
  Check,
  X,
} from "lucide-react";
import { getBlueprintFileUrl, getPageImageUrl } from "../api/client";
import {
  EQUIPMENT_TYPES,
  FIRE_SAFETY_TYPES,
  clientEventToViewerXY,
  mapPointToViewer,
  mapViewerToBlueprint,
} from "../utils/coordinates";

const RASTER_OR_SVG = new Set(["png", "jpg", "jpeg", "svg"]);

function formatLabel(value) {
  return String(value || "").replace(/_/g, " ");
}

export default function BlueprintViewer({
  blueprint,
  results,
  pagesInfo,
  textsInfo,
  safetyZoneReport,
  layers,
  selection,
  onSelectObject,
  editorMode,
  onChangeEditorMode,
  placementConfig,
  onChangePlacementConfig,
  onApplyCorrections,
  onToast,
}) {
  const containerRef = useRef(null);
  const svgRef = useRef(null);
  const worldRef = useRef(null);

  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [panning, setPanning] = useState(false);
  const panStartRef = useRef({ x: 0, y: 0 });

  const [activePage, setActivePage] = useState(1);
  const [viewMode, setViewMode] = useState("cleaned"); // cleaned | original | split | side_by_side
  const [splitPercent, setSplitPercent] = useState(50);
  const [draggingSplit, setDraggingSplit] = useState(false);

  // Interactive geometry draft states (stored in viewer pixel coordinates while dragging)
  const [draftVertices, setDraftVertices] = useState(null); // [[vx, vy], ...]
  const [draggingVertexIdx, setDraggingVertexIdx] = useState(null);
  const [draggingMarker, setDraggingMarker] = useState(null); // { kind, id, vx, vy }
  const [drawRoomPts, setDrawRoomPts] = useState([]);
  const [newRoomName, setNewRoomName] = useState("");
  const [busySave, setBusySave] = useState(false);

  useEffect(() => {
    setActivePage(1);
    setViewMode("cleaned");
    setDraftVertices(null);
    setDraggingMarker(null);
    setDrawRoomPts([]);
  }, [blueprint?.blueprint_id]);

  // Reset vertex draft when room selection or editorMode changes
  useEffect(() => {
    setDraggingVertexIdx(null);
    setDraggingMarker(null);
    if (editorMode !== "draw_room") {
      setDrawRoomPts([]);
    }
    if (editorMode === "edit_boundary" && selection?.kind === "room") {
      const room = (results?.rooms || []).find((r) => r.room_id === selection.id);
      const ring = room?.geometry?.coordinates?.[0];
      if (Array.isArray(ring) && ring.length >= 3) {
        const mapped = ring
          .map((pt) => mapPointToViewer(pt, coordSys, scaleInfo))
          .filter(Boolean);
        // Strip closing duplicate vertex for easier interactive vertex editing
        if (
          mapped.length > 3 &&
          Math.hypot(mapped[0][0] - mapped[mapped.length - 1][0], mapped[0][1] - mapped[mapped.length - 1][1]) < 0.5
        ) {
          mapped.pop();
        }
        setDraftVertices(mapped);
        return;
      }
    }
    setDraftVertices(null);
  }, [editorMode, selection?.kind, selection?.id, results?.rooms]);

  const pages = pagesInfo?.pages || [];
  const currentPageMeta = pages.find((p) => p.page_number === activePage) || pages[0];
  const scaleInfo = currentPageMeta?.scale_info || {};
  const coordSys = results?.coordinate_system || blueprint?.coordinate_system || "blueprint_local";
  const hasRenderedPage = Boolean(currentPageMeta?.has_rendered_image);
  const hasCleanedPage = Boolean(currentPageMeta?.has_cleaned_image);
  const effectiveViewMode = viewMode === "cleaned" && !hasCleanedPage ? "original" : viewMode;

  const canvasWidth = currentPageMeta?.width || blueprint?.image_width || 1200;
  const canvasHeight = currentPageMeta?.height || blueprint?.image_height || 800;

  if (!blueprint) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-slate-950 text-slate-400 p-8 text-center">
        <div className="max-w-md rounded-xl border border-slate-800 bg-slate-900/50 p-6">
          <h3 className="text-sm font-semibold text-slate-200">
            Interactive SVG Blueprint Canvas
          </h3>
          <p className="mt-2 text-xs text-slate-400 leading-relaxed">
            Upload a factory blueprint on the left or select an existing blueprint to inspect the
            preserved original file, edit room boundaries, add/move equipment, and verify extracted data.
          </p>
        </div>
      </div>
    );
  }

  const isDirectRenderable = RASTER_OR_SVG.has(blueprint.file_format);
  const originalHref = hasRenderedPage
    ? getPageImageUrl(blueprint.blueprint_id, activePage, "rendered", blueprint.updated_at)
    : isDirectRenderable
      ? getBlueprintFileUrl(blueprint.blueprint_id)
      : null;
  const cleanedHref = hasCleanedPage
    ? getPageImageUrl(blueprint.blueprint_id, activePage, "cleaned", blueprint.updated_at)
    : originalHref;

  const drawingBbox = scaleInfo?.preprocessing?.drawing_bbox;
  const strokeScale = Math.max(1.5, Math.min(canvasWidth, canvasHeight) * 0.0025);
  const labelFontSize = Math.max(12, Math.round(Math.min(canvasWidth, canvasHeight) * 0.016));
  const vertexRadius = Math.max(5, strokeScale * 2.6);

  const getViewerXY = (e) => clientEventToViewerXY(e, svgRef.current, worldRef.current);

  const handleWheel = (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    setZoom((z) => Math.min(8, Math.max(0.2, Number((z * factor).toFixed(3)))));
  };

  const resetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  const saveRoomBoundary = async () => {
    if (!selection || selection.kind !== "room" || !draftVertices || draftVertices.length < 3) return;
    const nativeRing = draftVertices
      .map((pt) => mapViewerToBlueprint(pt[0], pt[1], coordSys, scaleInfo))
      .filter(Boolean);
    if (nativeRing.length < 3) return;
    nativeRing.push(nativeRing[0]);

    setBusySave(true);
    try {
      await onApplyCorrections(
        blueprint.blueprint_id,
        [
          {
            target_type: "room",
            target_id: selection.id,
            action: "update",
            payload: { geometry: { type: "Polygon", coordinates: [nativeRing] } },
            reason: "Adjusted room boundary vertices in interactive editor",
          },
        ],
        { toastMessage: "Room boundary updated and logged to audit trail." }
      );
      onChangeEditorMode("select");
    } finally {
      setBusySave(false);
    }
  };

  const finishDrawRoom = async () => {
    if (drawRoomPts.length < 3) {
      onToast?.("Click at least 3 corner points to define a room polygon.");
      return;
    }
    const nativeRing = drawRoomPts
      .map((pt) => mapViewerToBlueprint(pt[0], pt[1], coordSys, scaleInfo))
      .filter(Boolean);
    nativeRing.push(nativeRing[0]);
    const createdId = `room_${Date.now().toString(36)}`;
    setBusySave(true);
    try {
      await onApplyCorrections(
        blueprint.blueprint_id,
        [
          {
            target_type: "room",
            target_id: createdId,
            action: "create",
            payload: {
              name: newRoomName.trim() || "Manual Room",
              page: activePage,
              geometry: { type: "Polygon", coordinates: [nativeRing] },
            },
            reason: "Manually digitized missing room boundary",
          },
        ],
        { toastMessage: `Created room '${newRoomName.trim() || "Manual Room"}'.` }
      );
      setDrawRoomPts([]);
      setNewRoomName("");
      onSelectObject({ kind: "room", id: createdId });
      onChangeEditorMode("select");
    } finally {
      setBusySave(false);
    }
  };

  const handleCanvasMouseDown = async (e) => {
    if (e.button !== 0) return;

    // Placement & Room-drawing modes act on click in world coordinates
    if (
      editorMode === "add_equipment" ||
      editorMode === "add_safety" ||
      editorMode === "add_door"
    ) {
      const vxy = getViewerXY(e);
      if (!vxy) return;
      const bpPt = mapViewerToBlueprint(vxy[0], vxy[1], coordSys, scaleInfo);
      if (!bpPt) return;

      const isSafety = editorMode === "add_safety";
      const isDoor = editorMode === "add_door";
      const targetType = isDoor ? "door" : isSafety ? "safety_symbol" : "equipment";
      const prefix = isDoor ? "str" : isSafety ? "sym" : "eq";
      const newId = `${prefix}_${Date.now().toString(36)}`;

      const chosenType = isSafety ? placementConfig.safetyType : placementConfig.equipmentType;
      const defaultLabel = isDoor
        ? placementConfig.isEmergencyExit
          ? "Emergency Exit"
          : "Door"
        : placementConfig.label.trim() || formatLabel(chosenType).toUpperCase();

      setBusySave(true);
      try {
        await onApplyCorrections(
          blueprint.blueprint_id,
          [
            {
              target_type: targetType,
              target_id: newId,
              action: "create",
              payload: isDoor
                ? {
                    name: defaultLabel,
                    is_emergency_exit: Boolean(placementConfig.isEmergencyExit),
                    position: bpPt,
                    page: activePage,
                  }
                : {
                    object_type: chosenType,
                    name: defaultLabel,
                    label: defaultLabel,
                    position: bpPt,
                    page: activePage,
                  },
              reason: `Manually placed ${targetType} via Stage 6 canvas`,
            },
          ],
          { toastMessage: `Added ${defaultLabel} at (${bpPt[0]}, ${bpPt[1]}).` }
        );
        onSelectObject({ kind: targetType, id: newId });
      } finally {
        setBusySave(false);
      }
      return;
    }

    if (editorMode === "draw_room") {
      const vxy = getViewerXY(e);
      if (!vxy) return;
      // Closing click near the starting vertex finishes the room when >= 3 points exist
      if (drawRoomPts.length >= 3) {
        const [sx, sy] = drawRoomPts[0];
        if (Math.hypot(vxy[0] - sx, vxy[1] - sy) <= vertexRadius * 2.2) {
          await finishDrawRoom();
          return;
        }
      }
      setDrawRoomPts((prev) => [...prev, vxy]);
      return;
    }

    setPanning(true);
    panStartRef.current = { x: e.clientX - pan.x, y: e.clientY - pan.y };
  };

  const handleCanvasMouseMove = (e) => {
    if (draggingSplit && containerRef.current) {
      const rect = containerRef.current.getBoundingClientRect();
      const pct = Math.max(5, Math.min(95, ((e.clientX - rect.left) / rect.width) * 100));
      setSplitPercent(pct);
      return;
    }

    if (draggingVertexIdx !== null && draftVertices) {
      const vxy = getViewerXY(e);
      if (!vxy) return;
      setDraftVertices((prev) => prev.map((pt, i) => (i === draggingVertexIdx ? vxy : pt)));
      return;
    }

    if (draggingMarker) {
      const vxy = getViewerXY(e);
      if (!vxy) return;
      setDraggingMarker((prev) => (prev ? { ...prev, vx: vxy[0], vy: vxy[1] } : null));
      return;
    }

    if (!panning) return;
    setPan({
      x: e.clientX - panStartRef.current.x,
      y: e.clientY - panStartRef.current.y,
    });
  };

  const handleCanvasMouseUp = async () => {
    setDraggingSplit(false);
    setDraggingVertexIdx(null);
    setPanning(false);

    if (draggingMarker) {
      const moved = draggingMarker;
      setDraggingMarker(null);
      const bpPt = mapViewerToBlueprint(moved.vx, moved.vy, coordSys, scaleInfo);
      if (bpPt) {
        await onApplyCorrections(
          blueprint.blueprint_id,
          [
            {
              target_type: moved.kind,
              target_id: moved.id,
              action: "update",
              payload: { position: bpPt },
              reason: `Repositioned ${moved.kind} on canvas`,
            },
          ],
          { toastMessage: `Moved ${moved.kind} to (${bpPt[0]}, ${bpPt[1]}).` }
        );
      }
    }
  };

  const renderOverlayLayers = ({ interactive = true } = {}) => (
    <>
      {layers.grid && (
        <rect x="0" y="0" width={canvasWidth} height={canvasHeight} fill="url(#bpGrid)" />
      )}

      {layers.grid && Array.isArray(drawingBbox) && drawingBbox.length === 4 && (
        <rect
          x={drawingBbox[0]}
          y={drawingBbox[1]}
          width={drawingBbox[2]}
          height={drawingBbox[3]}
          fill="none"
          stroke="#38bdf8"
          strokeWidth={strokeScale}
          strokeDasharray="10 6"
        />
      )}

      {/* Rooms Layer */}
      {layers.rooms &&
        (results?.rooms || []).map((room, idx) => {
          const isSelected = selection?.kind === "room" && selection?.id === room.room_id;
          const isEditingThisRoom = interactive && isSelected && editorMode === "edit_boundary" && draftVertices;

          let mapped = [];
          if (isEditingThisRoom) {
            mapped = draftVertices;
          } else {
            const ring = room.geometry?.coordinates?.[0];
            if (!Array.isArray(ring) || ring.length < 3) return null;
            mapped = ring.map((pt) => mapPointToViewer(pt, coordSys, scaleInfo)).filter(Boolean);
          }
          if (mapped.length < 3) return null;

          const points = mapped.map((pt) => `${pt[0]},${pt[1]}`).join(" ");
          const center = isEditingThisRoom
            ? [
                mapped.reduce((acc, p) => acc + p[0], 0) / mapped.length,
                mapped.reduce((acc, p) => acc + p[1], 0) / mapped.length,
              ]
            : mapPointToViewer(room.position, coordSys, scaleInfo);
          const isNamed = Boolean(room.name);
          const isVerified = room.verification_status === "verified";
          const roomLabel = `${room.name || `Room ${idx + 1} (Unnamed)`}${isVerified ? " ✓" : ""}`;
          const pillW = Math.max(70, roomLabel.length * labelFontSize * 0.58 + 14);
          const pillH = labelFontSize + 8;

          const strokeColor = isSelected ? "#facc15" : isVerified ? "#34d399" : isNamed ? "#10b981" : "#38bdf8";
          const fillColor = isSelected
            ? "rgba(250, 204, 21, 0.24)"
            : isNamed
              ? "rgba(16, 185, 129, 0.22)"
              : "rgba(56, 189, 248, 0.16)";

          const szRoom = (safetyZoneReport?.room_zones || []).find((z) => z.room_id === room.room_id);
          const szColor =
            szRoom?.zone_category === "exclusion_or_containment_zone"
              ? "#f43f5e"
              : szRoom?.zone_category === "thermal_or_arc_buffer_zone"
                ? "#f97316"
                : szRoom?.zone_category === "protected_egress_corridor"
                  ? "#22d3ee"
                  : null;

          return (
            <g
              key={room.room_id}
              onClick={
                interactive && editorMode !== "add_equipment" && editorMode !== "add_safety" && editorMode !== "add_door" && editorMode !== "draw_room"
                  ? (ev) => {
                      ev.stopPropagation();
                      onSelectObject({ kind: "room", id: room.room_id });
                    }
                  : undefined
              }
              className={interactive ? "cursor-pointer" : undefined}
            >
              <polygon
                points={points}
                fill={fillColor}
                stroke={strokeColor}
                strokeWidth={isSelected ? strokeScale * 1.7 : strokeScale}
              />
              {layers.safetyZones && szColor && (
                <polygon
                  points={points}
                  fill="none"
                  stroke={szColor}
                  strokeWidth={strokeScale * 2.1}
                  strokeDasharray="8 5"
                  strokeOpacity="0.9"
                />
              )}
              {center && (
                <g>
                  <rect
                    x={center[0] - pillW / 2}
                    y={center[1] - pillH / 2}
                    width={pillW}
                    height={pillH}
                    rx="5"
                    fill="rgba(2, 6, 23, 0.88)"
                    stroke={strokeColor}
                    strokeWidth={isSelected ? "2" : "1.2"}
                  />
                  <text
                    x={center[0]}
                    y={center[1] + labelFontSize * 0.34}
                    textAnchor="middle"
                    fill={isSelected ? "#fef08a" : isNamed ? "#6ee7b7" : "#7dd3fc"}
                    fontSize={labelFontSize * 0.9}
                    fontWeight="600"
                  >
                    {roomLabel}
                  </text>
                </g>
              )}

              {/* Interactive polygon vertex & midpoint handles */}
              {isEditingThisRoom &&
                mapped.map((pt, vIdx) => {
                  const nextPt = mapped[(vIdx + 1) % mapped.length];
                  const midX = (pt[0] + nextPt[0]) / 2;
                  const midY = (pt[1] + nextPt[1]) / 2;
                  return (
                    <g key={`vh-${vIdx}`}>
                      <circle
                        cx={midX}
                        cy={midY}
                        r={vertexRadius * 0.72}
                        fill="#0f172a"
                        stroke="#38bdf8"
                        strokeWidth="1.5"
                        className="cursor-copy"
                        onMouseDown={(ev) => {
                          ev.stopPropagation();
                          setDraftVertices((prev) => {
                            const next = [...prev];
                            next.splice(vIdx + 1, 0, [midX, midY]);
                            return next;
                          });
                          setDraggingVertexIdx(vIdx + 1);
                        }}
                      >
                        <title>Click &amp; drag to insert vertex</title>
                      </circle>
                      <circle
                        cx={pt[0]}
                        cy={pt[1]}
                        r={vertexRadius}
                        fill="#facc15"
                        stroke="#0f172a"
                        strokeWidth="2"
                        className="cursor-move"
                        onMouseDown={(ev) => {
                          ev.stopPropagation();
                          setDraggingVertexIdx(vIdx);
                        }}
                        onContextMenu={(ev) => {
                          ev.preventDefault();
                          ev.stopPropagation();
                          if (draftVertices.length > 3) {
                            setDraftVertices((prev) => prev.filter((_, idx2) => idx2 !== vIdx));
                          } else {
                            onToast?.("A room polygon must keep at least 3 vertices.");
                          }
                        }}
                      >
                        <title>Drag to move corner · Right-click to delete vertex</title>
                      </circle>
                    </g>
                  );
                })}
            </g>
          );
        })}

      {/* Draw new room preview */}
      {interactive && editorMode === "draw_room" && drawRoomPts.length > 0 && (
        <g>
          <polyline
            points={drawRoomPts.map((p) => `${p[0]},${p[1]}`).join(" ")}
            fill="rgba(56, 189, 248, 0.16)"
            stroke="#38bdf8"
            strokeWidth={strokeScale * 1.4}
            strokeDasharray="6 4"
          />
          {drawRoomPts.map((p, idx) => (
            <circle
              key={`dr-${idx}`}
              cx={p[0]}
              cy={p[1]}
              r={idx === 0 ? vertexRadius * 1.2 : vertexRadius * 0.85}
              fill={idx === 0 ? "#10b981" : "#38bdf8"}
              stroke="#0f172a"
              strokeWidth="1.5"
            />
          ))}
        </g>
      )}

      {/* Structural Walls & Doors */}
      {layers.walls &&
        (results?.structural_elements || []).map((el) => {
          if ((el.source_reference?.page || 1) !== activePage) return null;
          const coords = el.geometry?.coordinates;
          if (!Array.isArray(coords) || coords.length < 2) return null;
          const pts = (Array.isArray(coords[0]?.[0]) ? coords[0] : coords)
            .map((pt) => mapPointToViewer(pt, coordSys, scaleInfo))
            .filter(Boolean);
          if (pts.length < 2) return null;
          const d = pts.map((pt, idx) => `${idx === 0 ? "M" : "L"} ${pt[0]} ${pt[1]}`).join(" ");
          return (
            <path
              key={el.element_id}
              d={d}
              fill="none"
              stroke="#6366f1"
              strokeWidth={strokeScale}
              strokeOpacity="0.85"
            />
          );
        })}

      {layers.walls &&
        (results?.doors || []).map((door) => {
          const isMoving =
            interactive && draggingMarker?.kind === "door" && draggingMarker?.id === door.door_id;
          const pt = isMoving
            ? [draggingMarker.vx, draggingMarker.vy]
            : mapPointToViewer(door.position, coordSys, scaleInfo);
          if (!pt) return null;
          const isSelected = selection?.kind === "door" && selection?.id === door.door_id;
          return (
            <circle
              key={door.door_id}
              cx={pt[0]}
              cy={pt[1]}
              r={isSelected ? strokeScale * 3.4 : strokeScale * 2.5}
              fill={door.is_emergency_exit ? "#f43f5e" : "#38bdf8"}
              stroke={isSelected ? "#facc15" : "#0f172a"}
              strokeWidth={isSelected ? "2.5" : "1.5"}
              className={interactive ? "cursor-pointer" : undefined}
              onMouseDown={
                interactive && editorMode === "move_object"
                  ? (ev) => {
                      ev.stopPropagation();
                      onSelectObject({ kind: "door", id: door.door_id });
                      setDraggingMarker({ kind: "door", id: door.door_id, vx: pt[0], vy: pt[1] });
                    }
                  : undefined
              }
              onClick={
                interactive
                  ? (ev) => {
                      ev.stopPropagation();
                      onSelectObject({ kind: "door", id: door.door_id });
                    }
                  : undefined
              }
            >
              <title>{`${door.name || "Door"}${door.is_emergency_exit ? " (Emergency Exit)" : ""}`}</title>
            </circle>
          );
        })}

      {/* Room-to-Room Connectivity Graph */}
      {layers.connections &&
        (results?.connections || []).map((conn) => {
          const roomsById = new Map((results?.rooms || []).map((r) => [r.room_id, r]));
          const fromRoom = roomsById.get(conn.from_room_id);
          const toRoom = roomsById.get(conn.to_room_id);
          const p1 = fromRoom ? mapPointToViewer(fromRoom.position, coordSys, scaleInfo) : null;
          if (!p1) return null;

          let p2 = toRoom ? mapPointToViewer(toRoom.position, coordSys, scaleInfo) : null;
          if (!p2 && conn.via_door_id) {
            const viaDoor = (results?.doors || []).find((d) => d.door_id === conn.via_door_id);
            p2 = viaDoor ? mapPointToViewer(viaDoor.position, coordSys, scaleInfo) : null;
          }
          if (!p2) return null;

          return (
            <g key={conn.connection_id}>
              <title>{`${conn.connection_type}${conn.is_emergency_route ? " (Emergency Route)" : ""}`}</title>
              <line
                x1={p1[0]}
                y1={p1[1]}
                x2={p2[0]}
                y2={p2[1]}
                stroke={conn.is_emergency_route ? "#fb7185" : "#22d3ee"}
                strokeWidth={strokeScale * 1.5}
                strokeDasharray={conn.via_door_id ? "6 4" : "3 5"}
              />
            </g>
          );
        })}

      {/* Stage 9 Safe Evacuation Routes Layer */}
      {safetyZoneReport?.room_zones?.map((sz) => {
        const coords = sz.safe_route_coords || [];
        if (coords.length < 2) return null;
        const pts = coords
          .map((pt) => mapPointToViewer(pt, coordSys, scaleInfo))
          .filter(Boolean)
          .map((p) => `${p[0]},${p[1]}`)
          .join(" ");
        if (!pts) return null;
        return (
          <g key={`safe-route-${sz.room_id}`}>
            <title>{`Safe Evacuation Route: ${sz.room_name || sz.room_id} -> Exit (${sz.egress_distance_m ?? "?"}m)`}</title>
            <polyline
              points={pts}
              fill="none"
              stroke="#22c55e"
              strokeWidth={strokeScale * 2.4}
              strokeDasharray="8 4"
              strokeLinecap="round"
              strokeLinejoin="round"
              opacity={0.9}
            />
          </g>
        );
      })}

      {/* Equipment Layer */}
      {layers.equipment &&
        (results?.equipment || []).map((eq) => {
          if ((eq.source_reference?.page || 1) !== activePage) return null;
          const isMoving =
            interactive && draggingMarker?.kind === "equipment" && draggingMarker?.id === eq.equipment_id;
          const pt = isMoving
            ? [draggingMarker.vx, draggingMarker.vy]
            : mapPointToViewer(eq.position, coordSys, scaleInfo);
          if (!pt) return null;
          const isSelected = selection?.kind === "equipment" && selection?.id === eq.equipment_id;
          const isVerified = eq.verification_status === "verified";
          const tagText = `${eq.label || eq.name || eq.object_type}${isVerified ? " ✓" : ""}`;
          return (
            <g
              key={eq.equipment_id}
              className={interactive ? (editorMode === "move_object" ? "cursor-move" : "cursor-pointer") : undefined}
              onMouseDown={
                interactive && editorMode === "move_object"
                  ? (ev) => {
                      ev.stopPropagation();
                      onSelectObject({ kind: "equipment", id: eq.equipment_id });
                      setDraggingMarker({ kind: "equipment", id: eq.equipment_id, vx: pt[0], vy: pt[1] });
                    }
                  : undefined
              }
              onClick={
                interactive
                  ? (ev) => {
                      ev.stopPropagation();
                      onSelectObject({ kind: "equipment", id: eq.equipment_id });
                    }
                  : undefined
              }
            >
              <title>{`${eq.object_type}: ${tagText} (${Math.round((eq.confidence || 0) * 100)}%)`}</title>
              <circle
                cx={pt[0]}
                cy={pt[1]}
                r={isSelected ? strokeScale * 4.4 : strokeScale * 3.4}
                fill="rgba(245, 158, 11, 0.92)"
                stroke={isSelected ? "#ffffff" : isVerified ? "#34d399" : "#fef3c7"}
                strokeWidth={isSelected ? "3" : "2"}
              />
              <text
                x={pt[0]}
                y={pt[1] - strokeScale * 5}
                textAnchor="middle"
                fill={isSelected ? "#ffffff" : "#fbbf24"}
                fontSize={Math.max(10, Math.round(labelFontSize * 0.78))}
                fontWeight="700"
                paintOrder="stroke"
                stroke="#020617"
                strokeWidth="2.5"
              >
                {tagText}
              </text>
            </g>
          );
        })}

      {/* Fire Safety Layer */}
      {layers.fireSafety &&
        (results?.safety_symbols || []).map((sym) => {
          if ((sym.source_reference?.page || 1) !== activePage) return null;
          const isMoving =
            interactive && draggingMarker?.kind === "safety_symbol" && draggingMarker?.id === sym.symbol_id;
          const pt = isMoving
            ? [draggingMarker.vx, draggingMarker.vy]
            : mapPointToViewer(sym.position, coordSys, scaleInfo);
          if (!pt) return null;
          const isSelected = selection?.kind === "safety_symbol" && selection?.id === sym.symbol_id;
          const isVerified = sym.verification_status === "verified";
          const s = isSelected ? strokeScale * 5 : strokeScale * 4;
          const tagText = `${sym.label || sym.symbol_type}${isVerified ? " ✓" : ""}`;
          return (
            <g
              key={sym.symbol_id}
              className={interactive ? (editorMode === "move_object" ? "cursor-move" : "cursor-pointer") : undefined}
              onMouseDown={
                interactive && editorMode === "move_object"
                  ? (ev) => {
                      ev.stopPropagation();
                      onSelectObject({ kind: "safety_symbol", id: sym.symbol_id });
                      setDraggingMarker({ kind: "safety_symbol", id: sym.symbol_id, vx: pt[0], vy: pt[1] });
                    }
                  : undefined
              }
              onClick={
                interactive
                  ? (ev) => {
                      ev.stopPropagation();
                      onSelectObject({ kind: "safety_symbol", id: sym.symbol_id });
                    }
                  : undefined
              }
            >
              <title>{`${sym.symbol_type}: ${tagText} (${Math.round((sym.confidence || 0) * 100)}%)`}</title>
              <polygon
                points={`${pt[0]},${pt[1] - s} ${pt[0] + s},${pt[1]} ${pt[0]},${pt[1] + s} ${pt[0] - s},${pt[1]}`}
                fill="rgba(244, 63, 94, 0.92)"
                stroke={isSelected ? "#ffffff" : isVerified ? "#34d399" : "#ffe4e6"}
                strokeWidth={isSelected ? "3" : "2"}
              />
              <text
                x={pt[0]}
                y={pt[1] - s - 4}
                textAnchor="middle"
                fill={isSelected ? "#ffffff" : "#fb7185"}
                fontSize={Math.max(10, Math.round(labelFontSize * 0.78))}
                fontWeight="700"
                paintOrder="stroke"
                stroke="#020617"
                strokeWidth="2.5"
              >
                {tagText}
              </text>
            </g>
          );
        })}

      {/* OCR & Native Text Labels */}
      {layers.text &&
        (textsInfo?.texts || []).map((txt) => {
          if ((txt.page_number || 1) !== activePage) return null;
          const displayText = (txt.normalized_text || txt.raw_text || "").trim();
          if (layers.rooms && txt.text_class === "room_label" && txt.associated_object_id) {
            return null;
          }
          if (
            !displayText ||
            displayText === "Review Label" ||
            displayText.includes("[Review") ||
            displayText.length <= 1 ||
            /vectorstock/i.test(displayText) ||
            (txt.confidence != null && txt.confidence < 0.72)
          ) {
            return null;
          }
          if (layers.rooms && txt.text_class === "room_label" && txt.associated_object_id) {
            const linkedRoom = (results?.rooms || []).find((r) => r.room_id === txt.associated_object_id);
            if (linkedRoom?.name && linkedRoom.name.toUpperCase().includes(displayText.toUpperCase())) {
              return null;
            }
          }
          const pt = mapPointToViewer(txt.position, coordSys, scaleInfo);
          if (!pt) return null;
          const isSelected = selection?.kind === "text" && selection?.id === txt.text_id;
          const colorByClass = {
            room_label: "#c084fc",
            equipment_label: "#fbbf24",
            safety_annotation: "#fb7185",
            dimension: "#38bdf8",
          };
          const fill = colorByClass[txt.text_class] || "#e2e8f0";
          const textFs = Math.max(10, Math.round(labelFontSize * 0.78));
          const boxW = Math.max(36, displayText.length * textFs * 0.56 + 10);
          const boxH = textFs + 6;
          return (
            <g
              key={txt.text_id}
              onClick={
                interactive
                  ? (ev) => {
                      ev.stopPropagation();
                      onSelectObject({ kind: "text", id: txt.text_id });
                    }
                  : undefined
              }
              className={interactive ? "cursor-pointer" : undefined}
            >
              <title>
                {displayText}
                {txt.raw_text && txt.raw_text !== displayText ? ` (Original: ${txt.raw_text})` : ""}
              </title>
              <rect
                x={pt[0] - boxW / 2}
                y={pt[1] - boxH / 2}
                width={boxW}
                height={boxH}
                rx="4"
                fill="rgba(15, 23, 42, 0.84)"
                stroke={isSelected ? "#facc15" : fill}
                strokeWidth={isSelected ? "2" : "1"}
              />
              <text
                x={pt[0]}
                y={pt[1] + textFs * 0.34}
                textAnchor="middle"
                fill={fill}
                fontSize={textFs}
                fontFamily="sans-serif"
                fontWeight="600"
              >
                {displayText}
              </text>
            </g>
          );
        })}
    </>
  );

  const renderPlaceholderOrImage = (href) =>
    href ? (
      <image
        href={href}
        x="0"
        y="0"
        width={canvasWidth}
        height={canvasHeight}
        preserveAspectRatio="xMidYMid meet"
      />
    ) : (
      <g>
        <rect
          x="60"
          y="60"
          width={canvasWidth - 120}
          height={canvasHeight - 120}
          rx="12"
          fill="#0f172a"
          stroke="#334155"
          strokeWidth="2"
          strokeDasharray="8 6"
        />
        <text x={canvasWidth / 2} y={canvasHeight / 2 - 20} textAnchor="middle" fill="#38bdf8" fontSize="24" fontFamily="monospace">
          {blueprint.file_format.toUpperCase()} SOURCE PRESERVED
        </text>
        <text x={canvasWidth / 2} y={canvasHeight / 2 + 18} textAnchor="middle" fill="#94a3b8" fontSize="16">
          Click &quot;Process&quot; in the right inspector to parse &amp; extract geometry
        </text>
      </g>
    );

  const modeButton = (modeKey, icon, label, activeBg = "bg-sky-600") => (
    <button
      type="button"
      onClick={() => onChangeEditorMode(modeKey)}
      className={`flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium transition ${
        editorMode === modeKey
          ? `${activeBg} text-white`
          : "bg-slate-800/80 text-slate-300 hover:bg-slate-700"
      }`}
    >
      {icon}
      <span>{label}</span>
    </button>
  );

  return (
    <div className="relative flex-1 flex flex-col bg-slate-950 overflow-hidden">
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/90 px-3 py-2 text-xs">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-mono text-sky-400">{blueprint.blueprint_id}</span>
          <span className="text-slate-500">|</span>
          <span className="truncate text-slate-200 font-medium max-w-[170px]">
            {blueprint.original_filename}
          </span>
          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
            {canvasWidth} × {canvasHeight}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {pages.length > 1 && (
            <div className="flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 text-[11px]">
              <span className="text-slate-400">Page</span>
              <select
                value={activePage}
                onChange={(e) => setActivePage(Number(e.target.value))}
                className="bg-transparent text-slate-100 focus:outline-none"
              >
                {pages.map((p) => (
                  <option key={p.page_number} value={p.page_number} className="bg-slate-900">
                    {p.page_number} / {pages.length}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* Original vs. Processed Comparison Mode Switcher */}
          <div className="flex rounded border border-slate-700 overflow-hidden text-[11px]">
            {hasCleanedPage && (
              <button
                type="button"
                onClick={() => setViewMode("cleaned")}
                className={`flex items-center gap-1 px-2 py-0.5 ${
                  effectiveViewMode === "cleaned" ? "bg-emerald-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                }`}
              >
                <Sparkles className="h-3 w-3" />
                Clean
              </button>
            )}
            <button
              type="button"
              onClick={() => setViewMode("original")}
              className={`px-2 py-0.5 ${
                effectiveViewMode === "original" ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              Original
            </button>
            <button
              type="button"
              onClick={() => setViewMode("split")}
              className={`flex items-center gap-1 px-2 py-0.5 ${
                effectiveViewMode === "split" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
              title="Interactive split comparison slider"
            >
              <SplitSquareHorizontal className="h-3 w-3" />
              Split Compare
            </button>
            <button
              type="button"
              onClick={() => setViewMode("side_by_side")}
              className={`flex items-center gap-1 px-2 py-0.5 ${
                effectiveViewMode === "side_by_side" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
              title="Side-by-side synchronized Original vs Processed view"
            >
              <Columns2 className="h-3 w-3" />
              Side-by-Side
            </button>
          </div>

          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.2, Number((z * 0.85).toFixed(3))))}
            className="rounded border border-slate-700 bg-slate-800 p-1 text-slate-200 hover:bg-slate-700"
            title="Zoom out"
          >
            <ZoomOut className="h-3.5 w-3.5" />
          </button>
          <span className="w-11 text-center font-mono text-[11px] text-slate-300">
            {Math.round(zoom * 100)}%
          </span>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(8, Number((z * 1.15).toFixed(3))))}
            className="rounded border border-slate-700 bg-slate-800 p-1 text-slate-200 hover:bg-slate-700"
            title="Zoom in"
          >
            <ZoomIn className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={resetView}
            className="rounded border border-slate-700 bg-slate-800 p-1 text-slate-200 hover:bg-slate-700"
            title="Reset view"
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Stage 6 Interactive Editing Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/50 px-3 py-1.5 text-[11px]">
        <div className="flex flex-wrap items-center gap-1.5">
          {modeButton("select", <MousePointer2 className="h-3 w-3" />, "Select / Pan")}
          {modeButton("edit_boundary", <Pentagon className="h-3 w-3" />, "Edit Boundary", "bg-amber-600")}
          {modeButton("move_object", <Move className="h-3 w-3" />, "Move Object", "bg-cyan-600")}
          {modeButton("add_equipment", <PlusCircle className="h-3 w-3" />, "Add Equipment", "bg-amber-600")}
          {modeButton("add_safety", <Flame className="h-3 w-3" />, "Add Fire Safety", "bg-rose-600")}
          {modeButton("add_door", <DoorOpen className="h-3 w-3" />, "Add Door/Exit", "bg-indigo-600")}
          {modeButton("draw_room", <PlusCircle className="h-3 w-3" />, "Draw Room", "bg-emerald-600")}
        </div>

        {/* Mode-specific inline controls */}
        <div className="flex flex-wrap items-center gap-2">
          {editorMode === "edit_boundary" && (
            <>
              <span className="text-amber-300">
                {selection?.kind === "room"
                  ? "Drag yellow corners · Drag blue dots to split edge · Right-click corner to delete"
                  : "Click any Room polygon first to edit its boundary"}
              </span>
              {draftVertices && (
                <>
                  <button
                    type="button"
                    disabled={busySave}
                    onClick={saveRoomBoundary}
                    className="flex items-center gap-1 rounded bg-emerald-600 hover:bg-emerald-500 px-2 py-0.5 text-white font-medium"
                  >
                    <Check className="h-3 w-3" /> Save Boundary
                  </button>
                  <button
                    type="button"
                    onClick={() => onChangeEditorMode("select")}
                    className="flex items-center gap-1 rounded bg-slate-700 hover:bg-slate-600 px-2 py-0.5 text-slate-200"
                  >
                    <X className="h-3 w-3" /> Cancel
                  </button>
                </>
              )}
            </>
          )}

          {editorMode === "move_object" && (
            <span className="text-cyan-300">
              Drag any Equipment, Fire Safety symbol, or Door marker to relocate it (auto-saves on drop).
            </span>
          )}

          {editorMode === "add_equipment" && (
            <div className="flex items-center gap-1.5">
              <select
                value={placementConfig.equipmentType}
                onChange={(e) => onChangePlacementConfig({ ...placementConfig, equipmentType: e.target.value })}
                className="rounded bg-slate-900 border border-slate-700 px-1.5 py-0.5 text-slate-100"
              >
                {EQUIPMENT_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {formatLabel(t)}
                  </option>
                ))}
              </select>
              <input
                type="text"
                placeholder="Label / Tag (e.g. BLR-2)"
                value={placementConfig.label}
                onChange={(e) => onChangePlacementConfig({ ...placementConfig, label: e.target.value })}
                className="w-36 rounded bg-slate-900 border border-slate-700 px-1.5 py-0.5 text-slate-100"
              />
              <span className="text-amber-300">Click blueprint to place</span>
            </div>
          )}

          {editorMode === "add_safety" && (
            <div className="flex items-center gap-1.5">
              <select
                value={placementConfig.safetyType}
                onChange={(e) => onChangePlacementConfig({ ...placementConfig, safetyType: e.target.value })}
                className="rounded bg-slate-900 border border-slate-700 px-1.5 py-0.5 text-slate-100"
              >
                {FIRE_SAFETY_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {formatLabel(t)}
                  </option>
                ))}
              </select>
              <input
                type="text"
                placeholder="Tag (e.g. FE-02)"
                value={placementConfig.label}
                onChange={(e) => onChangePlacementConfig({ ...placementConfig, label: e.target.value })}
                className="w-32 rounded bg-slate-900 border border-slate-700 px-1.5 py-0.5 text-slate-100"
              />
              <span className="text-rose-300">Click blueprint to place</span>
            </div>
          )}

          {editorMode === "add_door" && (
            <label className="flex items-center gap-1.5 text-slate-200 cursor-pointer">
              <input
                type="checkbox"
                checked={Boolean(placementConfig.isEmergencyExit)}
                onChange={(e) => onChangePlacementConfig({ ...placementConfig, isEmergencyExit: e.target.checked })}
                className="rounded border-slate-600 bg-slate-900"
              />
              <span>Emergency Exit</span>
              <span className="text-indigo-300 ml-1">· Click blueprint to place</span>
            </label>
          )}

          {editorMode === "draw_room" && (
            <div className="flex items-center gap-1.5">
              <input
                type="text"
                placeholder="New room name"
                value={newRoomName}
                onChange={(e) => setNewRoomName(e.target.value)}
                className="w-36 rounded bg-slate-900 border border-slate-700 px-1.5 py-0.5 text-slate-100"
              />
              <span className="text-emerald-300">{drawRoomPts.length} pts</span>
              <button
                type="button"
                disabled={busySave || drawRoomPts.length < 3}
                onClick={finishDrawRoom}
                className="rounded bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 px-2 py-0.5 text-white font-medium"
              >
                Finish Room
              </button>
              <button
                type="button"
                onClick={() => setDrawRoomPts([])}
                className="rounded bg-slate-700 hover:bg-slate-600 px-2 py-0.5 text-slate-200"
              >
                Clear
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Main Viewport: Single / Split Compare / Side-by-Side */}
      {effectiveViewMode === "side_by_side" ? (
        <div
          ref={containerRef}
          onWheel={handleWheel}
          onMouseDown={handleCanvasMouseDown}
          onMouseMove={handleCanvasMouseMove}
          onMouseUp={handleCanvasMouseUp}
          onMouseLeave={handleCanvasMouseUp}
          className="flex-1 grid grid-cols-2 divide-x divide-slate-800 overflow-hidden select-none"
        >
          {/* Left: Original Unmodified Blueprint */}
          <div className="relative flex flex-col overflow-hidden">
            <span className="absolute top-2 left-2 z-10 rounded bg-slate-950/85 border border-sky-700/60 px-2 py-0.5 text-[10px] font-semibold text-sky-300">
              Original Blueprint (Immutable)
            </span>
            <svg className="w-full h-full bg-[#070c16]" viewBox={`0 0 ${canvasWidth} ${canvasHeight}`} preserveAspectRatio="xMidYMid meet">
              <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                {renderPlaceholderOrImage(originalHref)}
              </g>
            </svg>
          </div>

          {/* Right: Processed & Editable AI Layout */}
          <div className="relative flex flex-col overflow-hidden">
            <span className="absolute top-2 left-2 z-10 rounded bg-slate-950/85 border border-emerald-700/60 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
              Processed Clean Layout + AI Overlays
            </span>
            <svg
              ref={svgRef}
              className="w-full h-full bg-[#070c16]"
              viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
              preserveAspectRatio="xMidYMid meet"
            >
              <defs>
                <pattern id="bpGrid" width="50" height="50" patternUnits="userSpaceOnUse">
                  <path d="M 50 0 L 0 0 0 50" fill="none" stroke="#1e293b" strokeWidth="1" />
                </pattern>
              </defs>
              <g ref={worldRef} transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                {layers.original && renderPlaceholderOrImage(cleanedHref)}
                {renderOverlayLayers({ interactive: true })}
              </g>
            </svg>
          </div>
        </div>
      ) : (
        <div
          ref={containerRef}
          onWheel={handleWheel}
          onMouseDown={handleCanvasMouseDown}
          onMouseMove={handleCanvasMouseMove}
          onMouseUp={handleCanvasMouseUp}
          onMouseLeave={handleCanvasMouseUp}
          className={`relative flex-1 overflow-hidden select-none ${
            editorMode === "add_equipment" || editorMode === "add_safety" || editorMode === "add_door" || editorMode === "draw_room"
              ? "cursor-crosshair"
              : panning
                ? "cursor-grabbing"
                : "cursor-grab"
          }`}
        >
          {/* Processed / Active Interactive SVG Canvas */}
          <svg
            ref={svgRef}
            className="w-full h-full bg-[#070c16]"
            viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}
            preserveAspectRatio="xMidYMid meet"
          >
            <defs>
              <pattern id="bpGrid" width="50" height="50" patternUnits="userSpaceOnUse">
                <path d="M 50 0 L 0 0 0 50" fill="none" stroke="#1e293b" strokeWidth="1" />
              </pattern>
            </defs>

            <g ref={worldRef} transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
              {layers.original &&
                renderPlaceholderOrImage(
                  effectiveViewMode === "original" ? originalHref : cleanedHref
                )}
              {renderOverlayLayers({ interactive: true })}
            </g>
          </svg>

          {/* Split-Compare Original Overlay on left side */}
          {effectiveViewMode === "split" && (
            <>
              <div
                className="pointer-events-none absolute inset-0 overflow-hidden"
                style={{ clipPath: `inset(0 ${100 - splitPercent}% 0 0)` }}
              >
                <svg className="w-full h-full bg-[#070c16]" viewBox={`0 0 ${canvasWidth} ${canvasHeight}`} preserveAspectRatio="xMidYMid meet">
                  <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                    {renderPlaceholderOrImage(originalHref)}
                  </g>
                </svg>
                <span className="absolute top-2 left-2 rounded bg-slate-950/90 border border-sky-600/60 px-2 py-0.5 text-[10px] font-semibold text-sky-300">
                  Original Blueprint
                </span>
              </div>
              <span className="pointer-events-none absolute top-2 right-2 rounded bg-slate-950/90 border border-emerald-600/60 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                Processed AI Layout
              </span>
              <div
                onMouseDown={(ev) => {
                  ev.stopPropagation();
                  setDraggingSplit(true);
                }}
                style={{ left: `${splitPercent}%` }}
                className="absolute inset-y-0 z-20 w-1 -ml-0.5 bg-sky-400 cursor-ew-resize shadow-lg"
                title="Drag to compare Original vs Processed"
              >
                <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 rounded-full border border-sky-300 bg-slate-900 px-1.5 py-1 text-[10px] text-sky-300 shadow">
                  ↔
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {!originalHref && (
        <div className="border-t border-slate-800 bg-slate-900/90 px-3 py-1.5 flex items-center gap-2 text-[11px] text-slate-300">
          <FileCode2 className="h-3.5 w-3.5 text-sky-400" />
          <span>
            Original <strong>{blueprint.file_format.toUpperCase()}</strong> file is immutably stored.
            Run <strong>Process</strong> to extract pages, OCR texts, walls, and rooms.
          </span>
        </div>
      )}
    </div>
  );
}
