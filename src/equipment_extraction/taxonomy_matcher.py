"""Consistent taxonomy mapping from CAD blocks, layers, and text labels to EquipmentClass & FireSafetyClass."""

from dataclasses import dataclass
import re
from typing import Optional, Tuple

from config.taxonomy import EquipmentClass, FireSafetyClass, ObjectCategory


@dataclass(frozen=True)
class SymbolMatch:
    category: str  # ObjectCategory.EQUIPMENT.value | ObjectCategory.FIRE_SAFETY.value
    object_type: str
    matched_rule: str
    base_confidence: float


# Phrases that describe the whole drawing/sheet rather than a physical device
TITLE_OR_DIAGRAM_EXCLUSIONS = (
    "diagram",
    "floor plan",
    "compartment",
    "schematic",
    "layout",
    "elevation",
    "section",
    "legend",
    "schedule",
    "示意图",
    "平面图",
)

# Ordered specific-first keyword rules
FIRE_SAFETY_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("fire extinguisher", "extinguisher", "灭火器", "消火栓", "fire hydrant", "hydrant"), FireSafetyClass.FIRE_EXTINGUISHER.value),
    (("smoke detector", "smoke_detector", "smoke alarm", "感烟", "烟感"), FireSafetyClass.SMOKE_DETECTOR.value),
    (("fire alarm", "fire_alarm", "pull station", "manual call point", "报警器", "手报"), FireSafetyClass.FIRE_ALARM.value),
    (("sprinkler", "喷淋"), FireSafetyClass.SPRINKLER.value),
    (("fire hose", "fire_hose", "hose reel", "消防水带", "水龙带"), FireSafetyClass.FIRE_HOSE.value),
    (("emergency exit", "emergency_exit", "emergency sign", "emergency_sign", "exit sign", "egress sign", "安全出口标志", "exit"), FireSafetyClass.EMERGENCY_SIGN.value),
)

EQUIPMENT_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("electrical panel", "electrical_panel", "distribution board", "switchgear", "breaker panel", "mcc", "配电柜", "配电箱"), EquipmentClass.ELECTRICAL_PANEL.value),
    (("transformer", "xfmr", "变压器"), EquipmentClass.TRANSFORMER.value),
    (("chemical tank", "chemical_tank", "acid tank", "solvent tank", "危化品罐", "化学品罐"), EquipmentClass.CHEMICAL_TANK.value),
    (("fuel tank", "fuel_tank", "diesel tank", "oil tank", "储油罐", "燃料罐"), EquipmentClass.FUEL_TANK.value),
    (("boiler", "water heater", "锅炉", "热水器"), EquipmentClass.BOILER.value),
    (("furnace", "kiln", "oven", "熔炉", "加热炉"), EquipmentClass.FURNACE.value),
    (("ventilation", "hvac", "ahu", "exhaust fan", "air handler", "风机", "空调机组", "排风机"), EquipmentClass.VENTILATION_UNIT.value),
    (("industrial machine", "cnc", "lathe", "press", "compressor", "generator", "pump", "reactor", "turbine", "conveyor", "储罐", "反应釜", "水泵", "压缩机", "发电机"), EquipmentClass.INDUSTRIAL_MACHINE.value),
)

# Short industrial tag prefixes (e.g. FE-01, SD-12, FA-2, EP-1, T-101, B-01)
TAG_PREFIX_MAP: dict[str, Tuple[str, str]] = {
    "FE": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.FIRE_EXTINGUISHER.value),
    "FH": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.FIRE_HOSE.value),
    "FA": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.FIRE_ALARM.value),
    "SD": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.SMOKE_DETECTOR.value),
    "SP": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.SPRINKLER.value),
    "EX": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.EMERGENCY_SIGN.value),
    "EP": (ObjectCategory.EQUIPMENT.value, EquipmentClass.ELECTRICAL_PANEL.value),
    "DB": (ObjectCategory.EQUIPMENT.value, EquipmentClass.ELECTRICAL_PANEL.value),
    "MCC": (ObjectCategory.EQUIPMENT.value, EquipmentClass.ELECTRICAL_PANEL.value),
    "TX": (ObjectCategory.EQUIPMENT.value, EquipmentClass.TRANSFORMER.value),
    "XFMR": (ObjectCategory.EQUIPMENT.value, EquipmentClass.TRANSFORMER.value),
    "CT": (ObjectCategory.EQUIPMENT.value, EquipmentClass.CHEMICAL_TANK.value),
    "FT": (ObjectCategory.EQUIPMENT.value, EquipmentClass.FUEL_TANK.value),
    "BLR": (ObjectCategory.EQUIPMENT.value, EquipmentClass.BOILER.value),
    "HW": (ObjectCategory.EQUIPMENT.value, EquipmentClass.BOILER.value),
    "AHU": (ObjectCategory.EQUIPMENT.value, EquipmentClass.VENTILATION_UNIT.value),
    "EF": (ObjectCategory.EQUIPMENT.value, EquipmentClass.VENTILATION_UNIT.value),
    "BFM": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.EMERGENCY_SIGN.value),
    "YFM": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.EMERGENCY_SIGN.value),
    "FMZ": (ObjectCategory.FIRE_SAFETY.value, FireSafetyClass.EMERGENCY_SIGN.value),
}

TAG_CODE_RE = re.compile(r"^\s*([A-Z]{1,4})(?:[-_ ]?\d{1,4}[A-Z]?)?\s*$")


def match_equipment_or_safety_taxonomy(
    text: Optional[str] = None,
    layer: Optional[str] = None,
    block_name: Optional[str] = None,
) -> Optional[SymbolMatch]:
    """
    Match a CAD block, layer, or text label to the standardized EQUIPMENT or FIRE_SAFETY taxonomy.
    Returns None when the text is a sheet title, room name, or ambiguous non-equipment code.
    """
    combined_parts = [p.strip() for p in (block_name or "", text or "") if p and p.strip()]
    if not combined_parts:
        return None

    combined = " ".join(combined_parts)
    lower = combined.lower()
    layer_lower = (layer or "").lower()

    # Never confuse a drawing title or room label for a piece of equipment
    if any(excl in lower for excl in TITLE_OR_DIAGRAM_EXCLUSIONS):
        return None
    if any(
        room_kw in lower
        for room_kw in ("room", "corridor", "hall", "storage", "store", "area", "zone", "bay", "vestibule", "shaft")
    ) and not block_name:
        return None

    # 1. Fire safety keyword matching
    for keywords, cls_val in FIRE_SAFETY_RULES:
        if any(kw in lower for kw in keywords):
            return SymbolMatch(
                category=ObjectCategory.FIRE_SAFETY.value,
                object_type=cls_val,
                matched_rule=f"keyword:{cls_val}",
                base_confidence=0.92,
            )

    # 2. Equipment keyword matching
    for keywords, cls_val in EQUIPMENT_RULES:
        if any(kw in lower for kw in keywords):
            return SymbolMatch(
                category=ObjectCategory.EQUIPMENT.value,
                object_type=cls_val,
                matched_rule=f"keyword:{cls_val}",
                base_confidence=0.90,
            )

    # 3. Exact tag codes (e.g. FE-01, EP-2, HW, AHU-1)
    for token in combined_parts:
        m = TAG_CODE_RE.match(token.upper())
        if m:
            prefix = m.group(1)
            if prefix in TAG_PREFIX_MAP:
                cat, obj_type = TAG_PREFIX_MAP[prefix]
                return SymbolMatch(
                    category=cat,
                    object_type=obj_type,
                    matched_rule=f"tag:{prefix}",
                    base_confidence=0.84,
                )

    # 4. Generic tank fallback if on equipment/process layer
    if "tank" in lower:
        return SymbolMatch(
            category=ObjectCategory.EQUIPMENT.value,
            object_type=EquipmentClass.INDUSTRIAL_MACHINE.value,
            matched_rule="keyword:generic_tank",
            base_confidence=0.80,
        )

    # 5. CAD block on explicit EQUIPMENT / FIRE_SAFETY layer
    if block_name:
        if any(k in layer_lower for k in ("fire", "safety")):
            return SymbolMatch(
                category=ObjectCategory.FIRE_SAFETY.value,
                object_type=FireSafetyClass.FIRE_ALARM.value,
                matched_rule="cad_layer:fire_safety",
                base_confidence=0.72,
            )
        if any(k in layer_lower for k in ("equip", "mach", "mech", "elec")):
            return SymbolMatch(
                category=ObjectCategory.EQUIPMENT.value,
                object_type=EquipmentClass.INDUSTRIAL_MACHINE.value,
                matched_rule="cad_layer:equipment",
                base_confidence=0.72,
            )

    return None
