#!/bin/bash
#
# Run all four Calculator API variants through the verification pipeline.
#
# Prerequisites:
#   - Ethereum network running (e.g. ./eth.sh start in the starter pack)
#   - .env configured with RPC_URL, private keys, OpenAI key, and CONTRACT_ADDRESS
#   - Contract already deployed (docker compose run --rm verifier deploy)
#
# Usage:
#   ./run_all_variants.sh

set -e

SAMPLE_DIR="/app/samples/calculator_api"
VARIANTS=("complete" "missing_endpoint" "buggy" "crash_on_edge_case")

echo "============================================================"
echo "  AI-Verified Escrow -- Running all Calculator API variants"
echo "============================================================"
echo ""

for VARIANT in "${VARIANTS[@]}"; do
    echo "------------------------------------------------------------"
    echo "  Variant: ${VARIANT}"
    echo "------------------------------------------------------------"
    echo ""

    # Create a new escrow project
    echo "  Creating project..."
    CREATE_OUTPUT=$(docker compose run --rm verifier create-project \
        --sample-dir "$SAMPLE_DIR" --amount 1.0 2>&1)

    # Extract project ID from the output line "Project created with ID: N"
    PROJECT_ID=$(echo "$CREATE_OUTPUT" | \
        grep 'Project created with ID: ' | \
        sed 's/.*Project created with ID: //')

    if [ -z "$PROJECT_ID" ]; then
        echo "  ERROR: Could not parse project ID from create-project output:"
        echo "$CREATE_OUTPUT"
        exit 1
    fi

    echo "  Project ID: ${PROJECT_ID}"

    # Submit the deliverable
    echo "  Submitting deliverable..."
    docker compose run --rm verifier submit \
        --project-id "$PROJECT_ID" \
        --sample-dir "$SAMPLE_DIR" \
        --variant "$VARIANT" 2>&1

    # Run verification
    echo "  Running verification..."
    docker compose run --rm verifier verify \
        --project-id "$PROJECT_ID" \
        --sample-dir "$SAMPLE_DIR" \
        --variant "$VARIANT" 2>&1

    # Show final status
    echo ""
    echo "  Final status:"
    docker compose run --rm verifier status --project-id "$PROJECT_ID" 2>&1

    echo ""
done

echo "============================================================"
echo "  All variants complete. Reports are in ./reports/"
echo "============================================================"
