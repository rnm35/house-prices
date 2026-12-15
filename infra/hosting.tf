# The site's own address, houseprices.manrajsandhu.dev. Cloud Run can't map a domain itself in
# London, so Firebase Hosting answers there, with its own certificate, and passes every request
# to the Cloud Run service unchanged. The run.app address keeps working too.
#
# Firebase must first be added to the project in the Firebase console (which asks to accept its
# terms). The DNS records to add at Cloudflare are in `terraform output dns_records`; add them as
# "DNS only", not proxied, or Firebase can't issue the certificate.

variable "domain" {
  description = "Where the site is reached"
  type        = string
  default     = "houseprices.manrajsandhu.dev"
}

resource "google_project_service" "hosting" {
  for_each           = toset(["firebase.googleapis.com", "firebasehosting.googleapis.com"])
  service            = each.value
  disable_on_destroy = false
}

resource "google_firebase_hosting_site" "app" {
  provider   = google-beta
  project    = var.project_id
  site_id    = "manrajsandhu-houseprices"
  depends_on = [google_project_service.hosting]
}

# Everything goes to Cloud Run: the site, its API and its map tiles. Firebase keeps a copy only of
# answers marked public (the map tiles, for a week); everything else is passed through each time.
resource "google_firebase_hosting_version" "app" {
  provider = google-beta
  site_id  = google_firebase_hosting_site.app.site_id
  config {
    rewrites {
      glob = "**"
      run {
        service_id = google_cloud_run_v2_service.app.name
        region     = var.region
      }
    }
  }
}

resource "google_firebase_hosting_release" "app" {
  provider     = google-beta
  site_id      = google_firebase_hosting_site.app.site_id
  version_name = google_firebase_hosting_version.app.name
  message      = "Pass every request to Cloud Run"
}

resource "google_firebase_hosting_custom_domain" "app" {
  provider              = google-beta
  project               = var.project_id
  site_id               = google_firebase_hosting_site.app.site_id
  custom_domain         = var.domain
  wait_dns_verification = false
}

output "dns_records" {
  description = "Add these at Cloudflare, as DNS only (grey cloud)"
  value       = google_firebase_hosting_custom_domain.app.required_dns_updates
}
