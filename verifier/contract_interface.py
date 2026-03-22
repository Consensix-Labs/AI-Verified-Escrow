"""
Blockchain interface for the AIVerifiedEscrow contract.

Handles compilation, deployment, and all contract interactions.
Reads connection details from environment variables so it works
against any EVM-compatible chain (local Hardhat, Sepolia, mainnet, etc.).
"""

import json
import os
import hashlib
from pathlib import Path

from web3 import Web3
from solcx import compile_standard, install_solc

# ── Solidity compiler version matching the contract pragma ──────────────
SOLC_VERSION = "0.8.28"

# ── Path to the contract source (relative to project root) ─────────────
CONTRACT_DIR = Path(__file__).resolve().parent.parent / "contracts"
CONTRACT_FILE = "AIVerifiedEscrow.sol"

# ── Compiled artifact cache ─────────────────────────────────────────────
ARTIFACT_PATH = Path(__file__).resolve().parent / "artifacts" / "AIVerifiedEscrow.json"


def _get_web3() -> Web3:
    """Connect to the configured RPC endpoint."""
    rpc_url = os.environ.get("RPC_URL", "http://localhost:41545")
    w3 = Web3(Web3.HTTPProvider(rpc_url))
    if not w3.is_connected():
        raise ConnectionError(f"Cannot connect to Ethereum node at {rpc_url}")
    return w3


def _get_account(w3: Web3, env_key: str):
    """Load a private key from an env var and return an account object."""
    pk = os.environ.get(env_key)
    if not pk:
        raise EnvironmentError(f"Environment variable {env_key} is not set")
    return w3.eth.account.from_key(pk)


def compile_contract() -> dict:
    """
    Compile the Solidity contract and cache the artifact.
    Returns the compiled artifact dict with 'abi' and 'bytecode'.
    """
    if ARTIFACT_PATH.exists():
        with open(ARTIFACT_PATH) as f:
            return json.load(f)

    install_solc(SOLC_VERSION)

    source_path = CONTRACT_DIR / CONTRACT_FILE
    with open(source_path) as f:
        source_code = f.read()

    compiled = compile_standard(
        {
            "language": "Solidity",
            "sources": {CONTRACT_FILE: {"content": source_code}},
            "settings": {
                "outputSelection": {
                    "*": {"*": ["abi", "evm.bytecode"]}
                }
            },
        },
        solc_version=SOLC_VERSION,
    )

    contract_data = compiled["contracts"][CONTRACT_FILE]["AIVerifiedEscrow"]
    artifact = {
        "abi": contract_data["abi"],
        "bytecode": contract_data["evm"]["bytecode"]["object"],
    }

    ARTIFACT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(ARTIFACT_PATH, "w") as f:
        json.dump(artifact, f, indent=2)

    return artifact


def deploy_contract() -> str:
    """
    Deploy AIVerifiedEscrow to the configured chain.
    Uses PRIVATE_KEY_CLIENT as the deployer (arbitrary choice -- the contract
    has no owner concept, so any funded account works).
    Returns the deployed contract address.
    """
    w3 = _get_web3()
    deployer = _get_account(w3, "PRIVATE_KEY_CLIENT")
    artifact = compile_contract()

    contract = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])

    tx = contract.constructor().build_transaction({
        "from": deployer.address,
        "nonce": w3.eth.get_transaction_count(deployer.address),
        "gas": 5_000_000,
        "gasPrice": w3.eth.gas_price,
    })

    signed = deployer.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)

    if receipt.status != 1:
        raise RuntimeError("Contract deployment failed")

    return receipt.contractAddress


def get_contract(address: str):
    """Return a Web3 contract instance at the given address."""
    w3 = _get_web3()
    artifact = compile_contract()
    return w3.eth.contract(address=address, abi=artifact["abi"]), w3


def _send_tx(w3: Web3, account, tx_builder, value: int = 0) -> dict:
    """Build, sign, send a transaction and return the receipt."""
    tx = tx_builder.build_transaction({
        "from": account.address,
        "nonce": w3.eth.get_transaction_count(account.address),
        "gas": 3_000_000,
        "gasPrice": w3.eth.gas_price,
        "value": value,
    })
    signed = account.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
    if receipt.status != 1:
        raise RuntimeError(f"Transaction failed: {tx_hash.hex()}")
    return receipt


# ── High-level contract operations ──────────────────────────────────────

def create_project(
    contract_address: str,
    contractor_address: str,
    verifier_address: str,
    arbiter_address: str,
    requirements_hash: str,
    pass_threshold: int,
    deadline: int,
    amount_wei: int,
) -> int:
    """
    Client creates a new escrow project and deposits funds.
    Returns the project ID.
    """
    contract, w3 = get_contract(contract_address)
    client = _get_account(w3, "PRIVATE_KEY_CLIENT")

    receipt = _send_tx(
        w3, client,
        contract.functions.createProject(
            contractor_address,
            verifier_address,
            arbiter_address,
            requirements_hash,
            pass_threshold,
            deadline,
        ),
        value=amount_wei,
    )

    # Extract project ID from the ProjectCreated event
    event = contract.events.ProjectCreated().process_receipt(receipt)
    if not event:
        raise RuntimeError("ProjectCreated event not found in receipt")

    return event[0]["args"]["projectId"]


def submit_deliverable(
    contract_address: str,
    project_id: int,
    deliverable_hash: str,
) -> dict:
    """Contractor submits a deliverable hash on-chain."""
    contract, w3 = get_contract(contract_address)
    contractor = _get_account(w3, "PRIVATE_KEY_CONTRACTOR")

    return _send_tx(
        w3, contractor,
        contract.functions.submitDeliverable(project_id, deliverable_hash),
    )


def record_verification(
    contract_address: str,
    project_id: int,
    score: int,
    confidence: int,  # 0 = High, 1 = Low (matches Solidity enum order)
    summary_hash: str,
    model_id: str,
) -> dict:
    """AI verifier records the evaluation result on-chain."""
    contract, w3 = get_contract(contract_address)
    verifier = _get_account(w3, "PRIVATE_KEY_VERIFIER")

    return _send_tx(
        w3, verifier,
        contract.functions.recordVerification(
            project_id, score, confidence, summary_hash, model_id,
        ),
    )


def get_project(contract_address: str, project_id: int) -> dict:
    """Read project details from the contract."""
    contract, w3 = get_contract(contract_address)
    result = contract.functions.getProject(project_id).call()

    status_names = [
        "Created", "DeliverableSubmitted", "Completed",
        "Failed", "EscalatedToHuman", "Refunded",
    ]

    return {
        "client": result[0],
        "contractor": result[1],
        "verifier": result[2],
        "arbiter": result[3],
        "amount": result[4],
        "requirementsHash": result[5],
        "deliverableHash": result[6],
        "passThreshold": result[7],
        "status": status_names[result[8]],
        "deadline": result[9],
    }


def compute_hash(path: str) -> str:
    """
    Compute a SHA-256 hash of a file or directory.
    For directories, hashes all files sorted by path for determinism.
    """
    h = hashlib.sha256()
    p = Path(path)

    if p.is_file():
        h.update(p.read_bytes())
    elif p.is_dir():
        for file_path in sorted(p.rglob("*")):
            if file_path.is_file():
                # Include relative path in hash so renames are detected
                rel = file_path.relative_to(p)
                h.update(str(rel).encode())
                h.update(file_path.read_bytes())
    else:
        raise FileNotFoundError(f"Path not found: {path}")

    return h.hexdigest()
