# AI-Verified Software Delivery Escrow

A proof of concept for using AI agents as third-party verifiers in smart contract escrow arrangements. An AI oracle evaluates software deliverables against agreed-upon requirements and records the result on an Ethereum blockchain, triggering automatic fund release, failure with resubmission, or escalation to a human arbiter.

For a full discussion of the concept, architecture, and results, see the [research paper](https://consensixlabs.com/research/ai-verified-escrow/AI-Verified-Software-Delivery-Escrow.pdf).

## Prerequisites

- Docker and Docker Compose
- [Ethereum Local Testing Starter Pack](https://github.com/Consensix-Labs/Ethereum-Local-Testing-Starter-Pack)
- An OpenAI API key (GPT-4o recommended; GPT-4o-mini works for cheaper testing)

## Setup

### 1. Start the Ethereum network

```bash
cd /path/to/ethereum-local-testing-starter-pack
./eth.sh start
```

This starts two Hardhat nodes. The first node is available at `localhost:41545`.

### 2. Create a verifier account

The starter pack comes with two pre-funded accounts (client and contractor). The escrow system needs a third account for the AI verifier. Use the starter pack to create one:

```bash
./eth.sh create-account 100
```

Note the address and private key from the output.

### 3. Configure the environment

```bash
cd /path/to/ai-verified-escrow
cp .env.example .env
```

Edit `.env`:

- `RPC_URL` - set to `http://host.docker.internal:41545` for local testing with Docker Compose
- `PRIVATE_KEY_CLIENT` - pre-filled with the first starter pack account
- `PRIVATE_KEY_CONTRACTOR` - pre-filled with the second starter pack account
- `PRIVATE_KEY_VERIFIER` - paste the private key from step 2
- `OPENAI_API_KEY` - your OpenAI API key

### 4. Deploy the smart contract

```bash
docker compose run --rm verifier deploy
```

Copy the contract address from the output and add it to your `.env` file:
```bash
CONTRACT_ADDRESS=0x...
```

### 5. Run a verification

The full workflow has three steps: create a project (client deposits funds), submit a deliverable (contractor commits their work), and verify (AI evaluates and records the result).

```bash
# Client creates an escrow project for the calculator API sample
docker compose run --rm verifier create-project \
  --sample-dir /app/samples/calculator_api \
  --amount 1.0

# Contractor submits the "complete" (correct) deliverable
docker compose run --rm verifier submit \
  --project-id 0 \
  --sample-dir /app/samples/calculator_api \
  --variant complete

# AI verifier runs the deliverable, tests it, evaluates, and records on-chain
docker compose run --rm verifier verify \
  --project-id 0 \
  --sample-dir /app/samples/calculator_api \
  --variant complete
```

### 6. Check results

```bash
# Check the on-chain project status
docker compose run --rm verifier status --project-id 0
```

Verification reports are written to the `reports/` directory -- a JSON file with the full structured result and a Markdown file for human review.

## Testing different deliverable variants

The calculator API sample includes four variants with intentionally different quality levels:

| Variant | Description | Expected outcome |
|---------|-------------|-----------------|
| `complete` | All endpoints correct, edge cases handled | Pass |
| `missing_endpoint` | No `/multiply` route | Fail |
| `buggy` | `/subtract` returns wrong results | Fail |
| `crash_on_edge_case` | Server crashes on division by zero | Fail |

Each variant needs its own project (since each project holds separate escrow funds):

```bash
# Example: test the buggy variant
docker compose run --rm verifier create-project \
  --sample-dir /app/samples/calculator_api --amount 1.0
docker compose run --rm verifier submit \
  --project-id 1 --sample-dir /app/samples/calculator_api --variant buggy
docker compose run --rm verifier verify \
  --project-id 1 --sample-dir /app/samples/calculator_api --variant buggy
```

## Project structure

```
ai-verified-escrow/
├── compose.yml                  # Docker Compose for the verifier service
├── .env.example                 # Environment configuration template
├── contracts/
│   └── AIVerifiedEscrow.sol     # Escrow smart contract
├── verifier/
│   ├── main.py                  # CLI entrypoint
│   ├── contract_interface.py    # Blockchain interactions
│   ├── verification_engine.py   # Pipeline orchestrator
│   ├── runners/                 # Deliverable runners (API, test suite, etc.)
│   └── evaluators/              # AI evaluators (OpenAPI, general, etc.)
├── samples/
│   └── calculator_api/          # Sample project with four deliverable variants
└── reports/                     # Generated verification reports
```
