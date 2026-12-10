"""The fail-closed access map (contract section 5).

Pure data, with no heavy imports, so the client and the agents can import WRITE_TOOLS cheaply.
A tool missing from a role's tuple is not listed and not callable by that role.
"""

from __future__ import annotations

# Decision: the kind of every tool lives here, in one place. WRITE_TOOLS is derived from it, and
# a unit test checks that the tool registry agrees, so a tool cannot be a write in one file and
# a read in another.
TOOL_KINDS: dict[str, str] = {
    "session_info": "read",
    "list_entity_tree": "read",
    "ensure_location": "write",
    "list_locations": "read",
    "ensure_group": "write",
    "list_groups": "read",
    "ensure_user": "write",
    "list_users": "read",
    "ensure_supplier": "write",
    "list_suppliers": "read",
    "ensure_category": "write",
    "list_categories": "read",
    "list_computers": "read",
    "find_computers_by_serial": "read",
    "resolve_computer_values": "read",
    "update_computer": "write",
    "ensure_discrepancy_ticket": "write",
    "list_discrepancy_tickets": "read",
}

# Decision: written out per role, never "everything minus a denylist". A new tool is therefore
# invisible to every role until someone adds it here on purpose.
ROLE_TOOLS: dict[str, tuple[str, ...]] = {
    "onboarding": (
        "session_info",
        "list_entity_tree",
        "ensure_location",
        "list_locations",
        "ensure_group",
        "list_groups",
        "ensure_user",
        "list_users",
        "ensure_supplier",
        "list_suppliers",
        "ensure_category",
        "list_categories",
    ),
    "inventory": (
        "session_info",
        "list_entity_tree",
        "list_users",
        "list_computers",
        "find_computers_by_serial",
        "resolve_computer_values",
        "update_computer",
        "ensure_discrepancy_ticket",
        "list_discrepancy_tickets",
    ),
}

WRITE_TOOLS: frozenset[str] = frozenset(n for n, k in TOOL_KINDS.items() if k == "write")

# Every write tool and its paired read tool (contract section 5; Tier 1: every write has a read).
WRITE_READ_PAIRS: dict[str, str] = {
    "ensure_location": "list_locations",
    "ensure_group": "list_groups",
    "ensure_user": "list_users",
    "ensure_supplier": "list_suppliers",
    "ensure_category": "list_categories",
    "update_computer": "list_computers",
    "ensure_discrepancy_ticket": "list_discrepancy_tickets",
}
