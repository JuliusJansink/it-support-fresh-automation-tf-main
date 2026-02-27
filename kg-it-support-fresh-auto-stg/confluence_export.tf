# ==============================================================================
# Confluence Export Service Infrastructure
# ==============================================================================

# BigQuery Dataset for Confluence export metadata
resource "google_bigquery_dataset" "confluence_data" {
  project                    = local.project
  dataset_id                 = "confluence_data"
  location                   = "EU"
  description                = "Dataset for Confluence export metadata"
  delete_contents_on_destroy = false

  labels = merge(local.labels_microservices, {
    component = "confluence-export"
  })
}

# BigQuery Table for page export metadata
resource "google_bigquery_table" "page_exports" {
  project    = local.project
  dataset_id = google_bigquery_dataset.confluence_data.dataset_id
  table_id   = "page_exports"

  deletion_protection = false

  schema = jsonencode([
    {
      name        = "page_id"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Confluence page ID"
    },
    {
      name        = "space_key"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Confluence space key"
    },
    {
      name        = "title"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Page title"
    },
    {
      name        = "version"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "Page version number"
    },
    {
      name        = "page_url"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Web UI URL of the Confluence page"
    },
    {
      name        = "body_markdown"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Page body converted to Markdown (without header)"
    },
    {
      name        = "body_text"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Plain text extracted from the page body (for embeddings)"
    },
    {
      name        = "content_hash"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "SHA256 hash of body_text to detect changes"
    },
    {
      name        = "last_modified"
      type        = "TIMESTAMP"
      mode        = "NULLABLE"
      description = "Last modified timestamp from Confluence (if available)"
    },
    {
      name        = "gcs_uri"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "GCS URI of exported markdown file"
    },
    {
      name        = "export_timestamp"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "Timestamp of export"
    },
    {
      name        = "content_length"
      type        = "INTEGER"
      mode        = "NULLABLE"
      description = "Length of exported content in characters"
    },
    {
      name        = "updated_fields"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Comma-separated list of fields updated during this export"
    }
  ])

  labels = merge(local.labels_microservices, {
    component = "confluence-export"
  })
}

# BigQuery Table for page embeddings (vector search)
resource "google_bigquery_table" "page_embeddings" {
  project    = local.project
  dataset_id = google_bigquery_dataset.confluence_data.dataset_id
  table_id   = "page_embeddings"

  deletion_protection = false

  schema = jsonencode([
    {
      name        = "page_id"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Confluence page ID"
    },
    {
      name        = "space_key"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Confluence space key"
    },
    {
      name        = "title"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Page title"
    },
    {
      name        = "version"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "Page version number"
    },
    {
      name        = "page_url"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Web UI URL of the Confluence page"
    },
    {
      name        = "gcs_uri"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "GCS URI of exported markdown file"
    },
    {
      name        = "export_timestamp"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "Timestamp of export"
    },
    {
      name        = "combined_text"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Text used for embedding generation (may be truncated)"
    },
    {
      name        = "embedding"
      type        = "FLOAT64"
      mode        = "REPEATED"
      description = "Vector embedding"
    },
    {
      name        = "embedding_generated_at"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "When the embedding was generated"
    }
  ])

  labels = merge(local.labels_microservices, {
    component = "confluence-export"
  })
}

# Cloud Storage Bucket for Confluence exports
resource "google_storage_bucket" "confluence_exports" {
  project       = local.project
  name          = "confluence-exports-stg"
  location      = "EU"
  force_destroy = false

  uniform_bucket_level_access = true

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      age = 90 # Keep versions for 90 days
    }
    action {
      type = "Delete"
    }
  }

  labels = merge(local.labels_microservices, {
    component = "confluence-export"
  })
}

# ==============================================================================
# Confluence Export Cloud Run Service
# ==============================================================================

module "confluence_export_service" {
  source = "git::https://github.com/kramphub/gcp-cloud-functions-v2-tf.git?ref=v3.4.0"

  project_id        = local.project
  function_name     = "confluence-export-service"
  function_location = "europe-west1"

  runtime    = "python311"
  entrypoint = "main"

  environment_variables = {
    GCP_PROJECT_ID    = local.project
    SERVICE_VERSION   = local.service_version
    CONFLUENCE_BUCKET = google_storage_bucket.confluence_exports.name
    BQ_DATASET        = google_bigquery_dataset.confluence_data.dataset_id
    BQ_TABLE          = google_bigquery_table.page_exports.table_id
  }

  labels = merge(local.labels_microservices, {
    component = "confluence-export"
  })

  invokers            = local.invokers
  source_path         = "${path.module}/../service_confluence_export"
  available_memory_mb = 1024
  timeout             = 540 # 9 minutes (max for Cloud Run gen2)
}

# Grant service access to Secret Manager
resource "google_secret_manager_secret_iam_member" "confluence_service_secrets" {
  for_each  = toset(["confluence-url", "confluence-username", "confluence-api-token"])
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.confluence_export_service.service_account_email}"
}

# Grant service access to BigQuery
resource "google_bigquery_dataset_iam_member" "confluence_service_bq" {
  project    = local.project
  dataset_id = google_bigquery_dataset.confluence_data.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${module.confluence_export_service.service_account_email}"
}

# Allow the Confluence export service to run BigQuery query jobs (needed for MERGE upserts)
resource "google_project_iam_member" "confluence_service_bigquery_user" {
  project = local.project
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${module.confluence_export_service.service_account_email}"
}

# Grant team access to Confluence export dataset
resource "google_bigquery_dataset_iam_member" "confluence_team_viewer" {
  project    = local.project
  dataset_id = google_bigquery_dataset.confluence_data.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "group:team-it-support@kramphub.com"
}

# Allow the embeddings job (Cloud Run Jobs SA) to write embeddings into this dataset
resource "google_bigquery_dataset_iam_member" "confluence_embeddings_job_bq" {
  project    = local.project
  dataset_id = google_bigquery_dataset.confluence_data.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${module.fresh_service.service_account_email}"
}

# Allow the embeddings job (Cloud Run Jobs SA) to read exported markdown from GCS
resource "google_storage_bucket_iam_member" "confluence_embeddings_job_gcs" {
  bucket = google_storage_bucket.confluence_exports.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${module.fresh_service.service_account_email}"
}

# Allow AI solution service to read Confluence embeddings (for RAG context)
resource "google_bigquery_dataset_iam_member" "ai_solution_confluence_viewer" {
  project    = local.project
  dataset_id = google_bigquery_dataset.confluence_data.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${module.ai_solution.service_account_email}"
}

# Grant service access to Cloud Storage
resource "google_storage_bucket_iam_member" "confluence_service_gcs" {
  bucket = google_storage_bucket.confluence_exports.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${module.confluence_export_service.service_account_email}"
}

# ============================================================================== 
# Cloud Scheduler Jobs (Daily + Quarterly)
# ============================================================================== 

# Service account for Cloud Scheduler
resource "google_service_account" "confluence_scheduler" {
  project      = local.project
  account_id   = "confluence-scheduler-sa"
  display_name = "Confluence Export Scheduler Service Account"
  description  = "Service account for Cloud Scheduler to trigger Confluence exports"
}

# Grant scheduler SA permission to invoke Cloud Run
resource "google_cloud_run_service_iam_member" "scheduler_invoker" {
  service  = module.confluence_export_service.function_name
  project  = local.project
  location = "europe-west1"
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.confluence_scheduler.email}"
}

# Cloud Scheduler Job - Daily (00:00)
resource "google_cloud_scheduler_job" "confluence_export_daily" {
  project     = local.project
  region      = "europe-west1"
  name        = "confluence-export-daily"
  description = "Daily Confluence export"
  schedule    = "0 0 * * *" # Every day at 00:00
  time_zone   = "Europe/Amsterdam"

  http_target {
    http_method = "POST"
    uri         = module.confluence_export_service.function_uri

    headers = {
      "Content-Type" = "application/json"
    }

    body = base64encode(jsonencode({
      space_key = "KIS"
    }))

    oidc_token {
      service_account_email = google_service_account.confluence_scheduler.email
    }
  }

  retry_config {
    retry_count = 3
  }
}

# Cloud Scheduler Job - Q1 (January 1 at 02:00)
resource "google_cloud_scheduler_job" "confluence_export_q1" {
  project     = local.project
  region      = "europe-west1"
  name        = "confluence-export-q1"
  description = "Quarterly Confluence export - Q1 (January)"
  schedule    = "0 2 1 1 *" # At 02:00 on January 1st
  time_zone   = "Europe/Amsterdam"

  http_target {
    http_method = "POST"
    uri         = module.confluence_export_service.function_uri

    oidc_token {
      service_account_email = google_service_account.confluence_scheduler.email
    }
  }

  retry_config {
    retry_count = 3
  }
}

# Cloud Scheduler Job - Q2 (April 1 at 02:00)
resource "google_cloud_scheduler_job" "confluence_export_q2" {
  project     = local.project
  region      = "europe-west1"
  name        = "confluence-export-q2"
  description = "Quarterly Confluence export - Q2 (April)"
  schedule    = "0 2 1 4 *" # At 02:00 on April 1st
  time_zone   = "Europe/Amsterdam"

  http_target {
    http_method = "POST"
    uri         = module.confluence_export_service.function_uri

    oidc_token {
      service_account_email = google_service_account.confluence_scheduler.email
    }
  }

  retry_config {
    retry_count = 3
  }
}

# Cloud Scheduler Job - Q3 (July 1 at 02:00)
resource "google_cloud_scheduler_job" "confluence_export_q3" {
  project     = local.project
  region      = "europe-west1"
  name        = "confluence-export-q3"
  description = "Quarterly Confluence export - Q3 (July)"
  schedule    = "0 2 1 7 *" # At 02:00 on July 1st
  time_zone   = "Europe/Amsterdam"

  http_target {
    http_method = "POST"
    uri         = module.confluence_export_service.function_uri

    oidc_token {
      service_account_email = google_service_account.confluence_scheduler.email
    }
  }

  retry_config {
    retry_count = 3
  }
}

# Cloud Scheduler Job - Q4 (October 1 at 02:00)
resource "google_cloud_scheduler_job" "confluence_export_q4" {
  project     = local.project
  region      = "europe-west1"
  name        = "confluence-export-q4"
  description = "Quarterly Confluence export - Q4 (October)"
  schedule    = "0 2 1 10 *" # At 02:00 on October 1st
  time_zone   = "Europe/Amsterdam"

  http_target {
    http_method = "POST"
    uri         = module.confluence_export_service.function_uri

    oidc_token {
      service_account_email = google_service_account.confluence_scheduler.email
    }
  }

  retry_config {
    retry_count = 3
  }
}
