# Everything the site needs on Google Cloud. State is kept in a private bucket, made once with
# gcloud (see infra/README.md), because it holds the database passwords.

terraform {
  required_version = ">= 1.9"
  backend "gcs" {
    prefix = "house-prices"
  }
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
    google-beta = {
      source  = "hashicorp/google-beta"
      version = "~> 7.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "google" {
  project               = var.project_id
  region                = var.region
  billing_project       = var.project_id
  user_project_override = true
}

# Firebase Hosting's resources are only in the beta provider (see hosting.tf).
provider "google-beta" {
  project               = var.project_id
  region                = var.region
  billing_project       = var.project_id
  user_project_override = true
}

data "google_project" "this" {}

locals {
  services = [
    "artifactregistry.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudbuild.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "sqladmin.googleapis.com",
    "sts.googleapis.com",
  ]
}

resource "google_project_service" "on" {
  for_each           = toset(local.services)
  service            = each.value
  disable_on_destroy = false
}

# A warning, not a limit: emails at 50%, 90% and 100% of the monthly budget. The real limits on
# spending are the small database and Cloud Run's maximum of two copies of the app.
resource "google_billing_budget" "monthly" {
  billing_account = var.billing_account
  display_name    = "house-prices monthly"
  budget_filter {
    projects = ["projects/${data.google_project.this.number}"]
  }
  amount {
    specified_amount {
      currency_code = "GBP"
      units         = tostring(var.monthly_budget_pounds)
    }
  }
  dynamic "threshold_rules" {
    for_each = [0.5, 0.9, 1.0]
    content {
      threshold_percent = threshold_rules.value
    }
  }
  depends_on = [google_project_service.on]
}

# Where built containers and the model bundle are kept.
resource "google_artifact_registry_repository" "app" {
  repository_id = "house-prices"
  format        = "DOCKER"
  location      = var.region
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 5
    }
  }
  cleanup_policies {
    id     = "delete-old"
    action = "DELETE"
    condition {
      older_than = "2592000s" # 30 days, once outside the five kept
    }
  }
  depends_on = [google_project_service.on]
}

resource "google_storage_bucket" "models" {
  name                        = "${var.project_id}-models"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning {
    enabled = true
  }
}
