variable "my_secrets" {
  type = list(string)
  default = [
    "freshservice-api-key",
    "webhook-secret",
    "freshservice_api_endpoint",
    "GEMINI_API_KEY",
    "confluence-url",
    "confluence-username",
    "confluence-api-token",
  ]
}

# Create Secret Manager secrets for each item in the list
resource "google_secret_manager_secret" "api_secrets" {
  for_each  = toset(var.my_secrets)
  secret_id = each.value

  replication {
    auto {}
  }
}

# Grant access to the default Appspot service account (required for Cloud Functions v1/legacy)
resource "google_secret_manager_secret_iam_member" "accessor" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:kg-it-support-fresh-auto-stg@appspot.gserviceaccount.com"
}

# Grant access to the Cloud Run Function service accountt
resource "google_secret_manager_secret_iam_member" "function_accessor" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:cloud-run-function-staging@kg-it-support-fresh-auto-stg.iam.gserviceaccount.com"
}

# Grant access to the Cloud Run Jobs service account
resource "google_secret_manager_secret_iam_member" "jobs_accessor" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:fresh-service-jobs-sa@kg-it-support-fresh-auto-stg.iam.gserviceaccount.com"
}

# Grant admin rights to the team for managing secret contentsss
resource "google_secret_manager_secret_iam_member" "team_admin" {
  for_each  = toset(var.my_secrets)
  secret_id = google_secret_manager_secret.api_secrets[each.value].id
  role      = "roles/secretmanager.admin"
  member    = "group:team-it-support@kramphub.com"
}

data "google_project" "project" {
}

module "fresh_service" {
  source            = "../modules/common"
  project_id        = data.google_project.project.project_id
  enable_schedulers = false
  labels = {
    env       = "stg",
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

# Keep these to prevent Terraform from trying to disable the APIss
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

