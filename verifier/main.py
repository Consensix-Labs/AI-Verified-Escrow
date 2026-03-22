"""
AI-Verified Escrow -- CLI tool for the verification pipeline.

Commands:
  deploy          Deploy the AIVerifiedEscrow contract
  create-project  Create an escrow project (client deposits funds)
  submit          Submit a deliverable hash on-chain (contractor)
  verify          Run full verification: build → test → AI evaluate → record on-chain
  status          Check current project status on-chain
  fund-account    Transfer ETH from one account to another (for setting up test accounts)
"""

import json
import os
import sys
import time
from pathlib import Path

import click
from dotenv import load_dotenv

# Load .env from project root
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(env_path)

import contract_interface as ci


@click.group()
def cli():
    """AI-Verified Software Delivery Escrow -- verification pipeline CLI."""
    pass


@cli.command()
def deploy():
    """Deploy the AIVerifiedEscrow contract to the configured chain."""
    click.echo("Compiling contract...")
    ci.compile_contract()
    click.echo("Deploying contract...")
    address = ci.deploy_contract()
    click.echo(f"\nContract deployed at: {address}")
    click.echo("\nAdd this to your .env file:")
    click.echo(f"  CONTRACT_ADDRESS={address}")


@cli.command("create-project")
@click.option("--contract", envvar="CONTRACT_ADDRESS", help="Deployed contract address")
@click.option("--sample-dir", required=True, help="Path to sample project directory")
@click.option("--amount", default="1.0", help="ETH to escrow (default: 1.0)")
@click.option("--deadline-hours", default=None, type=int, help="Override deadline from project.json")
def create_project(contract, sample_dir, amount, deadline_hours):
    """Create an escrow project with funds deposited by the client."""
    contract = _resolve_contract(contract)
    sample_path = Path(sample_dir)
    config_path = sample_path / "project.json"

    with open(config_path) as f:
        config = json.load(f)

    # Load role addresses from environment
    from web3 import Web3
    w3 = Web3(Web3.HTTPProvider(os.environ.get("RPC_URL", "http://localhost:41545")))
    contractor_addr = w3.eth.account.from_key(os.environ["PRIVATE_KEY_CONTRACTOR"]).address
    verifier_addr = w3.eth.account.from_key(os.environ["PRIVATE_KEY_VERIFIER"]).address
    arbiter_addr = w3.eth.account.from_key(
        os.environ.get("PRIVATE_KEY_ARBITER", os.environ["PRIVATE_KEY_CLIENT"])
    ).address

    # Compute requirements hash
    req_path = sample_path / config["requirements"]["path"]
    requirements_hash = ci.compute_hash(str(req_path))

    threshold = config.get("pass_threshold", 70)
    hours = deadline_hours or config.get("deadline_hours", 168)

    # Deadline: current time + hours
    latest_block = w3.eth.get_block("latest")
    deadline = latest_block.timestamp + (hours * 3600)

    amount_wei = w3.to_wei(amount, "ether")

    click.echo(f"Creating project: {config.get('name', 'Unknown')}")
    click.echo(f"  Client:     {w3.eth.account.from_key(os.environ['PRIVATE_KEY_CLIENT']).address}")
    click.echo(f"  Contractor: {contractor_addr}")
    click.echo(f"  Verifier:   {verifier_addr}")
    click.echo(f"  Arbiter:    {arbiter_addr}")
    click.echo(f"  Amount:     {amount} ETH")
    click.echo(f"  Threshold:  {threshold}/100")
    click.echo(f"  Deadline:   {hours} hours from now")

    project_id = ci.create_project(
        contract_address=contract,
        contractor_address=contractor_addr,
        verifier_address=verifier_addr,
        arbiter_address=arbiter_addr,
        requirements_hash=requirements_hash,
        pass_threshold=threshold,
        deadline=deadline,
        amount_wei=amount_wei,
    )

    click.echo(f"\nProject created with ID: {project_id}")


@cli.command()
@click.option("--contract", envvar="CONTRACT_ADDRESS", help="Deployed contract address")
@click.option("--project-id", required=True, type=int, help="Project ID")
@click.option("--sample-dir", required=True, help="Path to sample project directory")
@click.option("--variant", required=True, help="Deliverable variant (e.g. 'complete', 'buggy')")
def submit(contract, project_id, sample_dir, variant):
    """Contractor submits a deliverable hash on-chain."""
    contract = _resolve_contract(contract)
    deliverable_path = Path(sample_dir) / "deliverables" / variant

    if not deliverable_path.exists():
        click.echo(f"Error: deliverable path not found: {deliverable_path}", err=True)
        sys.exit(1)

    deliverable_hash = ci.compute_hash(str(deliverable_path))
    click.echo(f"Deliverable hash: {deliverable_hash}")

    ci.submit_deliverable(contract, project_id, deliverable_hash)
    click.echo(f"Deliverable submitted for project {project_id}")


@cli.command()
@click.option("--contract", envvar="CONTRACT_ADDRESS", help="Deployed contract address")
@click.option("--project-id", required=True, type=int, help="Project ID")
@click.option("--sample-dir", required=True, help="Path to sample project directory")
@click.option("--variant", required=True, help="Deliverable variant to verify")
@click.option("--output-dir", default="/app/output/reports", help="Output directory for reports")
def verify(contract, project_id, sample_dir, variant, output_dir):
    """Run the full verification pipeline on a submitted deliverable."""
    contract = _resolve_contract(contract)

    from verification_engine import verify_deliverable

    result = verify_deliverable(
        contract_address=contract,
        project_id=project_id,
        sample_dir=sample_dir,
        deliverable_variant=variant,
        output_dir=output_dir,
    )

    click.echo(f"\nFinal result: {result['recommendation'].upper()} (score: {result['score']})")


@cli.command()
@click.option("--contract", envvar="CONTRACT_ADDRESS", help="Deployed contract address")
@click.option("--project-id", required=True, type=int, help="Project ID")
def status(contract, project_id):
    """Check the current status of a project on-chain."""
    contract = _resolve_contract(contract)
    project = ci.get_project(contract, project_id)

    click.echo(f"\nProject {project_id}:")
    click.echo(f"  Status:           {project['status']}")
    click.echo(f"  Client:           {project['client']}")
    click.echo(f"  Contractor:       {project['contractor']}")
    click.echo(f"  Verifier:         {project['verifier']}")
    click.echo(f"  Arbiter:          {project['arbiter']}")
    click.echo(f"  Amount:           {project['amount']} wei")
    click.echo(f"  Pass threshold:   {project['passThreshold']}")
    click.echo(f"  Requirements:     {project['requirementsHash']}")
    click.echo(f"  Deliverable:      {project['deliverableHash']}")
    click.echo(f"  Deadline:         {project['deadline']}")


@cli.command("fund-account")
@click.option("--to", "to_address", required=True, help="Address to fund")
@click.option("--amount", default="100.0", help="ETH to send (default: 100)")
def fund_account(to_address, amount):
    """
    Transfer ETH from the client account to another address.
    Useful for setting up the verifier and arbiter accounts on a local chain.
    """
    from web3 import Web3
    w3 = Web3(Web3.HTTPProvider(os.environ.get("RPC_URL", "http://localhost:41545")))
    sender = w3.eth.account.from_key(os.environ["PRIVATE_KEY_CLIENT"])
    amount_wei = w3.to_wei(amount, "ether")

    tx = {
        "from": sender.address,
        "to": to_address,
        "value": amount_wei,
        "nonce": w3.eth.get_transaction_count(sender.address),
        "gas": 21000,
        "gasPrice": w3.eth.gas_price,
    }

    signed = sender.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    w3.eth.wait_for_transaction_receipt(tx_hash)

    balance = w3.eth.get_balance(to_address)
    click.echo(f"Sent {amount} ETH to {to_address}")
    click.echo(f"New balance: {w3.from_wei(balance, 'ether')} ETH")


def _resolve_contract(address: str | None) -> str:
    """Resolve contract address from CLI argument or CONTRACT_ADDRESS env var."""
    if address:
        return address

    click.echo("Error: No contract address. Use --contract or set CONTRACT_ADDRESS in .env.", err=True)
    sys.exit(1)


if __name__ == "__main__":
    cli()
