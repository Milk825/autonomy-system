"""Intervention engine for reflex.

Handles intervention decisions and records.
"""

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Dict, List, Optional


class InterventionPriority(IntEnum):
    """Priority levels for interventions."""
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


@dataclass
class InterventionRecord:
    """Record of an intervention."""
    id: str
    tool: str
    priority: InterventionPriority
    reason: str
    timestamp: float
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class InterventionEngine:
    """Engine for evaluating and executing interventions."""
    
    config: Optional[Dict[str, Any]] = None
    
    def __post_init__(self):
        if self.config is None:
            self.config = {}
        self._records: List[InterventionRecord] = []
    
    def evaluate(
        self,
        tool: str,
        confidence: float,
        context: Dict[str, Any]
    ) -> Optional[InterventionRecord]:
        """Evaluate whether intervention is needed."""
        # Stub - only intervene on very low confidence
        if confidence < 0.2:
            import time
            record = InterventionRecord(
                id=f"int-{int(time.time() * 1000)}",
                tool=tool,
                priority=InterventionPriority.HIGH,
                reason="Low confidence score",
                timestamp=time.time(),
            )
            self._records.append(record)
            return record
        return None
    
    def should_block(self, record: InterventionRecord) -> bool:
        """Determine if intervention should block execution."""
        return record.priority >= InterventionPriority.HIGH
    
    def get_records(self, limit: int = 100) -> List[InterventionRecord]:
        """Get recent intervention records."""
        return self._records[-limit:]
