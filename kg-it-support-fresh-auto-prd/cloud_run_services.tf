# ==============================================================================
# Four Microservices Architecture for IT Support - PRODUCTION
# ==============================================================================

# Note: Reuses locals from cloud_run2.tf (project, service_version, invokers)

locals {
  labels_microservices = {
    owner  = "team-it-support"
    tenant = "kramp"
    env    = "prd"
    system = "kg-it-support-fresh-auto-prd"
  }
}

# ==============================================================================
# Service 1: Team Predictionnn
# ==============================================================================

module "team_prediction" {
  source = "git::https://github.com/kramphub/gcp-cloud-functions-v2-tf.git?ref=v3.4.0"

  project_id        = local.project
  function_name     = "team-prediction-service"
  function_location = "europe-west1"

  runtime    = "python312"
  entrypoint = "team_prediction"

  environment_variables = {
    GCP_PROJECT_ID      = local.project
    SERVICE_VERSION     = local.service_version
    FRESHSERVICE_DOMAIN = "kramp.freshservice.com"
  }

  labels = merge(local.labels_microservices, {
    component = "team-prediction"
  })

  invokers            = local.invokers
  source_path         = "${path.module}/../service_team_prediction"
  available_memory_mb = 512
  timeout             = 300
}

# tflint-ignore: granting_permission_to_non_organization_principal
resource "google_cloud_run_service_iam_member" "team_prediction_public" {
  service  = module.team_prediction.function_name
  project  = local.project
  location = "europe-west1"
  role     = "roles/run.invoker"
  member   = "allUsers"

  depends_on = [module.team_prediction]
}

# Grant team prediction service access to Secret Manager
resource "google_secret_manager_secret_iam_member" "team_prediction_secrets" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.team_prediction.service_account_email}"
}

# ==============================================================================
# Service 2: Similar Tickets Search
# ==============================================================================

module "similar_tickets" {
  source = "git::https://github.com/kramphub/gcp-cloud-functions-v2-tf.git?ref=v3.4.0"

  project_id        = local.project
  function_name     = "similar-tickets-service"
  function_location = "europe-west1"

  runtime    = "python312"
  entrypoint = "main"

  environment_variables = {
    GCP_PROJECT_ID  = local.project
    SERVICE_VERSION = local.service_version
  }

  labels = merge(local.labels_microservices, {
    component = "similar-tickets"
  })

  invokers            = local.invokers
  source_path         = "${path.module}/../service_similar_tickets"
  available_memory_mb = 1024
  timeout             = 60
}

# tflint-ignore: granting_permission_to_non_organization_principal
resource "google_cloud_run_service_iam_member" "similar_tickets_public" {
  service  = module.similar_tickets.function_name
  project  = local.project
  location = "europe-west1"
  role     = "roles/run.invoker"
  member   = "allUsers"

  depends_on = [module.similar_tickets]
}

# Grant similar tickets service access to Secret Manager
resource "google_secret_manager_secret_iam_member" "similar_tickets_secrets" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.similar_tickets.service_account_email}"
}

# Grant similar tickets service access to BigQuery
resource "google_bigquery_dataset_iam_member" "similar_tickets_bigquery" {
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${module.similar_tickets.service_account_email}"
}

# Grant similar tickets service BigQuery job user role
resource "google_project_iam_member" "similar_tickets_bigquery_user" {
  project = local.project
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${module.similar_tickets.service_account_email}"
}

# ==============================================================================
# Service 3: AI Solution Generation
# ==============================================================================

module "ai_solution" {
  source = "git::https://github.com/kramphub/gcp-cloud-functions-v2-tf.git?ref=v3.4.0"

  project_id        = local.project
  function_name     = "ai-solution-service"
  function_location = "europe-west1"

  runtime    = "python312"
  entrypoint = "main"

  environment_variables = {
    GCP_PROJECT_ID  = local.project
    SERVICE_VERSION = local.service_version
  }

  labels = merge(local.labels_microservices, {
    component = "ai-solution"
  })

  invokers            = local.invokers
  source_path         = "${path.module}/../service_ai_solution"
  available_memory_mb = 512
  timeout             = 120
}

# tflint-ignore: granting_permission_to_non_organization_principal
resource "google_cloud_run_service_iam_member" "ai_solution_public" {
  service  = module.ai_solution.function_name
  project  = local.project
  location = "europe-west1"
  role     = "roles/run.invoker"
  member   = "allUsers"

  depends_on = [module.ai_solution]
}

# Grant AI solution service access to Secret Manager
resource "google_secret_manager_secret_iam_member" "ai_solution_secrets" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.ai_solution.service_account_email}"
}

# Grant AI solution service access to BigQuery dataset
resource "google_bigquery_dataset_iam_member" "ai_solution_bigquery" {
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${module.ai_solution.service_account_email}"
}

# Grant AI solution service BigQuery job user role
resource "google_project_iam_member" "ai_solution_bigquery_user" {
  project = local.project
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${module.ai_solution.service_account_email}"
}

# ==============================================================================
# Service 4: Summary and Translationn
# ==============================================================================

module "summary" {
  source = "git::https://github.com/kramphub/gcp-cloud-functions-v2-tf.git?ref=v3.4.0"

  project_id        = local.project
  function_name     = "summary-service"
  function_location = "europe-west1"

  runtime    = "python312"
  entrypoint = "summary_service"

  environment_variables = {
    GCP_PROJECT_ID      = local.project
    SERVICE_VERSION     = local.service_version
    FRESHSERVICE_DOMAIN = "kramp.freshservice.com"
  }

  labels = merge(local.labels_microservices, {
    component = "summary"
  })

  invokers            = local.invokers
  source_path         = "${path.module}/../service_summary"
  available_memory_mb = 512
  timeout             = 60
}

# tflint-ignore: granting_permission_to_non_organization_principal
resource "google_cloud_run_service_iam_member" "summary_public" {
  service  = module.summary.function_name
  project  = local.project
  location = "europe-west1"
  role     = "roles/run.invoker"
  member   = "allUsers"

  depends_on = [module.summary]
}

# Grant summary service access to Secret Manager
resource "google_secret_manager_secret_iam_member" "summary_secrets" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.summary.service_account_email}"
}


# ==============================================================================
# Secret Manager IAM Permissions for all services
# ==============================================================================

# Grant Secret Manager access to the service accounts used by Cloud Run services
# Note: The gcp-cloud-functions-v2-tf module creates service accounts automatically
resource "google_secret_manager_secret_iam_member" "gemini_api_key_accessor" {
  secret_id = "GEMINI_API_KEY"
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.team_prediction.service_account_email}"
  project   = local.project
}

resource "google_secret_manager_secret_iam_member" "freshservice_api_key_accessor" {
  secret_id = "freshservice-api-key"
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.ai_solution.service_account_email}"
  project   = local.project
}
