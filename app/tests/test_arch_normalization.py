"""Unit tests for arch canvas payload normalization."""

from app.services.arch_normalization import normalize_arch_canvas_data


def test_normalize_arch_canvas_data_empty_input():
    normalized = normalize_arch_canvas_data({})

    assert normalized == {
        "version": 2,
        "nodes": {},
        "edges": {},
        "stickyNotes": {},
        "views": {
            "view_default": {
                "id": "view_default",
                "name": "Main View",
                "nodeIds": [],
                "edgeIds": [],
                "layout": {},
                "groupState": {},
                "scopeNodeId": None,
                "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
            }
        },
        "activeViewId": "view_default",
    }


def test_normalize_arch_canvas_data_rejects_non_object():
    normalized = normalize_arch_canvas_data("invalid")

    assert normalized == {
        "version": 2,
        "nodes": {},
        "edges": {},
        "stickyNotes": {},
        "views": {
            "view_default": {
                "id": "view_default",
                "name": "Main View",
                "nodeIds": [],
                "edgeIds": [],
                "layout": {},
                "groupState": {},
                "scopeNodeId": None,
                "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
            }
        },
        "activeViewId": "view_default",
    }


def test_normalize_arch_canvas_data_converts_legacy_edges_to_v2_edges():
    normalized = normalize_arch_canvas_data(
        {
            "nodes": [
                {"id": "n1", "type": "default", "position": {"x": 10, "y": 10}, "data": {"label": "A"}},
                {"id": "n2", "type": "default", "position": {"x": 40, "y": 20}, "data": {"label": "B"}},
            ],
            "edges": [{"id": "e1", "source": "n1", "target": "n2", "sourceHandle": "right", "targetHandle": "left"}],
        }
    )

    assert len(normalized["edges"]) == 1
    edge = next(iter(normalized["edges"].values()))
    assert edge["source"]["nodeId"] == "n1"
    assert edge["dest"]["nodeId"] == "n2"
    assert edge["source"]["handle"] == "right"
    assert edge["dest"]["handle"] == "left"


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
    assert "ok" in normalized["nodes"]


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

    view = normalized["views"][normalized["activeViewId"]]
    assert view["meta"]["canvas"] == {"zoom": 1, "pan": {"x": 5, "y": 0}}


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

    edge = next(iter(normalized["edges"].values()))
    assert edge["name"] == "Sends data to"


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

    edge = next(iter(normalized["edges"].values()))
    assert edge["name"] == "x" * 60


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

    edge = next(iter(normalized["edges"].values()))
    assert "name" not in edge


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

    edge = next(iter(normalized["edges"].values()))
    assert edge["name"] == "tunnel"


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

    edge = next(iter(normalized["edges"].values()))
    assert edge["name"] == "API call"


def test_normalize_arch_canvas_data_v2_preserves_valid_shape():
    normalized = normalize_arch_canvas_data(
        {
            "version": 2,
            "nodes": {
                "group1": {
                    "id": "group1",
                    "type": "group",
                    "data": {"label": "Group 1"},
                    "style": {"width": 300, "height": 200},
                },
                "node1": {
                    "id": "node1",
                    "type": "default",
                    "parentId": "group1",
                    "data": {"label": "Node 1"},
                },
            },
            "edges": {
                "edge1": {
                    "id": "edge1",
                    "source": {"nodeId": "node1", "handle": "right"},
                    "dest": {"nodeId": "group1", "handle": "left"},
                    "name": "depends on",
                }
            },
            "stickyNotes": {
                "note1": {"id": "note1", "text": "Remember this", "width": 200, "height": 120}
            },
            "views": {
                "view_default": {
                    "id": "view_default",
                    "name": "Main",
                    "nodeIds": ["group1", "node1", "note1"],
                    "edgeIds": ["edge1"],
                    "layout": {
                        "group1": {"x": 100, "y": 100, "width": 460, "height": 320},
                        "node1": {"x": 40, "y": 30, "width": 280, "height": 160},
                        "note1": {"x": 20, "y": 20, "width": 200, "height": 120},
                    },
                    "groupState": {"group1": {"collapsed": True}},
                    "meta": {"canvas": {"zoom": 0.8, "pan": {"x": 12, "y": 18}}},
                }
            },
            "activeViewId": "view_default",
        }
    )

    assert normalized["version"] == 2
    assert normalized["nodes"]["group1"]["type"] == "group"
    assert normalized["nodes"]["node1"]["parentId"] == "group1"
    assert normalized["edges"]["edge1"]["source"]["nodeId"] == "node1"
    assert normalized["edges"]["edge1"]["dest"]["nodeId"] == "group1"
    assert normalized["edges"]["edge1"]["name"] == "depends on"
    assert normalized["stickyNotes"]["note1"]["text"] == "Remember this"
    assert normalized["views"]["view_default"]["nodeIds"] == ["group1", "node1", "note1"]
    assert normalized["views"]["view_default"]["edgeIds"] == ["edge1"]
    assert normalized["views"]["view_default"]["groupState"]["group1"]["collapsed"] is True
    assert normalized["views"]["view_default"]["layout"]["group1"]["width"] == 460
    assert normalized["views"]["view_default"]["layout"]["group1"]["height"] == 320
    assert normalized["views"]["view_default"]["layout"]["note1"]["width"] == 200
    assert normalized["views"]["view_default"]["layout"]["note1"]["height"] == 120
    assert normalized["activeViewId"] == "view_default"


def test_normalize_arch_canvas_data_v2_drops_invalid_entries_and_defaults_view():
    normalized = normalize_arch_canvas_data(
        {
            "version": 2,
            "nodes": {
                "ok": {"id": "ok", "type": "default", "data": {"label": "OK"}},
                "bad_mismatch": {"id": "wrong", "type": "default", "data": {"label": "Bad"}},
            },
            "edges": {
                "ok_edge": {
                    "id": "ok_edge",
                    "source": {"nodeId": "ok"},
                    "dest": {"nodeId": "ok"},
                },
                "bad_edge": {"id": "bad_edge", "source": {"nodeId": "ok"}, "dest": "invalid"},
            },
            "stickyNotes": {
                "note_ok": {"id": "note_ok", "text": "n"},
                "note_bad": {"id": "wrong", "text": "x"},
            },
            "views": {},
            "activeViewId": "missing",
        }
    )

    assert normalized["version"] == 2
    assert set(normalized["nodes"].keys()) == {"ok"}
    assert set(normalized["edges"].keys()) == {"ok_edge"}
    assert set(normalized["stickyNotes"].keys()) == {"note_ok"}
    assert "view_default" in normalized["views"]
    assert normalized["views"]["view_default"]["nodeIds"] == []
    assert normalized["views"]["view_default"]["edgeIds"] == []
    assert normalized["activeViewId"] == "view_default"


def test_normalize_arch_canvas_data_routes_to_v2_when_nodes_is_record_without_version():
    normalized = normalize_arch_canvas_data(
        {
            "nodes": {
                "n1": {"id": "n1", "type": "default", "data": {"label": "N1"}},
            },
            "edges": {},
            "stickyNotes": {},
            "views": {
                "view_default": {
                    "id": "view_default",
                    "name": "Main",
                    "layout": {},
                    "groupState": {},
                    "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
                }
            },
            "activeViewId": "view_default",
        }
    )

    assert normalized["version"] == 2
    assert "n1" in normalized["nodes"]
