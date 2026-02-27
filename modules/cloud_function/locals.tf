locals {
  functional_account = google_service_account.fresh_service_sa.email
}

# Service account for Cloud Run Jobs
resource "google_service_account" "fresh_service_sa" {
  account_id   = "fresh-service-jobs-sa"
  display_name = "FreshService Cloud Run Jobs Service Account"
  description  = "Service account for FreshService export and tickets Cloud Run Jobs"
  project      = var.project_id
}

output "service_account_email" {
  value       = google_service_account.fresh_service_sa.email
  description = "Email of the service account used by Cloud Run Jobs"
}
