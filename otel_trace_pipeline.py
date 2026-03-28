"""
OpenTelemetry trace pipeline simulation: span generation, context propagation,
OTLP export, and sampling decision logic.
"""

from __future__ import annotations
import random
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class SamplingDecision(Enum):
    RECORD_AND_SAMPLE = "record_and_sample"
    DROP = "drop"


@dataclass
class SpanContext:
    trace_id: str
    span_id: str
    trace_flags: int = 1  # 1 = sampled


@dataclass
class Span:
    name: str
    trace_id: str
    span_id: str
    parent_span_id: Optional[str]
    start_time_ns: int
    end_time_ns: int
    attributes: dict = field(default_factory=dict)
    status: str = "OK"       # OK, ERROR
    service_name: str = "unknown"

    @property
    def duration_ms(self) -> float:
        return (self.end_time_ns - self.start_time_ns) / 1_000_000

    @property
    def is_error(self) -> bool:
        return self.status == "ERROR"


@dataclass
class ExportResult:
    spans_exported: int
    spans_dropped: int
    export_duration_ms: float
    endpoint: str


class TraceIdGenerator:
    """Generates deterministic trace and span IDs."""

    def __init__(self, seed: int = 42):
        self._rng = random.Random(seed)

    def new_trace_id(self) -> str:
        return format(self._rng.getrandbits(128), "032x")

    def new_span_id(self) -> str:
        return format(self._rng.getrandbits(64), "016x")


class SamplerConfig:
    """Configurable sampler: head-based probability sampling."""

    def __init__(self, sample_rate: float = 1.0):
        if not 0.0 <= sample_rate <= 1.0:
            raise ValueError(f"sample_rate must be 0.0–1.0, got {sample_rate}")
        self.sample_rate = sample_rate

    def should_sample(self, trace_id: str) -> SamplingDecision:
        # Use first 8 hex chars of trace_id as a deterministic hash
        hash_val = int(trace_id[:8], 16) / 0xFFFFFFFF
        if hash_val <= self.sample_rate:
            return SamplingDecision.RECORD_AND_SAMPLE
        return SamplingDecision.DROP


class SpanSimulator:
    """Simulates OpenTelemetry span generation for a service."""

    def __init__(self, service_name: str, seed: int = 42):
        self.service_name = service_name
        self._gen = TraceIdGenerator(seed=seed)
        self._rng = random.Random(seed + 1)

    def generate_trace(
        self,
        operation: str,
        num_spans: int = 3,
        error_rate: float = 0.1,
    ) -> list[Span]:
        trace_id = self._gen.new_trace_id()
        root_span_id = self._gen.new_span_id()
        now_ns = int(time.time() * 1e9)

        spans = []
        parent_id = None

        for i in range(num_spans):
            span_id = self._gen.new_span_id() if i > 0 else root_span_id
            start = now_ns + i * 1_000_000
            duration_ns = int(self._rng.uniform(0.5, 50.0) * 1_000_000)
            is_error = self._rng.random() < error_rate
            spans.append(
                Span(
                    name=f"{operation}.step_{i}",
                    trace_id=trace_id,
                    span_id=span_id,
                    parent_span_id=parent_id,
                    start_time_ns=start,
                    end_time_ns=start + duration_ns,
                    attributes={
                        "http.method": "GET",
                        "http.route": f"/api/{operation}",
                        "service.name": self.service_name,
                    },
                    status="ERROR" if is_error else "OK",
                    service_name=self.service_name,
                )
            )
            parent_id = span_id

        return spans


class OTLPExporter:
    """Simulates OTLP span export to a collector endpoint."""

    def __init__(self, endpoint: str = "http://otel-collector:4317", max_batch: int = 100):
        self.endpoint = endpoint
        self.max_batch = max_batch
        self._exported: list[Span] = []

    def export(self, spans: list[Span]) -> ExportResult:
        accepted = spans[: self.max_batch]
        dropped = len(spans) - len(accepted)
        self._exported.extend(accepted)
        return ExportResult(
            spans_exported=len(accepted),
            spans_dropped=dropped,
            export_duration_ms=round(len(accepted) * 0.05, 3),
            endpoint=self.endpoint,
        )

    def get_exported_spans(self) -> list[Span]:
        return list(self._exported)

    def flush(self) -> int:
        count = len(self._exported)
        self._exported.clear()
        return count


class OTelTracePipeline:
    """End-to-end OTel trace pipeline: generate → sample → export."""

    def __init__(
        self,
        service_name: str,
        sample_rate: float = 1.0,
        exporter: Optional[OTLPExporter] = None,
        seed: int = 42,
    ):
        self.service_name = service_name
        self.sampler = SamplerConfig(sample_rate=sample_rate)
        self.exporter = exporter or OTLPExporter()
        self._simulator = SpanSimulator(service_name, seed=seed)

    def run_operation(
        self, operation: str, num_spans: int = 3, error_rate: float = 0.05
    ) -> Optional[ExportResult]:
        spans = self._simulator.generate_trace(operation, num_spans, error_rate)
        if not spans:
            return None
        decision = self.sampler.should_sample(spans[0].trace_id)
        if decision == SamplingDecision.DROP:
            return None
        return self.exporter.export(spans)
