"""Reflex autonomy package."""

from .core.auto_reflection import AutoReflectionEngine, ReflectionRecord
from .core.bridge import BridgeServer
from .core.communication import CommunicationPolicy
from .core.integration import AutonomyCoordinator, AutonomyDecision, ConfidenceScorer, LessonPipeline
from .core.meta_cognition import MetaAssessment, MetaCognitionMonitor
from .core.preflight import PreflightAssessment, PreflightChecker, PreflightWarning
from .core.rollout import RolloutTracker
from .core.self_evaluation import SelfEvaluator

__version__ = "0.1.0"

__all__ = [
    "AutoReflectionEngine",
    "AutonomyCoordinator",
    "AutonomyDecision",
    "BridgeServer",
    "CommunicationPolicy",
    "ConfidenceScorer",
    "LessonPipeline",
    "MetaAssessment",
    "MetaCognitionMonitor",
    "PreflightAssessment",
    "PreflightChecker",
    "PreflightWarning",
    "ReflectionRecord",
    "RolloutTracker",
    "SelfEvaluator",
]
