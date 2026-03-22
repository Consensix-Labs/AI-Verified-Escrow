"""
Verification Engine -- orchestrates the full verification pipeline.

This is the core logic that:
  1. Loads the project config and requirements.
  2. Checks the deliverable hash against the on-chain record.
  3. Runs the appropriate runner to exercise the deliverable.
  4. Sends evidence to the AI evaluator.
  5. Records the result on-chain.
  6. Generates reports.

The engine is runner/evaluator-agnostic -- it selects the right
implementations based on the project config, so adding new requirement
types (test suites, visual designs, etc.) only requires writing new
runner/evaluator pairs.
"""

import json
import hashlib
import io
import sys
from pathlib import Path
from typing import Any

from runners.api_runner import ApiRunner
from evaluators.openapi_evaluator import OpenApiEvaluator
from reports.generator import generate_report
import contract_interface as ci


class _TeeWriter:
    """Write to both the original stream and a string buffer."""
    def __init__(self, original):
        self.original = original
        self.buffer = io.StringIO()

    def write(self, text):
        self.original.write(text)
        self.buffer.write(text)

    def flush(self):
        self.original.flush()

    def getvalue(self):
        return self.buffer.getvalue()


def _select_runner(runner_type: str):
    """Pick the right runner based on the project config."""
    runners = {
        "api": ApiRunner(),
    }
    # PRODUCTION: add "test_suite", "visual", etc. as new runners are built
    if runner_type not in runners:
        raise ValueError(f"Unknown runner type: {runner_type}. Available: {list(runners.keys())}")
    return runners[runner_type]


def _select_evaluator(req_type: str):
    """Pick the right evaluator based on the requirements type."""
    evaluators = {
        "openapi": OpenApiEvaluator(),
    }
    # PRODUCTION: add "test_suite", "pdf_spec", "visual_design", etc.
    if req_type not in evaluators:
        raise ValueError(f"Unknown requirement type: {req_type}. Available: {list(evaluators.keys())}")
    return evaluators[req_type]


def verify_deliverable(
    contract_address: str,
    project_id: int,
    sample_dir: str,
    deliverable_variant: str,
    output_dir: str = "/app/output/reports",
) -> dict[str, Any]:
    """
    Run the full verification pipeline for a deliverable.

    Args:
        contract_address: Deployed AIVerifiedEscrow address
        project_id: On-chain project ID
        sample_dir: Path to the sample project directory (contains project.json)
        deliverable_variant: Which deliverable subdirectory to test
        output_dir: Where to write reports

    Returns:
        Dict with verification result and report paths.
    """
    sample_path = Path(sample_dir)
    config_path = sample_path / "project.json"

    with open(config_path) as f:
        config = json.load(f)

    requirements_rel = config["requirements"]["path"]
    requirements_path = sample_path / requirements_rel
    deliverable_path = sample_path / "deliverables" / deliverable_variant

    if not deliverable_path.exists():
        raise FileNotFoundError(f"Deliverable not found: {deliverable_path}")

    # Capture all console output so it can be saved alongside the reports
    tee = _TeeWriter(sys.stdout)
    sys.stdout = tee

    try:
        return _run_verification(
            config, requirements_path, deliverable_path, deliverable_variant,
            contract_address, project_id, output_dir, tee,
        )
    finally:
        sys.stdout = tee.original


def _run_verification(
    config: dict,
    requirements_path: Path,
    deliverable_path: Path,
    deliverable_variant: str,
    contract_address: str,
    project_id: int,
    output_dir: str,
    tee: _TeeWriter,
) -> dict[str, Any]:
    """Inner verification logic, separated so stdout capture wraps cleanly."""

    print(f"\n{'='*60}")
    print(f"VERIFICATION: {config.get('name', 'Unknown')} -- variant: {deliverable_variant}")
    print(f"{'='*60}\n")

    # ── Step 1: Hash check ──────────────────────────────────────────────
    # Compute the deliverable hash and compare with what's on-chain.
    #
    # PRODUCTION: If these don't match, this should be recorded on-chain
    # to prevent accountability gaps. See whitepaper for discussion.
    # For the PoC we log the check but proceed on the happy path.

    deliverable_hash = ci.compute_hash(str(deliverable_path))
    print(f"  Deliverable hash: {deliverable_hash}")

    on_chain = ci.get_project(contract_address, project_id)
    on_chain_hash = on_chain.get("deliverableHash", "")
    print(f"  On-chain hash:    {on_chain_hash}")

    if deliverable_hash != on_chain_hash:
        print("  WARNING: Hash mismatch! In production, this would be recorded on-chain.")
        print("  Proceeding with verification for PoC purposes.\n")
    else:
        print("  Hash verified -- deliverable matches on-chain record.\n")

    # ── Step 2: Run the deliverable ─────────────────────────────────────
    runner = _select_runner(config["runner"])
    print("  Running deliverable and collecting evidence...")

    evidence = runner.run(
        deliverable_path=str(deliverable_path),
        requirements_path=str(requirements_path),
        project_config=config,
    )

    # ── Step 3: AI evaluation ───────────────────────────────────────────
    print("\n  Sending evidence to AI evaluator...")

    with open(requirements_path) as f:
        requirements_text = f.read()

    evaluator = _select_evaluator(config["requirements"]["type"])
    evaluation = evaluator.evaluate(requirements_text, evidence, config)

    score = evaluation.get("score", 0)
    confidence = evaluation.get("confidence", "low")
    recommendation = evaluation.get("recommendation", "escalate")
    model_id = evaluation.get("model_id", "unknown")

    print(f"\n  AI Evaluation Result:")
    print(f"    Score:          {score}/100")
    print(f"    Confidence:     {confidence}")
    print(f"    Recommendation: {recommendation}")
    print(f"    Model:          {model_id}")

    # ── Step 4: Record on-chain ─────────────────────────────────────────
    # Map confidence string to Solidity enum (0 = High, 1 = Low)
    confidence_enum = 0 if confidence == "high" else 1

    # Hash the full evaluation as the summary reference stored on-chain
    summary_json = json.dumps(evaluation, sort_keys=True, default=str)
    summary_hash = hashlib.sha256(summary_json.encode()).hexdigest()

    print(f"\n  Recording verification on-chain...")
    receipt = ci.record_verification(
        contract_address=contract_address,
        project_id=project_id,
        score=score,
        confidence=confidence_enum,
        summary_hash=summary_hash,
        model_id=model_id,
    )
    print(f"  Transaction hash: {receipt.transactionHash.hex()}")

    # Check resulting project status
    updated = ci.get_project(contract_address, project_id)
    print(f"  Project status:   {updated['status']}")

    # ── Step 5: Generate reports ────────────────────────────────────────
    print(f"\n  Generating reports...")
    report_paths = generate_report(
        project_id=project_id,
        project_config=config,
        evidence=evidence,
        evaluation=evaluation,
        contract_address=contract_address,
        deliverable_hash=deliverable_hash,
        output_dir=output_dir,
        console_log=tee.getvalue(),
    )

    print(f"  JSON report:    {report_paths['json_path']}")
    print(f"  Markdown report: {report_paths['markdown_path']}")
    print(f"  Console log:     {report_paths['log_path']}")

    print(f"\n{'='*60}")
    print(f"VERIFICATION COMPLETE -- {recommendation.upper()}")
    print(f"{'='*60}\n")

    return {
        "project_id": project_id,
        "score": score,
        "confidence": confidence,
        "recommendation": recommendation,
        "status": updated["status"],
        "report_paths": report_paths,
        "summary_hash": summary_hash,
    }
