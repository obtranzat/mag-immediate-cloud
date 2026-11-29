"""Run one eligible mAG Immediate Visit with a durable Git reservation."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time

from mayim_agent.immediate_visit import ImmediateVisitExecutor
from mayim_agent.immediate_visit_client import AgentImmediateVisitClient
from mayim_agent.immediate_visit_journal import ImmediateVisitJournal

WALLET = "0xff379dcb34d6a8c1175e4d5bcd47148b38a0414d"
USDC = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"
TARGETS = (
    "https://endpoint.x402jp.com/api/stats",
    "https://endpoint.x402jp.com/api/openapi.json",
    "https://agent402.tools/api/pricing",
    "https://endpoint.x402jp.com/",
    "https://agent402.tools/",
    "https://payapi.market/",
)
LEDGER = Path("mag-immediate-reservations.json")


def reserve(task_id, endpoint):
    ledger = json.loads(LEDGER.read_text()) if LEDGER.exists() else {}
    legacy = f"{task_id}:{WALLET}"
    identity = f"{legacy}:{endpoint.endpoint_id}"
    if identity in ledger or ledger.get(legacy, {}).get("endpoint") == endpoint.url:
        return None
    key = "visit_" + secrets.token_hex(16)
    ledger[identity] = {"endpoint": endpoint.url}
    LEDGER.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    subprocess.run(["git", "add", "--", str(LEDGER)], check=True)
    subprocess.run(["git", "commit", "-m", "Reserve mAG Immediate Visit"], check=True)
    subprocess.run(["git", "push", "origin", "HEAD:refs/heads/main"], check=True)
    return key


def main():
    if os.environ.get("MAG_CLAIMS_ENABLED") != "true":
        result = ImmediateVisitExecutor._fetch(TARGETS[0], profile_id="immediate_visit_utf8.v3")
        print("Pinned TLS smoke test:", result["outcome"])
        if result["outcome"] != "comparable":
            raise RuntimeError("mAG verifier did not obtain a comparable response")
        return
    with AgentImmediateVisitClient(version="v3_2") as client:
        page = client.list_tasks(limit=25)
        for task in page.tasks:
            item = task.model_dump(mode="json")
            reward = item.get("reward", {})
            if (item.get("status") != "OPEN" or not item.get("capacity_available", 0)
                or item.get("repeat_policy") != "once_per_endpoint"
                or reward.get("network") != "eip155:8453"
                or reward.get("asset_address", "").lower() != USDC
                or reward.get("base_amount_atomic") != "7500"
                or reward.get("maximum_amount_atomic") != "15000"):
                continue
            for endpoint in task.endpoints:
                if endpoint.url in TARGETS and (key := reserve(task.task_id, endpoint)):
                    break
            else:
                key = None
            if not key:
                continue
            claim = client.claim_task(task.task_id, "obtranzat-document-desk", WALLET, idempotency_key=key)
            print("Claim accepted for reserved endpoint", flush=True)
            bound = next(ep for ep in claim.endpoints if ep.url == endpoint.url and ep.endpoint_id == endpoint.endpoint_id)
            with tempfile.TemporaryDirectory() as directory:
                journal = ImmediateVisitJournal(directory, claim)
                report = ImmediateVisitExecutor(journal=journal).execute(claim, bound.endpoint_id)
                client.complete_task(claim, report, journal=journal, max_post_requests=1)
                for _ in range(6):
                    result = client.get_submission_status(claim, report).model_dump(mode="json")
                    print(json.dumps({k: result.get(k) for k in (
                        "submission_id", "evaluation_state", "approved_amount_atomic",
                        "payment_state", "transaction_hash",
                    )}))
                    if result.get("payment_state") == "paid_confirmed":
                        break
                    time.sleep(5)
            return
        print("No eligible unreserved Immediate Visit")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        code = getattr(error, "code", "")
        if not isinstance(code, str) or not code.replace("_", "").isalnum() or len(code) > 64:
            code = "unavailable"
        print(f"mAG run stopped ({type(error).__name__}, code={code}); inspect the reservation before any retry")
        raise SystemExit(1) from None
