"""Observability Stack — Structured logging and metrics for Daemon.

Provides:
- Structured JSON logging via structlog
- Prometheus metrics exposition (/metrics endpoint)
- Integration with existing logging setup
"""
from __future__ import annotations
import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

# Optional dependencies - gracefully degrade if not installed
try:
    import structlog
    _STRUCTLOG_AVAILABLE = True
except ImportError:
    _STRUCTLOG_AVAILABLE = False

try:
    from prometheus_client import Counter, Gauge, Histogram, generate_latest, CollectorRegistry, CONTENT_TYPE_LATEST
    _PROMETHEUS_AVAILABLE = True
except ImportError:
    _PROMETHEUS_AVAILABLE = False

logger = logging.getLogger(__name__)

# Global state
_metrics_registry: Optional["CollectorRegistry"] = None


@dataclass
class RequestTiming:
    """Typed lifecycle timing shared by UI and one-shot provider workers."""

    correlation_id: str
    started_at: float = field(default_factory=time.monotonic)
    queued_at: float = field(default_factory=time.monotonic)
    marks: dict[str, float] = field(default_factory=dict)

    def mark(self, phase: str) -> float:
        elapsed = time.monotonic() - self.started_at
        self.marks[phase] = elapsed
        return elapsed

    def duration(self, phase: str) -> float:
        return max(0.0, self.marks.get(phase, 0.0))


# =============================================================================
# Structured Logging (structlog)
# =============================================================================

def setup_structured_logging(
    level: int = logging.INFO,
    json_output: bool = True,
    add_timestamp: bool = True,
) -> None:
    """Configure structlog for structured JSON logging.

    Call this early in main() before other logging setup.
    """
    if not _STRUCTLOG_AVAILABLE:
        logger.warning("structlog not available, falling back to stdlib logging")
        return

    processors = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if add_timestamp:
        processors.append(structlog.processors.TimeStamper(fmt="iso"))

    if json_output:
        processors.append(structlog.processors.JSONRenderer())
    else:
        processors.append(structlog.dev.ConsoleRenderer())

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Also configure stdlib logging to use structlog
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
    )


# =============================================================================
# Prometheus Metrics
# =============================================================================

class DaemonMetrics:
    """Prometheus metrics for Daemon observability."""

    def __init__(self, registry: Optional["CollectorRegistry"] = None):
        self._registry = registry or CollectorRegistry()
        self._started_at = time.time()

        # System metrics
        self.uptime_seconds = Gauge(
            "daemon_uptime_seconds",
            "Daemon uptime in seconds",
            registry=self._registry,
        )

        # FSM metrics
        self.fsm_state = Gauge(
            "daemon_fsm_state",
            "Current FSM state (1=active, 0=inactive)",
            ["state"],
            registry=self._registry,
        )
        self.fsm_transitions_total = Counter(
            "daemon_fsm_transitions_total",
            "Total FSM state transitions",
            ["from_state", "to_state"],
            registry=self._registry,
        )

        # Emotion metrics
        self.current_emotion = Gauge(
            "daemon_current_emotion",
            "Current emotion (1=active, 0=inactive)",
            ["emotion"],
            registry=self._registry,
        )
        self.emotion_shifts_total = Counter(
            "daemon_emotion_shifts_total",
            "Total emotion shifts",
            ["from_emotion", "to_emotion"],
            registry=self._registry,
        )

        # LLM metrics
        self.llm_requests_total = Counter(
            "daemon_llm_requests_total",
            "Total LLM requests",
            ["type", "status"],  # type: user/autonomous/refill, status: success/error/timeout
            registry=self._registry,
        )
        self.llm_request_duration_seconds = Histogram(
            "daemon_llm_request_duration_seconds",
            "LLM request duration in seconds",
            ["type"],
            registry=self._registry,
        )
        self.llm_tokens_total = Counter(
            "daemon_llm_tokens_total",
            "Total LLM tokens (prompt + completion)",
            ["type"],
            registry=self._registry,
        )
        self.e2e_phase_seconds = Histogram(
            "daemon_e2e_phase_seconds",
            "End-to-end request phase duration",
            ["phase", "request_type", "provider"],
            registry=self._registry,
        )
        self.llm_fallback_total = Counter(
            "daemon_llm_fallback_total",
            "LLM fallback outcomes by reason",
            ["provider", "reason"],
            registry=self._registry,
        )
        self.request_in_flight = Gauge(
            "daemon_request_in_flight",
            "Current chatbot requests in flight",
            registry=self._registry,
        )
        self.request_queue_depth = Gauge(
            "daemon_request_queue_depth",
            "Current chatbot request queue depth",
            ["request_type"],
            registry=self._registry,
        )
        self.provider_health = Gauge(
            "daemon_provider_health",
            "Provider availability (1=available, 0=unavailable)",
            ["provider"],
            registry=self._registry,
        )
        self.cache_hits_total = Counter(
            "daemon_cache_hits_total",
            "Responses served from local/cache fast paths",
            ["cache"],
            registry=self._registry,
        )
        self.local_route_total = Counter(
            "daemon_local_route_total",
            "Interactive requests resolved by local fast-path or delegated",
            ["source", "status"],
            registry=self._registry,
        )
        self.request_cancellations_total = Counter(
            "daemon_request_cancellations_total",
            "Requests cancelled before completion",
            ["request_type"],
            registry=self._registry,
        )
        self.request_visible_latency_seconds = Histogram(
            "daemon_request_visible_latency_seconds",
            "Latency until first user-visible response event",
            ["request_type", "provider"],
            registry=self._registry,
        )
        self.request_throughput_total = Counter(
            "daemon_request_throughput_total",
            "Completed chatbot requests",
            ["request_type", "status"],
            registry=self._registry,
        )

        # Event stream metrics
        self.event_stream_state = Gauge(
            "daemon_event_stream_state",
            "Event stream state (0=offline, 1=online)",
            registry=self._registry,
        )
        self.event_stream_retries_total = Counter(
            "daemon_event_stream_retries_total",
            "Total event stream connection retries",
            registry=self._registry,
        )

        # Boredom metrics
        self.boredom_fires_total = Counter(
            "daemon_boredom_fires_total",
            "Total boredom trigger fires",
            registry=self._registry,
        )

        # LLM quota metrics
        self.llm_quota_errors_total = Counter(
            "daemon_llm_quota_errors_total",
            "Total LLM quota errors",
            registry=self._registry,
        )

        # MCP metrics
        self.mcp_tool_calls_total = Counter(
            "daemon_mcp_tool_calls_total",
            "Total MCP tool calls",
            ["tool", "status"],  # status: allowed/blocked/error
            registry=self._registry,
        )
        self.mcp_tool_duration_seconds = Histogram(
            "daemon_mcp_tool_duration_seconds",
            "MCP tool execution duration",
            ["tool"],
            registry=self._registry,
        )

        # Memory metrics
        self.memory_facts_total = Gauge(
            "daemon_memory_facts_total",
            "Total memory facts stored",
            registry=self._registry,
        )
        self.memory_sync_total = Counter(
            "daemon_memory_sync_total",
            "Total memory sync operations",
            ["direction", "status"],  # direction: to_local/from_local, status: success/failed
            registry=self._registry,
        )

        # Autonomous behavior metrics
        self.autonomous_triggers_total = Counter(
            "daemon_autonomous_triggers_total",
            "Total autonomous behavior triggers",
            ["mode", "status"],  # mode: chat/joke/boredom/refill, status: fired/blocked
            registry=self._registry,
        )
        self.thought_pool_size = Gauge(
            "daemon_thought_pool_size",
            "Current thought pool size",
            ["type"],  # typing_reaction, observation, intel_roast, idle_thought
            registry=self._registry,
        )

        # APM metrics
        self.current_apm = Gauge(
            "daemon_current_apm",
            "Current actions per minute",
            registry=self._registry,
        )

        # Health metrics
        self.health_check_status = Gauge(
            "daemon_health_check_status",
            "Health check status (1=healthy, 0=unhealthy)",
            ["component"],  # component: opencode, mcp
            registry=self._registry,
        )

    def get_registry(self) -> "CollectorRegistry":
        return self._registry

    def metrics_endpoint(self) -> bytes:
        """Generate Prometheus metrics output for /metrics endpoint."""
        self.uptime_seconds.set(time.time() - self._started_at)
        return generate_latest(self._registry)


# Global metrics instance
_metrics: Optional[DaemonMetrics] = None


def init_metrics(registry: Optional["CollectorRegistry"] = None) -> DaemonMetrics:
    """Initialize global metrics instance."""
    global _metrics
    _metrics = DaemonMetrics(registry)
    return _metrics


def get_metrics() -> Optional[DaemonMetrics]:
    return _metrics


# =============================================================================
# Convenience & Integration
# =============================================================================

def init_observability(
    log_level: int = logging.INFO,
    json_logs: bool = True,
    enable_metrics: bool = True,
) -> Dict[str, Any]:
    """Initialize all observability components.

    Returns dict with initialized components.
    """
    results = {}

    # 1. Structured logging
    if _STRUCTLOG_AVAILABLE:
        setup_structured_logging(level=log_level, json_output=json_logs)
        results["structured_logging"] = True
    else:
        results["structured_logging"] = False
        logger.warning("structlog not installed, skipping structured logging")

    # 2. Metrics
    if enable_metrics and _PROMETHEUS_AVAILABLE:
        metrics = init_metrics()
        results["metrics"] = metrics
    else:
        results["metrics"] = None
        if not _PROMETHEUS_AVAILABLE:
            logger.warning("prometheus-client not installed, skipping metrics")

    return results


def record_llm_request(
    request_type: str,
    duration_seconds: float,
    success: bool,
    tokens: int = 0,
) -> None:
    """Record LLM request metrics."""
    if _metrics:
        status = "success" if success else "error"
        _metrics.llm_requests_total.labels(type=request_type, status=status).inc()
        _metrics.llm_request_duration_seconds.labels(type=request_type).observe(duration_seconds)
        if tokens:
            _metrics.llm_tokens_total.labels(type=request_type).inc(tokens)
        _metrics.request_throughput_total.labels(
            request_type=request_type, status=status,
        ).inc()


def update_request_in_flight(value: int) -> None:
    if _metrics:
        _metrics.request_in_flight.set(max(0, value))


def update_request_queue_depth(request_type: str, value: int) -> None:
    if _metrics:
        _metrics.request_queue_depth.labels(request_type=request_type).set(max(0, value))


def update_provider_health(provider: str, healthy: bool) -> None:
    if _metrics:
        _metrics.provider_health.labels(provider=provider).set(1 if healthy else 0)


def update_event_stream_state(online: bool) -> None:
    if _metrics:
        _metrics.event_stream_state.set(1 if online else 0)


def record_event_stream_retry() -> None:
    if _metrics:
        _metrics.event_stream_retries_total.inc()


def record_boredom_fire() -> None:
    if _metrics:
        _metrics.boredom_fires_total.inc()


def record_llm_quota_error() -> None:
    if _metrics:
        _metrics.llm_quota_errors_total.inc()


def record_cache_hit(cache: str) -> None:
    if _metrics:
        _metrics.cache_hits_total.labels(cache=cache).inc()


def record_local_route(source: str, status: str) -> None:
    if _metrics:
        _metrics.local_route_total.labels(source=source, status=status).inc()


def record_request_cancellation(request_type: str) -> None:
    if _metrics:
        _metrics.request_cancellations_total.labels(request_type=request_type).inc()


def record_visible_latency(
    duration_seconds: float, request_type: str, provider: str,
) -> None:
    if _metrics:
        _metrics.request_visible_latency_seconds.labels(
            request_type=request_type, provider=provider,
        ).observe(max(0.0, duration_seconds))


def record_request_phase(timing: RequestTiming, phase: str, request_type: str,
                         provider: str) -> None:
    """Record one marked E2E phase without putting high-cardinality IDs in labels."""
    if _metrics and phase in timing.marks:
        logger.debug(
            "e2e_latency phase=%s duration_seconds=%.6f correlation_id=%s request_type=%s provider=%s",
            phase, timing.duration(phase), timing.correlation_id, request_type, provider,
        )
        _metrics.e2e_phase_seconds.labels(
            phase=phase, request_type=request_type, provider=provider,
        ).observe(timing.duration(phase))


def record_stage_duration(phase: str, duration_seconds: float,
                          request_type: str = "context",
                          provider: str = "na") -> None:
    if _metrics:
        _metrics.e2e_phase_seconds.labels(
            phase=phase, request_type=request_type, provider=provider,
        ).observe(max(0.0, duration_seconds))


def record_llm_fallback(provider: str, reason: str) -> None:
    if _metrics:
        _metrics.llm_fallback_total.labels(
            provider=provider, reason=reason,
        ).inc()


def record_mcp_tool_call(
    tool_name: str,
    duration_seconds: float,
    allowed: bool,
) -> None:
    """Record MCP tool call metrics."""
    if _metrics:
        status = "allowed" if allowed else "blocked"
        _metrics.mcp_tool_calls_total.labels(tool=tool_name, status=status).inc()
        _metrics.mcp_tool_duration_seconds.labels(tool=tool_name).observe(duration_seconds)


def record_fsm_transition(from_state: str, to_state: str) -> None:
    """Record FSM transition metrics."""
    if _metrics:
        _metrics.fsm_transitions_total.labels(from_state=from_state, to_state=to_state).inc()
        # Update current state gauges
        for state in ["IDLE", "SLEEP", "PERIMETER", "CHASE", "HYPER", "THINKING", "AUTONOMOUS_THINKING",
                       "CELEBRATE", "DEVASTATED", "DRAGGED", "FALLING", "SHAKING", "BOUNCING", "SPINNING", "LOOK_AWAY"]:
            _metrics.fsm_state.labels(state=state).set(1 if state == to_state else 0)


def record_autonomous_trigger(mode: str, fired: bool) -> None:
    """Record autonomous trigger metrics."""
    if _metrics:
        status = "fired" if fired else "blocked"
        _metrics.autonomous_triggers_total.labels(mode=mode, status=status).inc()


def update_apm(apm: int) -> None:
    """Update current APM metric."""
    if _metrics:
        _metrics.current_apm.set(apm)


def refresh_live_gauges(apm=None, fsm_state=None, thought_pool_total=None) -> None:
    """Refresh scrape-time gauges from a live activity snapshot.

    The /metrics route calls this with the PetWindow snapshot so gauges are
    never stale zeros between scattered record_* call sites.
    """
    if not _metrics:
        return
    if apm is not None:
        _metrics.current_apm.set(apm)
    if fsm_state:
        for state in ["IDLE", "SLEEP", "PERIMETER", "CHASE", "HYPER", "THINKING", "AUTONOMOUS_THINKING",
                      "CELEBRATE", "DEVASTATED", "DRAGGED", "FALLING", "SHAKING", "BOUNCING", "SPINNING", "LOOK_AWAY"]:
            _metrics.fsm_state.labels(state=state).set(1 if state == fsm_state else 0)
    if thought_pool_total is not None:
        _metrics.thought_pool_size.labels(type="total").set(thought_pool_total)


# =============================================================================
# Metrics Endpoint (for Prometheus scraping)
# =============================================================================

def get_metrics_output() -> bytes:
    """Get metrics output for Prometheus scraping (sync version)."""
    if _metrics:
        return _metrics.metrics_endpoint()
    return b"# Metrics not initialized\n"