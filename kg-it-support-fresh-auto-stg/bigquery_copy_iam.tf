variable "bq_copy_runner_member" {
  description = "Principal that runs stg->prd BigQuery copy jobs (example: serviceAccount:ci-deployer@kg-it-support-fresh-auto-prd.iam.gserviceaccount.com)"
  type        = string
  default     = ""
}

locals {
  bq_copy_reader_members = toset(compact([
    var.bq_copy_runner_member,
    "serviceAccount:fresh-service-jobs-sa@kg-it-support-fresh-auto-prd.iam.gserviceaccount.com",
  ]))
}

resource "google_bigquery_dataset_iam_member" "bq_copy_source_viewer" {
  for_each   = local.bq_copy_reader_members
  dataset_id = google_bigquery_dataset.freshservice_analytics.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = each.value
}
