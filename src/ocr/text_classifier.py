"""Rule-based bilingual (English + CJK) industrial blueprint text classifier and unit-hint detector."""

import re
from typing import Iterable, Optional

DIMENSION_RE = re.compile(
    r"^(?:~?\s*\d+(?:[.,]\d+)?\s*(?:mm|cm|m|m2|m²|㎡|ft|in|'|\"|x\s*\d+)|^\d{3,5}$)",
    re.IGNORECASE,
)
AREA_RE = re.compile(r"^\d+(?:\.\d+)?\s*(?:m2|m²|㎡|sqm)$", re.IGNORECASE)
FLOOR_RE = re.compile(
    r"(?:\b(?:floor|level|lvl|storey|story)\s*[-:#]?\s*[a-z0-9]+\b|[一二三四五六七八九十0-9]+层)",
    re.IGNORECASE,
)

SAFETY_KEYWORDS = {
    "exit",
    "egress",
    "fire",
    "extinguisher",
    "hydrant",
    "sprinkler",
    "alarm",
    "smoke",
    "detector",
    "hazard",
    "emergency",
    "evacuation",
    "hose",
    "caution",
    "danger",
    "flammable",
    "toxic",
    "review zone",
    "fm",
    # Chinese fire safety terms
    "防火",
    "消防",
    "疏散",
    "安全出口",
    "灭火",
    "消火栓",
    "报警",
    "喷淋",
    "排烟",
}

EQUIPMENT_KEYWORDS = {
    "boiler",
    "furnace",
    "tank",
    "pump",
    "transformer",
    "panel",
    "switchgear",
    "generator",
    "compressor",
    "chiller",
    "hvac",
    "ventilation",
    "ahu",
    "motor",
    "reactor",
    "valve",
    "turbine",
    "conveyor",
    "crane",
    "silo",
    # Chinese industrial equipment terms
    "锅炉",
    "变压器",
    "配电柜",
    "水泵",
    "储罐",
    "发电机",
    "空调",
    "风机",
    "压缩机",
    "反应釜",
    "正压送风",
    "排风",
    "送风",
    "电梯",
}

ROOM_KEYWORDS = {
    "room",
    "storage",
    "warehouse",
    "hall",
    "corridor",
    "hallway",
    "stair",
    "staircase",
    "lobby",
    "office",
    "substation",
    "control",
    "lab",
    "laboratory",
    "workshop",
    "bay",
    "store",
    "yard",
    "locker",
    "cafeteria",
    "security",
    "first aid",
    "assembly",
    "restricted",
    "furnace",
    "compressor",
    "battery",
    "generator",
    "transformer",
    "switchgear",
    "production",
    "area",
    "zone",
    "plant",
    "electrical",
    "chemical",
    "fuel",
    "mechanical",
    "utility",
    "boiler",
    "deck",
    "garage",
    "bath",
    "bathroom",
    "bedroom",
    "living",
    "livingroom",
    "dining",
    "diningroom",
    "kitchen",
    "closet",
    "pantry",
    "laundry",
    "patio",
    "porch",
    "foyer",
    "entry",
    "terrace",
    # Chinese room / architectural zone terms
    "连廊",
    "走廊",
    "过道",
    "平台",
    "露台",
    "阳台",
    "楼梯",
    "电梯",
    "管理用房",
    "值班室",
    "配电室",
    "配电间",
    "强电井",
    "弱电井",
    "水泵房",
    "机房",
    "仓库",
    "库房",
    "车间",
    "厂房",
    "实验室",
    "控制室",
    "商铺",
    "厨房",
    "男所",
    "女所",
    "观影厅",
    "合用前室",
    "前室",
    "消防电梯",
    "弱电间",
    "强电间",
    "水井",
    "备餐",
    "厨",
    "厕所",
    "卫生间",
    "门厅",
    "办公室",
    "区",
    "室",
    "间",
    "厅",
    # Japanese / Korean / European room terms
    "階段",
    "廊下",
    "倉庫",
    "계단",
    "복도",
    "창고",
    "화장실",
    "treppenhaus",
    "heizraum",
    "elektroraum",
    "lager",
    "escalier",
    "chaufferie",
    "entrepôt",
    "escalera",
    "almacén",
}


def classify_text(raw_text: str, layer: Optional[str] = None) -> str:
    """Classify extracted text into TextClass values without inventing missing semantics."""
    text = (raw_text or "").strip()
    if not text:
        return "unknown"

    lower = text.lower()
    layer_upper = (layer or "").upper()

    if any(tok in layer_upper for tok in ("SAFETY", "FIRE", "EGRESS", "EXIT")):
        return "safety_annotation"
    if any(tok in layer_upper for tok in ("EQUIP", "MECH", "ELEC")):
        if not any(rk in lower for rk in ("room", "hall", "zone", "室", "房", "间")):
            return "equipment_label"
    if any(tok in layer_upper for tok in ("DIM", "ELEV", "LEAD")):
        if DIMENSION_RE.match(text) or AREA_RE.match(text) or any(ch.isdigit() for ch in text):
            return "dimension"
    if "ROOM" in layer_upper and "LABEL" in layer_upper:
        return "room_label"

    if DIMENSION_RE.match(text) or AREA_RE.match(text):
        return "dimension"

    if any(
        fk in lower
        for fk in ("消防电梯", "消防控制室", "消防水泵房", "fire elevator", "fire control room", "fire pump room")
    ):
        return "room_label"

    if any(kw in lower for kw in SAFETY_KEYWORDS):
        return "safety_annotation"

    if any(kw in lower for kw in ROOM_KEYWORDS):
        return "room_label"

    if any(kw in lower for kw in EQUIPMENT_KEYWORDS) and "room" not in lower:
        return "equipment_label"

    if FLOOR_RE.search(text):
        return "room_label"

    # Standard Chinese non-fire door/window size codes (M1524, MC3624, TM3024, C4030) are architectural annotations
    if re.match(r"^(?:M|MC|TM|TLM|C)-?\d{1,4}$", text, re.IGNORECASE):
        return "technical_annotation"

    # Equipment & safety tag codes like T-101, FE-01, EP-2
    if re.match(r"^[A-Z]{1,4}-?\d{1,4}[A-Z]?$", text):
        return "equipment_label"

    return "technical_annotation"


def extract_unit_hint_from_texts(texts: Iterable[str]) -> Optional[str]:
    """Return explicit unit token found across dimension strings if unambiguous, else None."""
    unit_patterns = {
        "millimetres": re.compile(r"\b\d+(?:\.\d+)?\s*mm\b", re.IGNORECASE),
        "centimetres": re.compile(r"\b\d+(?:\.\d+)?\s*cm\b", re.IGNORECASE),
        "metres": re.compile(r"\b\d+(?:\.\d+)?\s*(?:m|m2|m²|㎡)\b", re.IGNORECASE),
        "feet": re.compile(r"\b\d+(?:\.\d+)?\s*ft\b", re.IGNORECASE),
        "inches": re.compile(r"\b\d+(?:\.\d+)?\s*in\b", re.IGNORECASE),
    }
    matched_units: set[str] = set()
    for t in texts:
        for unit_name, pattern in unit_patterns.items():
            if pattern.search(t or ""):
                matched_units.add(unit_name)
    if len(matched_units) == 1:
        return next(iter(matched_units))
    return None
