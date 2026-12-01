"""NELLY vision: fast OmniParser V3 + OCR layer, rule-based confidence gate, Qwen VL fallback,
coordinate manager, post-action verification and recovery. Heavy models load on first use."""
from .config import VisionConfig
from .coordinates import CoordinateManager, ScreenPoint, TargetRejected
from .perception import PerceptionResult, Perceiver, ground_target
from .verification import (ActionVerifier, Check, Expectation, RecoveryPolicy, VerificationOutcome,
                           default_expectations)

__all__ = ["ActionVerifier", "Check", "CoordinateManager", "Expectation", "PerceptionResult", "Perceiver",
           "RecoveryPolicy", "ScreenPoint", "TargetRejected", "VerificationOutcome", "VisionConfig",
           "default_expectations", "ground_target"]
