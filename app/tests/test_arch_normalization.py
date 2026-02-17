"""Unit tests for arch canvas payload normalization."""

from app.services.arch_normalization import normalize_arch_canvas_data


def test_normalize_arch_canvas_data_empty_input():
    normalized = normalize_arch_canvas_data({})

    assert normalized == {
        "nodes": [],
        "connections": {},
        "stickyNotes": [],
        "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
    }


def test_normalize_arch_canvas_data_rejects_non_object():
    normalized = normalize_arch_canvas_data("invalid")

    assert normalized == {
        "nodes": [],
        "connections": {},
        "stickyNotes": [],
        "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
    }


def test_normalize_arch_canvas_data_converts_legacy_edges_to_connections():
    normalized = normalize_arch_canvas_data(
        {
            "nodes": [
                {"id": "n1", "type": "default", "position": {"x": 10, "y": 10}, "data": {"label": "A"}},
                {"id": "n2", "type": "default", "position": {"x": 40, "y": 20}, "data": {"label": "B"}},
            ],
            "edges": [{"id": "e1", "source": "n1", "target": "n2", "sourceHandle": "right", "targetHandle": "left"}],
        }
    )

    assert normalized["connections"] == {
        "n1": {
            "LR": [
                {
                    "dest-node": "n2",
                    "type": "LR",
                    "index": 0,
                    "sourceHandle": "right",
                    "targetHandle": "left",
                }
            ]
        }
    }


def test_normalize_arch_canvas_data_drops_invalid_nodes():
    normalized = normalize_arch_canvas_data(
        {
            "nodes": [
                {"id": "ok", "type": "default", "position": {"x": 1, "y": 2}, "data": {"label": "ok"}},
                {"id": "", "type": "default", "position": {"x": 3, "y": 4}, "data": {"label": "bad"}},
                {"type": "default"},
            ]
        }
    )

    assert len(normalized["nodes"]) == 1
    assert normalized["nodes"][0]["id"] == "ok"


def test_normalize_arch_canvas_data_fixes_meta_canvas_defaults():
    normalized = normalize_arch_canvas_data(
        {
            "meta": {
                "canvas": {
                    "zoom": "bad",
                    "pan": {"x": 5, "y": "bad"},
                }
            }
        }
    )

    assert normalized["meta"]["canvas"] == {"zoom": 1, "pan": {"x": 5, "y": 0}}
