import aws_cdk as cdk
from eks_stack import EksStack
import os
import subprocess
import yaml
import boto3

app = cdk.App()

is_destroy = app.node.try_get_context("destroy") == "true"

if not is_destroy:
    # Decrypt SOPS secrets at synth time
    _raw = subprocess.check_output(["sops", "-d", "harness/secrets/harness-account-id.yaml"]).decode()
    _account_id = yaml.safe_load(_raw)["account_id"]

    _delegate_token = yaml.safe_load(
        subprocess.check_output(["sops", "-d", "harness/secrets/delegate-token-enc.yaml"]).decode()
    )["value"]

    _upgrader_token = yaml.safe_load(
        subprocess.check_output(["sops", "-d", "harness/secrets/upgrader-token-enc.yaml"]).decode()
    )["value"]

    # Push tokens to SSM as SecureString (CloudFormation doesn't support SecureString natively)
    _ssm = boto3.client("ssm", region_name="us-east-2")
    for name, value in [
        ("/harness/delegate/token", _delegate_token),
        ("/harness/delegate/upgrader-token", _upgrader_token),
    ]:
        _ssm.put_parameter(Name=name, Value=value, Type="SecureString", Overwrite=True,
                           KeyId="arn:aws:kms:us-east-2:080266302756:key/46086744-a74b-4dcd-bce2-6a0ed57822e7")
else:
    _account_id = "placeholder"

EksStack(app, "HarnessEksStack",
    env=cdk.Environment(
       account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
       region="us-east-2"
    ),
    harness_account_id=_account_id,
)

app.synth()
