"""
Test suite for the OpenTelemetry SLO Observability Platform POC.
"""

import pytest

from otel_trace_pipeline import (
    OTelTracePipeline,
    OTLPExporter,
    SamplerConfig,
    SamplingDecision,
    SpanSimulator,
    TraceIdGenerator,
)
from slo_engine import (
    AlertSeverity,
    ErrorBudget,
    MultiWindowAlert,
    SLIResult,
    SLOEngine,
)
from prometheus_rules import (
    AlertRule,
    GrafanaDashboardBuilder,
    PromQLEvaluator,
    RuleState,
)


# ===========================================================================
# TestOTelTracePipeline
# ===========================================================================

class TestOTelTracePipeline:

    def test_trace_id_generator_produces_32_hex(self):
        gen = TraceIdGenerator(seed=1)
        tid = gen.new_trace_id()
        assert len(tid) == 32
        assert all(c in "0123456789abcdef" for c in tid)

    def test_span_id_generator_produces_16_hex(self):
        gen = TraceIdGenerator(seed=1)
        sid = gen.new_span_id()
        assert len(sid) == 16

    def test_sampler_full_rate_always_samples(self):
        sampler = SamplerConfig(sample_rate=1.0)
        gen = TraceIdGenerator(seed=99)
        for _ in range(20):
            tid = gen.new_trace_id()
            assert sampler.should_sample(tid) == SamplingDecision.RECORD_AND_SAMPLE

    def test_sampler_zero_rate_always_drops(self):
        sampler = SamplerConfig(sample_rate=0.0)
        gen = TraceIdGenerator(seed=99)
        for _ in range(20):
            tid = gen.new_trace_id()
            assert sampler.should_sample(tid) == SamplingDecision.DROP

    def test_sampler_invalid_rate_raises(self):
        with pytest.raises(ValueError):
            SamplerConfig(sample_rate=1.5)

    def test_span_simulator_generates_correct_count(self):
        sim = SpanSimulator("test-service", seed=42)
        spans = sim.generate_trace("checkout", num_spans=5)
        assert len(spans) == 5

    def test_span_duration_positive(self):
        sim = SpanSimulator("test-service", seed=42)
        spans = sim.generate_trace("checkout", num_spans=3)
        for s in spans:
            assert s.duration_ms > 0

    def test_spans_share_trace_id(self):
        sim = SpanSimulator("svc", seed=42)
        spans = sim.generate_trace("op", num_spans=4)
        trace_ids = {s.trace_id for s in spans}
        assert len(trace_ids) == 1

    def test_root_span_has_no_parent(self):
        sim = SpanSimulator("svc", seed=42)
        spans = sim.generate_trace("op", num_spans=3)
        assert spans[0].parent_span_id is None

    def test_child_spans_have_parent(self):
        sim = SpanSimulator("svc", seed=42)
        spans = sim.generate_trace("op", num_spans=3)
        assert spans[1].parent_span_id is not None
        assert spans[2].parent_span_id is not None

    def test_otlp_exporter_counts_exported(self):
        exporter = OTLPExporter()
        sim = SpanSimulator("svc", seed=1)
        spans = sim.generate_trace("op", num_spans=5)
        result = exporter.export(spans)
        assert result.spans_exported == 5
        assert result.spans_dropped == 0

    def test_otlp_exporter_respects_max_batch(self):
        exporter = OTLPExporter(max_batch=3)
        sim = SpanSimulator("svc", seed=1)
        spans = sim.generate_trace("op", num_spans=10)
        result = exporter.export(spans)
        assert result.spans_exported == 3
        assert result.spans_dropped == 7

    def test_pipeline_runs_operation(self):
        pipeline = OTelTracePipeline("checkout-service", sample_rate=1.0, seed=42)
        result = pipeline.run_operation("payment", num_spans=3)
        assert result is not None
        assert result.spans_exported > 0

    def test_pipeline_drops_at_zero_rate(self):
        pipeline = OTelTracePipeline("svc", sample_rate=0.0, seed=42)
        results = [pipeline.run_operation("op") for _ in range(10)]
        assert all(r is None for r in results)


# ===========================================================================
# TestSLOEngine
# ===========================================================================

class TestSLOEngine:

    def test_sli_from_counts_correct_value(self):
        sli = SLIResult.from_counts("api", "availability", good=990, total=1000)
        assert abs(sli.sli_value - 0.99) < 1e-6

    def test_sli_zero_total_returns_zero(self):
        sli = SLIResult.from_counts("api", "availability", good=0, total=0)
        assert sli.sli_value == 0.0

    def test_error_budget_remaining_high_sli(self):
        engine = SLOEngine()
        sli = SLIResult.from_counts("api", "avail", good=9999, total=10000)
        budget = engine.calculate_error_budget(sli, slo_target=0.999)
        assert budget.budget_remaining_pct > 0.0
        assert not budget.is_exhausted

    def test_error_budget_exhausted_below_slo(self):
        engine = SLOEngine()
        sli = SLIResult.from_counts("api", "avail", good=900, total=1000)
        budget = engine.calculate_error_budget(sli, slo_target=0.999)
        assert budget.is_exhausted
        assert budget.budget_consumed_pct >= 1.0

    def test_error_budget_consumed_plus_remaining_approx_one(self):
        engine = SLOEngine()
        sli = SLIResult.from_counts("api", "avail", good=9990, total=10000)
        budget = engine.calculate_error_budget(sli, slo_target=0.999)
        total = budget.budget_remaining_pct + budget.budget_consumed_pct
        assert abs(total - 1.0) < 1e-4

    def test_burn_rate_healthy(self):
        engine = SLOEngine()
        sli = SLIResult.from_counts("api", "avail", good=9999, total=10000)
        rate = engine.calculate_burn_rate(sli, slo_target=0.999, window_hours=1.0)
        assert rate >= 0.0

    def test_multi_window_no_alert_healthy(self):
        engine = SLOEngine()
        # Perfect SLI (0% error rate) — burn rate is 0 across all windows
        sli_good = SLIResult.from_counts("api", "avail", good=10000, total=10000)
        result = engine.multi_window_alert("api", "availability", sli_good, sli_good, 0.999)
        assert result.highest_severity == AlertSeverity.NONE
        assert not result.any_firing

    def test_multi_window_fires_on_bad_sli(self):
        engine = SLOEngine()
        sli_bad = SLIResult.from_counts("api", "avail", good=50, total=1000)
        result = engine.multi_window_alert("api", "availability", sli_bad, sli_bad, 0.999)
        assert result.any_firing
        assert result.highest_severity == AlertSeverity.PAGE

    def test_multi_window_has_three_alerts(self):
        engine = SLOEngine()
        sli = SLIResult.from_counts("svc", "avail", good=9990, total=10000)
        result = engine.multi_window_alert("svc", "avail", sli, sli, 0.999)
        assert len(result.alerts) == 3


# ===========================================================================
# TestPrometheusRules
# ===========================================================================

class TestPrometheusRules:

    def _make_rule(self, name: str = "HighErrorRate", severity: str = "critical") -> AlertRule:
        return AlertRule(
            name=name,
            expr='sum(rate(errors[5m])) / sum(rate(requests[5m])) > 0.01',
            for_duration_s=60.0,
            severity=severity,
        )

    def test_rule_fires_when_above_threshold(self):
        evaluator = PromQLEvaluator()
        rule = self._make_rule()
        result = evaluator.evaluate_threshold_rule(rule, metric_value=0.05, threshold=0.01)
        assert result.state == RuleState.FIRING

    def test_rule_inactive_when_below_threshold(self):
        evaluator = PromQLEvaluator()
        rule = self._make_rule()
        result = evaluator.evaluate_threshold_rule(rule, metric_value=0.005, threshold=0.01)
        assert result.state == RuleState.INACTIVE

    def test_batch_evaluate_returns_correct_count(self):
        evaluator = PromQLEvaluator()
        rules = [(self._make_rule(f"rule_{i}"), 0.05, 0.01) for i in range(5)]
        results = evaluator.batch_evaluate(rules)
        assert len(results) == 5

    def test_firing_result_has_message(self):
        evaluator = PromQLEvaluator()
        rule = self._make_rule()
        result = evaluator.evaluate_threshold_rule(rule, 0.05, 0.01)
        assert len(result.message) > 0

    def test_grafana_slo_dashboard_has_panels(self):
        builder = GrafanaDashboardBuilder()
        dashboard = builder.build_slo_dashboard("checkout-service", slo_target=0.999)
        assert len(dashboard.panels) >= 4

    def test_grafana_dashboard_uid_non_empty(self):
        builder = GrafanaDashboardBuilder()
        dashboard = builder.build_slo_dashboard("api")
        assert len(dashboard.uid) > 0

    def test_grafana_infra_dashboard_has_panels(self):
        builder = GrafanaDashboardBuilder()
        dashboard = builder.build_infrastructure_dashboard("prod-cluster")
        assert len(dashboard.panels) >= 3

    def test_grafana_dashboard_tags_include_slo(self):
        builder = GrafanaDashboardBuilder()
        dashboard = builder.build_slo_dashboard("payment-service")
        assert "slo" in dashboard.tags

    def test_all_slo_panels_have_promql(self):
        builder = GrafanaDashboardBuilder()
        dashboard = builder.build_slo_dashboard("svc")
        for panel in dashboard.panels:
            assert len(panel.promql) > 0
            assert len(panel.title) > 0
