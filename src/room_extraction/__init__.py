"""Room reconstruction and spatial connectivity engine (Stage 5)."""

from typing import Any, Dict, List

from src.room_extraction.connectivity_engine import associate_doors_and_build_graph
from src.room_extraction.polygon_reconstructor import infer_room_type, reconstruct_validated_rooms


def reconstruct_rooms_and_connectivity(
    blueprint_id: str,
    floor_id: str,
    file_format: str,
    coordinate_system: str,
    structural_elements: List[Dict[str, Any]],
    existing_rooms: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Run full Stage 5 polygon validation, open-boundary checks, door association, and NetworkX graph."""
    poly_res = reconstruct_validated_rooms(
        blueprint_id=blueprint_id,
        floor_id=floor_id,
        file_format=file_format,
        structural_elements=structural_elements,
        existing_rooms=existing_rooms,
        coordinate_system=coordinate_system,
    )
    rooms = poly_res["rooms"]

    conn_res = associate_doors_and_build_graph(
        blueprint_id=blueprint_id,
        rooms=rooms,
        structural_elements=structural_elements,
        coordinate_system=coordinate_system,
    )

    return {
        "rooms": rooms,
        "dangling_endpoints": poly_res["dangling_endpoints"],
        "connections": conn_res["connections"],
        "graph_summary": conn_res["graph_summary"],
        "warnings": [*poly_res["warnings"], *conn_res["warnings"]],
    }


__all__ = [
    "associate_doors_and_build_graph",
    "infer_room_type",
    "reconstruct_rooms_and_connectivity",
    "reconstruct_validated_rooms",
]
