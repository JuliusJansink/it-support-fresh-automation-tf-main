# Cloud Run Job for FULL tickets sync (manual execution only, no scheduler)
resource "google_cloud_run_v2_job" "tickets_full_sync_job" {
  name                = "fresh-service-ticket-notes-full-job"
  project             = var.project_id
  location            = "europe-west1"
  labels              = var.labels
  deletion_protection = false

  template {
    template {
      timeout         = "86400s" # 24 hours for large ticket volumes
      service_account = local.functional_account

      containers {
        image = "gcr.io/${var.project_id}/fresh-service-tickets:latest"

        env {
          name  = "GCP_PROJECT_ID"
          value = var.project_id
        }
        env {
          name  = "LOG_LEVEL"
          value = "info"
        }
        env {
          name  = "FULL_SYNC"
          value = "true"
        }
        env {
          name = "FRESHSERVICE_API_KEY"
          value_source {
            secret_key_ref {
              secret  = "freshservice-api-key"
              version = "latest"
            }
          }
        }
        env {
          name  = "FRESHSERVICE_DOMAIN"
          value = "kramp.freshservice.com"
        }

        resources {
          limits = {
            cpu    = "2"
            memory = "2Gi"
          }
        }
      }
    }
  }
}

# IAM binding to allow manual execution
resource "google_cloud_run_v2_job_iam_member" "tickets_full_sync_invoker" {
  project  = var.project_id
  location = google_cloud_run_v2_job.tickets_full_sync_job.location
  name     = google_cloud_run_v2_job.tickets_full_sync_job.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.functional_account}"
}
