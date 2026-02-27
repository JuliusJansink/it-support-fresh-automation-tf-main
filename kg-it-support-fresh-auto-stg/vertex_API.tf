# Hardcoded API keys configuration
locals {
  api_keys_map = {
    phishing-detection = {
      allowed_apis = [
        "aiplatform.googleapis.com",
        "generativelanguage.googleapis.com"
      ]
    }
  }

  # Create a map with concatenated allowed services for labels
  api_keys_with_services = {
    for user, config in local.api_keys_map :
    user => merge(config, {
      services_label = substr(
        join("-", [
          for api in config.allowed_apis :
          replace(replace(api, ".googleapis.com", ""), ".", "-")
        ]),
        0,
        63 # GCP label value max length
      )
    })
  }
}

# Create API keys for each user in the YAML configuration
resource "google_apikeys_key" "model_garden_api_keys" {
  for_each = local.api_keys_map

  name         = "api-key-${each.key}"
  project      = "kg-it-support-fresh-auto-stg"
  display_name = "API Key for ${each.key}"

  restrictions {
    dynamic "api_targets" {
      for_each = each.value.allowed_apis
      content {
        service = api_targets.value
      }
    }
  }
}

# Store each API key in Secret Manager
resource "google_secret_manager_secret" "api_key_secrets" {
  for_each  = local.api_keys_with_services
  secret_id = "api-key-${each.key}"

  labels = {
    team             = "team-it-support"
    service          = "api-key"
    user             = each.key
    allowed_services = each.value.services_label
  }

  replication {
    user_managed {
      replicas {
        location = "europe-west1"
      }
    }
  }

  project = "kg-it-support-fresh-auto-stg"
}

# Store the API key values in Secret Manager
resource "google_secret_manager_secret_version" "api_key_versions" {
  for_each    = local.api_keys_map
  secret      = google_secret_manager_secret.api_key_secrets[each.key].id
  secret_data = google_apikeys_key.model_garden_api_keys[each.key].key_string
}