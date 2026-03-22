"""
Report generator for verification results.

Produces two outputs per verification:
  1. A JSON file with all structured data (machine-readable, archival).
  2. A Markdown file for human consumption -- either a confirmation of
     successful verification or a detailed escalation report that gives
     the human arbiter enough context to make a decision.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def generate_report(
    project_id: int,
    project_config: dict,
    evidence: dict[str, Any],
    evaluation: dict[str, Any],
    contract_address: str,
    deliverable_hash: str,
    output_dir: str = "reports",
    console_log: str = "",
) -> dict[str, str]:
    """
    Generate JSON and Markdown reports for a verification result.

    Returns:
        Dict with 'json_path', 'markdown_path', and 'log_path' of the generated files.
    """
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    base_name = f"verification_{project_id}_{timestamp}"

    # ── JSON report (complete structured data) ──────────────────────────
    json_report = {
        "project_id": project_id,
        "project_name": project_config.get("name", "Unknown"),
        "contract_address": contract_address,
        "deliverable_hash": deliverable_hash,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "evaluation": {
            k: v for k, v in evaluation.items() if k != "raw_response"
        },
        "evidence_summary": {
            "total_tests": len(evidence.get("evidence", [])),
            "passed": sum(1 for t in evidence.get("evidence", []) if t.get("passed")),
            "failed": sum(1 for t in evidence.get("evidence", []) if not t.get("passed")),
            "runner_success": evidence.get("success", False),
            "runner_error": evidence.get("error"),
        },
        "evidence_detail": evidence.get("evidence", []),
    }

    json_path = output / f"{base_name}.json"
    with open(json_path, "w") as f:
        json.dump(json_report, f, indent=2, default=str)

    # ── Markdown report (human-readable) ────────────────────────────────
    md = _build_markdown_report(json_report, evaluation)
    md_path = output / f"{base_name}.md"
    with open(md_path, "w") as f:
        f.write(md)

    # ── Console log (full verification output) ──────────────────────────
    log_path = output / f"{base_name}.log"
    with open(log_path, "w") as f:
        f.write(console_log)

    return {
        "json_path": str(json_path),
        "markdown_path": str(md_path),
        "log_path": str(log_path),
    }


def _build_markdown_report(report: dict, evaluation: dict) -> str:
    """Build a Markdown verification report."""
    lines = []
    recommendation = evaluation.get("recommendation", "unknown")
    score = evaluation.get("score", 0)
    confidence = evaluation.get("confidence", "unknown")
    project_name = report.get("project_name", "Unknown Project")
    summary = report.get("evidence_summary", {})

    # Header with status badge
    if recommendation == "release":
        badge = "PASSED -- Funds Released"
    elif recommendation == "fail":
        badge = "FAILED -- Resubmission Required"
    elif recommendation == "escalate":
        badge = "ESCALATED -- Human Review Required"
    else:
        badge = "UNKNOWN"

    lines.append(f"# Verification Report: {project_name}")
    lines.append("")
    lines.append(f"**Status:** {badge}")
    lines.append(f"**Score:** {score}/100 (Confidence: {confidence})")
    lines.append(f"**Date:** {report.get('timestamp', 'N/A')}")
    lines.append(f"**Contract:** `{report.get('contract_address', 'N/A')}`")
    lines.append(f"**Project ID:** {report.get('project_id', 'N/A')}")
    lines.append(f"**Deliverable Hash:** `{report.get('deliverable_hash', 'N/A')}`")
    lines.append(f"**AI Model:** {evaluation.get('model_id', 'N/A')}")
    lines.append("")

    # Summary
    lines.append("## Summary")
    lines.append("")
    lines.append(evaluation.get("summary", "No summary available."))
    lines.append("")

    # Criteria breakdown
    criteria = evaluation.get("criteria", [])
    if criteria:
        lines.append("## Criteria Breakdown")
        lines.append("")
        lines.append("| Criterion | Score | Status | Details |")
        lines.append("|-----------|-------|--------|---------|")
        for c in criteria:
            status = "Pass" if c.get("passed") else "Fail"
            lines.append(
                f"| {c.get('name', 'N/A')} | {c.get('score', 'N/A')}/100 "
                f"| {status} | {c.get('detail', '')} |"
            )
        lines.append("")

    # Issues
    issues = evaluation.get("issues", [])
    if issues:
        lines.append("## Issues Found")
        lines.append("")
        for issue in issues:
            lines.append(f"- {issue}")
        lines.append("")

    # Escalation reason (only for escalated cases)
    if recommendation == "escalate":
        lines.append("## Escalation Details")
        lines.append("")
        lines.append(
            "This verification has been escalated to a human arbiter because "
            "the AI verifier could not make a confident determination."
        )
        lines.append("")
        reason = evaluation.get("escalation_reason", "No specific reason provided.")
        lines.append(f"**Reason:** {reason}")
        lines.append("")
        lines.append(
            "The arbiter should review the test evidence below and the issues "
            "listed above, then call the `arbitrate()` function on the smart "
            "contract to approve or reject the deliverable."
        )
        lines.append("")

    # Test evidence detail
    evidence_detail = report.get("evidence_detail", [])
    if evidence_detail:
        lines.append("## Test Evidence")
        lines.append("")
        lines.append(
            f"**Tests run:** {summary.get('total_tests', 0)} | "
            f"**Passed:** {summary.get('passed', 0)} | "
            f"**Failed:** {summary.get('failed', 0)}"
        )
        lines.append("")

        for i, tc in enumerate(evidence_detail, 1):
            status = "PASS" if tc.get("passed") else "FAIL"
            lines.append(f"### Test {i}: [{status}] {tc.get('description', 'Unnamed')}")
            lines.append("")
            lines.append(f"- **Endpoint:** `{tc.get('method')} {tc.get('endpoint')}`")
            lines.append(f"- **Input:** `{json.dumps(tc.get('input'))}`")
            lines.append(
                f"- **Expected:** status {tc.get('expected_status')}"
                + (f", result = {tc.get('expected_result')}" if tc.get('expected_result') is not None else "")
            )
            actual_body = tc.get("actual_body", {})
            actual_result = actual_body.get("result") if isinstance(actual_body, dict) else None
            lines.append(
                f"- **Actual:** status {tc.get('actual_status')}"
                + (f", result = {actual_result}" if actual_result is not None else "")
            )
            if tc.get("error"):
                lines.append(f"- **Error:** {tc['error']}")
            lines.append("")

    lines.append("---")
    lines.append(
        "*This report was generated by the AI-Verified Escrow verification system.*"
    )

    return "\n".join(lines)
