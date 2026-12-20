# Industrial Blueprint AI — Annotation Guidelines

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
