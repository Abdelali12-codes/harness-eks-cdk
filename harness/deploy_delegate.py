#!/usr/bin/env python3
"""Renders harness-delegate.yaml.j2 with CDK outputs and applies to EKS."""
import subprocess
import json
import sys
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

STACK_NAME = "HarnessEksStack"
TEMPLATE = "harness-delegate.yaml.j2"
OUTPUT_FILE = "harness-delegate.yaml"


def get_cdk_output(key: str) -> str:
    result = subprocess.run(
        ["aws", "cloudformation", "describe-stacks", "--stack-name", STACK_NAME],
        capture_output=True, text=True, check=True
    )
    outputs = json.loads(result.stdout)["Stacks"][0]["Outputs"]
    return next(o["OutputValue"] for o in outputs if o["OutputKey"] == key)


def main():
    print(f"Fetching outputs from {STACK_NAME}...")
    delegate_role_arn = get_cdk_output("HarnessDelegateRoleArn")
    print(f"  delegate_role_arn = {delegate_role_arn}")

    harness_dir = Path(__file__).parent
    env = Environment(loader=FileSystemLoader(harness_dir))
    rendered = env.get_template(TEMPLATE).render(delegate_role_arn=delegate_role_arn)

    out_path = harness_dir / OUTPUT_FILE
    out_path.write_text(rendered)
    print(f"Rendered → {out_path}")

    print("Applying to EKS...")
    subprocess.run(["kubectl", "apply", "-f", str(out_path)], check=True)
    print("Done. Watch pods: kubectl get pods -n harness -w")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        print(e.stderr, file=sys.stderr)
        sys.exit(1)
