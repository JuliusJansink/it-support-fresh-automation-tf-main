# # ----------------------------
# Cloud Storage bucket for BigQuery data loading
# ----------------------------
resource "google_storage_bucket" "bq_data_staging" {
  project       = "kg-it-support-fresh-auto-prd"
  name          = "kg-it-support-bq-staging-prd"
  location      = "EU"
  storage_class = "STANDARD"

  uniform_bucket_level_access = true
  force_destroy               = true

  # Auto-delete files after 7 days (since they're just for loading
  lifecycle_rule {
    condition {
      age = 7
    }
    action {
      type = "Delete"
    }
  }

  labels = {
    owner     = "team-it-support"
    system    = "it-support-fresh-automation"
    component = "bigquery-staging"
    tenant    = "kramp"
    service   = "it-support-analytics"
  }
}

# FreshService Analytics Dataset and Table
# Dataset is created by Terraform, table is auto-created by Cloud Function
resource "google_bigquery_dataset" "freshservice_analytics" {
  dataset_id    = "freshservice_analytics"
  friendly_name = "FreshService Analytics"
  description   = "FreshService ticket and analytics export data"
  location      = "EU"

  labels = {
    owner     = "team-it-support"
    system    = "data-lake"
    component = "fresh-service"
    tenant    = "kramp"
    env       = "prd"
  }
}

# Grant team access to the dataset
resource "google_bigquery_dataset_iam_member" "team_viewer" {
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "group:team-it-support@kramphub.com"
}

# Grant Cloud Function service account permissions to write to BigQuery
resource "google_bigquery_dataset_iam_member" "function_editor" {
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${module.fresh_service.service_account_email}"

  depends_on = [module.fresh_service]
}

resource "google_project_iam_member" "function_bigquery_user" {
  project = "kg-it-support-fresh-auto-prd"
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${module.fresh_service.service_account_email}"

  depends_on = [module.fresh_service]
}

# Ticket embeddings table for vector search
resource "google_bigquery_table" "ticket_embeddings" {
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  table_id   = "ticket_embeddings"

  deletion_protection = false

  schema = jsonencode([
    {
      name        = "ticket_id"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "FreshService ticket ID"
    },
    {
      name        = "subject"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Ticket subject"
    },
    {
      name        = "description"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Ticket description"
    },
    {
      name        = "all_notes"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "All ticket notes concatenated"
    },
    {
      name        = "solution"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Resolution notes/solution provided when closing the ticket"
    },
    {
      name        = "combined_text"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Combined text used for embedding generation"
    },
    {
      name        = "embedding"
      type        = "FLOAT64"
      mode        = "REPEATED"
      description = "Vector embedding from Gemini text-embedding-004"
    },
    {
      name        = "status"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Ticket status"
    },
    {
      name        = "priority"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Ticket priority"
    },
    {
      name        = "created_at"
      type        = "TIMESTAMP"
      mode        = "NULLABLE"
      description = "Ticket creation timestamp"
    },
    {
      name        = "updated_at"
      type        = "TIMESTAMP"
      mode        = "NULLABLE"
      description = "Ticket last update timestamp"
    },
    {
      name        = "embedding_generated_at"
      type        = "TIMESTAMP"
      mode        = "NULLABLE"
      description = "When the embedding was generated"
    }
  ])

  labels = {
    owner     = "team-it-support"
    system    = "it-support-fresh-automation"
    component = "vector-search"
    tenant    = "kramp"
    env       = "prd"
  }
}

# Ticket predictions table for AI solution logging
resource "google_bigquery_table" "ticket_predictions" {
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  table_id   = "ticket_predictions"

  deletion_protection = false

  schema = jsonencode([
    {
      name        = "ticket_id"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "FreshService ticket ID"
    },
    {
      name        = "created_at"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "When the prediction was made"
    },
    {
      name        = "description"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Ticket description"
    },
    {
      name        = "ai_response"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "AI-generated solution suggestion"
    },
    {
      name        = "similar_tickets"
      type        = "RECORD"
      mode        = "REPEATED"
      description = "Similar tickets found"
      fields = [
        {
          name = "ticket_id"
          type = "STRING"
          mode = "NULLABLE"
        },
        {
          name = "similarity"
          type = "FLOAT64"
          mode = "NULLABLE"
        },
        {
          name = "subject"
          type = "STRING"
          mode = "NULLABLE"
        }
      ]
    }
  ])

  labels = {
    owner     = "team-it-support"
    system    = "it-support-fresh-automation"
    component = "ai-solution"
    tenant    = "kramp"
    env       = "prd"
  }
}

# Similar tickets log table
resource "google_bigquery_table" "similar_tickets_log" {
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  table_id   = "similar_tickets_log"

  deletion_protection = false

  schema = jsonencode([
    {
      name        = "query_ticket_id"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "The ticket being queried"
    },
    {
      name        = "similar_ticket_id"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Similar ticket found"
    },
    {
      name        = "similarity_score"
      type        = "FLOAT64"
      mode        = "REQUIRED"
      description = "Cosine similarity score"
    },
    {
      name        = "created_at"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "When the similarity was calculated"
    },
    {
      name        = "subject"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "Similar ticket subject"
    }
  ])

  labels = {
    owner     = "team-it-support"
    system    = "it-support-fresh-automation"
    component = "ai-solution"
    tenant    = "kramp"
    env       = "prd"
  }
}

# Ticket notes table for storing all conversations/notes per ticket
resource "google_bigquery_table" "ticket_notes" {
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  table_id   = "freshservice_ticket_notes"

  deletion_protection = false

  schema = jsonencode([
    {
      name        = "ticket_id"
      type        = "INTEGER"
      mode        = "REQUIRED"
      description = "FreshService ticket ID"
    },
    {
      name        = "all_notes"
      type        = "STRING"
      mode        = "NULLABLE"
      description = "All ticket notes/conversations concatenated"
    }
  ])

  labels = {
    owner     = "team-it-support"
    system    = "it-support-fresh-automation"
    component = "fresh-service-tickets"
    tenant    = "kramp"
    env       = "prd"
  }
}
