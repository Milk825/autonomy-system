from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Deque, Dict, Optional, Tuple

JSONDict = Dict[str, Any]


@dataclass
class HealthSnapshot:
    overall: float
    tool_success_rate: float
    config_stability: float
    correlated_config_failures: int
    recent_config_changes: int
    state: str
    updated_at: float

    def as_dict(self) -> JSONDict:
        return {
            "overall": self.overall,
            "normalized": self.overall,
            "toolSuccessRate": self.tool_success_rate,
            "configStability": self.config_stability,
            "correlatedConfigFailures": self.correlated_config_failures,
            "recentConfigChanges": self.recent_config_changes,
            "state": self.state,
            "updatedAt": self.updated_at,
        }


@dataclass
class _HealthSessionState:
    tool_outcomes: Deque[Tuple[float, bool]] = field(default_factory=lambda: deque(maxlen=120))
    config_changes: Deque[float] = field(default_factory=lambda: deque(maxlen=80))
    correlated_failures: Deque[float] = field(default_factory=lambda: deque(maxlen=80))
    explicit_health: Optional[float] = None
    last_snapshot: Optional[HealthSnapshot] = None


class HealthMonitor:
    """Tracks rolling health + cross-category correlations for interventions."""

    _CONFIG_HINTS = {
        "config.yaml",
        "config.yml",
        "config.json",
        "openclaw.plugin.json",
        ".env",
        "settings.json",
    }

    def __init__(
        self,
        *,
        outcome_window_seconds: float = 15 * 60,
        config_window_seconds: float = 10 * 60,
        correlation_window_seconds: float = 2 * 60,
    ) -> None:
        self._outcome_window_seconds = max(30.0, float(outcome_window_seconds))
        self._config_window_seconds = max(30.0, float(config_window_seconds))
        self._correlation_window_seconds = max(10.0, float(correlation_window_seconds))
        self._sessions: Dict[str, _HealthSessionState] = {}

    def observe_before_action(self, context: JSONDict) -> None:
        now = time.time()
        state = self._session_state(_session_key(context))
        tool_name = str(context.get("toolName") or context.get("tool") or "").lower().strip()
        params = context.get("params") if isinstance(context.get("params"), dict) else {}

        if self._is_config_change(tool_name=tool_name, params=params):
            state.config_changes.append(now)

        self._trim(state, now)

    def observe_after_action(self, context: JSONDict) -> HealthSnapshot:
        now = time.time()
        state = self._session_state(_session_key(context))
        tool_name = str(context.get("toolName") or context.get("tool") or "").lower().strip()
        ok = bool(context.get("ok"))

        state.tool_outcomes.append((now, ok))

        if not ok and self._config_recently_changed(state, now):
            state.correlated_failures.append(now)

        params = context.get("params") if isinstance(context.get("params"), dict) else {}
        if self._is_config_change(tool_name=tool_name, params=params):
            state.config_changes.append(now)

        self._trim(state, now)
        snapshot = self._build_snapshot(state, now)
        state.last_snapshot = snapshot
        return snapshot

    def on_health_update(self, context: JSONDict) -> HealthSnapshot:
        now = time.time()
        state = self._session_state(_session_key(context))
        normalized = _extract_health_score(context)
        if normalized is not None:
            state.explicit_health = normalized

        self._trim(state, now)
        snapshot = self._build_snapshot(state, now)
        state.last_snapshot = snapshot
        return snapshot

    def current_snapshot(self, context: JSONDict) -> HealthSnapshot:
        now = time.time()
        state = self._session_state(_session_key(context))
        self._trim(state, now)

        if state.last_snapshot is not None:
            if now - state.last_snapshot.updated_at <= 2.0:
                return state.last_snapshot

        snapshot = self._build_snapshot(state, now)
        state.last_snapshot = snapshot
        return snapshot

    def stats(self) -> JSONDict:
        states = {"good": 0, "degraded": 0, "critical": 0}
        for session in self._sessions.values():
            if session.last_snapshot is None:
                continue
            current = session.last_snapshot.state
            if current in states:
                states[current] += 1

        return {
            "sessions": len(self._sessions),
            "stateCounts": states,
        }

    def _build_snapshot(self, state: _HealthSessionState, now: float) -> HealthSnapshot:
        outcomes = list(state.tool_outcomes)
        success_rate = 1.0
        if outcomes:
            success_rate = sum(1 for _, ok in outcomes if ok) / len(outcomes)

        recent_config_changes = len(state.config_changes)
        correlated_failures = len(state.correlated_failures)

        config_penalty = min(0.95, recent_config_changes * 0.04 + correlated_failures * 0.22)
        config_stability = max(0.0, 1.0 - config_penalty)

        explicit = state.explicit_health
        if explicit is None:
            overall = 0.45 + 0.35 * success_rate + 0.20 * config_stability
        else:
            overall = 0.82 * explicit + 0.12 * success_rate + 0.06 * config_stability

        overall = max(0.0, min(1.0, overall))

        if overall <= 0.35 or correlated_failures >= 3:
            health_state = "critical"
        elif overall <= 0.62 or correlated_failures >= 1:
            health_state = "degraded"
        else:
            health_state = "good"

        return HealthSnapshot(
            overall=overall,
            tool_success_rate=success_rate,
            config_stability=config_stability,
            correlated_config_failures=correlated_failures,
            recent_config_changes=recent_config_changes,
            state=health_state,
            updated_at=now,
        )

    def _trim(self, state: _HealthSessionState, now: float) -> None:
        while state.tool_outcomes and now - state.tool_outcomes[0][0] > self._outcome_window_seconds:
            state.tool_outcomes.popleft()

        while state.config_changes and now - state.config_changes[0] > self._config_window_seconds:
            state.config_changes.popleft()

        while state.correlated_failures and now - state.correlated_failures[0] > self._config_window_seconds:
            state.correlated_failures.popleft()

    def _config_recently_changed(self, state: _HealthSessionState, now: float) -> bool:
        if not state.config_changes:
            return False
        return now - state.config_changes[-1] <= self._correlation_window_seconds

    def _is_config_change(self, *, tool_name: str, params: JSONDict) -> bool:
        if tool_name not in {"write", "edit", "exec", "bash"}:
            return False

        for key in ("path", "file_path", "filePath", "targetPath"):
            value = params.get(key)
            if isinstance(value, str) and self._is_config_path(value):
                return True

        if tool_name in {"exec", "bash"}:
            command = params.get("command")
            if isinstance(command, str):
                lowered = command.lower()
                return any(token in lowered for token in self._CONFIG_HINTS)

        return False

    def _is_config_path(self, value: str) -> bool:
        basename = Path(value).name.lower()
        if basename in self._CONFIG_HINTS:
            return True

        normalized = value.replace("\\", "/").lower()
        return "/config/" in normalized

    def _session_state(self, session_key: str) -> _HealthSessionState:
        state = self._sessions.get(session_key)
        if state is not None:
            return state

        created = _HealthSessionState()
        self._sessions[session_key] = created
        return created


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


def _extract_health_score(context: JSONDict) -> Optional[float]:
    health = context.get("health") if isinstance(context.get("health"), dict) else {}
    raw = (
        health.get("normalized")
        if "normalized" in health
        else health.get("score")
        if "score" in health
        else health.get("overall")
        if "overall" in health
        else health.get("overall_score")
        if "overall_score" in health
        else context.get("health")
    )

    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None

    if value > 1:
        value /= 100.0
    return max(0.0, min(1.0, value))
