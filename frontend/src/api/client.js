const RAW_BASE = import.meta.env.VITE_API_BASE_URL?.replace(/\/+$/, "") || "";
const API_BASE = RAW_BASE ? `${RAW_BASE}/api` : "/api";

async function handleResponse(res) {
  if (!res.ok) {
    let message = `Request failed with status ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) {
        message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(message);
  }
  return res.json();
}

export async function fetchHealth() {
  const res = await fetch(`${API_BASE}/health`);
  return handleResponse(res);
}

export async function fetchTaxonomy() {
  const res = await fetch(`${API_BASE}/taxonomy`);
  return handleResponse(res);
}

export async function listBlueprints() {
  const res = await fetch(`${API_BASE}/blueprints`);
  return handleResponse(res);
}

export async function uploadBlueprint({ file, factoryId, floorId, units }) {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("factory_id", factoryId || "factory_001");
  formData.append("floor_id", floorId || "floor_01");
  formData.append("units", units || "unknown");

  const res = await fetch(`${API_BASE}/blueprints/upload`, {
    method: "POST",
    body: formData,
  });
  return handleResponse(res);
}

export async function fetchBlueprintDetail(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}`);
  return handleResponse(res);
}

export async function fetchBlueprintResults(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/results`);
  return handleResponse(res);
}

export async function triggerProcessing(blueprintId, forceReprocess = true) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/process`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ force_reprocess: forceReprocess }),
  });
  return handleResponse(res);
}

export async function patchCorrections(blueprintId, payload) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/corrections`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse(res);
}

export async function exportBlueprint(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/export`);
  return handleResponse(res);
}

export async function fetchAuditLogs(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/audit`);
  return handleResponse(res);
}

export async function fetchBlueprintPages(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/pages`);
  return handleResponse(res);
}

export async function fetchParsedSummary(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/parsed`);
  return handleResponse(res);
}

export async function fetchBlueprintTexts(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/texts`);
  return handleResponse(res);
}

export function getBlueprintFileUrl(blueprintId) {
  return `${API_BASE}/blueprints/${blueprintId}/file`;
}

export function getPageImageUrl(blueprintId, pageNumber = 1, kind = "rendered", cacheBust = "") {
  const suffix = cacheBust ? `&t=${encodeURIComponent(cacheBust)}` : "";
  return `${API_BASE}/blueprints/${blueprintId}/pages/${pageNumber}/image?kind=${kind}${suffix}`;
}

export async function fetchHazardClassification(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/hazard-classification`);
  return handleResponse(res);
}

export async function runHazardClassification(blueprintId, body = {}) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/hazard-classification`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handleResponse(res);
}

export async function fetchSafetyZones(blueprintId) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/safety-zones`);
  return handleResponse(res);
}

export async function runSafetyZones(blueprintId, body = {}) {
  const res = await fetch(`${API_BASE}/blueprints/${blueprintId}/safety-zones`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handleResponse(res);
}
