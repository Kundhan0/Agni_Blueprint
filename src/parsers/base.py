"""Common data structures for all Stage 2 blueprint format parsers."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class ParsedPage:
    page_number: int
    width: int
    height: int
    dpi: Optional[int] = None
    rendered_image_path: Optional[Path] = None
    cleaned_image_path: Optional[Path] = None
    scale_info: Dict[str, Any] = field(default_factory=dict)
    preprocessing_metrics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedBlueprintResult:
    file_format: str
    pages: List[ParsedPage] = field(default_factory=list)
    layers: List[str] = field(default_factory=list)
    vector_entities: List[Dict[str, Any]] = field(default_factory=list)
    text_entities: List[Dict[str, Any]] = field(default_factory=list)
    detected_units: Optional[str] = None
    unit_source: Optional[str] = None
    unit_confidence: Optional[float] = None
    coordinate_system: str = "blueprint_local"
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
