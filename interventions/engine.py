from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List, Optional, Tuple

JSONDict = Dict[str, Any]


class InterventionPriority(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


class InterventionStatus(str, Enum):
    PENDING = "pending"
    ACTIVE = "active"
    RESOLVED = "resolved"
    EXPIRED = "expired"


@dataclass
class InterventionRecord:
    intervention_type: str
    priority: InterventionPriority
    directive: str
    reason: str
    metadata: JSONDict = field(default_factory=dict)
    ttl_seconds: float = 120.0
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: InterventionStatus = InterventionStatus.PENDING
    created_at: float = field(default_factory=time.time)
    activated_at: Optional[float] = None
    resolved_at: Optional[float] = None
    expires_at: Optional[float] = None

    def activate(self, now: Optional[float] = None) -> None:
        ts = now if now is not None else time.time()
        if self.status == InterventionStatus.PENDING:
            self.status = InterventionStatus.ACTIVE
            self.activated_at = ts
            self.expires_at = ts + max(1.0, self.ttl_seconds)

    def resolve(self, now: Optional[float] = None) -> None:
        ts = now if now is not None else time.time()
        self.status = InterventionStatus.RESOLVED
        self.resolved_at = ts

    def expire(self, now: Optional[float] = None) -> None:
        ts = now if now is not None else time.time()
        self.status = InterventionStatus.EXPIRED
        self.resolved_at = ts

    def is_expired(self, now: Optional[float] = None) -> bool:
        ts = now if now is not None else time.time()
        return self.expires_at is not None and ts >= self.expires_at

    def as_dict(self) -> JSONDict:
        return {
            "id": self.id,
            "type": self.intervention_type,
            "priority": self.priority.name,
            "priorityValue": int(self.priority),
            "directive": self.directive,
            "reason": self.reason,
            "status": self.status.value,
            "createdAt": self.created_at,
            "activatedAt": self.activated_at,
            "resolvedAt": self.resolved_at,
            "expiresAt": self.expires_at,
            "metadata": self.metadata,
        }


@dataclass
class ToolIntervention(InterventionRecord):
    tool_name: str = ""
    fallback_tool: Optional[str] = None
    circuit_breaker: bool = False
    rate_limited: bool = False

    def __post_init__(self) -> None:
        self.intervention_type = "tool"
        if self.tool_name:
            self.metadata = {
                **self.metadata,
                "toolName": self.tool_name,
            }
        if self.fallback_tool:
            self.metadata = {
                **self.metadata,
                "fallbackTool": self.fallback_tool,
                "alternativeTool": self.fallback_tool,
            }
        if self.circuit_breaker:
            self.metadata = {**self.metadata, "circuitBreaker": True}
        if self.rate_limited:
            self.metadata = {**self.metadata, "rateLimited": True}


@dataclass
class DecisionIntervention(InterventionRecord):
    alternatives: List[str] = field(default_factory=list)
    verify_required: bool = True

    def __post_init__(self) -> None:
        self.intervention_type = "decision"
        self.metadata = {
            **self.metadata,
            "verifyRequired": self.verify_required,
            "alternatives": list(self.alternatives),
        }


@dataclass
class ConfigIntervention(InterventionRecord):
    target_paths: List[str] = field(default_factory=list)
    suggest_rollback: bool = True

    def __post_init__(self) -> None:
        self.intervention_type = "config"
        self.metadata = {
            **self.metadata,
            "targetPaths": list(self.target_paths),
            "suggestRollback": self.suggest_rollback,
        }


@dataclass
class InteractionIntervention(InterventionRecord):
    confirmation_boost: int = 1
    pacing_delay_ms: int = 600

    def __post_init__(self) -> None:
        self.intervention_type = "interaction"
        self.metadata = {
            **self.metadata,
            "confirmationBoost": max(0, int(self.confirmation_boost)),
            "pacingDelayMs": max(0, int(self.pacing_delay_ms)),
        }


@dataclass
class _ToolState:
    recent_calls: Deque[float] = field(default_factory=lambda: deque(maxlen=100))
    consecutive_failures: int = 0
    recent_failures: Deque[float] = field(default_factory=lambda: deque(maxlen=50))
    circuit_open_until: float = 0.0


@dataclass
class _SessionState:
    interventions: Dict[str, InterventionRecord] = field(default_factory=dict)
    tool_state: Dict[str, _ToolState] = field(default_factory=lambda: defaultdict(_ToolState))


class InterventionEngine:
    """Policy engine for intervention selection + lifecycle management."""

    _CONFIG_PATH_HINTS = {
        "config.yaml",
        "config.yml",
        "config.json",
        ".env",
        "settings.json",
        "openclaw.plugin.json",
    }

    _FALLBACK_TOOLS = {
        "exec": "read",
        "bash": "read",
        "write": "edit",
        "browser": "web_fetch",
    }

    def __init__(
        self,
        *,
        circuit_failure_threshold: int = 3,
        circuit_cooldown_seconds: float = 90.0,
        rate_limit_calls: int = 6,
        rate_limit_window_seconds: float = 30.0,
    ) -> None:
        self._circuit_failure_threshold = max(1, int(circuit_failure_threshold))
        self._circuit_cooldown_seconds = max(5.0, float(circuit_cooldown_seconds))
        self._rate_limit_calls = max(2, int(rate_limit_calls))
        self._rate_limit_window_seconds = max(1.0, float(rate_limit_window_seconds))
        self._sessions: Dict[str, _SessionState] = {}

        self._created_count = 0
        self._resolved_count = 0
        self._expired_count = 0

    def evaluate_before_action(
        self,
        *,
        context: JSONDict,
        mode: str,
        base_directive: str,
        confidence: float,
        risk: float,
        meta_state: str,
        health: JSONDict,
    ) -> Optional[InterventionRecord]:
        now = time.time()
        session_key = _session_key(context)
        state = self._session_state(session_key)
        self._expire_old(state, now)

        tool_name = str(context.get("toolName") or context.get("tool") or "").lower().strip()
        params = context.get("params") if isinstance(context.get("params"), dict) else {}

        if tool_name:
            tool = state.tool_state[tool_name]
            tool.recent_calls.append(now)

        candidates: List[InterventionRecord] = []

        tool_candidate = self._tool_intervention(state=state, tool_name=tool_name, params=params, now=now)
        if tool_candidate is not None:
            candidates.append(tool_candidate)

        config_candidate = self._config_intervention(tool_name=tool_name, params=params, risk=risk)
        if config_candidate is not None:
            candidates.append(config_candidate)

        decision_candidate = self._decision_intervention(
            base_directive=base_directive,
            confidence=confidence,
            risk=risk,
            tool_name=tool_name,
        )
        if decision_candidate is not None:
            candidates.append(decision_candidate)

        interaction_candidate = self._interaction_intervention(
            meta_state=meta_state,
            health=health,
            mode=mode,
        )
        if interaction_candidate is not None:
            candidates.append(interaction_candidate)

        if not candidates:
            return None

        selected = sorted(candidates, key=lambda item: int(item.priority), reverse=True)[0]
        state.interventions[selected.id] = selected
        self._created_count += 1

        # lifecycle: pending -> active
        selected.activate(now)
        return selected

    def observe_after_action(self, context: JSONDict) -> None:
        now = time.time()
        session_key = _session_key(context)
        state = self._session_state(session_key)
        self._expire_old(state, now)

        tool_name = str(context.get("toolName") or context.get("tool") or "").lower().strip()
        if not tool_name:
            return

        ok = bool(context.get("ok"))
        tool = state.tool_state[tool_name]
        if ok:
            tool.consecutive_failures = 0
        else:
            tool.consecutive_failures += 1
            tool.recent_failures.append(now)
            if tool.consecutive_failures >= self._circuit_failure_threshold:
                tool.circuit_open_until = now + self._circuit_cooldown_seconds

        intervention_id = context.get("interventionId")
        if isinstance(intervention_id, str):
            intervention = state.interventions.get(intervention_id)
            if intervention and intervention.status == InterventionStatus.ACTIVE:
                intervention.resolve(now)
                self._resolved_count += 1

    def active_for_session(self, context: JSONDict) -> List[InterventionRecord]:
        state = self._session_state(_session_key(context))
        now = time.time()
        self._expire_old(state, now)
        return [i for i in state.interventions.values() if i.status == InterventionStatus.ACTIVE]

    def stats(self) -> JSONDict:
        active = 0
        pending = 0
        resolved = 0
        expired = 0
        for session in self._sessions.values():
            for intervention in session.interventions.values():
                if intervention.status == InterventionStatus.ACTIVE:
                    active += 1
                elif intervention.status == InterventionStatus.PENDING:
                    pending += 1
                elif intervention.status == InterventionStatus.RESOLVED:
                    resolved += 1
                elif intervention.status == InterventionStatus.EXPIRED:
                    expired += 1

        return {
            "sessions": len(self._sessions),
            "active": active,
            "pending": pending,
            "resolved": resolved,
            "expired": expired,
            "createdTotal": self._created_count,
            "resolvedTotal": self._resolved_count,
            "expiredTotal": self._expired_count,
        }

    def _session_state(self, key: str) -> _SessionState:
        state = self._sessions.get(key)
        if state is not None:
            return state
        created = _SessionState()
        self._sessions[key] = created
        return created

    def _expire_old(self, state: _SessionState, now: float) -> None:
        for intervention in state.interventions.values():
            if intervention.status in {InterventionStatus.RESOLVED, InterventionStatus.EXPIRED}:
                continue
            if intervention.is_expired(now):
                intervention.expire(now)
                self._expired_count += 1

    def _tool_intervention(
        self,
        *,
        state: _SessionState,
        tool_name: str,
        params: JSONDict,
        now: float,
    ) -> Optional[ToolIntervention]:
        if not tool_name:
            return None

        tool = state.tool_state[tool_name]
        fallback_tool = self._FALLBACK_TOOLS.get(tool_name)

        # Circuit breaker takes precedence and can be CRITICAL.
        if tool.circuit_open_until > now:
            directive = "SWITCH_ALTERNATIVE" if fallback_tool else "BLOCK"
            reason = (
                f"Circuit breaker open for '{tool_name}' due to repeated failures; using fallback '{fallback_tool}'"
                if fallback_tool
                else f"Circuit breaker open for '{tool_name}' due to repeated failures"
            )
            return ToolIntervention(
                intervention_type="tool",
                priority=InterventionPriority.CRITICAL,
                directive=directive,
                reason=reason,
                ttl_seconds=max(5.0, tool.circuit_open_until - now),
                tool_name=tool_name,
                fallback_tool=fallback_tool,
                circuit_breaker=True,
            )

        # Early fallback suggestion before hard circuit opens.
        if tool.consecutive_failures >= max(2, self._circuit_failure_threshold - 1) and fallback_tool:
            return ToolIntervention(
                intervention_type="tool",
                priority=InterventionPriority.HIGH,
                directive="SWITCH_ALTERNATIVE",
                reason=f"'{tool_name}' is unstable; suggest fallback '{fallback_tool}'",
                ttl_seconds=90.0,
                tool_name=tool_name,
                fallback_tool=fallback_tool,
            )

        # Soft rate limiting intervention.
        recent_calls = [ts for ts in tool.recent_calls if now - ts <= self._rate_limit_window_seconds]
        if len(recent_calls) >= self._rate_limit_calls:
            return ToolIntervention(
                intervention_type="tool",
                priority=InterventionPriority.MEDIUM,
                directive="ASK_CONFIRMATION",
                reason=f"Rate limit reached for '{tool_name}' ({len(recent_calls)} calls/{int(self._rate_limit_window_seconds)}s)",
                ttl_seconds=30.0,
                tool_name=tool_name,
                rate_limited=True,
                metadata={"callsInWindow": len(recent_calls)},
            )

        return None

    def _decision_intervention(
        self,
        *,
        base_directive: str,
        confidence: float,
        risk: float,
        tool_name: str,
    ) -> Optional[DecisionIntervention]:
        if base_directive not in {"PROCEED", "PROCEED_WITH_CAUTION"}:
            return None

        if confidence <= 0.60 and risk >= 0.45:
            alternatives = []
            fallback = self._FALLBACK_TOOLS.get(tool_name)
            if fallback:
                alternatives.append(fallback)
            alternatives.extend(["ask-user", "reduce-scope"])
            return DecisionIntervention(
                intervention_type="decision",
                priority=InterventionPriority.MEDIUM,
                directive="ASK_CONFIRMATION",
                reason="Verify intent before proceeding due to confidence/risk mismatch",
                ttl_seconds=90.0,
                alternatives=alternatives,
                verify_required=True,
            )

        return None

    def _config_intervention(self, *, tool_name: str, params: JSONDict, risk: float) -> Optional[ConfigIntervention]:
        if tool_name not in {"write", "edit", "exec", "bash"}:
            return None

        touched = list(self._extract_config_targets(params, tool_name=tool_name))
        if not touched:
            return None

        priority = InterventionPriority.CRITICAL if risk >= 0.90 else InterventionPriority.HIGH
        directive = "ASK_CONFIRMATION"
        reason = "Configuration change detected; verify before applying and prepare rollback"

        return ConfigIntervention(
            intervention_type="config",
            priority=priority,
            directive=directive,
            reason=reason,
            ttl_seconds=180.0,
            target_paths=touched,
            suggest_rollback=True,
        )

    def _interaction_intervention(self, *, meta_state: str, health: JSONDict, mode: str) -> Optional[InteractionIntervention]:
        normalized_health = _health_normalized(health)
        correlation = _as_int(health.get("correlatedConfigFailures"), default=0)

        if normalized_health <= 0.35 or correlation >= 3:
            return InteractionIntervention(
                intervention_type="interaction",
                priority=InterventionPriority.CRITICAL,
                directive="ASK_CONFIRMATION",
                reason="Health is critically degraded; slow down and require explicit confirmations",
                ttl_seconds=120.0,
                confirmation_boost=2,
                pacing_delay_ms=1200,
                metadata={"healthNormalized": normalized_health, "correlatedConfigFailures": correlation},
            )

        if meta_state in {"confused", "looping"}:
            return InteractionIntervention(
                intervention_type="interaction",
                priority=InterventionPriority.HIGH,
                directive="ASK_CLARIFICATION" if meta_state == "looping" else "ASK_CONFIRMATION",
                reason="Interaction quality degraded; increase confirmations and pacing",
                ttl_seconds=90.0,
                confirmation_boost=1,
                pacing_delay_ms=800,
                metadata={"healthNormalized": normalized_health, "metaState": meta_state},
            )

        if normalized_health <= 0.55:
            return InteractionIntervention(
                intervention_type="interaction",
                priority=InterventionPriority.HIGH,
                directive="PROCEED_WITH_CAUTION" if mode != "active" else "ASK_CONFIRMATION",
                reason="Interaction quality degraded; increase confirmations and pacing",
                ttl_seconds=90.0,
                confirmation_boost=1,
                pacing_delay_ms=800,
                metadata={"healthNormalized": normalized_health, "metaState": meta_state},
            )

        return None

    def _extract_config_targets(self, params: JSONDict, *, tool_name: str) -> Iterable[str]:
        seen: set[str] = set()

        for key in ("path", "file_path", "filePath", "targetPath", "oldPath", "newPath"):
            value = params.get(key)
            if isinstance(value, str):
                normalized = value.strip()
                if not normalized:
                    continue
                if self._is_config_path(normalized):
                    if normalized not in seen:
                        seen.add(normalized)
                        yield normalized

        if tool_name in {"exec", "bash"}:
            command = params.get("command")
            if isinstance(command, str):
                lowered = command.lower()
                for hint in self._CONFIG_PATH_HINTS:
                    if hint.lower() in lowered and hint not in seen:
                        seen.add(hint)
                        yield hint

    def _is_config_path(self, path_value: str) -> bool:
        basename = Path(path_value).name.lower()
        if basename in self._CONFIG_PATH_HINTS:
            return True

        normalized = path_value.replace("\\", "/").lower()
        if "/config/" in normalized:
            return True
        return False


def _session_key(context: JSONDict) -> str:
    session = context.get("session") if isinstance(context.get("session"), dict) else {}

    for key in ("sessionKey", "session_key", "sessionId", "session_id", "runId", "run_id"):
        value = session.get(key)
        if isinstance(value, str) and value:
            return value

    for key in ("sessionKey", "session_key", "sessionId", "session_id", "runId", "run_id"):
        value = context.get(key)
        if isinstance(value, str) and value:
            return value

    return "default"


def _health_normalized(health: JSONDict) -> float:
    raw = health.get("normalized", health.get("score", health.get("overall", health.get("overall_score", 0.75))))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 0.75
    if value > 1.0:
        value /= 100.0
    return max(0.0, min(1.0, value))


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
