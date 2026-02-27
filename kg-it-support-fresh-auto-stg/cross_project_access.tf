# Grant production Cloud Build service account access to read staging secrets
# This allows production Terraform to copy secret values from staging

# Production project Cloud Build service account
# Project number: 531953436171 (kg-it-support-fresh-auto-prd)
locals {
  production_secret_reader_sas = [
    "serviceAccount:531953436171@cloudbuild.gserviceaccount.com",
    "serviceAccount:531953436171-compute@developer.gserviceaccount.com",
    "serviceAccount:service-531953436171@gcp-sa-cloudbuild.iam.gserviceaccount.com",
  ]

  # Secrets that production needs to copy
  secrets_to_share = [
    "freshservice-api-key",
    "freshservice_api_endpoint",
    "GEMINI_API_KEY",
  ]
}

# Grant secretAccessor role to production CI identities
resource "google_secret_manager_secret_iam_member" "production_accessor" {
  for_each = {
    for pair in setproduct(local.secrets_to_share, local.production_secret_reader_sas) :
    "${pair[0]}|${pair[1]}" => {
      secret = pair[0]
      member = pair[1]
    }
  }

  secret_id = google_secret_manager_secret.api_secrets[each.value.secret].id
  role      = "roles/secretmanager.secretAccessor"
  member    = each.value.member
}
