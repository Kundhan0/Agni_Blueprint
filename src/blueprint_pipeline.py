"""Core pipeline coordinator for Industrial Blueprint AI (Stages 1-3)."""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy.orm import Session

from config.settings import Settings, get_settings
from src.db.models import (
    AuditLog,
    Blueprint,
    BlueprintPage,
    Equipment,
    ExtractedText,
    Room,
    RoomConnection,
    StructuralElement,
    Uncertainty,
)
from src.detection import detect_structure_and_rooms_cv
from src.equipment_extraction import extract_equipment_and_safety_symbols
from src.room_extraction import infer_room_type, reconstruct_rooms_and_connectivity
from src.events.bus import BlueprintEventBus, get_event_bus
from src.geometry import extract_structural_and_rooms_from_vectors
from src.ocr import (
    BaseOCREngine,
    associate_texts_to_rooms,
    classify_text,
    extract_unit_hint_from_texts,
    get_available_ocr_engine,
    translate_to_english,
)
from src.parsers import (
    DwgConverterNotAvailableError,
    ParsedBlueprintResult,
    convert_dwg_to_dxf,
    parse_dxf,
    parse_image,
    parse_pdf,
    parse_svg,
)
from src.preprocessing import preprocess_blueprint_image, remove_text_from_cleaned_image
from src.schemas.blueprint import (
    BlueprintOutputV1,
    ConnectionSchema,
    CorrectionPatchRequest,
    DoorSchema,
    EquipmentSchema,
    GeoJSONGeometry,
    RoomSchema,
    SafetySymbolSchema,
    SourceReferenceSchema,
    StructuralElementSchema,
    UncertaintySchema,
    WindowSchema,
)
from src.storage.object_store import LocalObjectStore, get_object_store
from src.validation.file_validator import validate_blueprint_upload


class BlueprintPipelineService:
    """Handles ingestion, Stage 2 parsing/preprocessing, Stage 3 OCR & structure extraction, corrections, and export."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        store: Optional[LocalObjectStore] = None,
        event_bus: Optional[BlueprintEventBus] = None,
        ocr_engine: Optional[BaseOCREngine] = None,
    ):
        self.settings = settings or get_settings()
        self.store = store or get_object_store(self.settings)
        self.event_bus = event_bus or get_event_bus(self.settings)
        self._ocr_engine_override = ocr_engine

    def ingest_blueprint(
        self,
        db: Session,
        filename: str,
        content: bytes,
        factory_id: str,
        floor_id: str,
        units: str = "unknown",
        unit_source: str = "unconfirmed",
        actor: str = "api_upload",
    ) -> Blueprint:
        """Validate, immutably store, and register an uploaded blueprint in the database."""
        validated = validate_blueprint_upload(filename, content, self.settings)
        blueprint_id = f"bp_{uuid.uuid4().hex[:12]}"

        stored = self.store.save_raw_blueprint(
            blueprint_id=blueprint_id,
            file_format=validated.file_format,
            original_filename=validated.original_filename,
            content=content,
        )

        normalized_units = (units or "unknown").strip() or "unknown"
        normalized_unit_source = (
            "user_declared"
            if normalized_units != "unknown" and unit_source == "unconfirmed"
            else unit_source
        )

        blueprint = Blueprint(
            id=blueprint_id,
            factory_id=factory_id.strip(),
            floor_id=floor_id.strip(),
            original_filename=validated.original_filename,
            file_format=validated.file_format,
            mime_type=validated.mime_type,
            file_size_bytes=stored.size_bytes,
            sha256=stored.sha256,
            storage_backend=stored.backend,
            storage_path=stored.relative_path,
            units=normalized_units,
            unit_confidence=1.0 if normalized_unit_source == "user_declared" else None,
            unit_source=normalized_unit_source,
            coordinate_system="blueprint_local",
            image_width=validated.image_width,
            image_height=validated.image_height,
            page_count=1,
            status="uploaded",
            processing_stage="stage_1_uploaded",
            progress_percent=10,
            verification_status="pending",
            metadata_json={"original_preserved": True},
        )
        db.add(blueprint)

        page = BlueprintPage(
            blueprint_id=blueprint_id,
            page_number=1,
            width=validated.image_width,
            height=validated.image_height,
        )
        db.add(page)

        if normalized_units == "unknown":
            db.add(
                Uncertainty(
                    blueprint_id=blueprint_id,
                    category="units_unconfirmed",
                    severity="high",
                    message=(
                        "Drawing units are currently 'unknown'. Confirm units from CAD metadata, "
                        "dimension annotations, or user verification before distance calculations."
                    ),
                    requires_human_review=True,
                    resolved=False,
                    source_reference={"blueprint_id": blueprint_id, "page": 1},
                )
            )

        db.add(
            AuditLog(
                blueprint_id=blueprint_id,
                actor=actor,
                action="blueprint_uploaded",
                target_type="blueprint",
                target_id=blueprint_id,
                after_state={
                    "original_filename": validated.original_filename,
                    "file_format": validated.file_format,
                    "sha256": stored.sha256,
                    "units": normalized_units,
                },
            )
        )

        db.commit()
        db.refresh(blueprint)

        self.event_bus.publish(
            "blueprint.uploaded",
            blueprint_id=blueprint_id,
            payload={
                "factory_id": blueprint.factory_id,
                "floor_id": blueprint.floor_id,
                "file_format": blueprint.file_format,
                "sha256": blueprint.sha256,
            },
        )
        return blueprint

    def _dispatch_stage2_parser(self, blueprint: Blueprint, raw_path: Path) -> ParsedBlueprintResult:
        converted_dir = self.settings.LOCAL_PROCESSED_DIR / "converted_images"
        fmt = blueprint.file_format.lower()

        if fmt in {"png", "jpg", "jpeg"}:
            return parse_image(raw_path, blueprint.id, converted_dir)
        if fmt == "pdf":
            return parse_pdf(raw_path, blueprint.id, converted_dir)
        if fmt == "dxf":
            return parse_dxf(raw_path, blueprint.id, converted_dir)
        if fmt == "svg":
            return parse_svg(raw_path, blueprint.id, converted_dir)
        if fmt == "dwg":
            dxf_out_dir = self.settings.LOCAL_PROCESSED_DIR / "converted_images" / blueprint.id / "dwg_to_dxf"
            converted_dxf = convert_dwg_to_dxf(raw_path, dxf_out_dir)
            result = parse_dxf(converted_dxf, blueprint.id, converted_dir)
            result.metadata["converted_from_dwg"] = True
            return result
        if fmt == "ifc":
            return ParsedBlueprintResult(
                file_format="ifc",
                pages=[],
                warnings=[
                    "IFC/BIM Priority 3 parsing requires IfcOpenShell integration; "
                    "source IFC file is preserved."
                ],
                metadata={"ifc_pending": True},
            )
        raise ValueError(f"No parser registered for format: {fmt}")

    def queue_or_run_processing(
        self,
        db: Session,
        blueprint: Blueprint,
        force_reprocess: bool = False,
    ) -> Blueprint:
        """Execute Stages 2-5: parsing, preprocessing, OCR, structure, equipment/safety, and room connectivity."""
        if blueprint.status == "stage_5_reconstructed" and not force_reprocess:
            return blueprint

        raw_path = self.store.resolve_raw_path(blueprint.storage_path)
        if not raw_path.exists():
            raise FileNotFoundError(f"Immutable source file missing at {raw_path}")

        self.event_bus.publish(
            "blueprint.processing_started",
            blueprint_id=blueprint.id,
            payload={"file_format": blueprint.file_format},
        )

        # --- STAGE 2: Format Parsing & OpenCV Preprocessing ---
        try:
            parsed = self._dispatch_stage2_parser(blueprint, raw_path)
        except DwgConverterNotAvailableError as exc:
            blueprint.status = "blocked_missing_converter"
            blueprint.processing_stage = "stage_2_dwg_converter_required"
            blueprint.error_message = str(exc)
            db.add(
                Uncertainty(
                    blueprint_id=blueprint.id,
                    category="dwg_converter_missing",
                    severity="high",
                    message=str(exc),
                    requires_human_review=True,
                    resolved=False,
                    source_reference={"blueprint_id": blueprint.id, "page": 1},
                )
            )
            db.add(
                AuditLog(
                    blueprint_id=blueprint.id,
                    actor="pipeline",
                    action="stage2_blocked",
                    target_type="blueprint",
                    target_id=blueprint.id,
                    after_state={"error": str(exc)},
                )
            )
            db.commit()
            db.refresh(blueprint)
            return blueprint

        cleaned_dir = self.settings.LOCAL_PROCESSED_DIR / "cleaned_drawings" / blueprint.id
        cleaned_dir.mkdir(parents=True, exist_ok=True)

        for page in parsed.pages:
            if page.rendered_image_path and page.rendered_image_path.exists():
                cleaned_path = cleaned_dir / f"page_{page.page_number:03d}_cleaned.png"
                prep = preprocess_blueprint_image(page.rendered_image_path, cleaned_path)
                page.cleaned_image_path = prep.cleaned_image_path
                page.preprocessing_metrics = prep.metrics

        # Idempotent clear of unverified prior extractions
        db.query(BlueprintPage).filter(BlueprintPage.blueprint_id == blueprint.id).delete()
        db.query(ExtractedText).filter(
            ExtractedText.blueprint_id == blueprint.id,
            ExtractedText.verification_status == "pending",
        ).delete()
        db.query(StructuralElement).filter(
            StructuralElement.blueprint_id == blueprint.id,
            StructuralElement.verification_status == "pending",
        ).delete()
        db.query(Room).filter(
            Room.blueprint_id == blueprint.id,
            Room.verification_status == "pending",
        ).delete()
        db.query(Equipment).filter(
            Equipment.blueprint_id == blueprint.id,
            Equipment.verification_status == "pending",
        ).delete()
        db.query(RoomConnection).filter(RoomConnection.blueprint_id == blueprint.id).delete()

        proc_root = self.settings.LOCAL_PROCESSED_DIR.resolve()

        def _rel_processed(p: Optional[Path]) -> Optional[str]:
            if p is None:
                return None
            return p.resolve().relative_to(proc_root).as_posix()

        for page in parsed.pages:
            db.add(
                BlueprintPage(
                    blueprint_id=blueprint.id,
                    page_number=page.page_number,
                    rendered_image_path=_rel_processed(page.rendered_image_path),
                    cleaned_image_path=_rel_processed(page.cleaned_image_path),
                    width=page.width,
                    height=page.height,
                    dpi=page.dpi,
                    scale_info={**page.scale_info, "preprocessing": page.preprocessing_metrics},
                )
            )

        geom_dir = self.settings.LOCAL_PROCESSED_DIR / "extracted_geometry"
        geom_dir.mkdir(parents=True, exist_ok=True)
        parsed_json_path = geom_dir / f"{blueprint.id}_stage2_parsed.json"
        parsed_payload = {
            "blueprint_id": blueprint.id,
            "file_format": parsed.file_format,
            "coordinate_system": parsed.coordinate_system,
            "layers": parsed.layers,
            "detected_units": parsed.detected_units,
            "unit_source": parsed.unit_source,
            "vector_entities": parsed.vector_entities,
            "text_entities": parsed.text_entities,
            "warnings": parsed.warnings,
            "metadata": parsed.metadata,
        }
        parsed_json_path.write_text(json.dumps(parsed_payload, indent=2), encoding="utf-8")

        blueprint.page_count = max(1, len(parsed.pages))
        blueprint.coordinate_system = parsed.coordinate_system
        if parsed.pages:
            if blueprint.image_width is None:
                blueprint.image_width = parsed.pages[0].width
            if blueprint.image_height is None:
                blueprint.image_height = parsed.pages[0].height

        if parsed.detected_units and blueprint.unit_source == "unconfirmed":
            blueprint.units = parsed.detected_units
            blueprint.unit_source = parsed.unit_source or "cad_metadata"
            blueprint.unit_confidence = parsed.unit_confidence
            for unc in blueprint.uncertainties:
                if unc.category == "units_unconfirmed":
                    unc.resolved = True

        # --- STAGE 3: OCR, Background Text Cleanup, Structural Geometry & Room Association ---
        stage3_warnings: List[str] = []
        structural_items: List[Dict[str, Any]] = []
        room_items: List[Dict[str, Any]] = []

        # Collect texts first: native vector texts + OCR on pages without native text
        all_texts: List[Dict[str, Any]] = []
        for txt in parsed.text_entities:
            all_texts.append(dict(txt))

        pages_with_native_text = {int(t.get("page_number", 1)) for t in all_texts}
        pages_needing_ocr = [p for p in parsed.pages if p.page_number not in pages_with_native_text]
        if pages_needing_ocr:
            ocr_engine = self._ocr_engine_override or get_available_ocr_engine()
            if ocr_engine is None:
                stage3_warnings.append(
                    "No raster OCR engine (Tesseract or PaddleOCR) is installed for non-vector pages; "
                    "text extraction on raster images was skipped without inventing labels."
                )
            else:
                for page in pages_needing_ocr:
                    # On dark-background cyanotypes, OCR works best on the watermark-suppressed inverted image;
                    # on normal light-background drawings, OCR works best on the sharp rendered image.
                    is_inverted = bool((page.preprocessing_metrics or {}).get("inverted_dark_background"))
                    target_img = (
                        (page.cleaned_image_path or page.rendered_image_path)
                        if is_inverted
                        else (page.rendered_image_path or page.cleaned_image_path)
                    )
                    if target_img and target_img.exists():
                        detections = ocr_engine.extract_text(target_img, page_number=page.page_number)
                        page_texts: List[Dict[str, Any]] = []
                        for det in detections:
                            item = {
                                "page_number": det.page_number,
                                "raw_text": det.raw_text,
                                "bbox": det.bbox,
                                "position": det.position,
                                "layer": det.layer,
                                "confidence": det.confidence,
                                "extraction_method": det.extraction_method,
                            }
                            all_texts.append(item)
                            page_texts.append(item)
                        # Remove unnecessary background text from the cleaned working image while preserving walls
                        if page.cleaned_image_path and page.cleaned_image_path.exists() and page_texts:
                            remove_text_from_cleaned_image(
                                page.cleaned_image_path,
                                page_texts,
                                page.cleaned_image_path,
                            )

        if parsed.vector_entities:
            vec_res = extract_structural_and_rooms_from_vectors(
                blueprint_id=blueprint.id,
                floor_id=blueprint.floor_id,
                file_format=parsed.file_format,
                vector_entities=parsed.vector_entities,
            )
            structural_items.extend(vec_res["structural_elements"])
            room_items.extend(vec_res["rooms"])
            stage3_warnings.extend(vec_res["warnings"])
        elif parsed.pages:
            # Raster PNG/JPG/JPEG or scanned PDF fallback via OpenCV on text-cleaned image
            for page in parsed.pages:
                if page.cleaned_image_path and page.cleaned_image_path.exists():
                    cv_res = detect_structure_and_rooms_cv(
                        cleaned_image_path=page.cleaned_image_path,
                        blueprint_id=blueprint.id,
                        floor_id=blueprint.floor_id,
                        page_number=page.page_number,
                        rendered_image_path=page.rendered_image_path,
                    )
                    structural_items.extend(cv_res["structural_elements"])
                    room_items.extend(cv_res["rooms"])
                    stage3_warnings.extend(cv_res["warnings"])

        # Classify & translate every extracted text to English while preserving original raw_text
        untranslated_count = 0
        for txt in all_texts:
            conf = float(txt.get("confidence") if txt.get("confidence") is not None else 1.0)
            english_text, translated_ok = translate_to_english(txt.get("raw_text", ""), confidence=conf)
            txt["normalized_text"] = english_text
            txt["translation_complete"] = translated_ok
            if not translated_ok:
                untranslated_count += 1
            txt["text_class"] = (
                txt.get("text_class")
                if txt.get("text_class") not in (None, "unknown")
                else classify_text(txt.get("raw_text", ""), layer=txt.get("layer"))
            )

        assoc_max_dist = 12.0 if parsed.coordinate_system == "cad_world" else 75.0
        associate_texts_to_rooms(all_texts, room_items, max_nearest_distance=assoc_max_dist)

        # --- STAGE 5: Room Reconstruction & Spatial Connectivity Engine ---
        stage5_res = reconstruct_rooms_and_connectivity(
            blueprint_id=blueprint.id,
            floor_id=blueprint.floor_id,
            file_format=parsed.file_format,
            coordinate_system=parsed.coordinate_system,
            structural_elements=structural_items,
            existing_rooms=room_items,
        )
        room_items = stage5_res["rooms"]
        connection_items = stage5_res["connections"]
        graph_summary = stage5_res["graph_summary"]
        dangling_endpoints = stage5_res["dangling_endpoints"]
        stage5_warnings = stage5_res["warnings"]

        # Re-align text room associations with validated/reconstructed Stage 5 rooms
        associate_texts_to_rooms(all_texts, room_items, max_nearest_distance=assoc_max_dist)
        for rm in room_items:
            if rm.get("name") and rm.get("room_type", "unknown") == "unknown":
                rm["room_type"] = infer_room_type(rm.get("name"))

        if untranslated_count > 0:
            stage3_warnings.append(
                f"{untranslated_count} non-English OCR label(s) could not be translated cleanly and were marked for review."
            )

        # Suggest unit hint from dimension strings without overriding unconfirmed scale
        if blueprint.units == "unknown" and all_texts:
            dim_texts = [t["raw_text"] for t in all_texts if t.get("text_class") == "dimension"]
            unit_hint = extract_unit_hint_from_texts(dim_texts)
            if unit_hint:
                stage3_warnings.append(
                    f"Dimension annotations suggest units may be '{unit_hint}'. Please verify and confirm units."
                )

        # Skip AI re-detections that duplicate already human-verified rooms
        existing_verified_rooms = (
            db.query(Room)
            .filter(Room.blueprint_id == blueprint.id, Room.verification_status == "verified")
            .all()
        )
        verified_room_polys = []
        if existing_verified_rooms:
            from shapely.geometry import Polygon as _Poly

            for vr in existing_verified_rooms:
                coords = (vr.geometry_geojson or {}).get("coordinates") or []
                if coords and len(coords[0]) >= 3:
                    try:
                        verified_room_polys.append(_Poly(coords[0]).buffer(0))
                    except Exception:
                        pass

        # Persist validated rooms, structural elements (with connected_room_ids), and texts
        for r in room_items:
            if verified_room_polys:
                coords = (r.get("geometry_geojson") or {}).get("coordinates") or []
                if coords and len(coords[0]) >= 3:
                    try:
                        cand_p = _Poly(coords[0]).buffer(0)
                        if any(
                            cand_p.union(vp).area > 0 and (cand_p.intersection(vp).area / cand_p.union(vp).area) >= 0.55
                            for vp in verified_room_polys
                        ):
                            continue
                    except Exception:
                        pass
            db.add(
                Room(
                    id=r["id"],
                    blueprint_id=blueprint.id,
                    floor_id=r["floor_id"],
                    name=r.get("name"),
                    room_type=r.get("room_type", "unknown"),
                    stored_material="unknown",
                    geometry_geojson=r.get("geometry_geojson"),
                    position_json=r.get("position_json"),
                    area=r.get("area"),
                    dimensions_json=r.get("dimensions_json"),
                    confidence=r.get("confidence"),
                    extraction_method=r.get("extraction_method", "geometry_reconstruction"),
                    verification_status=r.get("verification_status", "pending"),
                    source_reference=r.get("source_reference", {"blueprint_id": blueprint.id, "page": 1}),
                )
            )

        for el in structural_items:
            db.add(
                StructuralElement(
                    id=el["id"],
                    blueprint_id=blueprint.id,
                    floor_id=el["floor_id"],
                    element_type=el["element_type"],
                    name=el.get("name"),
                    is_emergency_exit=bool(el.get("is_emergency_exit", False)),
                    connected_room_ids=el.get("connected_room_ids", []),
                    geometry_geojson=el.get("geometry_geojson"),
                    position_json=el.get("position_json"),
                    confidence=el.get("confidence"),
                    extraction_method=el.get("extraction_method", "cad_vector"),
                    verification_status="pending",
                    source_reference=el.get("source_reference", {"blueprint_id": blueprint.id, "page": 1}),
                )
            )

        for conn in connection_items:
            db.add(
                RoomConnection(
                    id=conn["id"],
                    blueprint_id=blueprint.id,
                    from_room_id=conn["from_room_id"],
                    to_room_id=conn["to_room_id"],
                    via_door_id=conn.get("via_door_id"),
                    connection_type=conn.get("connection_type", "door"),
                    is_emergency_route=bool(conn.get("is_emergency_route", False)),
                )
            )

        low_conf_ocr_count = 0
        for txt in all_texts:
            conf = float(txt.get("confidence") if txt.get("confidence") is not None else 1.0)
            if conf < 0.70:
                low_conf_ocr_count += 1
            db.add(
                ExtractedText(
                    blueprint_id=blueprint.id,
                    page_number=int(txt.get("page_number", 1)),
                    raw_text=str(txt["raw_text"]),
                    normalized_text=str(txt.get("normalized_text") or txt["raw_text"]).strip(),
                    text_class=str(txt.get("text_class", "unknown")),
                    bbox_json=txt.get("bbox"),
                    associated_object_id=txt.get("associated_object_id"),
                    confidence=conf,
                    extraction_method=str(txt.get("extraction_method", "ocr")),
                    verification_status="pending",
                    source_reference={
                        "blueprint_id": blueprint.id,
                        "page": int(txt.get("page_number", 1)),
                        "layer": txt.get("layer"),
                        "entity_handle": txt.get("handle"),
                        "bbox": txt.get("bbox"),
                        "position": txt.get("position"),
                    },
                )
            )

        if low_conf_ocr_count > 0:
            stage3_warnings.append(
                f"{low_conf_ocr_count} OCR text detections have confidence < 0.70 and require human review."
            )

        unnamed_rooms = sum(1 for r in room_items if not r.get("name"))
        if unnamed_rooms > 0:
            stage3_warnings.append(
                f"{unnamed_rooms} detected room polygon(s) could not be matched to a room label; review room names."
            )

        # Save Stage 3 text & room outputs
        text_dir = self.settings.LOCAL_PROCESSED_DIR / "extracted_text"
        text_dir.mkdir(parents=True, exist_ok=True)
        (text_dir / f"{blueprint.id}_texts.json").write_text(
            json.dumps({"blueprint_id": blueprint.id, "texts": all_texts}, indent=2),
            encoding="utf-8",
        )

        rooms_dir = self.settings.LOCAL_PROCESSED_DIR / "segmented_rooms"
        rooms_dir.mkdir(parents=True, exist_ok=True)
        (rooms_dir / f"{blueprint.id}_stage3_rooms.json").write_text(
            json.dumps({"blueprint_id": blueprint.id, "rooms": room_items}, indent=2),
            encoding="utf-8",
        )

        # --- STAGE 4: Equipment & Fire Safety Symbol Recognition ---
        page_dicts = [
            {
                "page_number": p.page_number,
                "rendered_image_path": p.rendered_image_path,
                "cleaned_image_path": p.cleaned_image_path,
            }
            for p in parsed.pages
        ]
        stage4_res = extract_equipment_and_safety_symbols(
            blueprint_id=blueprint.id,
            floor_id=blueprint.floor_id,
            file_format=parsed.file_format,
            vector_entities=parsed.vector_entities,
            text_items=all_texts,
            rooms=room_items,
            pages=page_dicts,
        )
        equip_items = stage4_res["items"]
        stage4_warnings = stage4_res["warnings"]

        for eq in equip_items:
            db.add(
                Equipment(
                    id=eq["id"],
                    blueprint_id=blueprint.id,
                    floor_id=eq["floor_id"],
                    room_id=eq.get("room_id"),
                    category=eq["category"],
                    object_type=eq["object_type"],
                    name=eq.get("name"),
                    label=eq.get("label"),
                    geometry_geojson=eq.get("geometry_geojson"),
                    position_json=eq.get("position_json"),
                    dimensions_json=eq.get("dimensions_json"),
                    confidence=eq.get("confidence"),
                    extraction_method=eq.get("extraction_method", "ocr"),
                    verification_status="pending",
                    source_reference=eq.get("source_reference", {"blueprint_id": blueprint.id, "page": 1}),
                )
            )

        out_dir = self.settings.LOCAL_OUTPUTS_DIR / "extracted_blueprints"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{blueprint.id}_stage4_equipment.json").write_text(
            json.dumps({"blueprint_id": blueprint.id, "items": equip_items}, indent=2),
            encoding="utf-8",
        )

        room_json_dir = self.settings.LOCAL_OUTPUTS_DIR / "room_json"
        room_json_dir.mkdir(parents=True, exist_ok=True)
        (room_json_dir / f"{blueprint.id}_connectivity.json").write_text(
            json.dumps(
                {
                    "blueprint_id": blueprint.id,
                    "rooms": room_items,
                    "connections": connection_items,
                    "graph_summary": graph_summary,
                    "dangling_endpoints": dangling_endpoints,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Clear/refresh stage warnings cleanly
        for unc in blueprint.uncertainties:
            if unc.category == "pipeline_pending":
                unc.resolved = True
        db.query(Uncertainty).filter(
            Uncertainty.blueprint_id == blueprint.id,
            Uncertainty.category.in_(["stage2_warning", "stage3_warning", "stage4_warning", "stage5_warning"]),
        ).delete(synchronize_session=False)

        for warn in parsed.warnings:
            db.add(
                Uncertainty(
                    blueprint_id=blueprint.id,
                    category="stage2_warning",
                    severity="medium",
                    message=warn,
                    requires_human_review=True,
                    resolved=False,
                    source_reference={"blueprint_id": blueprint.id, "page": 1},
                )
            )
        for warn in stage3_warnings:
            db.add(
                Uncertainty(
                    blueprint_id=blueprint.id,
                    category="stage3_warning",
                    severity="medium",
                    message=warn,
                    requires_human_review=True,
                    resolved=False,
                    source_reference={"blueprint_id": blueprint.id, "page": 1},
                )
            )
        for warn in stage4_warnings:
            db.add(
                Uncertainty(
                    blueprint_id=blueprint.id,
                    category="stage4_warning",
                    severity="medium",
                    message=warn,
                    requires_human_review=True,
                    resolved=False,
                    source_reference={"blueprint_id": blueprint.id, "page": 1},
                )
            )
        for warn in stage5_warnings:
            db.add(
                Uncertainty(
                    blueprint_id=blueprint.id,
                    category="stage5_warning",
                    severity="medium",
                    message=warn,
                    requires_human_review=True,
                    resolved=False,
                    source_reference={"blueprint_id": blueprint.id, "page": 1},
                )
            )

        equipment_count = sum(1 for i in equip_items if i["category"] == "EQUIPMENT")
        safety_count = sum(1 for i in equip_items if i["category"] == "FIRE_SAFETY")

        blueprint.status = "stage_5_reconstructed"
        blueprint.processing_stage = "stage_5_rooms_and_connectivity_reconstructed"
        blueprint.progress_percent = 90
        blueprint.error_message = None
        blueprint.metadata_json = {
            **(blueprint.metadata_json or {}),
            "original_preserved": True,
            "layers": parsed.layers,
            "vector_entity_count": len(parsed.vector_entities),
            "native_text_count": len(parsed.text_entities),
            "extracted_text_count": len(all_texts),
            "structural_element_count": len(structural_items),
            "room_count": len(room_items),
            "equipment_count": equipment_count,
            "safety_symbol_count": safety_count,
            "connection_count": len(connection_items),
            "dangling_endpoint_count": len(dangling_endpoints),
            "connectivity_graph": graph_summary,
            "parsed_summary_path": _rel_processed(parsed_json_path),
        }

        db.add(
            AuditLog(
                blueprint_id=blueprint.id,
                actor="pipeline",
                action="stage5_rooms_and_connectivity_reconstructed",
                target_type="blueprint",
                target_id=blueprint.id,
                after_state={
                    "structural_elements": len(structural_items),
                    "rooms": len(room_items),
                    "extracted_texts": len(all_texts),
                    "equipment": equipment_count,
                    "safety_symbols": safety_count,
                    "connections": len(connection_items),
                    "dangling_endpoints": len(dangling_endpoints),
                    "units": blueprint.units,
                },
            )
        )
        db.commit()
        db.refresh(blueprint)

        self.event_bus.publish(
            "blueprint.stage5_completed",
            blueprint_id=blueprint.id,
            payload={
                "status": blueprint.status,
                "structural_elements": len(structural_items),
                "rooms": len(room_items),
                "equipment": equipment_count,
                "safety_symbols": safety_count,
                "connections": len(connection_items),
            },
        )
        return blueprint

    def get_parsed_summary(self, blueprint: Blueprint) -> Dict[str, Any]:
        """Load Stage 2 parsed layers, vector stats, and preprocessing metrics."""
        rel_path = (blueprint.metadata_json or {}).get("parsed_summary_path")
        if not rel_path:
            return {
                "blueprint_id": blueprint.id,
                "parsed": False,
                "layers": [],
                "vector_entities": [],
                "text_entities": [],
                "metadata": {},
            }
        summary_path = self.store.resolve_processed_path(rel_path)
        if not summary_path.exists():
            return {"blueprint_id": blueprint.id, "parsed": False}
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        data["parsed"] = True
        return data

    def build_output_schema(self, blueprint: Blueprint) -> BlueprintOutputV1:
        """Assemble the standardized versioned JSON output from persisted DB rows."""
        rooms = [
            RoomSchema(
                room_id=r.id,
                name=r.name,
                room_type=r.room_type,
                floor_id=r.floor_id,
                geometry=GeoJSONGeometry(**r.geometry_geojson) if r.geometry_geojson else None,
                position=r.position_json,
                area=r.area,
                dimensions=r.dimensions_json,
                equipment_ids=[eq.id for eq in blueprint.equipment if eq.room_id == r.id],
                stored_material=r.stored_material,
                confidence=r.confidence,
                extraction_method=r.extraction_method,
                verification_status=r.verification_status,
                source_reference=SourceReferenceSchema(**(r.source_reference or {"blueprint_id": blueprint.id})),
            )
            for r in blueprint.rooms
        ]

        equipment_items: List[EquipmentSchema] = []
        safety_symbols: List[SafetySymbolSchema] = []
        for eq in blueprint.equipment:
            src_ref = SourceReferenceSchema(**(eq.source_reference or {"blueprint_id": blueprint.id}))
            geom = GeoJSONGeometry(**eq.geometry_geojson) if eq.geometry_geojson else None
            if eq.category == "FIRE_SAFETY":
                safety_symbols.append(
                    SafetySymbolSchema(
                        symbol_id=eq.id,
                        symbol_type=eq.object_type,
                        label=eq.label or eq.name,
                        floor_id=eq.floor_id,
                        room_id=eq.room_id,
                        geometry=geom,
                        position=eq.position_json,
                        confidence=eq.confidence,
                        extraction_method=eq.extraction_method,
                        verification_status=eq.verification_status,
                        source_reference=src_ref,
                    )
                )
            else:
                equipment_items.append(
                    EquipmentSchema(
                        equipment_id=eq.id,
                        object_type=eq.object_type,
                        name=eq.name,
                        label=eq.label,
                        floor_id=eq.floor_id,
                        room_id=eq.room_id,
                        geometry=geom,
                        position=eq.position_json,
                        dimensions=eq.dimensions_json,
                        confidence=eq.confidence,
                        extraction_method=eq.extraction_method,
                        verification_status=eq.verification_status,
                        source_reference=src_ref,
                    )
                )

        doors: List[DoorSchema] = []
        windows: List[WindowSchema] = []
        structural: List[StructuralElementSchema] = []
        for el in blueprint.structural_elements:
            src_ref = SourceReferenceSchema(**(el.source_reference or {"blueprint_id": blueprint.id}))
            geom = GeoJSONGeometry(**el.geometry_geojson) if el.geometry_geojson else None
            if el.element_type == "door":
                doors.append(
                    DoorSchema(
                        door_id=el.id,
                        name=el.name,
                        is_emergency_exit=el.is_emergency_exit,
                        floor_id=el.floor_id,
                        connected_room_ids=el.connected_room_ids or [],
                        geometry=geom,
                        position=el.position_json,
                        width=el.width,
                        confidence=el.confidence,
                        extraction_method=el.extraction_method,
                        verification_status=el.verification_status,
                        source_reference=src_ref,
                    )
                )
            elif el.element_type == "window":
                windows.append(
                    WindowSchema(
                        window_id=el.id,
                        floor_id=el.floor_id,
                        room_id=el.connected_room_ids[0] if el.connected_room_ids else None,
                        geometry=geom,
                        position=el.position_json,
                        width=el.width,
                        confidence=el.confidence,
                        extraction_method=el.extraction_method,
                        verification_status=el.verification_status,
                        source_reference=src_ref,
                    )
                )
            else:
                structural.append(
                    StructuralElementSchema(
                        element_id=el.id,
                        element_type=el.element_type,
                        floor_id=el.floor_id,
                        geometry=geom,
                        confidence=el.confidence,
                        extraction_method=el.extraction_method,
                        verification_status=el.verification_status,
                        source_reference=src_ref,
                    )
                )

        uncertainties = [
            UncertaintySchema(
                uncertainty_id=u.id,
                category=u.category,
                severity=u.severity,  # type: ignore[arg-type]
                message=u.message,
                object_id=u.object_id,
                requires_human_review=u.requires_human_review,
                resolved=u.resolved,
                source_reference=SourceReferenceSchema(**u.source_reference) if u.source_reference else None,
            )
            for u in blueprint.uncertainties
        ]

        connections = [
            ConnectionSchema(
                connection_id=c.id,
                from_room_id=c.from_room_id,
                to_room_id=c.to_room_id,
                via_door_id=c.via_door_id,
                connection_type=c.connection_type,
                is_emergency_route=c.is_emergency_route,
            )
            for c in blueprint.connections
        ]

        return BlueprintOutputV1(
            factory_id=blueprint.factory_id,
            blueprint_id=blueprint.id,
            floor_id=blueprint.floor_id,
            units=blueprint.units,
            unit_confidence=blueprint.unit_confidence,
            unit_source=blueprint.unit_source,
            coordinate_system=blueprint.coordinate_system,
            rooms=rooms,
            equipment=equipment_items,
            doors=doors,
            windows=windows,
            safety_symbols=safety_symbols,
            structural_elements=structural,
            connections=connections,
            uncertainties=uncertainties,
            generated_at=datetime.now(timezone.utc),
        )

    @staticmethod
    def _room_metrics_from_geojson(geometry: Optional[Dict[str, Any]]) -> tuple[Optional[Dict[str, Any]], Optional[float], Optional[List[float]]]:
        """Validate polygon GeoJSON and return (normalized_geojson, area, centroid_xy)."""
        if not geometry or geometry.get("type") != "Polygon":
            return None, None, None
        coords = geometry.get("coordinates") or []
        if not coords or not isinstance(coords[0], list) or len(coords[0]) < 3:
            return None, None, None
        from shapely.geometry import Polygon

        ring = [[float(pt[0]), float(pt[1])] for pt in coords[0]]
        if ring[0] != ring[-1]:
            ring.append(ring[0])
        poly = Polygon(ring)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or poly.geom_type not in {"Polygon", "MultiPolygon"}:
            return None, None, None
        if poly.geom_type == "MultiPolygon":
            poly = max(poly.geoms, key=lambda g: g.area)
        norm_ring = [[round(float(x), 3), round(float(y), 3)] for x, y in poly.exterior.coords]
        centroid = poly.centroid
        return (
            {"type": "Polygon", "coordinates": [norm_ring]},
            round(float(poly.area), 3),
            [round(float(centroid.x), 3), round(float(centroid.y), 3)],
        )

    @staticmethod
    def _find_room_for_point(db: Session, blueprint_id: str, position: Optional[List[float]]) -> Optional[str]:
        """Find smallest Room polygon containing position [x, y]."""
        if not position or len(position) < 2:
            return None
        from shapely.geometry import Point, Polygon

        pt = Point(float(position[0]), float(position[1]))
        candidates: List[tuple[float, str]] = []
        for rm in db.query(Room).filter(Room.blueprint_id == blueprint_id).all():
            geom = rm.geometry_geojson or {}
            coords = geom.get("coordinates") or []
            if geom.get("type") != "Polygon" or not coords or len(coords[0]) < 3:
                continue
            try:
                poly = Polygon(coords[0])
                if not poly.is_valid:
                    poly = poly.buffer(0)
                if poly.contains(pt) or poly.touches(pt):
                    candidates.append((float(poly.area), rm.id))
            except Exception:
                continue
        if not candidates:
            return None
        candidates.sort(key=lambda pair: pair[0])
        return candidates[0][1]

    @staticmethod
    def _resolve_object_uncertainties(db: Session, blueprint_id: str, object_id: Optional[str]) -> None:
        if not object_id:
            return
        for unc in (
            db.query(Uncertainty)
            .filter(Uncertainty.blueprint_id == blueprint_id, Uncertainty.object_id == object_id, Uncertainty.resolved.is_(False))
            .all()
        ):
            unc.resolved = True

    def apply_corrections(
        self,
        db: Session,
        blueprint: Blueprint,
        request: CorrectionPatchRequest,
    ) -> List[str]:
        """Apply human corrections with full audit logging and event publishing."""
        audit_ids: List[str] = []

        for item in request.corrections:
            before_state: Optional[Dict[str, Any]] = None
            after_state: Dict[str, Any] = dict(item.payload)

            if item.target_type == "blueprint":
                before_state = {
                    "units": blueprint.units,
                    "unit_source": blueprint.unit_source,
                    "verification_status": blueprint.verification_status,
                    "floor_id": blueprint.floor_id,
                }
                if "units" in item.payload and item.payload["units"]:
                    blueprint.units = str(item.payload["units"])
                    blueprint.unit_source = "user_confirmed"
                    blueprint.unit_confidence = 1.0
                    for unc in blueprint.uncertainties:
                        if unc.category == "units_unconfirmed" or (
                            unc.category in {"stage2_warning", "stage3_warning"}
                            and any(k in (unc.message or "").lower() for k in ("units", "scale"))
                        ):
                            unc.resolved = True
                if "floor_id" in item.payload and item.payload["floor_id"]:
                    blueprint.floor_id = str(item.payload["floor_id"])
                if item.action == "verify":
                    blueprint.verification_status = "verified"

                after_state = {
                    "units": blueprint.units,
                    "unit_source": blueprint.unit_source,
                    "verification_status": blueprint.verification_status,
                    "floor_id": blueprint.floor_id,
                }

            elif item.target_type == "room":
                if item.action == "create":
                    new_id = item.target_id or f"room_{uuid.uuid4().hex[:10]}"
                    norm_geom, poly_area, centroid = self._room_metrics_from_geojson(item.payload.get("geometry"))
                    room_name = item.payload.get("name")
                    room_type = item.payload.get("room_type") or (infer_room_type(room_name) if room_name else "unknown")
                    new_room = Room(
                        id=new_id,
                        blueprint_id=blueprint.id,
                        floor_id=item.payload.get("floor_id") or blueprint.floor_id,
                        name=room_name,
                        room_type=room_type,
                        stored_material=item.payload.get("stored_material") or "unknown",
                        geometry_geojson=norm_geom or item.payload.get("geometry"),
                        position_json=item.payload.get("position") or centroid,
                        area=item.payload.get("area") if item.payload.get("area") is not None else poly_area,
                        confidence=1.0,
                        extraction_method="human_correction",
                        verification_status="verified",
                        source_reference={"blueprint_id": blueprint.id, "page": int(item.payload.get("page", 1)), "layer": "human_editor"},
                    )
                    db.add(new_room)
                    db.flush()
                    after_state = {
                        "id": new_id,
                        "name": new_room.name,
                        "room_type": new_room.room_type,
                        "area": new_room.area,
                        "geometry": new_room.geometry_geojson,
                    }
                else:
                    room = db.query(Room).filter(Room.id == item.target_id, Room.blueprint_id == blueprint.id).first()
                    if room:
                        before_state = {
                            "name": room.name,
                            "room_type": room.room_type,
                            "stored_material": room.stored_material,
                            "area": room.area,
                            "geometry": room.geometry_geojson,
                            "verification_status": room.verification_status,
                        }
                        if item.action == "delete":
                            db.query(RoomConnection).filter(
                                RoomConnection.blueprint_id == blueprint.id,
                                (RoomConnection.from_room_id == room.id) | (RoomConnection.to_room_id == room.id),
                            ).delete(synchronize_session=False)
                            db.query(Equipment).filter(
                                Equipment.blueprint_id == blueprint.id,
                                Equipment.room_id == room.id,
                            ).update({"room_id": None}, synchronize_session=False)
                            db.query(ExtractedText).filter(
                                ExtractedText.blueprint_id == blueprint.id,
                                ExtractedText.associated_object_id == room.id,
                            ).update({"associated_object_id": None}, synchronize_session=False)
                            self._resolve_object_uncertainties(db, blueprint.id, room.id)
                            db.delete(room)
                            after_state = {"deleted": True}
                        else:
                            if "name" in item.payload:
                                room.name = item.payload["name"]
                            if "room_type" in item.payload and item.payload["room_type"]:
                                room.room_type = item.payload["room_type"]
                            elif "name" in item.payload and item.payload["name"] and room.room_type == "unknown":
                                room.room_type = infer_room_type(item.payload["name"])
                            if "stored_material" in item.payload and item.payload["stored_material"] is not None:
                                room.stored_material = item.payload["stored_material"]
                            if "geometry" in item.payload and item.payload["geometry"]:
                                norm_geom, poly_area, centroid = self._room_metrics_from_geojson(item.payload["geometry"])
                                if norm_geom is not None:
                                    room.geometry_geojson = norm_geom
                                    room.area = poly_area
                                    room.position_json = centroid
                                    room.extraction_method = "human_correction"
                                    room.confidence = 1.0
                            if item.action == "verify" or item.payload.get("verification_status") == "verified":
                                room.verification_status = "verified"
                                room.confidence = 1.0
                                self._resolve_object_uncertainties(db, blueprint.id, room.id)
                            after_state = {
                                "name": room.name,
                                "room_type": room.room_type,
                                "stored_material": room.stored_material,
                                "area": room.area,
                                "geometry": room.geometry_geojson,
                                "verification_status": room.verification_status,
                            }

            elif item.target_type in {"equipment", "safety_symbol"}:
                category = "FIRE_SAFETY" if item.target_type == "safety_symbol" else "EQUIPMENT"
                if item.action == "create":
                    new_id = item.target_id or f"{'sym' if category == 'FIRE_SAFETY' else 'eq'}_{uuid.uuid4().hex[:10]}"
                    pos = item.payload.get("position")
                    resolved_room_id = item.payload.get("room_id") or self._find_room_for_point(db, blueprint.id, pos)
                    eq_obj = Equipment(
                        id=new_id,
                        blueprint_id=blueprint.id,
                        floor_id=item.payload.get("floor_id") or blueprint.floor_id,
                        room_id=resolved_room_id,
                        category=category,
                        object_type=str(
                            item.payload.get("object_type")
                            or ("fire_extinguisher" if category == "FIRE_SAFETY" else "industrial_machine")
                        ),
                        name=item.payload.get("name"),
                        label=item.payload.get("label") or item.payload.get("name"),
                        geometry_geojson=item.payload.get("geometry") or ({"type": "Point", "coordinates": pos} if pos else None),
                        position_json=pos,
                        confidence=1.0,
                        extraction_method="human_correction",
                        verification_status="verified",
                        source_reference={"blueprint_id": blueprint.id, "page": int(item.payload.get("page", 1)), "layer": "human_editor"},
                    )
                    db.add(eq_obj)
                    after_state = {
                        "id": new_id,
                        "object_type": eq_obj.object_type,
                        "name": eq_obj.name,
                        "room_id": eq_obj.room_id,
                        "position": eq_obj.position_json,
                    }
                else:
                    eq_obj = db.query(Equipment).filter(Equipment.id == item.target_id, Equipment.blueprint_id == blueprint.id).first()
                    if eq_obj:
                        before_state = {
                            "object_type": eq_obj.object_type,
                            "name": eq_obj.name,
                            "room_id": eq_obj.room_id,
                            "position": eq_obj.position_json,
                            "verification_status": eq_obj.verification_status,
                        }
                        if item.action == "delete":
                            self._resolve_object_uncertainties(db, blueprint.id, eq_obj.id)
                            db.delete(eq_obj)
                            after_state = {"deleted": True}
                        else:
                            for field in ("object_type", "name", "label", "room_id"):
                                if field in item.payload:
                                    setattr(eq_obj, field, item.payload[field])
                            if "position" in item.payload and item.payload["position"]:
                                eq_obj.position_json = [round(float(v), 3) for v in item.payload["position"][:2]]
                                eq_obj.geometry_geojson = {"type": "Point", "coordinates": eq_obj.position_json}
                                if "room_id" not in item.payload:
                                    eq_obj.room_id = self._find_room_for_point(db, blueprint.id, eq_obj.position_json)
                                eq_obj.extraction_method = "human_correction"
                                eq_obj.confidence = 1.0
                            if item.action == "verify" or item.payload.get("verification_status") == "verified":
                                eq_obj.verification_status = "verified"
                                self._resolve_object_uncertainties(db, blueprint.id, eq_obj.id)
                            after_state = {
                                "object_type": eq_obj.object_type,
                                "name": eq_obj.name,
                                "room_id": eq_obj.room_id,
                                "position": eq_obj.position_json,
                                "verification_status": eq_obj.verification_status,
                            }

            elif item.target_type in {"door", "window", "structural_element"}:
                default_el_type = (
                    "door"
                    if item.target_type == "door"
                    else ("window" if item.target_type == "window" else str(item.payload.get("element_type") or "wall"))
                )
                if item.action == "create":
                    new_id = item.target_id or f"str_{uuid.uuid4().hex[:10]}"
                    pos = item.payload.get("position")
                    el_obj = StructuralElement(
                        id=new_id,
                        blueprint_id=blueprint.id,
                        floor_id=item.payload.get("floor_id") or blueprint.floor_id,
                        element_type=default_el_type,
                        name=item.payload.get("name") or ("Emergency Exit" if item.payload.get("is_emergency_exit") else default_el_type.title()),
                        is_emergency_exit=bool(item.payload.get("is_emergency_exit", False)),
                        connected_room_ids=item.payload.get("connected_room_ids") or [],
                        geometry_geojson=item.payload.get("geometry") or ({"type": "Point", "coordinates": pos} if pos else None),
                        position_json=pos,
                        confidence=1.0,
                        extraction_method="human_correction",
                        verification_status="verified",
                        source_reference={"blueprint_id": blueprint.id, "page": int(item.payload.get("page", 1)), "layer": "human_editor"},
                    )
                    db.add(el_obj)
                    after_state = {
                        "id": new_id,
                        "element_type": el_obj.element_type,
                        "name": el_obj.name,
                        "is_emergency_exit": el_obj.is_emergency_exit,
                        "position": el_obj.position_json,
                    }
                else:
                    el_obj = (
                        db.query(StructuralElement)
                        .filter(StructuralElement.id == item.target_id, StructuralElement.blueprint_id == blueprint.id)
                        .first()
                    )
                    if el_obj:
                        before_state = {
                            "element_type": el_obj.element_type,
                            "name": el_obj.name,
                            "is_emergency_exit": el_obj.is_emergency_exit,
                            "position": el_obj.position_json,
                            "verification_status": el_obj.verification_status,
                        }
                        if item.action == "delete":
                            db.query(RoomConnection).filter(
                                RoomConnection.blueprint_id == blueprint.id,
                                RoomConnection.via_door_id == el_obj.id,
                            ).delete(synchronize_session=False)
                            self._resolve_object_uncertainties(db, blueprint.id, el_obj.id)
                            db.delete(el_obj)
                            after_state = {"deleted": True}
                        else:
                            for field in ("name", "element_type", "connected_room_ids"):
                                if field in item.payload:
                                    setattr(el_obj, field, item.payload[field])
                            if "is_emergency_exit" in item.payload:
                                el_obj.is_emergency_exit = bool(item.payload["is_emergency_exit"])
                            if "position" in item.payload and item.payload["position"]:
                                el_obj.position_json = [round(float(v), 3) for v in item.payload["position"][:2]]
                                el_obj.geometry_geojson = item.payload.get("geometry") or {"type": "Point", "coordinates": el_obj.position_json}
                                el_obj.extraction_method = "human_correction"
                                el_obj.confidence = 1.0
                            elif "geometry" in item.payload and item.payload["geometry"]:
                                el_obj.geometry_geojson = item.payload["geometry"]
                            if item.action == "verify" or item.payload.get("verification_status") == "verified":
                                el_obj.verification_status = "verified"
                                self._resolve_object_uncertainties(db, blueprint.id, el_obj.id)
                            after_state = {
                                "element_type": el_obj.element_type,
                                "name": el_obj.name,
                                "is_emergency_exit": el_obj.is_emergency_exit,
                                "position": el_obj.position_json,
                                "verification_status": el_obj.verification_status,
                            }

            elif item.target_type == "uncertainty":
                unc = (
                    db.query(Uncertainty)
                    .filter(Uncertainty.id == item.target_id, Uncertainty.blueprint_id == blueprint.id)
                    .first()
                )
                if unc:
                    before_state = {"resolved": unc.resolved, "category": unc.category}
                    unc.resolved = bool(item.payload.get("resolved", True))
                    after_state = {"resolved": unc.resolved, "category": unc.category}

            elif item.target_type == "text":
                txt_obj = (
                    db.query(ExtractedText)
                    .filter(ExtractedText.id == item.target_id, ExtractedText.blueprint_id == blueprint.id)
                    .first()
                )
                if txt_obj:
                    before_state = {
                        "normalized_text": txt_obj.normalized_text,
                        "text_class": txt_obj.text_class,
                        "verification_status": txt_obj.verification_status,
                    }
                    if "normalized_text" in item.payload:
                        txt_obj.normalized_text = item.payload["normalized_text"]
                    if "text_class" in item.payload:
                        txt_obj.text_class = item.payload["text_class"]
                    if "associated_object_id" in item.payload:
                        txt_obj.associated_object_id = item.payload["associated_object_id"]
                    if item.action == "verify" or item.payload.get("verification_status") == "verified":
                        txt_obj.verification_status = "verified"
                    after_state = {
                        "normalized_text": txt_obj.normalized_text,
                        "text_class": txt_obj.text_class,
                        "verification_status": txt_obj.verification_status,
                    }

            audit = AuditLog(
                blueprint_id=blueprint.id,
                actor=request.editor_id,
                action=f"{item.target_type}_{item.action}",
                target_type=item.target_type,
                target_id=item.target_id,
                before_state=before_state,
                after_state=after_state,
                reason=item.reason,
            )
            db.add(audit)
            db.flush()
            audit_ids.append(audit.id)

        if request.mark_blueprint_verified is True:
            blueprint.verification_status = "verified"
            for unc in blueprint.uncertainties:
                if unc.category in {"stage3_warning", "stage4_warning", "stage5_warning"}:
                    unc.resolved = True
            verify_audit = AuditLog(
                blueprint_id=blueprint.id,
                actor=request.editor_id,
                action="blueprint_verified",
                target_type="blueprint",
                target_id=blueprint.id,
                after_state={"verification_status": "verified"},
            )
            db.add(verify_audit)
            db.flush()
            audit_ids.append(verify_audit.id)

        # Invalidate cached Stage 8/9 reports so UI always reflects latest room/material/unit edits
        meta = dict(blueprint.metadata_json or {})
        meta.pop("latest_hazard_report", None)
        meta.pop("latest_safety_zone_report", None)
        blueprint.metadata_json = meta

        db.commit()
        db.refresh(blueprint)

        self.event_bus.publish(
            "blueprint.corrected",
            blueprint_id=blueprint.id,
            payload={
                "editor_id": request.editor_id,
                "applied_count": len(request.corrections),
                "verification_status": blueprint.verification_status,
            },
        )
        if blueprint.verification_status == "verified":
            self.event_bus.publish(
                "blueprint.verified",
                blueprint_id=blueprint.id,
                payload={"verified_by": request.editor_id},
            )
        return audit_ids
