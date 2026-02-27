# Cloud Run Job for fresh-service export (supports up to 24h execution)
resource "google_cloud_run_v2_job" "fresh_service_job" {
  name                = "fresh-service-export-job"
  project             = var.project_id
  location            = "europe-west1"
  labels              = var.labels
  deletion_protection = false

  template {
    template {
      timeout         = "7200s" # 2 hours
      service_account = local.functional_account

      containers {
        image = "gcr.io/${var.project_id}/fresh-service-export:latest"

        env {
          name  = "GCP_PROJECT_ID"
          value = var.project_id
        }
        env {
          name  = "LOG_LEVEL"
          value = "info"
        }
        env {
          name = "FRESHSERVICE_API_ENDPOINT"
          value_source {
            secret_key_ref {
              secret  = "freshservice_api_endpoint"
              version = "latest"
            }
          }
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

        resources {
          limits = {
            cpu    = "2"
            memory = "4Gi"
          }
        }
      }
    }
  }
}

# IAM binding to allow scheduler to run the job
resource "google_cloud_run_v2_job_iam_member" "scheduler_invoker" {
  project  = var.project_id
  location = google_cloud_run_v2_job.fresh_service_job.location
  name     = google_cloud_run_v2_job.fresh_service_job.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.functional_account}"
}

# Cloud Scheduler to trigger the jobbb
resource "google_cloud_scheduler_job" "fresh_service_scheduler" {
  name             = "fresh-service-export-scheduler"
  project          = var.project_id
  region           = "europe-west1"
  description      = "Daily scheduler to trigger FreshService export batch load"
  schedule         = "0 0 * * *"
  time_zone        = "Europe/Amsterdam"
  paused           = !var.enable_schedulers
  attempt_deadline = "320s" # Time to trigger the job, not the job execution timee

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/${google_cloud_run_v2_job.fresh_service_job.id}:run"

    oauth_token {
      service_account_email = local.functional_account
    }
  }

  retry_config {
    retry_count = 1
  }

  depends_on = [
    google_cloud_run_v2_job.fresh_service_job,
    google_cloud_run_v2_job_iam_member.scheduler_invoker
  ]
}
