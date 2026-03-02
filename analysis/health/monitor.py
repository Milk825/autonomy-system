"""Health monitoring for reflex.

Tracks system health and circuit breaker status.
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class HealthMonitor:
    """System health monitoring."""
    
    config: Optional[Dict[str, Any]] = None
    
    def __post_init__(self):
        if self.config is None:
            self.config = {}
        self._healthy = True
        self._failure_count = 0
    
    def check(self) -> bool:
        """Check system health status."""
        return self._healthy
    
    def record_failure(self) -> None:
        """Record a failure event."""
        self._failure_count += 1
    
    def record_success(self) -> None:
        """Record a success event."""
        if self._failure_count > 0:
            self._failure_count -= 1
    
    def get_status(self) -> Dict[str, Any]:
        """Get detailed health status."""
        return {
            "healthy": self._healthy,
            "failure_count": self._failure_count,
        }
