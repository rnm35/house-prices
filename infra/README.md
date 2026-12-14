# Google Cloud setup

Terraform for everything the site runs on: Cloud Run (site and API), Cloud SQL (PostgreSQL with
PostGIS), Secret Manager, Artifact Registry, Cloud Build and a monthly budget alert. London region.

**One-off, before the first `terraform init`:** a private bucket for Terraform's state, which holds
the database passwords.

```
gcloud storage buckets create gs://PROJECT-tfstate --location=europe-west2 --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update gs://PROJECT-tfstate --versioning
terraform init -backend-config="bucket=PROJECT-tfstate"
```

Put `project_id` and `billing_account` in `terraform.tfvars` (not committed), then `terraform apply`.
Add the Ordnance Survey key to the `os-maps-key` secret with `gcloud secrets versions add`.

**Costs:** the smallest Cloud SQL machine is the main one. Cloud Run runs nothing when nobody visits
and at most two copies at once. The budget alert warns; it doesn't stop spending.

**Loading data:** through the Cloud SQL Auth Proxy as the `loader` user, with `READER_PASSWORD` set
so the load also makes the read-only `reader` user the site connects as.

**Building:** `gcloud builds submit --config cloudbuild.yaml` with the `house-prices-builder`
service account; the model bundle comes from the `PROJECT-models` bucket, not git.

**Deploying:** automatic. After CI passes on `main`, GitHub Actions signs in with Workload Identity
Federation (no stored keys; only this repository's `main` branch is accepted), builds the container
with Cloud Build, deploys it to Cloud Run, and checks the live site answers.
