"""
Prometheus alerting rule evaluation engine and Grafana dashboard spec generator.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class RuleState(Enum):
    INACTIVE = "inactive"
    PENDING = "pending"
    FIRING = "firing"


@dataclass
class MetricSample:
    metric_name: str
    labels: dict
    value: float
    timestamp_s: float


@dataclass
class AlertRule:
    name: str
    expr: str               # PromQL expression (descriptive)
    for_duration_s: float   # pending period before firing
    severity: str           # "critical", "warning", "info"
    annotations: dict = field(default_factory=dict)


@dataclass
class AlertEvalResult:
    rule_name: str
    state: RuleState
    value: float
    threshold: float
    severity: str
    message: str


@dataclass
class DashboardPanel:
    title: str
    panel_type: str         # "graph", "stat", "gauge", "table"
    promql: str
    unit: str
    thresholds: list[float] = field(default_factory=list)


@dataclass
class GrafanaDashboard:
    title: str
    uid: str
    panels: list[DashboardPanel]
    tags: list[str] = field(default_factory=list)


class PromQLEvaluator:
    """Evaluates simplified Prometheus alerting rules against metric samples."""

    def evaluate_threshold_rule(
        self,
        rule: AlertRule,
        metric_value: float,
        threshold: float,
        operator: str = ">",
    ) -> AlertEvalResult:
        ops = {">": lambda v, t: v > t, ">=": lambda v, t: v >= t,
               "<": lambda v, t: v < t, "<=": lambda v, t: v <= t}
        is_firing = ops.get(operator, lambda v, t: v > t)(metric_value, threshold)
        state = RuleState.FIRING if is_firing else RuleState.INACTIVE
        msg = (
            f"ALERT {rule.name}: value={metric_value:.4f} {operator} threshold={threshold} "
            f"[{rule.severity.upper()}]"
            if is_firing else
            f"OK {rule.name}: value={metric_value:.4f} within bounds"
        )
        return AlertEvalResult(
            rule_name=rule.name,
            state=state,
            value=metric_value,
            threshold=threshold,
            severity=rule.severity,
            message=msg,
        )

    def evaluate_rate_rule(
        self, rule: AlertRule, rate_per_second: float, threshold: float
    ) -> AlertEvalResult:
        return self.evaluate_threshold_rule(rule, rate_per_second, threshold)

    def batch_evaluate(
        self, rules_and_values: list[tuple[AlertRule, float, float]]
    ) -> list[AlertEvalResult]:
        return [
            self.evaluate_threshold_rule(rule, value, threshold)
            for rule, value, threshold in rules_and_values
        ]


class GrafanaDashboardBuilder:
    """Builds Grafana dashboard specifications from SLO/SLI config."""

    def build_slo_dashboard(
        self, service: str, slo_target: float = 0.999
    ) -> GrafanaDashboard:
        slo_pct = slo_target * 100
        panels = [
            DashboardPanel(
                title=f"{service} — Availability (SLI)",
                panel_type="stat",
                promql=f'sum(rate(http_requests_total{{service="{service}",status!~"5.."}}[5m])) / sum(rate(http_requests_total{{service="{service}"}}[5m]))',
                unit="percentunit",
                thresholds=[slo_target * 0.99, slo_target],
            ),
            DashboardPanel(
                title=f"{service} — Error Budget Remaining",
                panel_type="gauge",
                promql=f'1 - (1 - slo:sli_value{{service="{service}"}}) / (1 - {slo_target})',
                unit="percentunit",
                thresholds=[0.0, 0.25, 0.50],
            ),
            DashboardPanel(
                title=f"{service} — Request Rate (RED)",
                panel_type="graph",
                promql=f'sum(rate(http_requests_total{{service="{service}"}}[5m]))',
                unit="reqps",
            ),
            DashboardPanel(
                title=f"{service} — P99 Latency",
                panel_type="graph",
                promql=f'histogram_quantile(0.99, sum(rate(http_request_duration_seconds_bucket{{service="{service}"}}[5m])) by (le))',
                unit="s",
                thresholds=[0.5, 1.0],
            ),
            DashboardPanel(
                title=f"{service} — Error Rate",
                panel_type="graph",
                promql=f'sum(rate(http_requests_total{{service="{service}",status=~"5.."}}[5m])) / sum(rate(http_requests_total{{service="{service}"}}[5m]))',
                unit="percentunit",
            ),
        ]
        return GrafanaDashboard(
            title=f"{service} — SLO Dashboard",
            uid=f"slo-{service.lower().replace(' ', '-')}",
            panels=panels,
            tags=["slo", "sli", service.lower(), "observability"],
        )

    def build_infrastructure_dashboard(self, cluster: str) -> GrafanaDashboard:
        panels = [
            DashboardPanel(
                title="Node CPU Usage",
                panel_type="graph",
                promql='100 - (avg by(node) (rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)',
                unit="percent",
                thresholds=[70.0, 90.0],
            ),
            DashboardPanel(
                title="Node Memory Utilisation",
                panel_type="gauge",
                promql="(node_memory_MemTotal_bytes - node_memory_MemAvailable_bytes) / node_memory_MemTotal_bytes",
                unit="percentunit",
                thresholds=[0.70, 0.90],
            ),
            DashboardPanel(
                title="Pod Restarts",
                panel_type="table",
                promql=f'sum by(pod, namespace) (kube_pod_container_status_restarts_total{{cluster="{cluster}"}})',
                unit="short",
            ),
        ]
        return GrafanaDashboard(
            title=f"{cluster} — Infrastructure Dashboard",
            uid=f"infra-{cluster.lower()}",
            panels=panels,
            tags=["kubernetes", "infrastructure", cluster.lower()],
        )
