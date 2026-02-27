# Cloud Run Job for tickets processing (supports up to 24h execution)
resource "google_cloud_run_v2_job" "tickets_job" {
  name                = "fresh-service-ticket-notes-scheduled-job"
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

# IAM binding to allow scheduler to run the job
resource "google_cloud_run_v2_job_iam_member" "tickets_scheduler_invoker" {
  project  = var.project_id
  location = google_cloud_run_v2_job.tickets_job.location
  name     = google_cloud_run_v2_job.tickets_job.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.functional_account}"
}

# Cloud Scheduler to trigger the tickets job daily
resource "google_cloud_scheduler_job" "tickets_scheduler" {
  name             = "fresh-service-ticket-notes-scheduler"
  project          = var.project_id
  region           = "europe-west1"
  description      = "Daily scheduler to trigger FreshService tickets with notes export"
  schedule         = "0 2 * * *" # Daily at 2 AM Amsterdam time
  time_zone        = "Europe/Amsterdam"
  paused           = !var.enable_schedulers
  attempt_deadline = "320s" # Time to trigger the job, not the job execution time

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/${google_cloud_run_v2_job.tickets_job.id}:run"

    oauth_token {
      service_account_email = local.functional_account
    }
  }

  retry_config {
    retry_count = 1
  }

  depends_on = [
    google_cloud_run_v2_job.tickets_job,
    google_cloud_run_v2_job_iam_member.tickets_scheduler_invoker
  ]
}
