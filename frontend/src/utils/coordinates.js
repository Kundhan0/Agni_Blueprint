/**
 * Bidirectional coordinate transforms between blueprint native space (CAD/SVG/pixels)
 * and the interactive SVG viewer canvas, plus shared taxonomy choices for Stage 6 editing.
 */

export function mapPointToViewer(pt, coordinateSystem, scaleInfo) {
  if (!Array.isArray(pt) || pt.length < 2) return null;
  const x = Number(pt[0]);
  const y = Number(pt[1]);
  if (Number.isNaN(x) || Number.isNaN(y)) return null;

  if (coordinateSystem === "cad_world" && scaleInfo?.preview_scale) {
    const px = (x - scaleInfo.cad_min_x) * scaleInfo.preview_scale + scaleInfo.preview_padding;
    const py =
      scaleInfo.preview_height_px -
      ((y - scaleInfo.cad_min_y) * scaleInfo.preview_scale + scaleInfo.preview_padding);
    return [px, py];
  }

  if (coordinateSystem === "svg_viewbox" && scaleInfo?.render_scale && Array.isArray(scaleInfo.viewBox)) {
    const [vbX, vbY] = scaleInfo.viewBox;
    const pad = scaleInfo.padding || 0;
    return [(x - vbX) * scaleInfo.render_scale + pad, (y - vbY) * scaleInfo.render_scale + pad];
  }

  return [x, y];
}

export function mapViewerToBlueprint(vx, vy, coordinateSystem, scaleInfo) {
  const px = Number(vx);
  const py = Number(vy);
  if (Number.isNaN(px) || Number.isNaN(py)) return null;

  if (coordinateSystem === "cad_world" && scaleInfo?.preview_scale) {
    const x = (px - scaleInfo.preview_padding) / scaleInfo.preview_scale + scaleInfo.cad_min_x;
    const y =
      (scaleInfo.preview_height_px - py - scaleInfo.preview_padding) / scaleInfo.preview_scale +
      scaleInfo.cad_min_y;
    return [Number(x.toFixed(3)), Number(y.toFixed(3))];
  }

  if (coordinateSystem === "svg_viewbox" && scaleInfo?.render_scale && Array.isArray(scaleInfo.viewBox)) {
    const [vbX, vbY] = scaleInfo.viewBox;
    const pad = scaleInfo.padding || 0;
    const x = (px - pad) / scaleInfo.render_scale + vbX;
    const y = (py - pad) / scaleInfo.render_scale + vbY;
    return [Number(x.toFixed(3)), Number(y.toFixed(3))];
  }

  return [Number(px.toFixed(2)), Number(py.toFixed(2))];
}

export function clientEventToViewerXY(event, svgEl, worldGroupEl) {
  if (!svgEl || !worldGroupEl) return null;
  const ctm = worldGroupEl.getScreenCTM();
  if (!ctm) return null;
  const pt = svgEl.createSVGPoint();
  pt.x = event.clientX;
  pt.y = event.clientY;
  const mapped = pt.matrixTransform(ctm.inverse());
  return [mapped.x, mapped.y];
}

export const ROOM_TYPES = [
  "electrical_room",
  "boiler_room",
  "chemical_storage",
  "fuel_storage",
  "storage",
  "corridor",
  "staircase",
  "vestibule",
  "shaft",
  "elevator",
  "technical_room",
  "office",
  "restroom",
  "kitchen_dining",
  "pantry",
  "industrial_area",
  "general_room",
  "unknown",
];

export const EQUIPMENT_TYPES = [
  "electrical_panel",
  "transformer",
  "industrial_machine",
  "boiler",
  "furnace",
  "chemical_tank",
  "fuel_tank",
  "ventilation_unit",
];

export const FIRE_SAFETY_TYPES = [
  "fire_extinguisher",
  "fire_alarm",
  "smoke_detector",
  "sprinkler",
  "fire_hose",
  "emergency_sign",
];
