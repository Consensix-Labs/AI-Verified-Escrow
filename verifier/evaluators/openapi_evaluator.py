"""
OpenAPI Evaluator -- uses OpenAI to assess API test evidence against a spec.

The evaluator doesn't just check pass/fail counts (the runner already does
that mechanically). Its value is in interpreting _patterns_ of failure:
  - Is a missing endpoint a critical gap or a minor omission?
  - Does a crash on an edge case suggest fragile architecture?
  - Are wrong results likely a typo or a fundamental misunderstanding?

This contextual judgment is what justifies using AI rather than a simple
pass-rate threshold.
"""

import json
import os

from openai import OpenAI

from .base import BaseEvaluator


# The system prompt establishes the AI's role and output format
SYSTEM_PROMPT = """You are a software delivery verification agent. Your job is to
evaluate whether a software deliverable meets its requirements specification.

You will receive:
1. An OpenAPI specification describing the required API.
2. Structured test evidence showing the results of exercising the API.

Produce a JSON evaluation with this exact structure:
{
  "score": <integer 0-100>,
  "confidence": "high" or "low",
  "summary": "<2-3 sentence overall assessment>",
  "criteria": [
    {
      "name": "<criterion name>",
      "score": <0-100>,
      "passed": true/false,
      "detail": "<1-2 sentence explanation>"
    }
  ],
  "recommendation": "release" or "fail" or "escalate",
  "issues": ["<issue 1>", "<issue 2>"],
  "escalation_reason": "<only if recommendation is escalate, explain why>"
}

Scoring guidelines:
- 90-100: All endpoints work correctly, edge cases handled, production-ready.
- 70-89:  Core functionality works, minor issues (e.g. one edge case mishandled).
- 40-69:  Significant issues -- missing endpoints, wrong results, poor error handling.
- 0-39:   Fundamental failures -- crashes, most endpoints broken, unusable.

Confidence guidelines:
- "high": The test evidence clearly shows pass or fail. You can make a definitive call.
- "low": The evidence is ambiguous, incomplete, or the failures might have innocent
  explanations (e.g. test environment issues rather than real bugs). A human should review.

Evaluate these criteria:
1. Endpoint Completeness -- Are all required endpoints present and responding?
2. Correctness -- Do the endpoints return correct results for standard inputs?
3. Error Handling -- Does the API handle edge cases (division by zero, invalid input) properly?
4. Schema Compliance -- Do responses match the expected JSON structure?
5. Stability -- Does the server remain responsive throughout all tests?

IMPORTANT: Respond with ONLY the JSON object. No markdown, no backticks, no explanation."""


class OpenApiEvaluator(BaseEvaluator):

    def __init__(self):
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise EnvironmentError("OPENAI_API_KEY environment variable is not set")
        self.client = OpenAI(api_key=api_key)
        self.model = os.environ.get("OPENAI_MODEL", "gpt-4o")

    def evaluate(
        self,
        requirements: str,
        evidence: dict,
        project_config: dict,
    ) -> dict:

        # Build a clear, structured prompt with all the evidence
        user_prompt = self._build_prompt(requirements, evidence)

        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,  # Low temperature for consistent, deterministic results
            max_tokens=2000,
        )

        raw_response = response.choices[0].message.content.strip()

        # Parse the response -- strip markdown fences if the model adds them
        cleaned = raw_response
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        cleaned = cleaned.strip()

        try:
            result = json.loads(cleaned)
        except json.JSONDecodeError:
            # If parsing fails, return a low-confidence escalation
            return {
                "score": 0,
                "confidence": "low",
                "summary": f"AI evaluation response could not be parsed. Raw: {raw_response[:500]}",
                "criteria": [],
                "model_id": self.model,
                "recommendation": "escalate",
                "issues": ["AI response parsing failure"],
                "escalation_reason": "The AI model's response was not valid JSON",
                "raw_response": raw_response,
            }

        result["model_id"] = self.model
        result["raw_response"] = raw_response

        return result

    def _build_prompt(self, requirements: str, evidence: dict) -> str:
        """
        Assemble the user prompt with requirements and evidence.

        The prompt is structured so the AI can clearly see:
        - What was required (the OpenAPI spec)
        - What was tested (each test case with inputs and outputs)
        - What the runner observed (pass/fail per test, any errors)
        """
        parts = []

        parts.append("## REQUIREMENTS (OpenAPI Specification)\n")
        parts.append(requirements)
        parts.append("\n\n")

        # Summarize evidence from the runner
        parts.append("## TEST EVIDENCE\n")

        if not evidence.get("success"):
            parts.append(f"RUNNER ERROR: {evidence.get('error', 'Unknown error')}\n")
            parts.append("The deliverable could not be started or tested.\n")
            if evidence.get("raw_logs"):
                parts.append(f"\nContainer logs:\n{evidence['raw_logs'][:2000]}\n")
            return "".join(parts)

        test_results = evidence.get("evidence", [])
        total = len(test_results)
        passed = sum(1 for t in test_results if t.get("passed"))
        failed = total - passed

        parts.append(f"Total tests: {total} | Passed: {passed} | Failed: {failed}\n\n")

        for i, tc in enumerate(test_results, 1):
            status = "PASS" if tc.get("passed") else "FAIL"
            parts.append(f"### Test {i}: [{status}] {tc.get('description', 'Unnamed')}\n")
            parts.append(f"  Endpoint: {tc.get('method')} {tc.get('endpoint')}\n")
            parts.append(f"  Input: {json.dumps(tc.get('input'))}\n")
            parts.append(f"  Expected status: {tc.get('expected_status')}")
            parts.append(f" | Actual status: {tc.get('actual_status')}\n")

            if tc.get("expected_result") is not None:
                parts.append(f"  Expected result: {tc.get('expected_result')}")
                actual_body = tc.get("actual_body", {})
                actual_val = actual_body.get("result") if isinstance(actual_body, dict) else None
                parts.append(f" | Actual result: {actual_val}\n")

            if tc.get("error"):
                parts.append(f"  Error: {tc['error']}\n")

            parts.append("\n")

        if evidence.get("raw_logs"):
            parts.append("## CONTAINER LOGS (last 1000 chars)\n")
            parts.append(evidence["raw_logs"][-1000:])

        return "".join(parts)
