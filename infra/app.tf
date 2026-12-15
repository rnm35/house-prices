# The site and API, run on demand: none running when nobody visits, at most two at once.

resource "google_service_account" "app" {
  account_id   = "house-prices-app"
  display_name = "house-prices site and API"
}

resource "google_project_iam_member" "app_sql" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.app.member
}

resource "google_secret_manager_secret_iam_member" "app" {
  for_each = {
    reader    = google_secret_manager_secret.db["db-reader-password"].id
    asker     = google_secret_manager_secret.db["db-asker-password"].id
    os        = google_secret_manager_secret.os_maps_key.id
    anthropic = google_secret_manager_secret.anthropic_api_key.id
  }
  secret_id = each.value
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.app.member
}

resource "google_cloud_run_v2_service" "app" {
  name                 = "house-prices"
  location             = var.region
  ingress              = "INGRESS_TRAFFIC_ALL"
  invoker_iam_disabled = true # a public website: anyone may visit
  deletion_protection  = false

  template {
    service_account                  = google_service_account.app.email
    max_instance_request_concurrency = 40
    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }
    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.db.connection_name]
      }
    }
    containers {
      image = var.image
      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
        cpu_idle          = true # only charged while answering
        startup_cpu_boost = true
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT" # links the app's logs to Cloud Run's traces of each request
        value = var.project_id
      }
      env {
        name  = "PGHOST"
        value = "/cloudsql/${google_sql_database_instance.db.connection_name}"
      }
      env {
        name  = "PGDATABASE"
        value = google_sql_database.houseprices.name
      }
      env {
        name  = "PGUSER"
        value = "reader"
      }
      env {
        name = "PGPASSWORD"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.db["db-reader-password"].secret_id
            version = "latest"
          }
        }
      }
      env {
        name = "OsMaps__Key"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.os_maps_key.secret_id
            version = "latest"
          }
        }
      }
      # The AI features: the model's key, and the password of the login its queries run as.
      env {
        name = "ANTHROPIC_API_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.anthropic_api_key.secret_id
            version = "latest"
          }
        }
      }
      env {
        name = "ASKER_PASSWORD"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.db["db-asker-password"].secret_id
            version = "latest"
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }
  depends_on = [google_project_iam_member.app_sql, google_secret_manager_secret_iam_member.app]
}

output "url" {
  value = google_cloud_run_v2_service.app.uri
}

output "database" {
  value = google_sql_database_instance.db.connection_name
}

# Cloud Run would log every request: the visitor's IP address, the address looked up and their
# browser, kept for 30 days. None of that is needed, so it isn't stored. The app's own logs
# (errors and warnings, with nothing about visitors) are kept.
resource "google_logging_project_exclusion" "requests" {
  name        = "no-visitor-request-logs"
  description = "Don't keep visitors' IP addresses, searches or browsers"
  filter      = "resource.type=\"cloud_run_revision\" AND log_id(\"run.googleapis.com/requests\")"
}
