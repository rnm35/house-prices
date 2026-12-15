# PostgreSQL with PostGIS on the smallest shared-core machine. It has a public address but
# accepts no networks directly: only Google's connector (Cloud Run's, or the Cloud SQL Auth Proxy
# for loading), which checks Google sign-in and encrypts the connection.

resource "google_sql_database_instance" "db" {
  name                = "house-prices"
  database_version    = "POSTGRES_17"
  region              = var.region
  deletion_protection = true
  settings {
    edition           = "ENTERPRISE"
    tier              = "db-f1-micro"
    availability_type = "ZONAL"
    disk_type         = "PD_SSD"
    disk_size         = 30 # England and Wales: about 13 GB, and room to load a new copy beside it
    disk_autoresize   = false
    ip_configuration {
      ipv4_enabled = true
      ssl_mode     = "ENCRYPTED_ONLY"
    }
    backup_configuration {
      enabled = true
      backup_retention_settings {
        retained_backups = 7
      }
    }
    insights_config {
      query_insights_enabled = false
    }
  }
  depends_on = [google_project_service.on]
}

resource "google_sql_database" "houseprices" {
  name     = "houseprices"
  instance = google_sql_database_instance.db.name
}

# Loads the data (houseprices load-homes). The site connects as a separate read-only user,
# made by the load itself, since users made here are given administrator rights.
resource "random_password" "loader" {
  length  = 32
  special = false
}

resource "google_sql_user" "loader" {
  name     = "loader"
  instance = google_sql_database_instance.db.name
  password = random_password.loader.result
}

resource "random_password" "reader" {
  length  = 32
  special = false
}

# The login "Ask the data" runs the model's queries as: it can read only the ask schema. Made in
# the database by `houseprices ask-setup` with this password.
resource "random_password" "asker" {
  length  = 32
  special = false
}

resource "google_secret_manager_secret" "db" {
  for_each  = toset(["db-loader-password", "db-reader-password", "db-asker-password"])
  secret_id = each.value
  replication {
    auto {}
  }
  depends_on = [google_project_service.on]
}

resource "google_secret_manager_secret_version" "loader" {
  secret      = google_secret_manager_secret.db["db-loader-password"].id
  secret_data = random_password.loader.result
}

resource "google_secret_manager_secret_version" "reader" {
  secret      = google_secret_manager_secret.db["db-reader-password"].id
  secret_data = random_password.reader.result
}

resource "google_secret_manager_secret_version" "asker" {
  secret      = google_secret_manager_secret.db["db-asker-password"].id
  secret_data = random_password.asker.result
}

# The Ordnance Survey key: Terraform makes the place for it; its value is added with gcloud,
# so it never appears in Terraform's files or state.
resource "google_secret_manager_secret" "os_maps_key" {
  secret_id = "os-maps-key"
  replication {
    auto {}
  }
  depends_on = [google_project_service.on]
}

# The Anthropic API key for the AI features, made in the Anthropic Console: like the Ordnance
# Survey key, only the place for it is made here; its value is added with gcloud.
resource "google_secret_manager_secret" "anthropic_api_key" {
  secret_id = "anthropic-api-key"
  replication {
    auto {}
  }
  depends_on = [google_project_service.on]
}

# Big loads go through here: a compressed copy of the new tables is uploaded, and Cloud SQL
# imports it on Google's side, which is much quicker than sending rows from home one at a time.
resource "google_storage_bucket" "imports" {
  name                        = "${var.project_id}-imports"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  lifecycle_rule {
    condition {
      age = 3
    }
    action {
      type = "Delete"
    }
  }
}

resource "google_storage_bucket_iam_member" "imports_read_by_database" {
  bucket = google_storage_bucket.imports.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_sql_database_instance.db.service_account_email_address}"
}
