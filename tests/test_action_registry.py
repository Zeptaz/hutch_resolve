"""The action registry is the single source of truth for proposal action types."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

from backend.resolve import actions
from backend.resolve.conversation.dto import CONTRACT_ACTION_TYPES, ActionType

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = ROOT / "backend" / "resolve" / "migrations" / "versions"


def _latest_action_check() -> str:
    found = None
    for path in sorted(VERSIONS.glob("0*.py")):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        if getattr(module, "ACTION_CHECK", None):
            found = module.ACTION_CHECK
    assert found, "no migration declares ACTION_CHECK"
    return found


def test_enum_contract_tuple_and_registry_agree() -> None:
    assert [member.value for member in ActionType] == list(actions.ACTION_TYPES)
    assert [member.value for member in CONTRACT_ACTION_TYPES] == list(actions.ACTION_TYPES)


def test_database_constraint_matches_registry() -> None:
    assert set(re.findall(r"'([A-Z_]+)'", _latest_action_check())) == set(actions.ACTION_TYPES)


def test_openapi_action_enums_match_registry() -> None:
    openapi = json.loads((ROOT / "docs" / "contracts" / "openapi.json").read_text(encoding="utf-8"))
    enums: list[list[str]] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            values = node.get("enum")
            if isinstance(values, list) and "DEACTIVATE_VAS" in values:
                enums.append(values)
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(openapi)
    assert enums and all(set(values) == set(actions.ACTION_TYPES) for values in enums)


def test_every_action_has_a_provider_operation_and_consequence_source() -> None:
    for spec in actions.ACTIONS:
        assert spec.provider and spec.operation
        assert spec.confirm_modes <= {"screen", "dtmf"} and spec.confirm_modes
        assert spec.requires_terms or "{label}" in spec.consequence_template


def test_catalogue_actions_cannot_be_proposed_from_an_investigation() -> None:
    assert "ACTIVATE_PACKAGE" not in actions.investigation_actions()
    assert "RESET_RETAILER_PIN" not in actions.investigation_actions()
