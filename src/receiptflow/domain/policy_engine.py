"""Expense policy routing engine deciding Straight-Through Processing or escalation tier."""

from dataclasses import dataclass
from decimal import Decimal

from receiptflow.domain.enums import RiskFlag

_HIGH_SEVERITY_DUPLICATE_FLAGS: frozenset[RiskFlag] = frozenset(
    {
        RiskFlag.DUPLICATE_IMAGE,
        RiskFlag.DUPLICATE_VISUAL_DHASH,
        RiskFlag.DUPLICATE_SEMANTIC_RECEIPT,
    }
)


@dataclass(frozen=True)
class ExpensePolicyConfig:
    """Configurable monetary thresholds governing automated approval routing."""

    auto_approve_enabled: bool = False
    auto_approve_limit_vnd: Decimal = Decimal("200000")
    tier1_approval_limit_vnd: Decimal = Decimal("5000000")
    prespend_budget_tolerance_ratio: Decimal = Decimal("0.05")


@dataclass(frozen=True)
class PolicyRoutingVerdict:
    """Policy evaluation decision guiding case status plus reviewer tier."""

    should_auto_approve: bool
    required_approval_tier: int
    policy_flags: tuple[RiskFlag, ...]


class ExpensePolicyEngine:
    """Evaluates extracted receipt evidence against corporate financial thresholds."""

    def __init__(self, config: ExpensePolicyConfig) -> None:
        self._cfg = config

    def evaluate(
        self,
        *,
        base_total_cost_vnd: Decimal | None,
        risk_flags: tuple[RiskFlag, ...],
        has_grounded_evidence: bool,
        seller_present: bool,
        timestamp_present: bool,
        approved_report_budget_vnd: Decimal | None = None,
        report_spent_so_far_vnd: Decimal = Decimal("0"),
    ) -> PolicyRoutingVerdict:
        """Return Straight-Through Processing decision alongside escalation tier."""
        extra_flags: list[RiskFlag] = []
        tier = 1

        if (
            base_total_cost_vnd is not None
            and base_total_cost_vnd > self._cfg.tier1_approval_limit_vnd
        ):
            tier = 2
            extra_flags.append(RiskFlag.POLICY_LIMIT_EXCEEDED)

        if (
            base_total_cost_vnd is not None
            and approved_report_budget_vnd is not None
            and approved_report_budget_vnd > Decimal("0")
        ):
            ceiling = approved_report_budget_vnd * (
                Decimal("1") + self._cfg.prespend_budget_tolerance_ratio
            )
            if (report_spent_so_far_vnd + base_total_cost_vnd) > ceiling:
                tier = 2
                extra_flags.append(RiskFlag.OVER_APPROVED_BUDGET)

        if any(flag in _HIGH_SEVERITY_DUPLICATE_FLAGS for flag in risk_flags):
            tier = 2

        can_stp = (
            self._cfg.auto_approve_enabled
            and not risk_flags
            and not extra_flags
            and has_grounded_evidence
            and seller_present
            and timestamp_present
            and base_total_cost_vnd is not None
            and Decimal("0") < base_total_cost_vnd <= self._cfg.auto_approve_limit_vnd
        )
        return PolicyRoutingVerdict(
            should_auto_approve=can_stp,
            required_approval_tier=tier,
            policy_flags=tuple(extra_flags),
        )
