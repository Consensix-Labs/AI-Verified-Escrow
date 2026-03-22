"""
Abstract base class for project runners.

Each runner knows how to start a deliverable, exercise it according
to the requirement type, and collect structured evidence for the
AI evaluator. Subclasses implement the specifics for APIs, test suites,
visual comparisons, etc.
"""

from abc import ABC, abstractmethod
from typing import Any


class BaseRunner(ABC):
    """
    A runner starts the deliverable, exercises it, and returns evidence.
    """

    @abstractmethod
    def run(
        self,
        deliverable_path: str,
        requirements_path: str,
        project_config: dict,
    ) -> dict[str, Any]:
        """
        Execute the deliverable and collect evidence.

        Args:
            deliverable_path: Path to the deliverable source directory
            requirements_path: Path to the requirements file/directory
            project_config: Parsed project.json with runner-specific settings

        Returns:
            A dict containing:
              - "evidence": list of test results / observations
              - "raw_logs": container stdout/stderr
              - "success": bool indicating if the runner itself completed
              - "error": optional error message if the runner failed
        """
        ...
