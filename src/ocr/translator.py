"""Multi-language to English label normalization for industrial and architectural blueprints."""

import re
from typing import Dict, List, Optional, Tuple

NON_ASCII_RE = re.compile(r"[^\x00-\x7F]")
ASCII_ALNUM_RE = re.compile(r"[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)?")

# Chinese numerals for floor/zone numbers
CN_NUMERALS: Dict[str, str] = {
    "一": "1",
    "二": "2",
    "三": "3",
    "四": "4",
    "五": "5",
    "六": "6",
    "七": "7",
    "八": "8",
    "九": "9",
    "十": "10",
    "地下": "Basement ",
    "负一": "B1 ",
    "负二": "B2 ",
}

# Ordered longest-first at runtime. Covers Chinese, Japanese, Korean, German, French, Spanish industrial & floorplan terms.
TERM_GLOSSARY: Dict[str, str] = {
    # Chinese multi-word industrial / fire / architectural terms
    "防火分区示意图": "Fire Compartment Diagram",
    "疏散示意图": "Evacuation Diagram",
    "安全出口": "Emergency Exit",
    "疏散楼梯": "Evacuation Staircase",
    "封闭楼梯间": "Enclosed Stairwell",
    "防烟楼梯间": "Smoke-Proof Stairwell",
    "钢结构连廊": "Steel Structure Corridor",
    "消防控制室": "Fire Control Room",
    "消防水泵房": "Fire Pump Room",
    "消防电梯": "Fire Elevator",
    "合用前室": "Shared Vestibule",
    "前室": "Vestibule",
    "弱电间": "Low-Voltage Room",
    "强电间": "High-Voltage Room",
    "水井": "Water Pipe Shaft",
    "电井": "Electrical Shaft",
    "备餐": "Pantry",
    "正压送风": "Positive-Pressure Ventilation",
    "排风": "Exhaust Ventilation",
    "送风": "Supply Ventilation",
    "高压配电室": "High-Voltage Electrical Room",
    "低压配电室": "Low-Voltage Electrical Room",
    "配电室": "Electrical Distribution Room",
    "配电间": "Electrical Room",
    "变电所": "Substation",
    "强电井": "High-Voltage Shaft",
    "弱电井": "Low-Voltage Shaft",
    "管道井": "Pipe Shaft",
    "排烟井": "Smoke Exhaust Shaft",
    "送风井": "Air Supply Shaft",
    "管理用房": "Management Room",
    "设备用房": "Equipment Room",
    "值班室": "Guard Room",
    "控制室": "Control Room",
    "锅炉房": "Boiler Room",
    "化学品库": "Chemical Storage",
    "危化品库": "Hazardous Chemical Storage",
    "燃料库": "Fuel Storage",
    "发电机房": "Generator Room",
    "压缩机房": "Compressor Room",
    "空调机房": "HVAC Room",
    "风机房": "Ventilation Fan Room",
    "水泵房": "Pump Room",
    "灭火器": "Fire Extinguisher",
    "消火栓": "Fire Hydrant",
    "防火门": "Fire Door",
    "防火卷帘": "Fire Shutter",
    "防火分区": "Fire Compartment",
    "示意图": "Diagram",
    "平面图": "Floor Plan",
    "男厕所": "Men's Restroom",
    "女厕所": "Women's Restroom",
    "男卫生间": "Men's Restroom",
    "女卫生间": "Women's Restroom",
    "男所": "Men's Restroom",
    "女所": "Women's Restroom",
    "卫生间": "Restroom",
    "厕所": "Restroom",
    "钢结构": "Steel Structure",
    "连廊": "Corridor",
    "走廊": "Corridor",
    "过道": "Hallway",
    "楼梯间": "Stairwell",
    "楼梯": "Staircase",
    "电梯厅": "Elevator Lobby",
    "电梯": "Elevator",
    "货梯": "Freight Elevator",
    "平台": "Platform",
    "露台": "Terrace",
    "阳台": "Balcony",
    "商铺": "Shop",
    "厨房": "Kitchen",
    "厨": "Kitchen",
    "餐厅": "Dining Room",
    "办公室": "Office",
    "会议室": "Meeting Room",
    "实验室": "Laboratory",
    "车间": "Workshop",
    "厂房": "Factory Hall",
    "仓库": "Warehouse",
    "库房": "Storage Room",
    "储藏室": "Storage Room",
    "门厅": "Lobby",
    "大厅": "Main Hall",
    "观影厅": "Screening Hall",
    "休息室": "Lounge",
    "防火": "Fire Protection",
    "消防": "Fire Safety",
    "疏散": "Evacuation",
    "排烟": "Smoke Exhaust",
    "喷淋": "Sprinkler",
    "报警": "Alarm",
    "锅炉": "Boiler",
    "变压器": "Transformer",
    "配电柜": "Electrical Panel",
    "储罐": "Storage Tank",
    "反应釜": "Reactor",
    "水泵": "Water Pump",
    "风机": "Ventilation Fan",
    # Japanese
    "階段": "Staircase",
    "廊下": "Corridor",
    "電気室": "Electrical Room",
    "機械室": "Mechanical Room",
    "倉庫": "Warehouse",
    "消火器": "Fire Extinguisher",
    "非常口": "Emergency Exit",
    # Korean
    "계단": "Staircase",
    "복도": "Corridor",
    "전기실": "Electrical Room",
    "기계실": "Mechanical Room",
    "창고": "Warehouse",
    "화장실": "Restroom",
    "비상구": "Emergency Exit",
    "소화기": "Fire Extinguisher",
    # German
    "treppenhaus": "Stairwell",
    "flur": "Corridor",
    "lager": "Storage",
    "elektroraum": "Electrical Room",
    "heizraum": "Boiler Room",
    "notausgang": "Emergency Exit",
    "feuerlöscher": "Fire Extinguisher",
    # French
    "escalier": "Staircase",
    "couloir": "Corridor",
    "entrepôt": "Warehouse",
    "local électrique": "Electrical Room",
    "chaufferie": "Boiler Room",
    "sortie de secours": "Emergency Exit",
    "extincteur": "Fire Extinguisher",
    # Spanish
    "escalera": "Staircase",
    "pasillo": "Corridor",
    "almacén": "Warehouse",
    "cuarto eléctrico": "Electrical Room",
    "salida de emergencia": "Emergency Exit",
    "extintor": "Fire Extinguisher",
}

_SORTED_GLOSSARY: List[Tuple[str, str]] = sorted(
    TERM_GLOSSARY.items(),
    key=lambda kv: len(kv[0]),
    reverse=True,
)


def _normalize_units_symbols(text: str) -> str:
    return (
        text.replace("㎡", "m2")
        .replace("m²", "m2")
        .replace("²", "2")
        .replace("（", "(")
        .replace("）", ")")
        .replace("：", ":")
        .replace("－", "-")
    )


def has_non_ascii(text: str) -> bool:
    return bool(NON_ASCII_RE.search(text or ""))


def translate_to_english(raw_text: str, confidence: float = 1.0) -> Tuple[str, bool]:
    """
    Convert blueprint text from any supported language into English-only display text.

    Returns (english_label, is_fully_translated):
    - Preserves ASCII/English/codes/dimensions directly (normalizing m² -> m2).
    - Translates known Chinese/Japanese/Korean/German/French/Spanish architectural & safety phrases.
    - Never outputs raw non-ASCII characters; unmapped fragments are labeled safely for human review.
    """
    cleaned = _normalize_units_symbols((raw_text or "").strip())
    if not cleaned:
        return ("", True)

    if not has_non_ascii(cleaned):
        # Check exact lowercase European keywords too
        lower = cleaned.lower()
        for src, dst in _SORTED_GLOSSARY:
            if src.isascii() and lower == src:
                return (dst, True)
        return (cleaned, True)

    working = cleaned

    # Convert Chinese floor prefixes like "四层" / "4层" -> "Floor 4 "
    def _floor_repl(match: re.Match) -> str:
        tok = match.group(1)
        num = CN_NUMERALS.get(tok, tok)
        return f" Floor {num.strip()} "

    working = re.sub(r"(地下|负一|负二|[一二三四五六七八九十0-9]+)\s*[层楼階층]", _floor_repl, working)

    matched_any = False
    for src, dst in _SORTED_GLOSSARY:
        if not src.isascii() and src in working:
            working = working.replace(src, f" {dst} ")
            matched_any = True

    # Strip any remaining unmapped non-ASCII characters cleanly
    ascii_only = re.sub(r"[^\x20-\x7E]+", " ", working)
    ascii_only = re.sub(r"\s+", " ", ascii_only).strip()

    if not has_non_ascii(working) and ascii_only:
        return (ascii_only, True)

    if matched_any and ascii_only:
        # Partial match (e.g. translated core noun + ASCII ID, plus minor OCR noise stripped)
        if confidence < 0.70:
            return (f"{ascii_only} [Review]", False)
        return (ascii_only, True)

    # No reliable glossary translation found
    ascii_tokens = ASCII_ALNUM_RE.findall(cleaned)
    if ascii_tokens and confidence >= 0.75:
        joined = " ".join(ascii_tokens)
        return (f"{joined} [Review Label]", False)

    return ("Review Label", False)
