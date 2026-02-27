variable "my_secrets" {
  type = list(string)
  default = [
    "freshservice-api-key",
    "webhook-secret",
    "freshservice_api_endpoint",
    "GEMINI_API_KEY",
  ]
}

# Create Secret Manager secrets for each item in the list
resource "google_secret_manager_secret" "api_secrets" {
  for_each  = toset(var.my_secrets)
  secret_id = each.value
  project   = "kg-it-support-fresh-auto-prd"

  replication {
    auto {}
  }
}

# Grant access to the default Appspot service account (required for Cloud Functions v1/legacy)
resource "google_secret_manager_secret_iam_member" "accessor" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:kg-it-support-fresh-auto-prd@appspot.gserviceaccount.com"
}

# Commented out: Service account doesn't exist since module.function is disabled
# resource "google_secret_manager_secret_iam_member" "function_accessor" {
#   for_each  = toset(var.my_secrets)
#   secret_id = google_secret_manager_secret.api_secrets[each.value].id
#   role      = "roles/secretmanager.secretAccessor"
#   member    = "serviceAccount:cloud-run-function-vtwo@kg-it-support-fresh-auto-prd.iam.gserviceaccount.com"
# }

# Grant access to the Cloud Run Jobs service account
resource "google_secret_manager_secret_iam_member" "jobs_accessor" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:fresh-service-jobs-sa@kg-it-support-fresh-auto-prd.iam.gserviceaccount.com"
}

# Grant admin rights to the team for managing secret contents
resource "google_secret_manager_secret_iam_member" "team_admin" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.admin"
  member    = "group:team-it-support@kramphub.com"
}

data "google_project" "project" {
}

# Requires Docker images to be built first - see instructions below
module "fresh_service" {
  source     = "../modules/common"
  project_id = data.google_project.project.project_id
  labels = {
    env       = "prd",
    component = "fresh-service"
    system    = "data-lake"
    owner     = "team-it-support"
    tenant    = "kramp"
  }

  depends_on = [
    google_secret_manager_secret.api_secrets,
    google_project_service.cloud_scheduler,
    google_project_service.cloud_run
  ]
}

# Keep these to prevent Terraform from trying to disable the APIs
resource "google_project_service" "cloud_scheduler" {
  service            = "cloudscheduler.googleapis.com"
  project            = data.google_project.project.project_id
  disable_on_destroy = false
}

resource "google_project_service" "cloud_run" {
  service            = "run.googleapis.com"
  project            = data.google_project.project.project_id
  disable_on_destroy = false
}

resource "google_project_service" "generative_language" {
  service            = "generativelanguage.googleapis.com"
  project            = data.google_project.project.project_id
  disable_on_destroy = false
}

# Grant team Cloud Run Developer to delete jobs
# tflint-ignore: iam_policy_on_project_level
resource "google_project_iam_member" "team_cloud_run_developer" {
  project = data.google_project.project.project_id
  role    = "roles/run.developer"
  member  = "group:team-it-support@kramphub.com"
}

# resource "google_sql_database_instance" "prd_db_fresh_data" {
#   database_version = "POSTGRES_13"
#   settings {
#     tier = "db-f1-micro"
#     ip_configuration {
#       ipv4_enabled = true
#       ssl_mode     = "ALLOW_UNENCRYPTED_AND_ENCRYPTED"
#     }

#     # maintenance_window {
#     #   day  = 7
#     #   hour = 1
#     # }
#   }
# }

resource "google_storage_bucket" "store_code_bucket" {
  project                     = "kg-it-support-fresh-auto-prd"
  name                        = "store_code_bucket"
  location                    = "EU"
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  labels = {
    owner     = "team-it-support",
    system    = "store_code_bucket-it-support",
    component = "store_code_bucket-it-support",
    tenant    = "kramp",
    service   = "store_code_bucket-it-support"
  }
}
