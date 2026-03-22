"""
Abstract base class for AI evaluators.

An evaluator takes structured evidence from a runner plus the original
requirements, sends them to an AI model, and returns a structured
verification result with score, confidence, and detailed breakdown.
"""

from abc import ABC, abstractmethod
from typing import Any


class BaseEvaluator(ABC):

    @abstractmethod
    def evaluate(
        self,
        requirements: str,
        evidence: dict[str, Any],
        project_config: dict,
    ) -> dict[str, Any]:
        """
        Evaluate evidence against requirements using AI.

        Args:
            requirements: The raw requirements text (spec content)
            evidence: Structured output from the runner
            project_config: Parsed project.json

        Returns:
            A dict containing:
              - "score": int 0-100
              - "confidence": "high" or "low"
              - "summary": str human-readable summary
              - "criteria": list of per-criterion results
              - "model_id": str which model was used
              - "recommendation": str "release" | "fail" | "escalate"
        """
        ...
