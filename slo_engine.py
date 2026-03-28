"""
SLO/SLI/Error Budget engine: SLI measurement, burn-rate calculation,
multi-window alerting policies.
"""

from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from typing import Optional


class AlertSeverity(Enum):
    PAGE = "page"
    TICKET = "ticket"
    NONE = "none"


@dataclass
class SLIResult:
    service: str
    sli_name: str
    good_events: int
    total_events: int
    sli_value: float        # 0.0–1.0 (good / total)

    @classmethod
    def from_counts(cls, service: str, sli_name: str, good: int, total: int) -> "SLIResult":
        val = round(good / total, 6) if total > 0 else 0.0
        return cls(service=service, sli_name=sli_name, good_events=good,
                   total_events=total, sli_value=val)


@dataclass
class ErrorBudget:
    slo_target: float       # e.g. 0.999
    sli_value: float
    budget_remaining_pct: float     # 0.0–1.0
    budget_consumed_pct: float      # 0.0–1.0
    is_exhausted: bool


@dataclass
class BurnRateAlert:
    window_hours: float
    burn_rate: float
    threshold: float
    severity: AlertSeverity
    is_firing: bool
    message: str


@dataclass
class MultiWindowAlert:
    service: str
    slo_name: str
    alerts: list[BurnRateAlert]
    any_firing: bool
    highest_severity: AlertSeverity


class SLOEngine:
    """SLO/SLI measurement, error budget accounting, and burn-rate alerting."""

    def calculate_error_budget(
        self, sli: SLIResult, slo_target: float
    ) -> ErrorBudget:
        error_budget_total = 1.0 - slo_target           # e.g. 0.001 for 99.9%
        actual_error_rate = 1.0 - sli.sli_value
        consumed = actual_error_rate / error_budget_total if error_budget_total > 0 else 1.0
        consumed = min(1.0, max(0.0, consumed))
        remaining = 1.0 - consumed
        return ErrorBudget(
            slo_target=slo_target,
            sli_value=sli.sli_value,
            budget_remaining_pct=round(remaining, 6),
            budget_consumed_pct=round(consumed, 6),
            is_exhausted=consumed >= 1.0,
        )

    def calculate_burn_rate(
        self,
        sli: SLIResult,
        slo_target: float,
        window_hours: float = 1.0,
        total_window_hours: float = 720.0,  # 30 days
    ) -> float:
        """Burn rate = (error rate in window) / (total error budget)."""
        error_budget = 1.0 - slo_target
        if error_budget <= 0:
            return 0.0
        error_rate = 1.0 - sli.sli_value
        # Normalise burn rate relative to the budget window
        burn = (error_rate / error_budget) * (total_window_hours / window_hours)
        return round(max(0.0, burn), 4)

    def multi_window_alert(
        self,
        service: str,
        slo_name: str,
        sli_short: SLIResult,
        sli_long: SLIResult,
        slo_target: float = 0.999,
    ) -> MultiWindowAlert:
        """
        Google SRE multi-window burn-rate alerting:
        - 1h window: burn > 14.4 → PAGE
        - 6h window: burn > 6   → PAGE
        - 72h window: burn > 1  → TICKET
        """
        windows = [
            (1.0,  sli_short, 14.4, AlertSeverity.PAGE),
            (6.0,  sli_short, 6.0,  AlertSeverity.PAGE),
            (72.0, sli_long,  1.0,  AlertSeverity.TICKET),
        ]
        alerts = []
        for hours, sli, threshold, severity in windows:
            rate = self.calculate_burn_rate(sli, slo_target, hours)
            firing = rate > threshold
            alerts.append(
                BurnRateAlert(
                    window_hours=hours,
                    burn_rate=rate,
                    threshold=threshold,
                    severity=severity,
                    is_firing=firing,
                    message=(
                        f"{service}: {slo_name} burn rate {rate:.2f}x > {threshold}x "
                        f"over {hours}h window — {severity.value.upper()}"
                        if firing else
                        f"{service}: {slo_name} burn rate {rate:.2f}x OK (< {threshold}x)"
                    ),
                )
            )
        any_firing = any(a.is_firing for a in alerts)
        severities = [a.severity for a in alerts if a.is_firing]
        highest = (
            AlertSeverity.PAGE
            if AlertSeverity.PAGE in severities
            else (AlertSeverity.TICKET if severities else AlertSeverity.NONE)
        )
        return MultiWindowAlert(
            service=service,
            slo_name=slo_name,
            alerts=alerts,
            any_firing=any_firing,
            highest_severity=highest,
        )
