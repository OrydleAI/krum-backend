"""Unit tests for OperationApplier and compute_orphaned_views."""

import copy

import pytest

from app.schemas.arch import DiagramOperation, OperationType
from app.services.arch_operations import OperationApplier, compute_orphaned_views


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _base_canvas() -> dict:
    """Return a minimal V2 WorkflowJSON canvas for testing."""
    return {
        "version": 2,
        "config": {},
        "nodeToChildView": {},
        "nodes": {
            "uuid-node-a": {
                "id": "uuid-node-a",
                "type": "terminal-system",
                "slugId": "api-gateway",
                "data": {
                    "label": "API Gateway",
                    "c4Type": "system",
                    "registryType": "workflow",
                    "description": "Routes requests",
                },
            },
            "uuid-node-b": {
                "id": "uuid-node-b",
                "type": "terminal-system",
                "slugId": "auth-service",
                "data": {
                    "label": "Auth Service",
                    "c4Type": "container",
                    "registryType": "workflow",
                },
            },
            "uuid-group-1": {
                "id": "uuid-group-1",
                "type": "group",
                "slugId": "backend-group",
                "data": {"label": "Backend Group", "registryType": "group"},
            },
        },
        "edges": {
            "uuid-edge-1": {
                "id": "uuid-edge-1",
                "source": {"nodeId": "uuid-node-a"},
                "dest": {"nodeId": "uuid-node-b"},
                "name": "authenticates",
            },
        },
        "views": {
            "uuid-view-ctx": {
                "id": "uuid-view-ctx",
                "slugId": "system-landscape",
                "name": "System Landscape",
                "kind": "context",
                "parentViewId": None,
                "scopeNodeId": None,
                "membership": {},
                "stickyNotes": {},
                "layout": {
                    "uuid-node-a": {"x": 100, "y": 100},
                    "uuid-node-b": {"x": 200, "y": 200},
                    "uuid-group-1": {"x": 50, "y": 50},
                },
                "groupState": {},
                "meta": {"canvas": {"zoom": 1, "pan": {"x": 0, "y": 0}}},
            },
        },
        "activeViewId": "uuid-view-ctx",
    }


def _op(op: str, **params) -> DiagramOperation:
    """Shorthand to create a DiagramOperation."""
    return DiagramOperation(op=OperationType(op), params=params)


# ---------------------------------------------------------------------------
# add_node
# ---------------------------------------------------------------------------


class TestAddNode:
    def test_basic(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("add_node", id="payment-svc", label="Payment Service", type="container")],
        )
        assert applier.applied == 1
        assert applier.errors == []
        # Node exists with correct slugId
        node = next(n for n in canvas["nodes"].values() if n["slugId"] == "payment-svc")
        assert node["data"]["label"] == "Payment Service"
        assert node["data"]["c4Type"] == "container"
        # Layout entry added at sentinel position
        view = canvas["views"]["uuid-view-ctx"]
        assert view["layout"][node["id"]] == {"x": 0, "y": 0}

    def test_with_parent_group(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [
                _op(
                    "add_node",
                    id="db-service",
                    label="DB Service",
                    type="container",
                    parent_id="backend-group",
                ),
            ],
        )
        assert applier.applied == 1
        node = next(n for n in canvas["nodes"].values() if n["slugId"] == "db-service")
        assert node["parentId"] == "uuid-group-1"

    def test_parent_not_group_errors(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [
                _op(
                    "add_node",
                    id="new-svc",
                    label="New Service",
                    type="system",
                    parent_id="api-gateway",  # not a group node
                ),
            ],
        )
        assert applier.applied == 0
        assert any("not a group" in e for e in applier.errors)

    def test_duplicate_slug_errors(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("add_node", id="api-gateway", label="Duplicate", type="system")],
        )
        assert applier.applied == 0
        assert any("duplicate" in e.lower() for e in applier.errors)

    def test_invalid_type_errors(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("add_node", id="new-node", label="Node", type="database")],
        )
        assert applier.applied == 0
        assert any("invalid type" in e for e in applier.errors)


# ---------------------------------------------------------------------------
# remove_node
# ---------------------------------------------------------------------------


class TestRemoveNode:
    def test_remove_model(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("remove_node", id="api-gateway", remove_type="model")],
        )
        assert applier.applied == 1
        # Node removed from nodes dict
        assert not any(n.get("slugId") == "api-gateway" for n in canvas["nodes"].values())
        # Layout entry removed
        assert "uuid-node-a" not in canvas["views"]["uuid-view-ctx"]["layout"]
        # Edge referencing this node removed
        assert len(canvas["edges"]) == 0

    def test_remove_view_only(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("remove_node", id="api-gateway", remove_type="view")],
        )
        assert applier.applied == 1
        # Node still exists in model
        assert any(n.get("slugId") == "api-gateway" for n in canvas["nodes"].values())
        # But removed from this view's layout
        assert "uuid-node-a" not in canvas["views"]["uuid-view-ctx"]["layout"]

    def test_remove_nonexistent_errors(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("remove_node", id="nonexistent")],
        )
        assert applier.applied == 0
        assert any("not found" in e for e in applier.errors)


# ---------------------------------------------------------------------------
# update_node
# ---------------------------------------------------------------------------


class TestUpdateNode:
    def test_update_label_regenerates_slug(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("update_node", id="api-gateway", label="Main Gateway")],
        )
        assert applier.applied == 1
        node = canvas["nodes"]["uuid-node-a"]
        assert node["data"]["label"] == "Main Gateway"
        assert node["slugId"] == "main-gateway"

    def test_update_description(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("update_node", id="api-gateway", description="Updated desc")],
        )
        assert applier.applied == 1
        assert canvas["nodes"]["uuid-node-a"]["data"]["description"] == "Updated desc"


# ---------------------------------------------------------------------------
# add_edge / remove_edge / update_edge
# ---------------------------------------------------------------------------


class TestEdgeOperations:
    def test_add_edge(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        # First add a third node so we can create a new edge
        applier.apply(
            "system-landscape",
            [_op("add_node", id="payment-svc", label="Payment", type="system")],
        )
        applier.apply(
            "system-landscape",
            [_op("add_edge", source="api-gateway", target="payment-svc", label="pays via")],
        )
        assert applier.applied == 2  # add_node + add_edge
        edges = list(canvas["edges"].values())
        new_edge = [e for e in edges if e.get("name") == "pays via"]
        assert len(new_edge) == 1

    def test_remove_edge(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("remove_edge", source="api-gateway", target="auth-service")],
        )
        assert applier.applied == 1
        assert len(canvas["edges"]) == 0

    def test_remove_nonexistent_edge_errors(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("remove_edge", source="auth-service", target="api-gateway")],  # reversed
        )
        assert applier.applied == 0
        assert any("no edge" in e for e in applier.errors)

    def test_update_edge_label(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("update_edge", source="api-gateway", target="auth-service", label="new label")],
        )
        assert applier.applied == 1
        assert canvas["edges"]["uuid-edge-1"]["name"] == "new label"


# ---------------------------------------------------------------------------
# add_group / remove_group / move_to_group
# ---------------------------------------------------------------------------


class TestGroupOperations:
    def test_add_group(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("add_group", id="frontend-group", label="Frontend Services")],
        )
        assert applier.applied == 1
        group = next(n for n in canvas["nodes"].values() if n["slugId"] == "frontend-group")
        assert group["type"] == "group"
        assert group["data"]["registryType"] == "group"

    def test_remove_group_ungroups_children(self):
        canvas = _base_canvas()
        # First assign a child to the group
        canvas["nodes"]["uuid-node-b"]["parentId"] = "uuid-group-1"

        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("remove_group", id="backend-group")],
        )
        assert applier.applied == 1
        # Group node removed
        assert "uuid-group-1" not in canvas["nodes"]
        # Child ungrouped
        assert "parentId" not in canvas["nodes"]["uuid-node-b"]

    def test_move_to_group(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("move_to_group", id="auth-service", group_id="backend-group")],
        )
        assert applier.applied == 1
        assert canvas["nodes"]["uuid-node-b"]["parentId"] == "uuid-group-1"

    def test_move_to_group_null_ungroups(self):
        canvas = _base_canvas()
        canvas["nodes"]["uuid-node-b"]["parentId"] = "uuid-group-1"

        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("move_to_group", id="auth-service", group_id=None)],
        )
        assert applier.applied == 1
        assert "parentId" not in canvas["nodes"]["uuid-node-b"]

    def test_move_to_non_group_errors(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("move_to_group", id="auth-service", group_id="api-gateway")],
        )
        assert applier.applied == 0
        assert any("not a group" in e for e in applier.errors)


# ---------------------------------------------------------------------------
# create_diagram / remove_diagram
# ---------------------------------------------------------------------------


class TestDiagramOperations:
    def test_create_diagram(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [
                _op(
                    "create_diagram",
                    id="gateway-internals",
                    name="Gateway Internals",
                    kind="app",
                    linked_to_node="api-gateway",
                ),
            ],
        )
        assert applier.applied == 1
        new_view = next(v for v in canvas["views"].values() if v["slugId"] == "gateway-internals")
        assert new_view["name"] == "Gateway Internals"
        assert new_view["kind"] == "app"
        assert new_view["scopeNodeId"] == "uuid-node-a"
        # nodeToChildView updated
        assert canvas["nodeToChildView"]["uuid-node-a"] == new_view["id"]

    def test_create_diagram_without_link_fails(self):
        """linked_to_node is now REQUIRED for create_diagram."""
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("create_diagram", id="standalone", name="Standalone", kind="context")],
        )
        assert applier.applied == 0
        assert len(applier.errors) == 1
        assert "linked_to_node is required" in applier.errors[0]

    def test_remove_diagram(self):
        canvas = _base_canvas()
        # Add a child view first
        canvas["views"]["uuid-view-child"] = {
            "id": "uuid-view-child",
            "slugId": "child-view",
            "name": "Child",
            "kind": "app",
            "scopeNodeId": "uuid-node-a",
        }
        canvas["nodeToChildView"]["uuid-node-a"] = "uuid-view-child"

        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [_op("remove_diagram", id="child-view")],
        )
        assert applier.applied == 1
        assert "uuid-view-child" not in canvas["views"]
        assert "uuid-node-a" not in canvas["nodeToChildView"]

    def test_duplicate_view_slug_errors(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [
                _op(
                    "create_diagram",
                    id="system-landscape",
                    name="Duplicate",
                    kind="context",
                ),
            ],
        )
        assert applier.applied == 0
        assert any("duplicate" in e.lower() for e in applier.errors)


# ---------------------------------------------------------------------------
# Partial application
# ---------------------------------------------------------------------------


class TestPartialApplication:
    def test_valid_ops_applied_despite_invalid_ones(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "system-landscape",
            [
                _op("add_node", id="svc-1", label="Service 1", type="system"),
                _op("add_node", id="api-gateway", label="Duplicate", type="system"),  # duplicate
                _op("add_node", id="svc-2", label="Service 2", type="container"),
            ],
        )
        assert applier.applied == 2
        assert len(applier.errors) == 1

    def test_unknown_view_slug_errors_all(self):
        canvas = _base_canvas()
        applier = OperationApplier(canvas)
        applier.apply(
            "nonexistent-view",
            [_op("add_node", id="svc", label="Service", type="system")],
        )
        assert applier.applied == 0
        assert any("not found" in e for e in applier.errors)


# ---------------------------------------------------------------------------
# compute_orphaned_views
# ---------------------------------------------------------------------------


class TestComputeOrphanedViews:
    def test_root_view_never_orphaned(self):
        canvas = _base_canvas()
        compute_orphaned_views(canvas)
        assert canvas["views"]["uuid-view-ctx"]["orphaned"] is False

    def test_child_view_with_visible_scope_node(self):
        canvas = _base_canvas()
        canvas["views"]["uuid-view-child"] = {
            "id": "uuid-view-child",
            "slugId": "child-view",
            "name": "Child",
            "kind": "app",
            "scopeNodeId": "uuid-node-a",
            "layout": {},
        }
        compute_orphaned_views(canvas)
        # uuid-node-a is in uuid-view-ctx layout → globally visible → not orphaned
        assert canvas["views"]["uuid-view-child"]["orphaned"] is False

    def test_child_view_orphaned(self):
        canvas = _base_canvas()
        # Add a scope node that's NOT in any view's layout
        canvas["nodes"]["uuid-orphan-node"] = {
            "id": "uuid-orphan-node",
            "slugId": "orphan-node",
            "data": {"label": "Orphan"},
        }
        canvas["views"]["uuid-view-orphan"] = {
            "id": "uuid-view-orphan",
            "slugId": "orphan-view",
            "name": "Orphan View",
            "kind": "app",
            "scopeNodeId": "uuid-orphan-node",
            "layout": {},
        }
        compute_orphaned_views(canvas)
        assert canvas["views"]["uuid-view-orphan"]["orphaned"] is True
