"""Merge split OCR word fragments and stacked multi-line blueprint labels."""

import re
from typing import List, TYPE_CHECKING

if TYPE_CHECKING:
    from src.ocr.ocr_engine import OCRDetection

COMMON_COMPOUND_FIXES = {
    "LIVINGROOM": "LIVING ROOM",
    "LMINGROOM": "LIVING ROOM",
    "DININGROOM": "DINING ROOM",
    "MASTERBEDROOM": "MASTER BEDROOM",
    "MASTERBATH": "MASTER BATH",
    "UTILITYROOM": "UTILITY ROOM",
    "BOILERROOM": "BOILER ROOM",
    "CONTROLROOM": "CONTROL ROOM",
    "STORAGEROOM": "STORAGE ROOM",
    "ELECTRICALROOM": "ELECTRICAL ROOM",
    "MECHANICALROOM": "MECHANICAL ROOM",
    "RESTRICTEDZONE": "RESTRICTED ZONE",
    "VEHICLEROUTE": "VEHICLE ROUTE",
}

STACKED_FIRST_WORDS = {
    "MASTER", "LIVING", "DINING", "BOILER", "CONTROL", "ELECTRICAL",
    "MECHANICAL", "CHEMICAL", "FUEL", "FIRE", "PUMP", "UTILITY",
    "STORAGE", "EMERGENCY", "CONFERENCE", "SERVER", "SERVER/", "GENERATOR",
    "FRONT", "BACK", "RAW", "MATERIAL", "FURNACE", "SWITCHGEAR",
    "TRANSFORMER", "MAIN", "PRODUCTION", "COMPRESSOR", "MAINTENANCE",
    "BATTERY", "MEN'S", "WOMEN'S", "FINISHED", "GOODS", "LOADING",
    "ADMIN", "FIRST", "ASSEMBLY", "RESTRICTED", "VEHICLE", "CORRIDOR",
}

STACKED_SECOND_WORDS = {
    "BEDROOM", "BATH", "BATHROOM", "ROOM", "STORAGE", "HALL", "AREA",
    "ZONE", "EXIT", "DOOR", "STATION", "PANEL", "TANK", "SUITE",
    "MATERIAL", "STORE", "YARD", "BAY", "WAREHOUSE", "WORKSHOP",
    "OFFICE", "AID", "POINT", "LOCKER", "ROUTE", "SWITCHGEAR",
    "PRODUCTION", "GOODS", "CONTROL", "CORRIDOR",
}

ROOM_TAG_RE = re.compile(r"^\([A-Z0-9]{3,6}\)$", re.IGNORECASE)


def normalize_english_spacing(text: str) -> str:
    """Fix common missing-space OCR outputs like LIVINGROOM -> LIVING ROOM."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    upper = cleaned.upper()
    if upper in COMMON_COMPOUND_FIXES:
        return COMMON_COMPOUND_FIXES[upper]
    return cleaned


def merge_adjacent_ocr_tokens(detections: List["OCRDetection"]) -> List["OCRDetection"]:
    """
    Merge split horizontal word fragments (e.g. MASTE + R -> MASTER) and
    vertically stacked multi-line room names (e.g. MASTER / BEDROOM -> MASTER BEDROOM).
    """
    if not detections:
        return detections

    from src.ocr.ocr_engine import OCRDetection

    # Normalize spacing first
    items = [
        OCRDetection(
            page_number=d.page_number,
            raw_text=normalize_english_spacing(d.raw_text),
            confidence=d.confidence,
            bbox=list(d.bbox),
            position=list(d.position),
            extraction_method=d.extraction_method,
            layer=d.layer,
        )
        for d in detections
    ]

    # Pass 1: Merge horizontal split fragments like "MASTE" + "R" -> "MASTER"
    items.sort(key=lambda d: ((d.bbox[1] + d.bbox[3]) / 2.0, d.bbox[0]))
    horiz_merged: List[OCRDetection] = []
    used = [False] * len(items)

    for i in range(len(items)):
        if used[i]:
            continue
        cur = items[i]
        cur_h = max(1.0, cur.bbox[3] - cur.bbox[1])
        cur_cy = (cur.bbox[1] + cur.bbox[3]) / 2.0

        for j in range(i + 1, len(items)):
            if used[j]:
                continue
            nxt = items[j]
            nxt_h = max(1.0, nxt.bbox[3] - nxt.bbox[1])
            nxt_cy = (nxt.bbox[1] + nxt.bbox[3]) / 2.0

            if abs(cur_cy - nxt_cy) > max(cur_h, nxt_h) * 0.45:
                continue

            gap_x = nxt.bbox[0] - cur.bbox[2]
            if not (-4.0 <= gap_x <= max(cur_h, nxt_h) * 0.45):
                continue

            # Only merge alphabetic word fragments when combined forms a clean English word/prefix
            t1 = cur.raw_text.strip()
            t2 = nxt.raw_text.strip()
            if t1.isalpha() and t2.isalpha() and len(t2) <= 3 and len(t1) >= 2:
                combined = normalize_english_spacing(f"{t1}{t2}")
                # Avoid fusing a spurious single rotated quote char like KITCHEN + N
                if len(t1) >= 6 and t1.upper() in {"KITCHEN", "BEDROOM", "GARAGE", "STORAGE", "BATHROOM"}:
                    continue
                x0 = min(cur.bbox[0], nxt.bbox[0])
                y0 = min(cur.bbox[1], nxt.bbox[1])
                x1 = max(cur.bbox[2], nxt.bbox[2])
                y1 = max(cur.bbox[3], nxt.bbox[3])
                cur = OCRDetection(
                    page_number=cur.page_number,
                    raw_text=combined,
                    confidence=round(min(cur.confidence, nxt.confidence), 3),
                    bbox=[x0, y0, x1, y1],
                    position=[round((x0 + x1) / 2.0, 2), round((y0 + y1) / 2.0, 2)],
                    extraction_method=cur.extraction_method,
                    layer=cur.layer,
                )
                used[j] = True

        used[i] = True
        horiz_merged.append(cur)

    # Pass 2: Merge vertically stacked room labels (2-4 lines, e.g. RAW / MATERIAL / STORE / (1001))
    horiz_merged.sort(key=lambda d: (d.bbox[1], d.bbox[0]))
    final_list: List[OCRDetection] = []
    used2 = [False] * len(horiz_merged)

    def _can_stack(top_txt: str, bot_txt: str) -> bool:
        tu = top_txt.upper()
        bu = bot_txt.upper()
        if ROOM_TAG_RE.match(bu) or re.match(r"^\(MAX\s*\d+\s*PERSONS\)$", bu, re.IGNORECASE):
            return True
        top_tokens = set(tu.replace("/", " ").split())
        bot_tokens = set(bu.replace("/", " ").split())
        return bool((top_tokens & STACKED_FIRST_WORDS) and (bot_tokens & STACKED_SECOND_WORDS))

    for i in range(len(horiz_merged)):
        if used2[i]:
            continue
        cur = horiz_merged[i]
        used2[i] = True
        cur_words = cur.raw_text.strip().upper().split()
        if not (set(w.rstrip("/") for w in cur_words) & STACKED_FIRST_WORDS):
            final_list.append(cur)
            continue

        # Greedily chain up to 3 additional aligned lines directly below
        for _step in range(3):
            cur_cx = (cur.bbox[0] + cur.bbox[2]) / 2.0
            cur_w = max(20.0, cur.bbox[2] - cur.bbox[0])
            cur_h = max(8.0, cur.bbox[3] - cur.bbox[1])
            line_h = cur_h / max(1, _step + 1)
            matched_idx = None
            for j in range(i + 1, len(horiz_merged)):
                if used2[j]:
                    continue
                bot_det = horiz_merged[j]
                t_bot = bot_det.raw_text.strip()
                if not _can_stack(cur.raw_text, t_bot):
                    continue
                bot_cx = (bot_det.bbox[0] + bot_det.bbox[2]) / 2.0
                gap_y = bot_det.bbox[1] - cur.bbox[3]
                if abs(cur_cx - bot_cx) <= max(45.0, cur_w * 0.65) and -4.0 <= gap_y <= max(14.0, line_h * 1.45):
                    matched_idx = j
                    break
            if matched_idx is None:
                break
            bot_det = horiz_merged[matched_idx]
            used2[matched_idx] = True
            x0 = min(cur.bbox[0], bot_det.bbox[0])
            y0 = min(cur.bbox[1], bot_det.bbox[1])
            x1 = max(cur.bbox[2], bot_det.bbox[2])
            y1 = max(cur.bbox[3], bot_det.bbox[3])
            joined = normalize_english_spacing(f"{cur.raw_text.strip()} {bot_det.raw_text.strip()}")
            cur = OCRDetection(
                page_number=cur.page_number,
                raw_text=joined,
                confidence=round((cur.confidence + bot_det.confidence) / 2.0, 3),
                bbox=[x0, y0, x1, y1],
                position=[round((x0 + x1) / 2.0, 2), round((y0 + y1) / 2.0, 2)],
                extraction_method=cur.extraction_method,
                layer=cur.layer,
            )

        final_list.append(cur)

    return final_list
