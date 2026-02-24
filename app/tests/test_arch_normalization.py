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


def test_normalize_arch_canvas_data_preserves_connection_label():
    normalized = normalize_arch_canvas_data(
        {
            "connections": {
                "n1": {
                    "LR": [
                        {
                            "dest-node": "n2",
                            "type": "LR",
                            "index": 0,
                            "label": "  Sends data to  ",
                        }
                    ]
                }
            }
        }
    )

    assert normalized["connections"]["n1"]["LR"][0]["label"] == "Sends data to"


def test_normalize_arch_canvas_data_trims_and_caps_connection_label():
    long_label = "x" * 100
    normalized = normalize_arch_canvas_data(
        {
            "connections": {
                "n1": {
                    "LR": [
                        {
                            "dest-node": "n2",
                            "type": "LR",
                            "index": 0,
                            "label": f"  {long_label}  ",
                        }
                    ]
                }
            }
        }
    )

    assert normalized["connections"]["n1"]["LR"][0]["label"] == "x" * 60


def test_normalize_arch_canvas_data_drops_empty_connection_label():
    normalized = normalize_arch_canvas_data(
        {
            "connections": {
                "n1": {
                    "LR": [
                        {
                            "dest-node": "n2",
                            "type": "LR",
                            "index": 0,
                            "label": "   ",
                        }
                    ]
                }
            }
        }
    )

    assert "label" not in normalized["connections"]["n1"]["LR"][0]


def test_normalize_arch_canvas_data_preserves_hidden_edge_label():
    normalized = normalize_arch_canvas_data(
        {
            "hiddenEdges": {
                "group-1": [
                    {"id": "e1", "source": "a", "target": "b", "type": "LR", "label": "  tunnel  "}
                ]
            }
        }
    )

    assert normalized["hiddenEdges"]["group-1"][0]["label"] == "tunnel"


def test_normalize_arch_canvas_data_migrates_legacy_edge_label():
    normalized = normalize_arch_canvas_data(
        {
            "edges": [
                {
                    "id": "e1",
                    "source": "a",
                    "target": "b",
                    "sourceHandle": "right",
                    "targetHandle": "left",
                    "data": {"edgeType": "LR", "label": "  API call  "},
                }
            ]
        }
    )

    assert normalized["connections"]["a"]["LR"][0]["label"] == "API call"
