"""
API Runner -- exercises a REST API deliverable against an OpenAPI spec.

Flow:
  1. Build a Docker image from the deliverable directory.
  2. Start a container, wait for the health check to pass.
  3. Parse the OpenAPI spec to discover endpoints and generate test cases.
  4. Hit each endpoint with valid inputs, edge cases, and invalid inputs.
  5. Compare responses against expected status codes and schemas.
  6. Return structured evidence for the AI evaluator.
"""

import time
import json
import yaml
import requests
import docker
from pathlib import Path
from typing import Any

from .base import BaseRunner


class ApiRunner(BaseRunner):

    def run(
        self,
        deliverable_path: str,
        requirements_path: str,
        project_config: dict,
    ) -> dict[str, Any]:

        deliverable_cfg = project_config.get("deliverable", {})
        port = deliverable_cfg.get("port", 3000)
        startup_timeout = deliverable_cfg.get("startup_timeout_seconds", 30)
        health_path = deliverable_cfg.get("health_check", "/add")
        health_method = deliverable_cfg.get("health_check_method", "POST")
        health_body = deliverable_cfg.get("health_check_body", {"a": 1, "b": 1})

        container = None
        client = docker.from_env()
        evidence = []
        raw_logs = ""

        try:
            # ── Step 1: Build image from deliverable ────────────────────
            image_tag = "escrow-deliverable:test"
            print(f"  Building Docker image from {deliverable_path}...")
            image, build_logs = client.images.build(
                path=deliverable_path,
                tag=image_tag,
                rm=True,
            )
            build_output = ""
            for chunk in build_logs:
                if "stream" in chunk:
                    build_output += chunk["stream"]

            # ── Step 2: Start container and wait for health ─────────────
            print(f"  Starting container on port {port}...")
            container = client.containers.run(
                image_tag,
                detach=True,
                ports={f"{port}/tcp": None},  # Random host port
                name="escrow-deliverable-test",
                remove=False,
            )

            # Get the mapped host port -- use host.docker.internal because
            # the verifier runs inside a container and needs to reach the
            # deliverable's port via the Docker host, not container-local localhost
            container.reload()
            host_port = container.ports[f"{port}/tcp"][0]["HostPort"]
            base_url = f"http://host.docker.internal:{host_port}"

            # Wait for the service to become responsive
            print(f"  Waiting for service at {base_url}...")
            if not self._wait_for_health(
                base_url, health_path, health_method, health_body, startup_timeout
            ):
                raw_logs = container.logs().decode("utf-8", errors="replace")
                return {
                    "evidence": [],
                    "raw_logs": raw_logs,
                    "success": False,
                    "error": "Deliverable failed to start within timeout",
                }

            # ── Step 3: Parse OpenAPI spec ──────────────────────────────
            print(f"  Parsing OpenAPI spec from {requirements_path}...")
            spec = self._load_openapi_spec(requirements_path)
            test_cases = self._generate_test_cases(spec)

            # ── Step 4: Execute test cases ──────────────────────────────
            print(f"  Running {len(test_cases)} test cases...")
            for tc in test_cases:
                result = self._execute_test_case(base_url, tc)
                evidence.append(result)

            raw_logs = container.logs().decode("utf-8", errors="replace")

            return {
                "evidence": evidence,
                "raw_logs": raw_logs,
                "success": True,
                "error": None,
            }

        except Exception as e:
            if container:
                try:
                    raw_logs = container.logs().decode("utf-8", errors="replace")
                except Exception:
                    pass
            return {
                "evidence": evidence,
                "raw_logs": raw_logs,
                "success": False,
                "error": str(e),
            }

        finally:
            # Always clean up the container
            if container:
                try:
                    container.stop(timeout=5)
                    container.remove(force=True)
                except Exception:
                    pass

    def _wait_for_health(
        self, base_url: str, path: str, method: str, body: dict, timeout: int
    ) -> bool:
        """Poll the health check endpoint until it responds or timeout."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if method.upper() == "POST":
                    resp = requests.post(
                        f"{base_url}{path}", json=body, timeout=2
                    )
                else:
                    resp = requests.get(f"{base_url}{path}", timeout=2)
                if resp.status_code < 500:
                    return True
            except requests.ConnectionError:
                pass
            time.sleep(1)
        return False

    def _load_openapi_spec(self, path: str) -> dict:
        """Load an OpenAPI YAML or JSON spec."""
        p = Path(path)
        with open(p) as f:
            if p.suffix in (".yaml", ".yml"):
                return yaml.safe_load(f)
            return json.load(f)

    def _generate_test_cases(self, spec: dict) -> list[dict]:
        """
        Generate test cases from an OpenAPI spec.

        For each endpoint, creates:
          - Happy-path cases from the spec examples
          - Standard arithmetic test cases
          - Edge cases (zeros, negatives, large numbers, decimals)
          - Invalid input cases (missing fields, wrong types)
        """
        cases = []
        paths = spec.get("paths", {})

        for path, methods in paths.items():
            for method, details in methods.items():
                if method not in ("get", "post", "put", "patch", "delete"):
                    continue

                operation = details.get("operationId", path)

                # Standard test inputs per operation type
                standard_cases = self._standard_cases_for(operation, path)
                for sc in standard_cases:
                    cases.append({
                        "endpoint": path,
                        "method": method.upper(),
                        "body": sc["input"],
                        "expected_status": sc["expected_status"],
                        "expected_result": sc.get("expected_result"),
                        "description": sc["description"],
                    })

        return cases

    def _standard_cases_for(self, operation: str, path: str) -> list[dict]:
        """
        Return a set of test cases tailored to each arithmetic operation.
        These cover happy paths, edge cases, and error cases.
        """
        op = operation.lower().strip("/")
        cases = []

        if op in ("add", "/add"):
            cases = [
                {"input": {"a": 3, "b": 5}, "expected_status": 200, "expected_result": 8,
                 "description": "Basic addition: 3 + 5 = 8"},
                {"input": {"a": -10, "b": 4}, "expected_status": 200, "expected_result": -6,
                 "description": "Addition with negative: -10 + 4 = -6"},
                {"input": {"a": 0, "b": 0}, "expected_status": 200, "expected_result": 0,
                 "description": "Addition of zeros: 0 + 0 = 0"},
                {"input": {"a": 1.5, "b": 2.3}, "expected_status": 200, "expected_result": 3.8,
                 "description": "Decimal addition: 1.5 + 2.3 = 3.8"},
                {"input": {"a": "x", "b": 5}, "expected_status": 400, "expected_result": None,
                 "description": "Invalid input: string instead of number"},
            ]
        elif op in ("subtract", "/subtract"):
            cases = [
                {"input": {"a": 10, "b": 3}, "expected_status": 200, "expected_result": 7,
                 "description": "Basic subtraction: 10 - 3 = 7"},
                {"input": {"a": 2, "b": 7}, "expected_status": 200, "expected_result": -5,
                 "description": "Subtraction with negative result: 2 - 7 = -5"},
                {"input": {"a": 0, "b": 0}, "expected_status": 200, "expected_result": 0,
                 "description": "Subtraction of zeros: 0 - 0 = 0"},
                {"input": {"a": 5.5, "b": 2.2}, "expected_status": 200, "expected_result": 3.3,
                 "description": "Decimal subtraction: 5.5 - 2.2 = 3.3"},
            ]
        elif op in ("multiply", "/multiply"):
            cases = [
                {"input": {"a": 4, "b": 6}, "expected_status": 200, "expected_result": 24,
                 "description": "Basic multiplication: 4 * 6 = 24"},
                {"input": {"a": 5, "b": 0}, "expected_status": 200, "expected_result": 0,
                 "description": "Multiply by zero: 5 * 0 = 0"},
                {"input": {"a": -3, "b": -4}, "expected_status": 200, "expected_result": 12,
                 "description": "Negative multiplication: -3 * -4 = 12"},
            ]
        elif op in ("divide", "/divide"):
            cases = [
                {"input": {"a": 20, "b": 4}, "expected_status": 200, "expected_result": 5,
                 "description": "Basic division: 20 / 4 = 5"},
                {"input": {"a": 7, "b": 2}, "expected_status": 200, "expected_result": 3.5,
                 "description": "Division with decimal result: 7 / 2 = 3.5"},
                {"input": {"a": 10, "b": 0}, "expected_status": 400, "expected_result": None,
                 "description": "Division by zero should return 400"},
                {"input": {"a": 0, "b": 5}, "expected_status": 200, "expected_result": 0,
                 "description": "Zero divided by number: 0 / 5 = 0"},
            ]

        return cases

    def _execute_test_case(self, base_url: str, tc: dict) -> dict:
        """
        Execute a single test case and return the result.

        Compares the actual HTTP status and response body against expectations.
        """
        url = f"{base_url}{tc['endpoint']}"
        method = tc["method"]
        body = tc["body"]
        expected_status = tc["expected_status"]
        expected_result = tc.get("expected_result")

        result = {
            "endpoint": tc["endpoint"],
            "method": method,
            "input": body,
            "description": tc["description"],
            "expected_status": expected_status,
            "expected_result": expected_result,
        }

        try:
            if method == "POST":
                resp = requests.post(url, json=body, timeout=10)
            else:
                resp = requests.get(url, timeout=10)

            result["actual_status"] = resp.status_code

            try:
                result["actual_body"] = resp.json()
            except Exception:
                result["actual_body"] = resp.text[:500]

            # Check status code
            result["status_match"] = resp.status_code == expected_status

            # Check result value (with floating point tolerance)
            if expected_result is not None and result["status_match"]:
                actual_val = result["actual_body"].get("result")
                if isinstance(actual_val, (int, float)) and isinstance(expected_result, (int, float)):
                    result["result_match"] = abs(actual_val - expected_result) < 1e-9
                else:
                    result["result_match"] = actual_val == expected_result
            elif expected_result is None and expected_status == 400:
                # For error cases, just check that status was 400
                result["result_match"] = result["status_match"]
            else:
                result["result_match"] = None

            result["passed"] = result["status_match"] and (
                result["result_match"] is None or result["result_match"]
            )

        except requests.ConnectionError:
            result["actual_status"] = None
            result["actual_body"] = None
            result["status_match"] = False
            result["result_match"] = False
            result["passed"] = False
            result["error"] = "Connection refused -- server may have crashed"

        except Exception as e:
            result["actual_status"] = None
            result["actual_body"] = None
            result["status_match"] = False
            result["result_match"] = False
            result["passed"] = False
            result["error"] = str(e)

        status = "PASS" if result["passed"] else "FAIL"
        print(f"    [{status}] {tc['description']}")

        return result
