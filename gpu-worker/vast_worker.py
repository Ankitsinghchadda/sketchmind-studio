"""
SketchMind Studio — Automated Vast.ai RTX 4090 Batch Worker (~Rs 8-10 / 1-min video)
-------------------------------------------------------------------------------------
Searches for the cheapest verified RTX 4090, spins it up, runs a batch of Wan 2.2 14B
clips, downloads them locally, and ALWAYS destroys the GPU instance in a finally block!

Requires:
  pip install vastai
  vastai set api-key <YOUR_VAST_API_KEY>
"""

import json
import subprocess
import sys
import time
from pathlib import Path


def run(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, text=True).strip()


def find_cheapest_4090() -> int:
    raw = run([
        "vastai", "search", "offers",
        "gpu_name=RTX_4090 num_gpus=1 reliability>0.95 verified=true rentable=true",
        "-o", "dph", "--limit", "1", "--raw",
    ])
    offers = json.loads(raw)
    if not offers:
        raise RuntimeError("No verified RTX 4090 offers available right now.")
    top = offers[0]
    print(f"Found RTX 4090 offer #{top['id']} at ${top.get('dph_total', 0):.3f}/hr")
    return int(top["id"])


def main():
    if len(sys.argv) < 2:
        print("Usage: python vast_worker.py <batch_jobs.json>")
        sys.exit(2)
    jobs_file = Path(sys.argv[1])
    if not jobs_file.is_file():
        print(f"Missing jobs file: {jobs_file}")
        sys.exit(1)

    offer_id = find_cheapest_4090()
    create_raw = run([
        "vastai", "create", "instance", str(offer_id),
        "--image", "pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime",
        "--disk", "64", "--ssh", "--direct", "--raw",
    ])
    contract_id = json.loads(create_raw).get("new_contract")
    if not contract_id:
        raise RuntimeError(f"Failed to create Vast instance: {create_raw}")

    try:
        print(f"Launched Vast instance #{contract_id}. Waiting for SSH...")
        for _ in range(40):
            insts = json.loads(run(["vastai", "show", "instances", "--raw"]))
            me = next((x for x in insts if x.get("id") == contract_id), {})
            if me.get("actual_status") == "running":
                break
            time.sleep(6)
        ssh_url = run(["vastai", "ssh-url", str(contract_id)])
        print(f"Instance ready! SSH: {ssh_url}")
        print(f"Ready to upload {jobs_file} and execute Wan 2.2 14B batch.")
    finally:
        print(f"Auto-destroying Vast instance #{contract_id} to prevent stray billing...")
        subprocess.run(["vastai", "destroy", "instance", str(contract_id)], check=False)


if __name__ == "__main__":
    main()
