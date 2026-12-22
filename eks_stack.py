import aws_cdk as cdk
import aws_cdk.aws_eks as eks
import aws_cdk.aws_ec2 as ec2
import aws_cdk.aws_iam as iam
import aws_cdk.aws_kms as kms
from constructs import Construct
from aws_cdk.lambda_layer_kubectl_v32 import KubectlV32Layer
from cdk_sops_secrets import SopsStringParameter
from pathlib import Path
import yaml
from jinja2 import Environment, FileSystemLoader


class EksStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, harness_account_id: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        # VPC
        vpc = ec2.Vpc(self, "HarnessVpc",
            max_azs=2,
            nat_gateways=1,
            subnet_configuration=[
                ec2.SubnetConfiguration(name="Public", subnet_type=ec2.SubnetType.PUBLIC, cidr_mask=24),
                ec2.SubnetConfiguration(name="Private", subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS, cidr_mask=24),
            ]
        )

        # EKS Cluster (OIDC enabled for IRSA — needed by Harness delegate)
        cluster = eks.Cluster(self, "HarnessCluster",
            cluster_name="harness-eks",
            version=eks.KubernetesVersion.V1_32,
            kubectl_layer=KubectlV32Layer(self, "KubectlLayer"),
            vpc=vpc,
            vpc_subnets=[ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS)],
            default_capacity=0,
        )

        # Node group
        node_group = cluster.add_nodegroup_capacity("HarnessNodeGroup",
            instance_types=[ec2.InstanceType("t3.medium")],
            min_size=1,
            desired_size=2,
            max_size=3,
            disk_size=20,
            ami_type=eks.NodegroupAmiType.AL2_X86_64,
        )

        node_role = node_group.role

        describecluster = iam.PolicyDocument(
            statements=[
                iam.PolicyStatement(
                    actions=["eks:DescribeCluster"],
                    resources=[cluster.cluster_arn]
                )
            ]
        )

        role = iam.Role(self, "eksauthrole",
            assumed_by=iam.AccountRootPrincipal(),
            role_name="eksauthrole",
            inline_policies={"describecluster": describecluster}
        )

        cluster.aws_auth.add_role_mapping(node_role, username="system:node:{{EC2PrivateDNSName}}", groups=["system:bootstrappers", "system:nodes"])
        cluster.aws_auth.add_role_mapping(role, username="rootrole", groups=["system:masters"])

        # Delegate namespace + service account constants (must match harness-delegate.yaml)
        delegate_namespace = "harness"
        delegate_sa = "harness-serviceaccount"

        # CfnJson defers OIDC issuer token resolution to deploy time (required for map keys)
        oidc_condition = cdk.CfnJson(self, "OidcCondition",
            value={
                f"{cluster.cluster_open_id_connect_issuer}:sub": f"system:serviceaccount:{delegate_namespace}:{delegate_sa}"
            }
        )

        # IAM role for Harness Delegate (uses IRSA)
        harness_delegate_role = iam.Role(self, "HarnessDelegateRole",
            assumed_by=iam.FederatedPrincipal(
                cluster.open_id_connect_provider.open_id_connect_provider_arn,
                conditions={"StringEquals": oidc_condition},
                assume_role_action="sts:AssumeRoleWithWebIdentity"
            ),
            managed_policies=[
                iam.ManagedPolicy.from_aws_managed_policy_name("AdministratorAccess")  # Scope down for production
            ]
        )

        # SSM + KMS read permissions for External Secrets Operator
        harness_delegate_role.add_to_policy(iam.PolicyStatement(
            actions=["ssm:GetParameter", "ssm:GetParameters"],
            resources=[f"arn:aws:ssm:{self.region}:{self.account}:parameter/harness/*"]
        ))
        harness_delegate_role.add_to_policy(iam.PolicyStatement(
            actions=["kms:Decrypt"],
            resources=["arn:aws:kms:us-east-2:080266302756:key/46086744-a74b-4dcd-bce2-6a0ed57822e7"]
        ))

        # SSM parameters managed outside CDK via app.py boto3 calls
        ssm_key = kms.Key.from_key_arn(self, "SsmKey",
            "arn:aws:kms:us-east-2:080266302756:key/46086744-a74b-4dcd-bce2-6a0ed57822e7"
        )

        SopsStringParameter(self, "HarnessAccountId",
            parameter_name="/harness/account-id",
            sops_file_path="harness/secrets/harness-account-id.yaml",
            sops_file_format="yaml",
            encryption_key=ssm_key,
        )

        # External Secrets Operator
        eso = cluster.add_helm_chart("ExternalSecretsOperator",
            chart="external-secrets",
            repository="https://charts.external-secrets.io",
            namespace="external-secrets",
            create_namespace=True,
            wait=True,
            values={"installCRDs": True},
        )

        # Render Jinja2 template and apply all manifests via CDK
        harness_dir = Path(__file__).parent / "harness"
        jinja_env = Environment(loader=FileSystemLoader(str(harness_dir)))
        rendered = jinja_env.get_template("harness-delegate.yaml.j2").render(
            delegate_role_arn=harness_delegate_role.role_arn,
            account_id=harness_account_id,
        )
        manifests = list(yaml.safe_load_all(rendered))

        ns = cluster.add_manifest("HarnessDelegateNamespace",
            {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": delegate_namespace}}
        )
        ns.node.add_dependency(eso)
        for i, doc in enumerate(manifests):
            if doc:
                m = cluster.add_manifest(f"HarnessDelegateManifest{i}", doc)
                m.node.add_dependency(ns)

        # IAM role for GitHub Actions OIDC (ECR push)
        github_oidc_provider = iam.OpenIdConnectProvider(self, "GitHubOidc",
            url="https://token.actions.githubusercontent.com",
            client_ids=["sts.amazonaws.com"],
        )

        github_actions_role = iam.Role(self, "GitHubActionsRole",
            assumed_by=iam.FederatedPrincipal(
                github_oidc_provider.open_id_connect_provider_arn,
                conditions={
                    "StringLike": {
                        "token.actions.githubusercontent.com:sub": "repo:Abdelali12-codes/harness-eks-cdk:ref:refs/heads/master"
                    }
                },
                assume_role_action="sts:AssumeRoleWithWebIdentity"
            ),
            managed_policies=[
                iam.ManagedPolicy.from_aws_managed_policy_name("AmazonEC2ContainerRegistryPowerUser")
            ]
        )

        cdk.CfnOutput(self, "GitHubActionsRoleArn", value=github_actions_role.role_arn)

        # Outputs
        cdk.CfnOutput(self, "ClusterName", value=cluster.cluster_name)
        cdk.CfnOutput(self, "ClusterEndpoint", value=cluster.cluster_endpoint)
        cdk.CfnOutput(self, "HarnessDelegateRoleArn", value=harness_delegate_role.role_arn, export_name="HarnessDelegateRoleArn")
        cdk.CfnOutput(self, "KubeconfigCommand",
            value=f"aws eks update-kubeconfig --name {cluster.cluster_name} --region {self.region} --alias {cluster.cluster_name}",
        )
