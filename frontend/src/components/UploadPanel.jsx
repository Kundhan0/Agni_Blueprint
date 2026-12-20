import { useRef, useState } from "react";
import { UploadCloud, FileUp, AlertCircle } from "lucide-react";

const ACCEPTED = ".pdf,.png,.jpg,.jpeg,.dxf,.svg,.ifc,.dwg";

export default function UploadPanel({ onUpload, isUploading }) {
  const fileInputRef = useRef(null);
  const [selectedFile, setSelectedFile] = useState(null);
  const [factoryId, setFactoryId] = useState("factory_001");
  const [floorId, setFloorId] = useState("floor_01");
  const [units, setUnits] = useState("unknown");
  const [dragActive, setDragActive] = useState(false);
  const [error, setError] = useState("");

  const handleFilePick = (file) => {
    if (!file) return;
    setError("");
    setSelectedFile(file);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setDragActive(false);
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      handleFilePick(e.dataTransfer.files[0]);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!selectedFile) {
      setError("Please select a blueprint file first.");
      return;
    }
    setError("");
    try {
      await onUpload({
        file: selectedFile,
        factoryId,
        floorId,
        units,
      });
      setSelectedFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    } catch (err) {
      setError(err.message || "Upload failed");
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-3 p-3 border-b border-slate-800">
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Upload Blueprint
        </h2>
        <span className="text-[11px] text-sky-400">Immutable Raw Store</span>
      </div>

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={handleDrop}
        onClick={() => fileInputRef.current?.click()}
        className={`cursor-pointer rounded-lg border-2 border-dashed p-3 text-center transition ${
          dragActive
            ? "border-sky-400 bg-sky-950/30"
            : "border-slate-700 bg-slate-900/60 hover:border-slate-500"
        }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept={ACCEPTED}
          className="hidden"
          onChange={(e) => handleFilePick(e.target.files?.[0])}
        />
        <UploadCloud className="mx-auto mb-1.5 h-6 w-6 text-sky-400" />
        <p className="text-xs text-slate-200 font-medium truncate">
          {selectedFile ? selectedFile.name : "Drop blueprint or click to browse"}
        </p>
        <p className="mt-1 text-[10px] text-slate-400">
          PDF, PNG, JPG, DXF, SVG, IFC, DWG
        </p>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className="block text-[10px] text-slate-400 mb-1">Factory ID</label>
          <input
            type="text"
            value={factoryId}
            onChange={(e) => setFactoryId(e.target.value)}
            className="w-full rounded bg-slate-900 border border-slate-700 px-2 py-1 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            required
          />
        </div>
        <div>
          <label className="block text-[10px] text-slate-400 mb-1">Floor ID</label>
          <input
            type="text"
            value={floorId}
            onChange={(e) => setFloorId(e.target.value)}
            className="w-full rounded bg-slate-900 border border-slate-700 px-2 py-1 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            required
          />
        </div>
      </div>

      <div>
        <label className="block text-[10px] text-slate-400 mb-1">
          Drawing Units (default: unknown)
        </label>
        <select
          value={units}
          onChange={(e) => setUnits(e.target.value)}
          className="w-full rounded bg-slate-900 border border-slate-700 px-2 py-1 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
        >
          <option value="unknown">unknown (verify from CAD/annotations)</option>
          <option value="metres">metres</option>
          <option value="millimetres">millimetres</option>
          <option value="centimetres">centimetres</option>
          <option value="feet">feet</option>
          <option value="inches">inches</option>
        </select>
      </div>

      {error && (
        <div className="flex items-start gap-1.5 rounded bg-red-950/60 border border-red-800 px-2.5 py-1.5 text-xs text-red-200">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-400" />
          <span>{error}</span>
        </div>
      )}

      <button
        type="submit"
        disabled={isUploading || !selectedFile}
        className="w-full flex items-center justify-center gap-1.5 rounded-md bg-sky-600 hover:bg-sky-500 disabled:bg-slate-700 disabled:text-slate-400 px-3 py-1.5 text-xs font-semibold text-white transition"
      >
        <FileUp className="h-3.5 w-3.5" />
        {isUploading ? "Uploading..." : "Upload & Preserve Original"}
      </button>
    </form>
  );
}
