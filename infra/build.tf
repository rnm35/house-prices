# Builds containers with Cloud Build. Its own account, with only what building needs: read the
# uploaded source and the model, write the container, write logs.

resource "google_service_account" "builder" {
  account_id   = "house-prices-builder"
  display_name = "house-prices container builds"
}

resource "google_storage_bucket" "builds" {
  name                        = "${var.project_id}-builds"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  lifecycle_rule {
    condition {
      age = 7
    }
    action {
      type = "Delete"
    }
  }
}

resource "google_storage_bucket_iam_member" "builder_reads" {
  for_each = {
    builds = google_storage_bucket.builds.name
    models = google_storage_bucket.models.name
  }
  bucket = each.value
  role   = "roles/storage.objectViewer"
  member = google_service_account.builder.member
}

resource "google_artifact_registry_repository_iam_member" "builder_writes" {
  repository = google_artifact_registry_repository.app.name
  location   = var.region
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.builder.member
}

resource "google_project_iam_member" "builder_logs" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = google_service_account.builder.member
}

output "builder" {
  value = google_service_account.builder.email
}
