# The monthly scorecard: the app's container run as a job with `score`, started every morning.
# It does nothing until Land Registry publishes a new monthly file, then scores it.

resource "google_project_service" "scheduler" {
  service            = "cloudscheduler.googleapis.com"
  disable_on_destroy = false
}

resource "google_service_account" "scorer" {
  account_id   = "house-prices-scorer"
  display_name = "house-prices monthly scorecard"
}

resource "google_project_iam_member" "scorer_sql" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.scorer.member
}

# It writes the scorecard tables, so it signs in as the loader, not the read-only reader.
resource "google_secret_manager_secret_iam_member" "scorer" {
  secret_id = google_secret_manager_secret.db["db-loader-password"].id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.scorer.member
}

resource "google_cloud_run_v2_job" "score" {
  name                = "house-prices-score"
  location            = var.region
  deletion_protection = false

  template {
    template {
      service_account = google_service_account.scorer.email
      timeout         = "1800s"
      max_retries     = 1
      volumes {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [google_sql_database_instance.db.connection_name]
        }
      }
      containers {
        # The same container as the site, so the same model and code. Deploys update both.
        image = google_cloud_run_v2_service.app.template[0].containers[0].image
        args  = ["score"]
        resources {
          limits = {
            cpu    = "1"
            memory = "2Gi"
          }
        }
        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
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
          value = "loader"
        }
        env {
          name = "PGPASSWORD"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.db["db-loader-password"].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }
  depends_on = [google_project_iam_member.scorer_sql, google_secret_manager_secret_iam_member.scorer]
}

# Cloud Scheduler starts the job with its own account, allowed to do only that.
resource "google_service_account" "scheduler" {
  account_id   = "house-prices-scheduler"
  display_name = "starts the house-prices scorecard"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler" {
  name     = google_cloud_run_v2_job.score.name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.scheduler.member
}

# Files come out on the 20th working day of the month, but not at a set time: check every morning.
resource "google_cloud_scheduler_job" "score" {
  name      = "house-prices-score"
  region    = var.region
  schedule  = "0 10 * * *"
  time_zone = "Europe/London"
  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/${google_cloud_run_v2_job.score.id}:run"
    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }
  depends_on = [google_project_service.scheduler, google_cloud_run_v2_job_iam_member.scheduler]
}

# Deploys update the job's container too.
resource "google_cloud_run_v2_job_iam_member" "deployer" {
  name     = google_cloud_run_v2_job.score.name
  location = var.region
  role     = "roles/run.developer"
  member   = google_service_account.deployer.member
}

# An email when the job reports a problem (a bad file, scores outside the alert levels) or fails.
resource "google_monitoring_notification_channel" "email" {
  display_name = "house-prices alerts"
  type         = "email"
  labels = {
    email_address = var.alert_email
  }
}

resource "google_monitoring_alert_policy" "scorecard" {
  display_name = "house-prices scorecard needs a look"
  combiner     = "OR"
  conditions {
    display_name = "The scorecard job wrote an error"
    condition_matched_log {
      filter = "resource.type=\"cloud_run_job\" AND resource.labels.job_name=\"${google_cloud_run_v2_job.score.name}\" AND severity>=ERROR"
    }
  }
  alert_strategy {
    notification_rate_limit {
      period = "3600s"
    }
    auto_close = "86400s"
  }
  documentation {
    content = "See the job's logs in Cloud Run. Alert levels are in api/HousePrices.Api/ScorecardJob.cs."
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
}
