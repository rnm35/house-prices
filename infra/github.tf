# Deploys from GitHub Actions with no stored keys. GitHub gives each run a short-lived token saying
# which repository and branch it is from; Google swaps it for access as the deployer account, but
# only for this repository's main branch.

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "house-prices"
  display_name                       = "house-prices repository"
  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
  }
  attribute_condition = "assertion.repository == '${var.github_repository}' && assertion.ref == 'refs/heads/main'"
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account" "deployer" {
  account_id   = "house-prices-deployer"
  display_name = "house-prices deploys from GitHub"
}

resource "google_service_account_iam_member" "github_is_deployer" {
  service_account_id = google_service_account.deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repository}"
}

# Start builds (run as the builder account) and use the project's APIs.
resource "google_project_iam_member" "deployer" {
  for_each = toset(["roles/cloudbuild.builds.editor", "roles/serviceusage.serviceUsageConsumer"])
  project  = var.project_id
  role     = each.value
  member   = google_service_account.deployer.member
}

# Upload the source for a build, to its own bucket only.
resource "google_storage_bucket_iam_member" "deployer_uploads" {
  bucket = google_storage_bucket.builds.name
  role   = "roles/storage.admin"
  member = google_service_account.deployer.member
}

# Act as the builder (for builds), the app and the scorer (for new versions of the service and job).
resource "google_service_account_iam_member" "deployer_acts_as" {
  for_each = {
    builder = google_service_account.builder.name
    app     = google_service_account.app.name
    scorer  = google_service_account.scorer.name
  }
  service_account_id = each.value
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.deployer.member
}

# Cloud Run checks that whoever deploys can read the container being deployed.
resource "google_artifact_registry_repository_iam_member" "deployer_reads" {
  repository = google_artifact_registry_repository.app.name
  location   = var.region
  role       = "roles/artifactregistry.reader"
  member     = google_service_account.deployer.member
}

# Deploy new versions of this one service, and nothing else.
resource "google_cloud_run_v2_service_iam_member" "deployer" {
  name     = google_cloud_run_v2_service.app.name
  location = var.region
  role     = "roles/run.developer"
  member   = google_service_account.deployer.member
}

output "github_provider" {
  value = google_iam_workload_identity_pool_provider.github.name
}

output "deployer" {
  value = google_service_account.deployer.email
}
