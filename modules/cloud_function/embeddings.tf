# Build the embeddings service Docker image
resource "null_resource" "build_embeddings_image" {
  triggers = {
    # Rebuild when any of these files change
    dockerfile   = filemd5("${path.module}/../../service_embeddings/Dockerfile")
    main_py      = filemd5("${path.module}/../../service_embeddings/main.py")
    requirements = filemd5("${path.module}/../../service_embeddings/requirements.txt")
  }

  provisioner "local-exec" {
    command     = "gcloud builds submit --tag gcr.io/${var.project_id}/fresh-service-embeddings:latest --project ${var.project_id} --quiet 2>&1 | tail -1"
    working_dir = "${path.module}/../../service_embeddings"
  }
}

# Cloud Run Job for embedding generation
# NOTE: Build the image first with: 
#   cd service_embeddings && gcloud builds submit --tag gcr.io/PROJECT_ID/fresh-service-embeddings:latest
resource "google_cloud_run_v2_job" "embeddings_job" {
  name                = "fresh-service-embeddings-job"
  project             = var.project_id
  location            = "europe-west1"
  labels              = var.labels
  deletion_protection = false

  lifecycle {
    ignore_changes = [
      template[0].template[0].containers[0].image
    ]
  }

  template {
    template {
      timeout         = "7200s" # 2 hours for large volumes
      service_account = local.functional_account

      containers {
        image = "gcr.io/${var.project_id}/fresh-service-embeddings:latest"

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
          value = "false" # Set to "true" to regenerate all embeddings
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

  depends_on = [null_resource.build_embeddings_image]
}

# IAM binding to allow scheduler to run the job
resource "google_cloud_run_v2_job_iam_member" "embeddings_scheduler_invoker" {
  project  = var.project_id
  location = google_cloud_run_v2_job.embeddings_job.location
  name     = google_cloud_run_v2_job.embeddings_job.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.functional_account}"
}

# Cloud Scheduler to trigger the embeddings job daily
resource "google_cloud_scheduler_job" "embeddings_scheduler" {
  name             = "fresh-service-embeddings-scheduler"
  project          = var.project_id
  region           = "europe-west1"
  description      = "Daily scheduler to generate embeddings for new/updated tickets"
  schedule         = "0 4 * * *" # Daily at 4 AM Amsterdam time
  time_zone        = "Europe/Amsterdam"
  paused           = !var.enable_schedulers
  attempt_deadline = "320s"

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/${google_cloud_run_v2_job.embeddings_job.id}:run"

    oauth_token {
      service_account_email = local.functional_account
    }
  }

  retry_config {
    retry_count = 1
  }

  depends_on = [
    google_cloud_run_v2_job.embeddings_job,
    google_cloud_run_v2_job_iam_member.embeddings_scheduler_invoker
  ]
}

# ------------------------------------------------------------------------------
# Confluence embeddings job (reads exported markdown from GCS + writes vectors to BigQuery)
# ------------------------------------------------------------------------------

resource "google_cloud_run_v2_job" "confluence_embeddings_job" {
  name                = "confluence-embeddings-job"
  project             = var.project_id
  location            = "europe-west1"
  labels              = var.labels
  deletion_protection = false

  lifecycle {
    ignore_changes = [
      template[0].template[0].containers[0].image
    ]
  }

  template {
    template {
      timeout         = "7200s"
      service_account = local.functional_account

      containers {
        image = "gcr.io/${var.project_id}/fresh-service-embeddings:latest"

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
          value = "false"
        }
        env {
          name  = "EMBED_SOURCE"
          value = "confluence"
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

  depends_on = [null_resource.build_embeddings_image]
}

resource "google_cloud_run_v2_job_iam_member" "confluence_embeddings_scheduler_invoker" {
  project  = var.project_id
  location = google_cloud_run_v2_job.confluence_embeddings_job.location
  name     = google_cloud_run_v2_job.confluence_embeddings_job.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.functional_account}"
}

resource "google_cloud_scheduler_job" "confluence_embeddings_scheduler" {
  name             = "confluence-embeddings-scheduler"
  project          = var.project_id
  region           = "europe-west1"
  description      = "Daily scheduler to generate embeddings for Confluence exports"
  schedule         = "30 0 * * *" # Daily at 00:30 Amsterdam time (after 00:00 export)
  time_zone        = "Europe/Amsterdam"
  paused           = !var.enable_schedulers
  attempt_deadline = "320s"

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/${google_cloud_run_v2_job.confluence_embeddings_job.id}:run"

    oauth_token {
      service_account_email = local.functional_account
    }
  }

  retry_config {
    retry_count = 1
  }

  depends_on = [
    google_cloud_run_v2_job.confluence_embeddings_job,
    google_cloud_run_v2_job_iam_member.confluence_embeddings_scheduler_invoker
  ]
}
