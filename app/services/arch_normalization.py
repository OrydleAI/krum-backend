"""
Arch canvas payload normalization utilities.

Supports both v1 (legacy) and v2 (model-view) formats:
- v1: { nodes: [], connections: {}, stickyNotes: [], meta: {} }
- v2: { version: 2, nodes: {}, edges: {}, views: {<id>: { stickyNotes: {} }}, activeViewId: string }
"""

from __future__ import annotations

from typing import Any

DEFAULT_ZOOM = 1
DEFAULT_PAN_X = 0
DEFAULT_PAN_Y = 0
EDGE_LABEL_MAX_LENGTH = 60
DEFAULT_VIEW_ID = "view_default"


def _detect_version(payload: dict[str, Any]) -> int:
    """Detect workflow format version from payload."""
    version = payload.get("version")
    if version == 2:
        return 2
    # Heuristic: v2 has nodes as dict, v1 has nodes as list
    if isinstance(payload.get("nodes"), dict):
        return 2
    return 1


def default_arch_canvas_data() -> dict[str, Any]:
    """Return canonical default arch canvas payload (v1 format for backward compat)."""
    return {
        "nodes": [],
        "connections": {},
        "stickyNotes": [],
        "meta": {
            "canvas": {
                "zoom": DEFAULT_ZOOM,
                "pan": {"x": DEFAULT_PAN_X, "y": DEFAULT_PAN_Y},
            }
        },
    }


def default_arch_canvas_data_v2() -> dict[str, Any]:
    """Return canonical default arch canvas payload in v2 format."""
    return {
        "version": 2,
        "config": {
            "defaultMode": "derived",
            "includeContextNeighbors": False,
        },
        "nodeToChildView": {},
        "nodes": {},
        "edges": {},
        # Legacy compatibility only; canonical sticky notes live under views[*].stickyNotes.
        "stickyNotes": {},
        "views": {
            DEFAULT_VIEW_ID: {
                "id": DEFAULT_VIEW_ID,
                "name": "Context View",
                "kind": "context",
                "parentViewId": None,
                "scopeNodeId": None,
                "membership": {"mode": "derived"},
                "stickyNotes": {},
                "layout": {},
                "groupState": {},
                "meta": {
                    "canvas": {
                        "zoom": DEFAULT_ZOOM,
                        "pan": {"x": DEFAULT_PAN_X, "y": DEFAULT_PAN_Y},
                    }
                },
            }
        },
        "activeViewId": DEFAULT_VIEW_ID,
    }


def _is_dict(value: Any) -> bool:
    return isinstance(value, dict)


def _to_number(value: Any, fallback: float | int) -> float | int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return fallback


def _normalize_edge_label(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    return trimmed[:EDGE_LABEL_MAX_LENGTH]


def _normalize_position(value: Any) -> dict[str, float | int]:
    if not _is_dict(value):
        return {"x": DEFAULT_PAN_X, "y": DEFAULT_PAN_Y}
    return {
        "x": _to_number(value.get("x"), DEFAULT_PAN_X),
        "y": _to_number(value.get("y"), DEFAULT_PAN_Y),
    }


def _normalize_layout_entry(value: Any) -> dict[str, float | int]:
    entry = _normalize_position(value)
    if _is_dict(value):
        width = value.get("width")
        height = value.get("height")
        if isinstance(width, (int, float)) and not isinstance(width, bool):
            entry["width"] = width
        if isinstance(height, (int, float)) and not isinstance(height, bool):
            entry["height"] = height
    return entry


def _normalize_node(raw: Any) -> dict[str, Any] | None:
    if not _is_dict(raw):
        return None

    node_id = raw.get("id")
    if not isinstance(node_id, str) or not node_id:
        return None

    raw_data = raw.get("data")
    data: dict[str, Any] = dict(raw_data) if _is_dict(raw_data) else {}
    if not isinstance(data.get("label"), str):
        data["label"] = node_id

    node: dict[str, Any] = {
        "id": node_id,
        "type": raw.get("type") if isinstance(raw.get("type"), str) else "default",
        "position": _normalize_position(raw.get("position")),
        "data": data,
    }

    if raw.get("parentId") is None or isinstance(raw.get("parentId"), str):
        if "parentId" in raw:
            node["parentId"] = raw.get("parentId")
    if isinstance(raw.get("collapsed"), bool):
        node["collapsed"] = raw["collapsed"]
    if isinstance(raw.get("visible"), bool):
        node["visible"] = raw["visible"]
    if "style" in raw:
        node["style"] = raw["style"]

    return node


def _normalize_sticky_note(raw: Any) -> dict[str, Any] | None:
    if not _is_dict(raw):
        return None

    note_id = raw.get("id")
    if not isinstance(note_id, str) or not note_id:
        return None

    note: dict[str, Any] = {
        "id": note_id,
        "position": _normalize_position(raw.get("position")),
        "text": raw.get("text") if isinstance(raw.get("text"), str) else "",
    }

    if isinstance(raw.get("color"), str):
        note["color"] = raw["color"]
    if isinstance(raw.get("width"), (int, float)) and not isinstance(raw.get("width"), bool):
        note["width"] = raw["width"]
    if isinstance(raw.get("height"), (int, float)) and not isinstance(raw.get("height"), bool):
        note["height"] = raw["height"]

    return note


def _normalize_connection_entry(raw: Any, default_type: str, index: int) -> dict[str, Any] | None:
    if not _is_dict(raw):
        return None

    dest = raw.get("dest-node")
    if not isinstance(dest, str) or not dest:
        return None

    edge_type = raw.get("type") if raw.get("type") in {"LR", "TB"} else default_type
    entry: dict[str, Any] = {
        "dest-node": dest,
        "type": edge_type,
        "index": raw.get("index")
        if isinstance(raw.get("index"), (int, float)) and raw.get("index") >= 0
        else index,
    }

    if isinstance(raw.get("sourceHandle"), str) and raw.get("sourceHandle"):
        entry["sourceHandle"] = raw["sourceHandle"]
    if isinstance(raw.get("targetHandle"), str) and raw.get("targetHandle"):
        entry["targetHandle"] = raw["targetHandle"]
    label = _normalize_edge_label(raw.get("label"))
    if label:
        entry["label"] = label

    return entry


def _normalize_connections(raw: Any) -> dict[str, dict[str, list[dict[str, Any]]]]:
    if not _is_dict(raw):
        return {}

    normalized: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for source_id, bucket in raw.items():
        if not isinstance(source_id, str) or not _is_dict(bucket):
            continue

        normalized_bucket: dict[str, list[dict[str, Any]]] = {}
        for edge_type in ("LR", "TB"):
            edges = bucket.get(edge_type)
            if not isinstance(edges, list):
                continue
            normalized_edges: list[dict[str, Any]] = []
            for idx, item in enumerate(edges):
                entry = _normalize_connection_entry(item, edge_type, idx)
                if entry is not None:
                    normalized_edges.append(entry)
            if normalized_edges:
                normalized_bucket[edge_type] = normalized_edges

        if normalized_bucket:
            normalized[source_id] = normalized_bucket

    return normalized


def _normalize_legacy_edges(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []

    normalized: list[dict[str, Any]] = []
    for index, edge in enumerate(raw):
        if not _is_dict(edge):
            continue
        source = edge.get("source")
        target = edge.get("target")
        if not isinstance(source, str) or not isinstance(target, str):
            continue

        edge_type = edge.get("type") if edge.get("type") in {"LR", "TB"} else None
        if edge_type is None and _is_dict(edge.get("data")):
            data_edge_type = edge["data"].get("edgeType")
            if data_edge_type in {"LR", "TB"}:
                edge_type = data_edge_type
        if edge_type is None:
            source_handle = edge.get("sourceHandle")
            target_handle = edge.get("targetHandle")
            is_vertical = source_handle in {"top", "bottom"} or target_handle in {
                "top",
                "bottom",
            }
            edge_type = "TB" if is_vertical else "LR"

        normalized_edge: dict[str, Any] = {
            "id": edge.get("id") if isinstance(edge.get("id"), str) else f"legacy-edge-{index}",
            "source": source,
            "target": target,
            "type": edge_type,
        }
        if isinstance(edge.get("sourceHandle"), str):
            normalized_edge["sourceHandle"] = edge["sourceHandle"]
        if isinstance(edge.get("targetHandle"), str):
            normalized_edge["targetHandle"] = edge["targetHandle"]
        label = _normalize_edge_label(edge.get("label"))
        if label is None and _is_dict(edge.get("data")):
            label = _normalize_edge_label(edge["data"].get("label"))
        if label:
            normalized_edge["label"] = label

        normalized.append(normalized_edge)

    return normalized


def _legacy_edges_to_connections(
    edges: list[dict[str, Any]],
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    normalized: dict[str, dict[str, list[dict[str, Any]]]] = {}
    seen: set[str] = set()

    for edge in edges:
        source = edge["source"]
        target = edge["target"]
        edge_type = edge["type"]
        edge_key = f"{source}|{target}|{edge_type}|{edge.get('sourceHandle', '')}|{edge.get('targetHandle', '')}"
        if edge_key in seen:
            continue
        seen.add(edge_key)

        source_bucket = normalized.setdefault(source, {})
        edge_list = source_bucket.setdefault(edge_type, [])
        entry: dict[str, Any] = {
            "dest-node": target,
            "type": edge_type,
            "index": len(edge_list),
        }
        if isinstance(edge.get("sourceHandle"), str):
            entry["sourceHandle"] = edge["sourceHandle"]
        if isinstance(edge.get("targetHandle"), str):
            entry["targetHandle"] = edge["targetHandle"]
        label = _normalize_edge_label(edge.get("label"))
        if label:
            entry["label"] = label

        edge_list.append(entry)

    return normalized


def _normalize_hidden_nodes(raw: Any) -> dict[str, list[dict[str, Any]]] | None:
    if not _is_dict(raw):
        return None

    normalized: dict[str, list[dict[str, Any]]] = {}
    for group_id, group_nodes in raw.items():
        if not isinstance(group_id, str) or not isinstance(group_nodes, list):
            continue
        nodes = [
            node for node in (_normalize_node(item) for item in group_nodes) if node is not None
        ]
        if nodes:
            normalized[group_id] = nodes

    return normalized or None


def _normalize_hidden_edge(raw: Any, index: int) -> dict[str, Any] | None:
    if not _is_dict(raw):
        return None
    source = raw.get("source")
    target = raw.get("target")
    if not isinstance(source, str) or not isinstance(target, str):
        return None

    normalized: dict[str, Any] = {
        "id": raw.get("id") if isinstance(raw.get("id"), str) else f"hidden-edge-{index}",
        "source": source,
        "target": target,
        "type": "TB" if raw.get("type") == "TB" else "LR",
    }
    if isinstance(raw.get("sourceHandle"), str):
        normalized["sourceHandle"] = raw["sourceHandle"]
    if isinstance(raw.get("targetHandle"), str):
        normalized["targetHandle"] = raw["targetHandle"]
    label = _normalize_edge_label(raw.get("label"))
    if label:
        normalized["label"] = label

    return normalized


def _normalize_hidden_edges(raw: Any) -> dict[str, list[dict[str, Any]]] | None:
    if not _is_dict(raw):
        return None

    normalized: dict[str, list[dict[str, Any]]] = {}
    for group_id, group_edges in raw.items():
        if not isinstance(group_id, str) or not isinstance(group_edges, list):
            continue
        edges: list[dict[str, Any]] = []
        for index, item in enumerate(group_edges):
            edge = _normalize_hidden_edge(item, index)
            if edge is not None:
                edges.append(edge)
        if edges:
            normalized[group_id] = edges

    return normalized or None


def _normalize_meta(raw: Any) -> dict[str, Any]:
    meta = raw if _is_dict(raw) else {}
    canvas = meta.get("canvas") if _is_dict(meta.get("canvas")) else {}
    pan = canvas.get("pan") if _is_dict(canvas.get("pan")) else {}

    normalized_meta: dict[str, Any] = {
        "canvas": {
            "zoom": _to_number(canvas.get("zoom"), DEFAULT_ZOOM),
            "pan": {
                "x": _to_number(pan.get("x"), DEFAULT_PAN_X),
                "y": _to_number(pan.get("y"), DEFAULT_PAN_Y),
            },
        }
    }

    if isinstance(meta.get("lastPrompt"), str):
        normalized_meta["lastPrompt"] = meta["lastPrompt"]
    if isinstance(meta.get("lastPromptAt"), str):
        normalized_meta["lastPromptAt"] = meta["lastPromptAt"]

    return normalized_meta


def _normalize_v2_model_node(node_id: str, raw: Any) -> dict[str, Any] | None:
    """Normalize a v2 model node (stored as dict value)."""
    if not _is_dict(raw):
        return None

    # Ensure required fields
    if not isinstance(raw.get("id"), str) or raw["id"] != node_id:
        return None
    if not isinstance(raw.get("type"), str):
        return None

    node: dict[str, Any] = {
        "id": node_id,
        "type": raw["type"],
        "data": dict(raw["data"]) if _is_dict(raw.get("data")) else {"label": node_id},
    }

    if isinstance(raw.get("parentId"), str):
        node["parentId"] = raw["parentId"]
    # Preserve c4ParentId so the ancestry resolver (hasAncestor) can walk the C4 parent chain.
    if isinstance(raw.get("c4ParentId"), str):
        node["c4ParentId"] = raw["c4ParentId"]
    if _is_dict(raw.get("style")):
        node["style"] = raw["style"]

    return node


def _normalize_v2_edge(edge_id: str, raw: Any) -> dict[str, Any] | None:
    """Normalize a v2 model edge (stored as dict value)."""
    if not _is_dict(raw):
        return None

    if not isinstance(raw.get("id"), str) or raw["id"] != edge_id:
        return None

    source = raw.get("source")
    dest = raw.get("dest")
    if not _is_dict(source) or not _is_dict(dest):
        return None
    if not isinstance(source.get("nodeId"), str) or not isinstance(dest.get("nodeId"), str):
        return None

    edge: dict[str, Any] = {
        "id": edge_id,
        "source": {
            "nodeId": source["nodeId"],
        },
        "dest": {
            "nodeId": dest["nodeId"],
        },
    }

    # Handle is optional
    if isinstance(source.get("handle"), str):
        edge["source"]["handle"] = source["handle"]
    if isinstance(dest.get("handle"), str):
        edge["dest"]["handle"] = dest["handle"]

    name = _normalize_edge_label(raw.get("name"))
    if name:
        edge["name"] = name

    direction = raw.get("direction")
    if direction in {"outgoing", "bidirectional", "none"}:
        edge["direction"] = direction

    if isinstance(raw.get("via"), str):
        edge["via"] = raw["via"]

    status = raw.get("status")
    if status in {"live", "future", "deprecated", "removed"}:
        edge["status"] = status

    tags = raw.get("tags")
    if isinstance(tags, list):
        edge["tags"] = [t for t in tags if isinstance(t, str)]

    techs = raw.get("technologies")
    if isinstance(techs, list):
        edge["technologies"] = [t for t in techs if isinstance(t, str)]

    links = raw.get("links")
    if isinstance(links, list):
        valid_links = []
        for link in links:
            if _is_dict(link) and isinstance(link.get("url"), str):
                valid_link: dict[str, str] = {"url": link["url"]}
                if isinstance(link.get("label"), str):
                    valid_link["label"] = link["label"]
                valid_links.append(valid_link)
        if valid_links:
            edge["links"] = valid_links

    return edge


def _normalize_v2_sticky_note(note_id: str, raw: Any) -> dict[str, Any] | None:
    """Normalize a v2 sticky note (stored as dict value)."""
    if not _is_dict(raw):
        return None

    if not isinstance(raw.get("id"), str) or raw["id"] != note_id:
        return None

    note: dict[str, Any] = {
        "id": note_id,
        "text": raw.get("text") if isinstance(raw.get("text"), str) else "",
    }

    if isinstance(raw.get("color"), str):
        note["color"] = raw["color"]
    if isinstance(raw.get("width"), (int, float)) and not isinstance(raw.get("width"), bool):
        note["width"] = raw["width"]
    if isinstance(raw.get("height"), (int, float)) and not isinstance(raw.get("height"), bool):
        note["height"] = raw["height"]

    return note


_VALID_VIEW_KINDS = {"context", "app", "component"}
_VALID_VIEW_MODES = {"manual", "derived", "mixed"}


def _normalize_membership(
    raw: Any, legacy_node_ids: list[str], legacy_edge_ids: list[str]
) -> dict[str, Any]:
    """Normalize view membership. Falls back to legacy nodeIds/edgeIds as manual membership."""
    if _is_dict(raw):
        mode = raw.get("mode")
        if mode in _VALID_VIEW_MODES:
            # Already new shape — pass through with light normalization
            normalized: dict[str, Any] = {"mode": mode}
            if mode == "manual":
                node_ids = raw.get("nodeIds")
                edge_ids = raw.get("edgeIds")
                normalized["nodeIds"] = (
                    [n for n in node_ids if isinstance(n, str)]
                    if isinstance(node_ids, list)
                    else []
                )
                if isinstance(edge_ids, list):
                    normalized["edgeIds"] = [e for e in edge_ids if isinstance(e, str)]
            elif mode in ("derived", "mixed"):
                # Carry through optional derived sub-fields verbatim
                for key in ("include", "exclude", "overrides", "manual"):
                    if key in raw:
                        normalized[key] = raw[key]
            return normalized

    # Legacy payload: had top-level nodeIds/edgeIds — treat as manual membership
    if legacy_node_ids or legacy_edge_ids:
        membership: dict[str, Any] = {"mode": "manual", "nodeIds": legacy_node_ids}
        if legacy_edge_ids:
            membership["edgeIds"] = legacy_edge_ids
        return membership

    # Default
    return {"mode": "derived"}


def _normalize_v2_view(
    view_id: str,
    raw: Any,
    legacy_sticky_notes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Normalize a v2 view definition."""
    if not _is_dict(raw):
        return {
            "id": view_id,
            "name": "Context View",
            "kind": "context",
            "parentViewId": None,
            "scopeNodeId": None,
            "membership": {"mode": "derived"},
            "stickyNotes": {},
            "layout": {},
            "groupState": {},
            "meta": {
                "canvas": {"zoom": DEFAULT_ZOOM, "pan": {"x": DEFAULT_PAN_X, "y": DEFAULT_PAN_Y}}
            },
        }

    layout: dict[str, dict[str, float | int]] = {}
    if _is_dict(raw.get("layout")):
        for item_id, pos in raw["layout"].items():
            if isinstance(item_id, str) and _is_dict(pos):
                layout[item_id] = _normalize_layout_entry(pos)

    group_state: dict[str, dict[str, bool]] = {}
    if _is_dict(raw.get("groupState")):
        for group_id, state in raw["groupState"].items():
            if isinstance(group_id, str) and _is_dict(state):
                group_state[group_id] = {"collapsed": bool(state.get("collapsed", False))}

    # Backward-compat: extract legacy nodeIds/edgeIds before building membership
    legacy_node_ids = [n for n in (raw.get("nodeIds") or []) if isinstance(n, str)]
    legacy_edge_ids = [e for e in (raw.get("edgeIds") or []) if isinstance(e, str)]

    sticky_notes: dict[str, dict[str, Any]] = {}
    if _is_dict(raw.get("stickyNotes")):
        for note_id, raw_note in raw["stickyNotes"].items():
            if not isinstance(note_id, str):
                continue
            normalized_note = _normalize_v2_sticky_note(note_id, raw_note)
            if normalized_note is not None:
                sticky_notes[note_id] = normalized_note

    # Legacy fallback: lift top-level sticky notes into this view when referenced.
    if not sticky_notes and legacy_sticky_notes:
        for note_id, note in legacy_sticky_notes.items():
            if note_id in layout:
                sticky_notes[note_id] = note

    scope_node_id = raw.get("scopeNodeId") if isinstance(raw.get("scopeNodeId"), str) else None

    raw_kind = raw.get("kind")
    kind = raw_kind if raw_kind in _VALID_VIEW_KINDS else "context"

    raw_parent_view_id = raw.get("parentViewId")
    parent_view_id = raw_parent_view_id if isinstance(raw_parent_view_id, str) else None

    membership = _normalize_membership(raw.get("membership"), legacy_node_ids, legacy_edge_ids)

    view: dict[str, Any] = {
        "id": view_id,
        "name": raw.get("name") if isinstance(raw.get("name"), str) else "Context View",
        "kind": kind,
        "parentViewId": parent_view_id,
        "scopeNodeId": scope_node_id,
        "membership": membership,
        "stickyNotes": sticky_notes,
        "layout": layout,
        "groupState": group_state,
        "meta": _normalize_meta(raw.get("meta")),
    }

    return view


def _normalize_config(raw: Any) -> dict[str, Any]:
    """Normalize WorkflowViewConfig with defaults."""
    if not _is_dict(raw):
        return {"defaultMode": "derived", "includeContextNeighbors": False}
    default_mode = raw.get("defaultMode")
    include_context_neighbors = raw.get("includeContextNeighbors")
    return {
        "defaultMode": default_mode if default_mode in _VALID_VIEW_MODES else "derived",
        "includeContextNeighbors": bool(include_context_neighbors)
        if isinstance(include_context_neighbors, bool)
        else False,
    }


def _normalize_node_to_child_view(raw: Any) -> dict[str, str]:
    """Normalize nodeToChildView mapping."""
    if not _is_dict(raw):
        return {}
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}


def _normalize_arch_canvas_data_v2(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a v2 arch canvas payload."""
    # Normalize config
    config = _normalize_config(payload.get("config"))

    # Normalize nodeToChildView
    node_to_child_view = _normalize_node_to_child_view(payload.get("nodeToChildView"))

    # Collect sticky notes from deprecated top-level key and legacy model nodes.
    sticky_notes: dict[str, dict[str, Any]] = {}

    # Normalize nodes (dict of ModelNode)
    nodes: dict[str, dict[str, Any]] = {}
    if _is_dict(payload.get("nodes")):
        for node_id, raw_node in payload["nodes"].items():
            normalized_node = _normalize_v2_model_node(node_id, raw_node)
            if normalized_node:
                if normalized_node.get("type") == "sticky-note":
                    node_data = normalized_node.get("data")
                    text = node_data.get("text") if _is_dict(node_data) else ""
                    sticky_note = {
                        "id": node_id,
                        "text": text if isinstance(text, str) else "",
                    }
                    if _is_dict(node_data):
                        color = node_data.get("color")
                        if isinstance(color, str):
                            sticky_note["color"] = color
                    sticky_notes[node_id] = sticky_note
                    continue
                nodes[node_id] = normalized_node

    # Normalize edges (dict of ModelEdge)
    edges: dict[str, dict[str, Any]] = {}
    if _is_dict(payload.get("edges")):
        for edge_id, raw_edge in payload["edges"].items():
            normalized_edge = _normalize_v2_edge(edge_id, raw_edge)
            if normalized_edge:
                edges[edge_id] = normalized_edge
    # Normalize legacy top-level sticky notes (deprecated in v2).
    if _is_dict(payload.get("stickyNotes")):
        for note_id, raw_note in payload["stickyNotes"].items():
            normalized_note = _normalize_v2_sticky_note(note_id, raw_note)
            if normalized_note:
                sticky_notes[note_id] = normalized_note

    # Normalize views
    views: dict[str, dict[str, Any]] = {}
    if _is_dict(payload.get("views")):
        for view_id, raw_view in payload["views"].items():
            if isinstance(view_id, str):
                views[view_id] = _normalize_v2_view(view_id, raw_view, sticky_notes)

    # Ensure at least one view exists
    if not views:
        views[DEFAULT_VIEW_ID] = _normalize_v2_view(DEFAULT_VIEW_ID, None, sticky_notes)

    # Normalize activeViewId
    active_view_id = payload.get("activeViewId")
    if not isinstance(active_view_id, str) or active_view_id not in views:
        active_view_id = next(iter(views.keys()))

    return {
        "version": 2,
        "config": config,
        "nodeToChildView": node_to_child_view,
        "nodes": nodes,
        "edges": edges,
        # Keep legacy key empty; canonical sticky notes are per-view.
        "stickyNotes": {},
        "views": views,
        "activeViewId": active_view_id,
    }


def _normalize_arch_canvas_data_v1(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a v1 (legacy) arch canvas payload."""
    nodes = (
        [
            node
            for node in (_normalize_node(item) for item in payload.get("nodes", []))
            if node is not None
        ]
        if isinstance(payload.get("nodes"), list)
        else []
    )

    connections = _normalize_connections(payload.get("connections"))
    if not connections:
        legacy_edges = _normalize_legacy_edges(payload.get("edges"))
        if legacy_edges:
            connections = _legacy_edges_to_connections(legacy_edges)

    sticky_notes = (
        [
            note
            for note in (_normalize_sticky_note(item) for item in payload.get("stickyNotes", []))
            if note is not None
        ]
        if isinstance(payload.get("stickyNotes"), list)
        else []
    )

    normalized: dict[str, Any] = {
        "nodes": nodes,
        "connections": connections,
        "stickyNotes": sticky_notes,
        "meta": _normalize_meta(payload.get("meta")),
    }

    hidden_nodes = _normalize_hidden_nodes(payload.get("hiddenNodes"))
    if hidden_nodes:
        normalized["hiddenNodes"] = hidden_nodes

    hidden_edges = _normalize_hidden_edges(payload.get("hiddenEdges"))
    if hidden_edges:
        normalized["hiddenEdges"] = hidden_edges

    return normalized


def _convert_v1_to_v2(v1: dict[str, Any]) -> dict[str, Any]:
    """Convert a normalized v1 payload into canonical v2 shape."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[str, dict[str, Any]] = {}
    view_sticky_notes: dict[str, dict[str, Any]] = {}
    layout: dict[str, dict[str, float | int]] = {}
    group_state: dict[str, dict[str, bool]] = {}
    edge_counter = 0

    def _add_node(raw_node: dict[str, Any]) -> None:
        node_id = raw_node["id"]
        node_type = raw_node.get("type", "default")
        node_data = dict(raw_node.get("data") or {})

        model_type = node_type
        if node_type == "custom" and node_data.get("originalType") == "group":
            model_type = "group"

        node: dict[str, Any] = {
            "id": node_id,
            "type": model_type,
            "data": node_data,
        }

        if isinstance(raw_node.get("parentId"), str):
            node["parentId"] = raw_node["parentId"]
        if _is_dict(raw_node.get("style")):
            node["style"] = raw_node["style"]

        nodes[node_id] = node

        original_position = node_data.get("originalPosition")
        if (
            node_type == "custom"
            and node_data.get("originalType") == "group"
            and _is_dict(original_position)
        ):
            entry = _normalize_layout_entry(original_position)
            if _is_dict(node.get("style")):
                width = node["style"].get("width")
                height = node["style"].get("height")
                if isinstance(width, (int, float)) and not isinstance(width, bool):
                    entry["width"] = width
                if isinstance(height, (int, float)) and not isinstance(height, bool):
                    entry["height"] = height
            layout[node_id] = entry
            group_state[node_id] = {"collapsed": True}
        else:
            entry = _normalize_layout_entry(raw_node.get("position"))
            if _is_dict(raw_node.get("style")):
                width = raw_node["style"].get("width")
                height = raw_node["style"].get("height")
                if isinstance(width, (int, float)) and not isinstance(width, bool):
                    entry["width"] = width
                if isinstance(height, (int, float)) and not isinstance(height, bool):
                    entry["height"] = height
            layout[node_id] = entry
            if bool(node_data.get("isCollapsed")):
                group_state[node_id] = {"collapsed": True}

    def _add_edge(
        source_id: str,
        dest_id: str,
        source_handle: str | None,
        target_handle: str | None,
        label: str | None,
    ) -> None:
        nonlocal edge_counter
        edge_id = f"edge_{edge_counter}"
        edge_counter += 1
        edge: dict[str, Any] = {
            "id": edge_id,
            "source": {"nodeId": source_id},
            "dest": {"nodeId": dest_id},
        }
        if source_handle:
            edge["source"]["handle"] = source_handle
        if target_handle:
            edge["dest"]["handle"] = target_handle
        if label:
            edge["name"] = label
        edges[edge_id] = edge

    for node in v1.get("nodes", []):
        if _is_dict(node) and isinstance(node.get("id"), str):
            _add_node(node)

    if _is_dict(v1.get("hiddenNodes")):
        for _, hidden_nodes in v1["hiddenNodes"].items():
            if isinstance(hidden_nodes, list):
                for node in hidden_nodes:
                    if (
                        _is_dict(node)
                        and isinstance(node.get("id"), str)
                        and node["id"] not in nodes
                    ):
                        _add_node(node)

    for note in v1.get("stickyNotes", []):
        if not _is_dict(note) or not isinstance(note.get("id"), str):
            continue
        note_id = note["id"]
        sticky: dict[str, Any] = {
            "id": note_id,
            "text": note.get("text") if isinstance(note.get("text"), str) else "",
        }
        if isinstance(note.get("color"), str):
            sticky["color"] = note["color"]
        if isinstance(note.get("width"), (int, float)) and not isinstance(note.get("width"), bool):
            sticky["width"] = note["width"]
        if isinstance(note.get("height"), (int, float)) and not isinstance(
            note.get("height"), bool
        ):
            sticky["height"] = note["height"]
        view_sticky_notes[note_id] = sticky
        entry = _normalize_layout_entry(note.get("position"))
        if isinstance(sticky.get("width"), (int, float)) and not isinstance(
            sticky.get("width"), bool
        ):
            entry["width"] = sticky["width"]
        if isinstance(sticky.get("height"), (int, float)) and not isinstance(
            sticky.get("height"), bool
        ):
            entry["height"] = sticky["height"]
        layout[note_id] = entry

    for source_id, buckets in v1.get("connections", {}).items():
        if not isinstance(source_id, str) or not _is_dict(buckets):
            continue
        for axis in ("LR", "TB"):
            entries = buckets.get(axis)
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not _is_dict(entry) or not isinstance(entry.get("dest-node"), str):
                    continue
                _add_edge(
                    source_id,
                    entry["dest-node"],
                    entry.get("sourceHandle")
                    if isinstance(entry.get("sourceHandle"), str)
                    else None,
                    entry.get("targetHandle")
                    if isinstance(entry.get("targetHandle"), str)
                    else None,
                    _normalize_edge_label(entry.get("label")),
                )

    if _is_dict(v1.get("hiddenEdges")):
        for _, hidden_edges in v1["hiddenEdges"].items():
            if not isinstance(hidden_edges, list):
                continue
            for edge in hidden_edges:
                if not _is_dict(edge):
                    continue
                source_id = edge.get("source")
                dest_id = edge.get("target")
                if not isinstance(source_id, str) or not isinstance(dest_id, str):
                    continue
                _add_edge(
                    source_id,
                    dest_id,
                    edge.get("sourceHandle") if isinstance(edge.get("sourceHandle"), str) else None,
                    edge.get("targetHandle") if isinstance(edge.get("targetHandle"), str) else None,
                    _normalize_edge_label(edge.get("label")),
                )

    view: dict[str, Any] = {
        "id": DEFAULT_VIEW_ID,
        "name": "Context View",
        "kind": "context",
        "parentViewId": None,
        "scopeNodeId": None,
        "membership": {
            "mode": "manual",
            "nodeIds": list(nodes.keys()),
            "edgeIds": list(edges.keys()),
        },
        "stickyNotes": view_sticky_notes,
        "layout": layout,
        "groupState": group_state,
        "meta": _normalize_meta(v1.get("meta")),
    }

    return {
        "version": 2,
        "config": {"defaultMode": "derived", "includeContextNeighbors": False},
        "nodeToChildView": {},
        "nodes": nodes,
        "edges": edges,
        # Keep legacy key empty; canonical sticky notes are per-view.
        "stickyNotes": {},
        "views": {DEFAULT_VIEW_ID: view},
        "activeViewId": DEFAULT_VIEW_ID,
    }


def normalize_arch_canvas_data(raw: Any) -> dict[str, Any]:
    """
    Normalize any arch canvas payload into canonical workflow JSON shape.

    Supports both v1 and v2 formats:
    - v1: { nodes: [], connections: {}, stickyNotes: [], meta: {} }
    - v2: { version: 2, nodes: {}, edges: {}, views: {<id>: { stickyNotes: {} }}, activeViewId: string }

    Returns canonical v2 payload for all inputs.
    """
    payload = raw if _is_dict(raw) else {}

    version = _detect_version(payload)
    if version == 2:
        return _normalize_arch_canvas_data_v2(payload)
    else:
        return _convert_v1_to_v2(_normalize_arch_canvas_data_v1(payload))
