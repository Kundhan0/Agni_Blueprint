"""Generate Label Studio, CVAT, and annotation guideline artifacts matching the Blueprint AI taxonomy."""

import json
from pathlib import Path
from typing import Dict

from config.taxonomy import EquipmentClass, FireSafetyClass, StructureClass, TextClass


def build_label_studio_xml() -> str:
    """Return a ready-to-import Label Studio XML labeling interface for industrial blueprints."""
    struct_opts = "\n".join(f'    <Label value="{c.value}" background="#38bdf8"/>' for c in StructureClass)
    equip_opts = "\n".join(f'    <Label value="{c.value}" background="#f59e0b"/>' for c in EquipmentClass)
    safety_opts = "\n".join(f'    <Label value="{c.value}" background="#f43f5e"/>' for c in FireSafetyClass)
    text_opts = "\n".join(f'    <Label value="{c.value}" background="#a855f7"/>' for c in TextClass)

    return f"""<View>
  <Header value="Industrial Blueprint AI - Stage 7 Annotation Interface"/>
  <Image name="blueprint" value="$image" zoom="true" zoomControl="true" rotateControl="true"/>

  <Header value="1. Structural Polygons (Rooms, Corridors, Staircases, Walls)"/>
  <PolygonLabels name="structure_polygons" toName="blueprint" strokeWidth="2" pointSize="small">
{struct_opts}
  </PolygonLabels>

  <Header value="2. Industrial Equipment Bounding Boxes"/>
  <RectangleLabels name="equipment_boxes" toName="blueprint" strokeWidth="2">
{equip_opts}
  </RectangleLabels>

  <Header value="3. Fire Safety Symbol Bounding Boxes"/>
  <RectangleLabels name="fire_safety_boxes" toName="blueprint" strokeWidth="2">
{safety_opts}
  </RectangleLabels>

  <Header value="4. Blueprint Text &amp; OCR Regions"/>
  <RectangleLabels name="text_boxes" toName="blueprint" strokeWidth="1">
{text_opts}
  </RectangleLabels>

  <TextArea name="transcription" toName="blueprint" editable="true" perRegion="true"
            placeholder="Exact label / unit / normalized English text"/>
</View>
"""


def build_cvat_labels_json() -> list[Dict]:
    """Return CVAT task label specification JSON across STRUCTURE, EQUIPMENT, FIRE_SAFETY, and TEXT."""
    labels: list[Dict] = []
    for item in StructureClass:
        labels.append({"name": item.value, "color": "#38bdf8", "type": "polygon" if item.value in {"room", "corridor", "staircase"} else "any"})
    for item in EquipmentClass:
        labels.append({"name": item.value, "color": "#f59e0b", "type": "rectangle"})
    for item in FireSafetyClass:
        labels.append({"name": item.value, "color": "#f43f5e", "type": "rectangle"})
    for item in TextClass:
        labels.append({"name": item.value, "color": "#a855f7", "type": "rectangle"})
    return labels


ANNOTATION_GUIDELINES_MD = """# Industrial Blueprint AI — Annotation Guidelines

## 1. Strict Split & Privacy Rules
- **Confidentiality**: Never ingest confidential customer/factory drawings without signed reuse permission.
- **Zero-Leakage Splits**: Split datasets strictly by `factory_id` / source drawing — never place random crops from the same floorplan across `train` and `val`/`test`.

## 2. Class Definitions & Labeling Rules
### STRUCTURE
- `wall`: Structural load-bearing and interior partition walls. Exclude dimension lines and furniture.
- `door`: Hinged, sliding, or roll-up doors. Include swing-arc extents inside bbox when labeling door objects.
- `window`: Glazed exterior/interior wall openings.
- `room`: Strictly enclosed interior usable spaces (trace inner wall faces cleanly). **Do NOT label open yards, driveways, or exterior porches as `room`.**
- `corridor`: Circulation hallways connecting multiple rooms or egress routes.
- `staircase`: Enclosed stairwells or stair flights connecting floors.
- `emergency_exit`: Egress doors leading directly to exterior safe assembly or pressurized exit stairwells.

### EQUIPMENT
- `electrical_panel`, `transformer`, `industrial_machine`, `boiler`, `furnace`, `chemical_tank`, `fuel_tank`, `ventilation_unit`.
- Tight bounding box around the schematic symbol + primary embedded tag if enclosed (e.g., `HW` circle).
- Do NOT label room names containing equipment nouns (e.g., `"FURNACE BAY"`) as equipment instances.

### FIRE_SAFETY
- `fire_extinguisher`, `fire_alarm`, `smoke_detector`, `sprinkler`, `fire_hose`, `emergency_sign`.
- Include fire-rated exit/egress door symbols (`EXIT`, `BFM`, `YFM`, `FMZ`) as `emergency_sign` / `emergency_exit` according to sheet legend.

### TEXT
- `room_label`, `equipment_label`, `dimension`, `safety_annotation`.
- Preserve exact source text in `raw_text` alongside normalized English `normalized_text`.
"""


def write_annotation_configs(annotations_dir: Path) -> Dict[str, str]:
    """Write Label Studio XML, CVAT JSON, and markdown annotation guidelines to `data/annotations/`."""
    annotations_dir.mkdir(parents=True, exist_ok=True)
    ls_path = annotations_dir / "label_studio_industrial.xml"
    cvat_path = annotations_dir / "cvat_labels.json"
    guide_path = annotations_dir / "ANNOTATION_GUIDELINES.md"

    ls_path.write_text(build_label_studio_xml(), encoding="utf-8")
    cvat_path.write_text(json.dumps(build_cvat_labels_json(), indent=2), encoding="utf-8")
    guide_path.write_text(ANNOTATION_GUIDELINES_MD, encoding="utf-8")
    return {
        "label_studio_xml": str(ls_path),
        "cvat_labels_json": str(cvat_path),
        "guidelines_md": str(guide_path),
    }
