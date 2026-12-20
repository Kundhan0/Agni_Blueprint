import { Layers } from "lucide-react";

const LAYER_CONFIG = [
  { key: "original", label: "Original Blueprint", color: "bg-sky-400" },
  { key: "grid", label: "Coordinate Grid", color: "bg-slate-400" },
  { key: "walls", label: "Walls & Structure", color: "bg-indigo-400" },
  { key: "rooms", label: "Detected Rooms", color: "bg-emerald-400" },
  { key: "connections", label: "Connectivity Graph", color: "bg-cyan-400" },
  { key: "equipment", label: "Industrial Equipment", color: "bg-amber-400" },
  { key: "fireSafety", label: "Fire Safety Symbols", color: "bg-rose-400" },
  { key: "safetyZones", label: "Safety Zones (Stage 9)", color: "bg-orange-400" },
  { key: "text", label: "OCR & Labels", color: "bg-purple-400" },
];

export default function LayerControlPanel({ layers, onToggle }) {
  return (
    <div className="border-b border-slate-800 p-3">
      <div className="flex items-center gap-1.5 mb-2">
        <Layers className="h-3.5 w-3.5 text-sky-400" />
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Layer Visibility
        </h3>
      </div>
      <div className="space-y-1.5">
        {LAYER_CONFIG.map((layer) => (
          <label
            key={layer.key}
            className="flex items-center justify-between text-xs text-slate-300 cursor-pointer select-none hover:text-white"
          >
            <span className="flex items-center gap-2">
              <span className={`h-2 w-2 rounded-full ${layer.color}`} />
              {layer.label}
            </span>
            <input
              type="checkbox"
              checked={Boolean(layers[layer.key])}
              onChange={() => onToggle(layer.key)}
              className="rounded border-slate-600 bg-slate-800 text-sky-500 focus:ring-sky-500"
            />
          </label>
        ))}
      </div>
    </div>
  );
}
