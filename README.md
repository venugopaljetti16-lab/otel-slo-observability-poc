# OpenTelemetry SLO Observability Platform POC

**Contract Role:** Observability Engineer — QualityContracts / FinTech client
**Contract Type:** Outside IR35 | UK Remote

## Overview

End-to-end observability platform demonstrating OpenTelemetry trace pipelines,
SLO/error budget engineering, Prometheus alerting rule evaluation, and Grafana
dashboard generation — applied to FinTech microservices environments.

## Components

### 1. OTel Trace Pipeline (`otel_trace_pipeline.py`)
- **TraceIdGenerator** — deterministic trace/span ID generation
- **SamplerConfig** — head-based probability sampling with configurable rate
- **SpanSimulator** — realistic span generation with parent-child context propagation
- **OTLPExporter** — OTLP export simulation with batch limits
- **OTelTracePipeline** — end-to-end: generate → sample → export

### 2. SLO Engine (`slo_engine.py`)
- **SLOEngine** — SLI measurement, error budget calculation, burn-rate computation
- **MultiWindowAlert** — Google SRE multi-window burn-rate alerting (1h/6h/72h windows)
- Severity levels: PAGE (1h >14.4x, 6h >6x) and TICKET (72h >1x)

### 3. Prometheus Rules (`prometheus_rules.py`)
- **PromQLEvaluator** — alerting rule evaluation against metric samples
- **GrafanaDashboardBuilder** — SLO and infrastructure dashboard spec generation
- RED/USE metrics panels: availability, error budget, request rate, P99 latency

## Test Suite

32 tests covering all components.

```bash
pip install pytest
pytest test_observability_platform.py -v
```

## Architecture

```
Service Instrumentation (OpenTelemetry SDK)
        │
        ▼
┌─────────────────────────┐
│  OTel Trace Pipeline     │  Span generation, sampling, OTLP export
│  (otel_trace_pipeline)   │
└──────────┬──────────────┘
           │
           ▼
┌─────────────────────────┐
│  SLO Engine              │  SLI → error budget → burn-rate alerts
│  (slo_engine)            │  Crawl/Walk/Run maturity model
└──────────┬──────────────┘
           │
           ▼
┌─────────────────────────┐
│  Prometheus Rules        │  Alert evaluation + Grafana dashboard specs
│  (prometheus_rules)      │  RED/USE metrics, P99 latency panels
└─────────────────────────┘
```

## Relevance to Role

| JD Requirement | Demonstrated |
|---|---|
| OpenTelemetry instrumentation | `OTelTracePipeline`, OTLP export |
| Prometheus + PromQL alerting | `PromQLEvaluator`, `AlertRule` evaluation |
| SLO/SLI/error budget | `SLOEngine`, burn-rate calculation |
| Multi-window alerting | Google SRE 1h/6h/72h burn-rate alerts |
| Grafana dashboard development | `GrafanaDashboardBuilder`, RED/USE panels |
| Distributed tracing | Span context propagation, parent-child hierarchy |
| Sampling strategies | Head-based probability sampler |
| Python for observability tooling | Pure Python, modular, fully tested |
