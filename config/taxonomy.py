"""Standardized class-label taxonomy for Industrial Blueprint AI."""

from enum import Enum


class ObjectCategory(str, Enum):
    STRUCTURE = "STRUCTURE"
    EQUIPMENT = "EQUIPMENT"
    FIRE_SAFETY = "FIRE_SAFETY"
    TEXT = "TEXT"


class StructureClass(str, Enum):
    WALL = "wall"
    DOOR = "door"
    WINDOW = "window"
    ROOM = "room"
    CORRIDOR = "corridor"
    STAIRCASE = "staircase"
    EMERGENCY_EXIT = "emergency_exit"


class EquipmentClass(str, Enum):
    ELECTRICAL_PANEL = "electrical_panel"
    TRANSFORMER = "transformer"
    INDUSTRIAL_MACHINE = "industrial_machine"
    BOILER = "boiler"
    FURNACE = "furnace"
    CHEMICAL_TANK = "chemical_tank"
    FUEL_TANK = "fuel_tank"
    VENTILATION_UNIT = "ventilation_unit"


class FireSafetyClass(str, Enum):
    FIRE_EXTINGUISHER = "fire_extinguisher"
    FIRE_ALARM = "fire_alarm"
    SMOKE_DETECTOR = "smoke_detector"
    SPRINKLER = "sprinkler"
    FIRE_HOSE = "fire_hose"
    EMERGENCY_SIGN = "emergency_sign"


class TextClass(str, Enum):
    ROOM_LABEL = "room_label"
    EQUIPMENT_LABEL = "equipment_label"
    DIMENSION = "dimension"
    SAFETY_ANNOTATION = "safety_annotation"


class VerificationStatus(str, Enum):
    PENDING = "pending"
    VERIFIED = "verified"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"


class ExtractionMethod(str, Enum):
    CAD_VECTOR = "cad_vector"
    IFC_BIM = "ifc_bim"
    PDF_VECTOR = "pdf_vector"
    CV_DETECTION = "cv_detection"
    CV_SEGMENTATION = "cv_segmentation"
    OCR = "ocr"
    GEOMETRY_RECONSTRUCTION = "geometry_reconstruction"
    HUMAN_CORRECTION = "human_correction"
    UNPROCESSED = "unprocessed"


TAXONOMY_MAP = {
    ObjectCategory.STRUCTURE: [item.value for item in StructureClass],
    ObjectCategory.EQUIPMENT: [item.value for item in EquipmentClass],
    ObjectCategory.FIRE_SAFETY: [item.value for item in FireSafetyClass],
    ObjectCategory.TEXT: [item.value for item in TextClass],
}
