# Harness + EKS Learning Project

## Architecture
```
CDK (Python) → EKS Cluster → Harness Delegate → Harness Pipeline
```

---

## 1. Deploy EKS Cluster

```bash
pip install -r requirements.txt
cdk bootstrap aws://<ACCOUNT_ID>/us-east-1
cdk deploy --context account=<ACCOUNT_ID> --context region=us-east-1
```

After deploy, configure kubectl:
```bash
aws eks update-kubeconfig --name harness-eks --region us-east-1
```

---

## 2. Install Harness Delegate on EKS

In Harness UI: **Account Settings → Delegates → New Delegate → Kubernetes**

Download the generated YAML and apply:
```bash
kubectl apply -f harness-delegate.yml
kubectl get pods -n harness-delegate-ng   # wait for Running
```

---

## 3. Harness Core Concepts (K8s Deployment)

### Service
Defines **what** you deploy.
- Artifact: Docker image (e.g., from ECR/DockerHub)
- Kubernetes manifests (Deployment, Service YAMLs) or Helm chart
- Service Variables (e.g., `APP_PORT`, `REPLICA_COUNT`)

### Environment
Defines **where** you deploy.
- Type: `Production` or `Pre-Production`
- Overrides: env-specific variables/manifests that override the Service defaults

### Infrastructure Definition
Defines **how** to connect to the target cluster (lives inside an Environment).
- Type: Kubernetes (Direct)
- Connector: points to your EKS cluster via the Delegate
- Namespace: e.g., `dev`, `staging`, `prod`

### Pipeline
Wires everything together:
```
Trigger → Stage (Deploy)
              ├── Service        (what)
              ├── Environment    (where)
              ├── Infrastructure (how)
              └── Execution Steps
                    ├── Rolling / Canary / Blue-Green
                    └── Approval, Notification, etc.
```

---

## 4. Typical K8s Deployment Flow in Harness

1. **Artifact** (ECR image tag) triggers pipeline
2. Harness renders your K8s manifests with the new image tag
3. Delegate applies manifests to EKS namespace
4. Harness tracks rollout status and marks success/failure

---

## 5. Key Harness Entities Cheat Sheet

| Entity              | Purpose                                      |
|---------------------|----------------------------------------------|
| Connector           | Auth to cloud/repo/registry                  |
| Delegate            | Agent running inside your EKS cluster        |
| Service             | App definition + artifact + manifests        |
| Environment         | Target environment (dev/staging/prod)        |
| Infrastructure Def  | Cluster + namespace inside an Environment    |
| Pipeline            | Orchestrates stages and steps                |
| Input Set           | Runtime values for a pipeline run            |
| Trigger             | Auto-run pipeline on git push / new artifact |

---

## Project Structure
```
.
├── app.py          # CDK entry point
├── eks_stack.py    # EKS cluster + node group + IAM for delegate
├── requirements.txt
└── cdk.json
```
