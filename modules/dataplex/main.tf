resource "google_storage_bucket" "storage" {
  name     = "${var.project_id}-fresh-service"
  location = "EU"
  labels   = var.labels
  project  = var.project_id

  force_destroy = true
}

# Grant team access to read bucket contents
resource "google_storage_bucket_iam_member" "team_viewer" {
  bucket = google_storage_bucket.storage.name
  role   = "roles/storage.objectViewer"
  member = "group:team-it-support@kramphub.com"
}

module "dataplex_lake" {
  source = "git::https://github.com/kramphub/gcp-dataplex-tf.git?ref=v1"

  project_id = var.project_id
  labels     = var.labels

  dataplex_lake = {
    name         = "freshservice"
    display_name = "FreshService Data Lake"
    description  = "Lake for all the data coming from FreshService"
  }

  dataplex_zone = {
    name         = "landingzone--freshservice"
    display_name = "FreshService Data Zone"
    description  = "FreshService dataplex data zone"
    type         = "RAW"
    discovery_spec = {
      enabled = true
    }
    resource_spec = {
      location_type = "MULTI_REGION"
    }
  }

  dataplex_asset = {
    name         = "freshservice-analytics-export"
    display_name = "FreshService Analytics Export"
    description  = "Analytics Export Data of FreshService API"
    resource_spec = {
      name             = "projects/${var.project_id}/buckets/${var.project_id}-fresh-service"
      type             = "STORAGE_BUCKET"
      read_access_mode = "MANAGED"
    }
    discovery_spec = {
      enabled          = true
      include_patterns = ["**"]
      schedule         = "0 * * * *"
    }
  }
}
