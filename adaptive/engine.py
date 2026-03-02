from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict

from interventions.engine import InterventionRecord

JSONDict = Dict[str, Any]


@dataclass
class BehaviorAdjustment:
    profile: str
    tool_preferences: Dict[str, str] = field(default_factory=dict)
    confirmation_frequency: float = 0.25
    pacing_delay_ms: int = 0
    updated_at: float = field(default_factory=time.time)

    def as_dict(self) -> JSONDict:
        return {
            "profile": self.profile,
            "toolPreferences": dict(self.tool_preferences),
            "confirmationFrequency": self.confirmation_frequency,
            "pacingDelayMs": self.pacing_delay_ms,
            "updatedAt": self.updated_at,
        }


class AdaptiveBehaviorEngine:
    """Translates health + interventions into behavior adjustments."""

    def __init__(self) -> None:
        self._sessions: Dict[str, BehaviorAdjustment] = {}

    def update_from_health(self, session_key: str, health: JSONDict) -> BehaviorAdjustment:
        normalized = _health_normalized(health)

        if normalized <= 0.45:
            profile = "conservative"
            confirmation_frequency = 0.85
            pacing_delay_ms = 1200
            preferences = {"exec": "read", "write": "edit", "browser": "web_fetch"}
        elif normalized >= 0.80:
            profile = "aggressive"
            confirmation_frequency = 0.10
            pacing_delay_ms = 0
            preferences = {"write": "write", "exec": "exec"}
        else:
            profile = "balanced"
            confirmation_frequency = 0.35
            pacing_delay_ms = 350
            preferences = {"exec": "exec", "write": "edit"}

        adjustment = BehaviorAdjustment(
            profile=profile,
            tool_preferences=preferences,
            confirmation_frequency=confirmation_frequency,
            pacing_delay_ms=pacing_delay_ms,
        )
        self._sessions[session_key] = adjustment
        return adjustment

    def apply_intervention(self, session_key: str, intervention: InterventionRecord) -> BehaviorAdjustment:
        state = self._sessions.get(session_key)
        if state is None:
            state = BehaviorAdjustment(profile="balanced")

        if intervention.intervention_type == "tool":
            fallback = intervention.metadata.get("fallbackTool")
            tool_name = intervention.metadata.get("toolName")
            if isinstance(tool_name, str) and isinstance(fallback, str):
                state.tool_preferences[tool_name] = fallback

        elif intervention.intervention_type == "interaction":
            boost = intervention.metadata.get("confirmationBoost")
            pacing = intervention.metadata.get("pacingDelayMs")
            if isinstance(boost, int):
                state.confirmation_frequency = min(1.0, state.confirmation_frequency + 0.2 * boost)
            if isinstance(pacing, int):
                state.pacing_delay_ms = max(state.pacing_delay_ms, pacing)

        elif intervention.intervention_type == "config":
            state.confirmation_frequency = min(1.0, max(state.confirmation_frequency, 0.8))
            state.profile = "conservative"

        elif intervention.intervention_type == "decision":
            state.confirmation_frequency = min(1.0, max(state.confirmation_frequency, 0.55))

        state.updated_at = time.time()
        self._sessions[session_key] = state
        return state

    def current(self, session_key: str) -> BehaviorAdjustment:
        state = self._sessions.get(session_key)
        if state is not None:
            return state

        created = BehaviorAdjustment(profile="balanced")
        self._sessions[session_key] = created
        return created

    def stats(self) -> JSONDict:
        profile_counts: Dict[str, int] = {"conservative": 0, "balanced": 0, "aggressive": 0}
        for state in self._sessions.values():
            profile_counts[state.profile] = profile_counts.get(state.profile, 0) + 1

        return {
            "sessions": len(self._sessions),
            "profiles": profile_counts,
        }


def _health_normalized(health: JSONDict) -> float:
    raw = health.get("normalized", health.get("overall", health.get("score", 0.75)))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 0.75

    if value > 1:
        value /= 100.0

    return max(0.0, min(1.0, value))
