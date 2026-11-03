"""Single registry of the account-changing actions Resolve may propose.

Every allow-list in the API, DTOs, facade, worker and templates is derived from
``ACTIONS``. Adding an action means adding one ``ActionSpec`` here, a writer
branch for its provider operation, an Alembic revision that widens the
``action_proposals_action_type_check`` constraint, and the OpenAPI enum value.
``tests/test_action_registry.py`` fails if any of those drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# How a customer may confirm a proposal. ``screen`` is the existing button
# confirmation in chat or the browser call UI; ``dtmf`` is a keypad press on a
# phone call, captured by the telephony gateway (never by the language model).
ConfirmMode = Literal["screen", "dtmf"]


@dataclass(frozen=True, slots=True)
class ActionSpec:
    action_type: str
    provider: str
    operation: str
    label_en: str
    # ``investigation``: offered from a complaint investigation's eligible actions.
    # ``catalogue``: created by a dedicated Resolve flow (package selection, PIN reset).
    source: Literal["investigation", "catalogue"]
    confirm_modes: frozenset[str]
    # Name of the boolean Settings attribute that must be true, or None if always on.
    feature_flag: str | None = None
    # Only an escalation may carry a free-text reason for the human reviewer.
    allows_escalation_reason: bool = False
    # Proposal must carry structured terms (price, validity) shown before consent.
    requires_terms: bool = False
    # Template for the consequences sentence; ``{label}`` is the target label.
    consequence_template: str = ""


ACTIONS: tuple[ActionSpec, ...] = (
    ActionSpec("DEACTIVATE_VAS", "vas", "deactivate", "stop future renewals", "investigation",
               frozenset({"screen", "dtmf"}),
               consequence_template="Stop future renewals for {label}; past charges remain under investigation."),
    ActionSpec("SEND_SETTINGS_INSTRUCTIONS", "messaging", "send_settings", "send settings instructions", "investigation",
               frozenset({"screen", "dtmf"}),
               consequence_template="Send setup instructions for {label}; this will not change network service."),
    ActionSpec("CREATE_REVIEW_TICKET", "crm", "create_ticket", "send this to our review team", "investigation",
               frozenset({"screen", "dtmf"}), allows_escalation_reason=True,
               consequence_template="Create a human review request for {label}; no account change is made now."),
    ActionSpec("ACTIVATE_PACKAGE", "package", "activate", "activate the package", "catalogue",
               frozenset({"screen", "dtmf"}), feature_flag="package_activation_enabled", requires_terms=True),
    ActionSpec("RESET_RETAILER_PIN", "retail", "reset_pin", "reset your wallet PIN", "catalogue",
               frozenset({"dtmf", "screen"}), feature_flag="retail_enabled",
               consequence_template=("Reset the wallet PIN for {label}. A new PIN is sent by SMS to the registered "
                                     "number only; the old PIN stops working immediately.")),
)

ACTION_TYPES: tuple[str, ...] = tuple(spec.action_type for spec in ACTIONS)
_BY_TYPE = {spec.action_type: spec for spec in ACTIONS}

# ``Literal`` built from the registry so every Pydantic contract uses one closed list.
ActionTypeName = Literal[ACTION_TYPES]  # type: ignore[valid-type]


def get(action_type: str) -> ActionSpec:
    try:
        return _BY_TYPE[action_type]
    except KeyError:
        raise KeyError(f"unknown action type {action_type!r}") from None


def is_known(action_type: str) -> bool:
    return action_type in _BY_TYPE


def investigation_actions() -> frozenset[str]:
    return frozenset(spec.action_type for spec in ACTIONS if spec.source == "investigation")


def provider_operation(action_type: str) -> tuple[str, str]:
    spec = get(action_type)
    return spec.provider, spec.operation


def consequence(action_type: str, label: str) -> str:
    spec = get(action_type)
    if not spec.consequence_template:
        raise ValueError(f"{action_type} builds its consequences from structured terms")
    return spec.consequence_template.format(label=label)


def check_constraint_sql() -> str:
    """The CHECK body the latest Alembic revision must install (compared in tests)."""
    values = ",".join(f"'{name}'" for name in ACTION_TYPES)
    return f"action_type IN ({values})"
