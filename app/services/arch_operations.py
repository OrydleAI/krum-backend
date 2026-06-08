"""
OperationApplier — validates and applies atomic operations to a V2 WorkflowJSON dict.

All agent-facing IDs are slugIds (human-readable kebab-case).
This class resolves slugId → internal UUID and generates UUIDs for new entities.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.schemas.arch import DiagramOperation, OperationType

_VALID_C4_TYPES = {"person", "system", "container", "component"}
_VALID_VIEW_KINDS = {"context", "app", "component"}


def _generate_id() -> str:
    return str(uuid.uuid4())


def _slugify(label: str) -> str:
    """Generate a URL-friendly slug from a label."""
    slug = label.lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    slug = slug.strip("-")
    return slug or "node"


def _unique_slug(base_slug: str, existing: set[str]) -> str:
    """Ensure slug uniqueness by appending a counter suffix if needed."""
    if base_slug not in existing:
        return base_slug
    counter = 2
    while f"{base_slug}-{counter}" in existing:
        counter += 1
    return f"{base_slug}-{counter}"


class OperationApplier:
    """Validates and applies atomic operations to a V2 WorkflowJSON dict."""

    def __init__(self, canvas: dict[str, Any]):
        self.canvas = canvas
        self.errors: list[str] = []
        self.applied: int = 0

        # Build slugId → internal ID lookup tables
        self._node_slug_to_id: dict[str, str] = {}
        for nid, n in canvas.get("nodes", {}).items():
            slug = n.get("slugId")
            if slug:
                self._node_slug_to_id[slug] = nid

        self._view_slug_to_id: dict[str, str] = {}
        for vid, v in canvas.get("views", {}).items():
            slug = v.get("slugId")
            if slug:
                self._view_slug_to_id[slug] = vid

    def _resolve_node(self, slug: str) -> str | None:
        return self._node_slug_to_id.get(slug)

    def _resolve_view(self, slug: str) -> str | None:
        return self._view_slug_to_id.get(slug)

    def _is_group_node(self, internal_id: str) -> bool:
        node = self.canvas.get("nodes", {}).get(internal_id)
        if not node:
            return False
        return node.get("type") == "group" or node.get("data", {}).get("registryType") == "group"

    def apply(self, view_slug: str, operations: list[DiagramOperation]) -> None:
        """Apply all operations targeting the given view slugId."""
        view_internal_id = self._resolve_view(view_slug)
        if view_internal_id is None:
            self.errors.append(f"Target view '{view_slug}' not found")
            return

        dispatch = {
            OperationType.ADD_NODE: self._add_node,
            OperationType.REMOVE_NODE: self._remove_node,
            OperationType.UPDATE_NODE: self._update_node,
            OperationType.ADD_EDGE: self._add_edge,
            OperationType.REMOVE_EDGE: self._remove_edge,
            OperationType.UPDATE_EDGE: self._update_edge,
            OperationType.ADD_GROUP: self._add_group,
            OperationType.REMOVE_GROUP: self._remove_group,
            OperationType.UPDATE_GROUP: self._update_group,
            OperationType.MOVE_TO_GROUP: self._move_to_group,
            OperationType.CREATE_DIAGRAM: self._create_diagram,
            OperationType.REMOVE_DIAGRAM: self._remove_diagram,
        }

        for idx, op in enumerate(operations):
            handler = dispatch.get(op.op)
            if handler is None:
                self.errors.append(f"op {idx}: unknown operation '{op.op}'")
                continue
            try:
                handler(view_internal_id, op.params, idx)
            except Exception as e:
                self.errors.append(f"{op.op} op {idx}: {e}")

    # ------------------------------------------------------------------
    # add_node
    # ------------------------------------------------------------------
    def _add_node(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        slug = params.get("id")
        label = params.get("label")
        c4_type = params.get("type")

        if not slug or not isinstance(slug, str):
            self.errors.append(f"add_node op {idx}: missing or invalid 'id'")
            return
        if not label or not isinstance(label, str):
            self.errors.append(f"add_node op {idx}: missing or invalid 'label'")
            return
        if c4_type not in _VALID_C4_TYPES:
            self.errors.append(f"add_node op {idx}: invalid type '{c4_type}'")
            return
        if slug in self._node_slug_to_id:
            self.errors.append(f"add_node op {idx}: duplicate slugId '{slug}'")
            return

        parent_internal = None
        parent_slug = params.get("parent_id")
        if parent_slug:
            parent_internal = self._resolve_node(parent_slug)
            if parent_internal is None:
                self.errors.append(
                    f"add_node op {idx}: parent_id '{parent_slug}' not found"
                )
                return
            if not self._is_group_node(parent_internal):
                self.errors.append(
                    f"add_node op {idx}: parent_id '{parent_slug}' is not a group node"
                )
                return

        internal_id = _generate_id()
        node: dict[str, Any] = {
            "id": internal_id,
            "type": "terminal-system",
            "slugId": slug,
            "data": {
                "label": label,
                "c4Type": c4_type,
                "registryType": "workflow",
            },
        }
        if params.get("description"):
            node["data"]["description"] = str(params["description"])
        if isinstance(params.get("technologies"), list):
            node["data"]["technologies"] = [
                str(t) for t in params["technologies"] if isinstance(t, str)
            ]
        if parent_internal:
            node["parentId"] = parent_internal

        self.canvas.setdefault("nodes", {})[internal_id] = node
        view = self.canvas.get("views", {}).get(view_id)
        if view:
            view.setdefault("layout", {})[internal_id] = {"x": 0, "y": 0}

        self._node_slug_to_id[slug] = internal_id
        self.applied += 1

    # ------------------------------------------------------------------
    # remove_node
    # ------------------------------------------------------------------
    def _remove_node(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        slug = params.get("id")
        remove_type = params.get("remove_type", "model")

        if not slug or not isinstance(slug, str):
            self.errors.append(f"remove_node op {idx}: missing or invalid 'id'")
            return

        internal_id = self._resolve_node(slug)
        if internal_id is None:
            self.errors.append(f"remove_node op {idx}: node '{slug}' not found")
            return

        if remove_type == "view":
            view = self.canvas.get("views", {}).get(view_id)
            if view:
                view.get("layout", {}).pop(internal_id, None)
                membership = view.get("membership", {})
                overrides = membership.get("overrides", {})
                remove_ids = overrides.get("removeNodeIds")
                if isinstance(remove_ids, list):
                    if internal_id not in remove_ids:
                        remove_ids.append(internal_id)
                else:
                    overrides["removeNodeIds"] = [internal_id]
                    membership["overrides"] = overrides
                    view["membership"] = membership
        elif remove_type == "model":
            # Remove from nodes
            self.canvas.get("nodes", {}).pop(internal_id, None)
            # Remove from all views' layout
            for v in self.canvas.get("views", {}).values():
                v.get("layout", {}).pop(internal_id, None)
            # Remove edges referencing this node
            edges = self.canvas.get("edges", {})
            to_remove = [
                eid
                for eid, e in edges.items()
                if e.get("source", {}).get("nodeId") == internal_id
                or e.get("dest", {}).get("nodeId") == internal_id
            ]
            for eid in to_remove:
                edges.pop(eid, None)
            # Clean nodeToChildView
            n2cv = self.canvas.get("nodeToChildView", {})
            child_view_id = n2cv.pop(internal_id, None)
            # Remove linked child view if it exists
            if child_view_id:
                self.canvas.get("views", {}).pop(child_view_id, None)
            # Remove from slug lookup
            self._node_slug_to_id.pop(slug, None)
        else:
            self.errors.append(
                f"remove_node op {idx}: invalid remove_type '{remove_type}'"
            )
            return

        self.applied += 1

    # ------------------------------------------------------------------
    # update_node
    # ------------------------------------------------------------------
    def _update_node(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        slug = params.get("id")
        if not slug or not isinstance(slug, str):
            self.errors.append(f"update_node op {idx}: missing or invalid 'id'")
            return

        internal_id = self._resolve_node(slug)
        if internal_id is None:
            self.errors.append(f"update_node op {idx}: node '{slug}' not found")
            return

        node = self.canvas.get("nodes", {}).get(internal_id)
        if not node:
            self.errors.append(f"update_node op {idx}: node '{slug}' not in canvas")
            return

        data = node.setdefault("data", {})
        updated = False

        if "label" in params:
            data["label"] = str(params["label"])
            # Regenerate slugId on label change
            new_slug = _slugify(str(params["label"]))
            existing_slugs = set(self._node_slug_to_id.keys()) - {slug}
            new_slug = _unique_slug(new_slug, existing_slugs)
            self._node_slug_to_id.pop(slug, None)
            node["slugId"] = new_slug
            self._node_slug_to_id[new_slug] = internal_id
            updated = True
        if "description" in params:
            data["description"] = str(params["description"]) if params["description"] else None
            updated = True
        if "technologies" in params:
            techs = params["technologies"]
            data["technologies"] = (
                [str(t) for t in techs if isinstance(t, str)]
                if isinstance(techs, list)
                else None
            )
            updated = True
        if "type" in params:
            if params["type"] in _VALID_C4_TYPES:
                data["c4Type"] = params["type"]
                updated = True
            else:
                self.errors.append(
                    f"update_node op {idx}: invalid type '{params['type']}'"
                )
                return

        if not updated:
            self.errors.append(
                f"update_node op {idx}: no valid fields to update"
            )
            return

        self.applied += 1

    # ------------------------------------------------------------------
    # add_edge
    # ------------------------------------------------------------------
    def _add_edge(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        source_slug = params.get("source")
        target_slug = params.get("target")

        if not source_slug or not isinstance(source_slug, str):
            self.errors.append(f"add_edge op {idx}: missing or invalid 'source'")
            return
        if not target_slug or not isinstance(target_slug, str):
            self.errors.append(f"add_edge op {idx}: missing or invalid 'target'")
            return

        source_id = self._resolve_node(source_slug)
        if source_id is None:
            self.errors.append(f"add_edge op {idx}: source '{source_slug}' not found")
            return
        target_id = self._resolve_node(target_slug)
        if target_id is None:
            self.errors.append(f"add_edge op {idx}: target '{target_slug}' not found")
            return

        edge_id = _generate_id()
        edge: dict[str, Any] = {
            "id": edge_id,
            "source": {"nodeId": source_id},
            "dest": {"nodeId": target_id},
        }
        label = params.get("label")
        if label and isinstance(label, str):
            edge["name"] = label
        direction = params.get("direction")
        if direction in ("outgoing", "bidirectional", "none"):
            edge["direction"] = direction

        self.canvas.setdefault("edges", {})[edge_id] = edge
        self.applied += 1

    # ------------------------------------------------------------------
    # remove_edge
    # ------------------------------------------------------------------
    def _remove_edge(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        source_slug = params.get("source")
        target_slug = params.get("target")

        if not source_slug or not isinstance(source_slug, str):
            self.errors.append(f"remove_edge op {idx}: missing or invalid 'source'")
            return
        if not target_slug or not isinstance(target_slug, str):
            self.errors.append(f"remove_edge op {idx}: missing or invalid 'target'")
            return

        source_id = self._resolve_node(source_slug)
        if source_id is None:
            self.errors.append(f"remove_edge op {idx}: source '{source_slug}' not found")
            return
        target_id = self._resolve_node(target_slug)
        if target_id is None:
            self.errors.append(f"remove_edge op {idx}: target '{target_slug}' not found")
            return

        edges = self.canvas.get("edges", {})
        found_id: str | None = None
        for eid, e in edges.items():
            if (
                e.get("source", {}).get("nodeId") == source_id
                and e.get("dest", {}).get("nodeId") == target_id
            ):
                found_id = eid
                break

        if found_id is None:
            self.errors.append(
                f"remove_edge op {idx}: no edge from '{source_slug}' to '{target_slug}'"
            )
            return

        edges.pop(found_id)
        self.applied += 1

    # ------------------------------------------------------------------
    # update_edge
    # ------------------------------------------------------------------
    def _update_edge(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        source_slug = params.get("source")
        target_slug = params.get("target")

        if not source_slug or not isinstance(source_slug, str):
            self.errors.append(f"update_edge op {idx}: missing or invalid 'source'")
            return
        if not target_slug or not isinstance(target_slug, str):
            self.errors.append(f"update_edge op {idx}: missing or invalid 'target'")
            return

        source_id = self._resolve_node(source_slug)
        if source_id is None:
            self.errors.append(f"update_edge op {idx}: source '{source_slug}' not found")
            return
        target_id = self._resolve_node(target_slug)
        if target_id is None:
            self.errors.append(f"update_edge op {idx}: target '{target_slug}' not found")
            return

        edges = self.canvas.get("edges", {})
        found_edge: dict[str, Any] | None = None
        for e in edges.values():
            if (
                e.get("source", {}).get("nodeId") == source_id
                and e.get("dest", {}).get("nodeId") == target_id
            ):
                found_edge = e
                break

        if found_edge is None:
            self.errors.append(
                f"update_edge op {idx}: no edge from '{source_slug}' to '{target_slug}'"
            )
            return

        updated = False
        if "label" in params:
            found_edge["name"] = str(params["label"]) if params["label"] else None
            updated = True
        if "direction" in params:
            if params["direction"] in ("outgoing", "bidirectional", "none"):
                found_edge["direction"] = params["direction"]
                updated = True

        if not updated:
            self.errors.append(f"update_edge op {idx}: no valid fields to update")
            return

        self.applied += 1

    # ------------------------------------------------------------------
    # add_group
    # ------------------------------------------------------------------
    def _add_group(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        slug = params.get("id")
        label = params.get("label")

        if not slug or not isinstance(slug, str):
            self.errors.append(f"add_group op {idx}: missing or invalid 'id'")
            return
        if not label or not isinstance(label, str):
            self.errors.append(f"add_group op {idx}: missing or invalid 'label'")
            return
        if slug in self._node_slug_to_id:
            self.errors.append(f"add_group op {idx}: duplicate slugId '{slug}'")
            return

        internal_id = _generate_id()
        node: dict[str, Any] = {
            "id": internal_id,
            "type": "group",
            "slugId": slug,
            "data": {
                "label": label,
                "registryType": "group",
            },
        }
        if params.get("description"):
            node["data"]["description"] = str(params["description"])

        self.canvas.setdefault("nodes", {})[internal_id] = node
        view = self.canvas.get("views", {}).get(view_id)
        if view:
            view.setdefault("layout", {})[internal_id] = {"x": 0, "y": 0}

        self._node_slug_to_id[slug] = internal_id
        self.applied += 1

    # ------------------------------------------------------------------
    # remove_group
    # ------------------------------------------------------------------
    def _remove_group(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        slug = params.get("id")
        if not slug or not isinstance(slug, str):
            self.errors.append(f"remove_group op {idx}: missing or invalid 'id'")
            return

        internal_id = self._resolve_node(slug)
        if internal_id is None:
            self.errors.append(f"remove_group op {idx}: group '{slug}' not found")
            return
        if not self._is_group_node(internal_id):
            self.errors.append(f"remove_group op {idx}: '{slug}' is not a group node")
            return

        # Ungroup children
        for n in self.canvas.get("nodes", {}).values():
            if n.get("parentId") == internal_id:
                n.pop("parentId", None)

        # Remove the group node
        self.canvas.get("nodes", {}).pop(internal_id, None)
        for v in self.canvas.get("views", {}).values():
            v.get("layout", {}).pop(internal_id, None)

        self._node_slug_to_id.pop(slug, None)
        self.applied += 1

    # ------------------------------------------------------------------
    # update_group
    # ------------------------------------------------------------------
    def _update_group(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        slug = params.get("id")
        if not slug or not isinstance(slug, str):
            self.errors.append(f"update_group op {idx}: missing or invalid 'id'")
            return

        internal_id = self._resolve_node(slug)
        if internal_id is None:
            self.errors.append(f"update_group op {idx}: group '{slug}' not found")
            return

        node = self.canvas.get("nodes", {}).get(internal_id)
        if not node:
            self.errors.append(f"update_group op {idx}: group '{slug}' not in canvas")
            return

        data = node.setdefault("data", {})
        updated = False

        if "label" in params:
            data["label"] = str(params["label"])
            new_slug = _slugify(str(params["label"]))
            existing_slugs = set(self._node_slug_to_id.keys()) - {slug}
            new_slug = _unique_slug(new_slug, existing_slugs)
            self._node_slug_to_id.pop(slug, None)
            node["slugId"] = new_slug
            self._node_slug_to_id[new_slug] = internal_id
            updated = True
        if "description" in params:
            data["description"] = str(params["description"]) if params["description"] else None
            updated = True

        if not updated:
            self.errors.append(f"update_group op {idx}: no valid fields to update")
            return

        self.applied += 1

    # ------------------------------------------------------------------
    # move_to_group
    # ------------------------------------------------------------------
    def _move_to_group(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        node_slug = params.get("id")
        group_slug = params.get("group_id")

        if not node_slug or not isinstance(node_slug, str):
            self.errors.append(f"move_to_group op {idx}: missing or invalid 'id'")
            return

        node_internal = self._resolve_node(node_slug)
        if node_internal is None:
            self.errors.append(f"move_to_group op {idx}: node '{node_slug}' not found")
            return

        node = self.canvas.get("nodes", {}).get(node_internal)
        if not node:
            self.errors.append(f"move_to_group op {idx}: node '{node_slug}' not in canvas")
            return

        if group_slug is None:
            # Ungroup
            node.pop("parentId", None)
            self.applied += 1
            return

        if not isinstance(group_slug, str):
            self.errors.append(f"move_to_group op {idx}: invalid 'group_id'")
            return

        group_internal = self._resolve_node(group_slug)
        if group_internal is None:
            self.errors.append(
                f"move_to_group op {idx}: group_id '{group_slug}' not found"
            )
            return
        if not self._is_group_node(group_internal):
            self.errors.append(
                f"move_to_group op {idx}: group_id '{group_slug}' is not a group node"
            )
            return

        node["parentId"] = group_internal
        self.applied += 1

    # ------------------------------------------------------------------
    # create_diagram
    # ------------------------------------------------------------------
    def _create_diagram(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        slug = params.get("id")
        name = params.get("name")
        kind = params.get("kind")
        linked_slug = params.get("linked_to_node")

        if not slug or not isinstance(slug, str):
            self.errors.append(f"create_diagram op {idx}: missing or invalid 'id'")
            return
        if not name or not isinstance(name, str):
            self.errors.append(f"create_diagram op {idx}: missing or invalid 'name'")
            return
        if kind not in _VALID_VIEW_KINDS:
            self.errors.append(f"create_diagram op {idx}: invalid kind '{kind}'")
            return
        if slug in self._view_slug_to_id:
            self.errors.append(f"create_diagram op {idx}: duplicate view slugId '{slug}'")
            return

        # linked_to_node is REQUIRED - diagrams must be linked to a node
        if not linked_slug or not isinstance(linked_slug, str):
            self.errors.append(
                f"create_diagram op {idx}: linked_to_node is required (use lowercase-with-dashes format)"
            )
            return

        linked_internal = self._resolve_node(linked_slug)
        if linked_internal is None:
            self.errors.append(
                f"create_diagram op {idx}: linked_to_node '{linked_slug}' not found"
            )
            return

        internal_id = _generate_id()
        view_def: dict[str, Any] = {
            "id": internal_id,
            "slugId": slug,
            "name": name,
            "kind": kind,
            "parentViewId": None,
            "scopeNodeId": linked_internal,
            "membership": {},
            "stickyNotes": {},
            "layout": {},
            "groupState": {},
            "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
        }

        # Register in nodeToChildView
        self.canvas.setdefault("nodeToChildView", {})[linked_internal] = internal_id
        
        # Derive parentViewId from the linked node's c4ParentId ancestry
        parent_view_id = self._derive_parent_view(linked_internal)
        if parent_view_id:
            view_def["parentViewId"] = parent_view_id

        self.canvas.setdefault("views", {})[internal_id] = view_def
        self._view_slug_to_id[slug] = internal_id
        self.applied += 1

    def _derive_parent_view(self, node_internal_id: str) -> str | None:
        """Derive parentViewId by walking the c4ParentId chain of the linked node."""
        node = self.canvas.get("nodes", {}).get(node_internal_id)
        if not node:
            return None

        c4_parent_id = node.get("c4ParentId")
        if not c4_parent_id:
            # No c4 parent — find a root context view as parent
            for vid, v in self.canvas.get("views", {}).items():
                if v.get("kind") == "context" and not v.get("parentViewId"):
                    return vid
            return None

        # Find the view whose scopeNodeId matches the c4Parent
        for vid, v in self.canvas.get("views", {}).items():
            if v.get("scopeNodeId") == c4_parent_id:
                return vid

        return None

    # ------------------------------------------------------------------
    # remove_diagram
    # ------------------------------------------------------------------
    def _remove_diagram(self, view_id: str, params: dict[str, Any], idx: int) -> None:
        slug = params.get("id")
        if not slug or not isinstance(slug, str):
            self.errors.append(f"remove_diagram op {idx}: missing or invalid 'id'")
            return

        internal_id = self._resolve_view(slug)
        if internal_id is None:
            self.errors.append(f"remove_diagram op {idx}: view '{slug}' not found")
            return

        # Remove from views
        self.canvas.get("views", {}).pop(internal_id, None)

        # Clean nodeToChildView entries pointing to this view
        n2cv = self.canvas.get("nodeToChildView", {})
        keys_to_remove = [k for k, v in n2cv.items() if v == internal_id]
        for k in keys_to_remove:
            n2cv.pop(k)

        self._view_slug_to_id.pop(slug, None)
        self.applied += 1


# ============================================================================
# Orphan computation
# ============================================================================


def compute_orphaned_views(canvas: dict[str, Any]) -> None:
    """Mark views whose scopeNodeId is not globally visible as orphaned.

    A node is globally visible if it appears in ANY view's visible set
    (excluding itself as that view's scopeNodeId).

    Views without scopeNodeId (root views) are never orphaned.
    """
    views = canvas.get("views", {})
    nodes = canvas.get("nodes", {})

    # Build global visible set: union of all layout keys across all views
    # (layout keys = nodes that have position in a view = visible)
    globally_visible: set[str] = set()
    for v in views.values():
        layout = v.get("layout", {})
        for node_id in layout:
            if node_id in nodes:
                globally_visible.add(node_id)

    for v in views.values():
        scope_node_id = v.get("scopeNodeId")
        if not scope_node_id:
            v["orphaned"] = False
            continue
        v["orphaned"] = scope_node_id not in globally_visible
