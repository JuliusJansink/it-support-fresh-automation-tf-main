locals {
  project   = "kg-it-support-fresh-auto-stg"
  component = "cloud-run-function-staging"
  labels = {
    owner     = "team-it-support"
    component = local.component
    tenant    = "kramp"
    env       = "stg"
    system    = "kg-it-support-fresh-auto-stg"
  }
  service_version = "0.2.42"

  invokers = [
    "group:team-it-support@kramphub.com",
  ]
}

module "function" {
  # root of the repo (no //modules/function because it doesn't exist at v3.4.0)
  source = "git::https://github.com/kramphub/gcp-cloud-functions-v2-tf.git?ref=v3.4.0"

  project_id        = local.project
  function_name     = local.component
  function_location = "europe-west1"

  # Make these match your actual code
  runtime    = "python312"
  entrypoint = "main"

  environment_variables = {
    GCP_PROJECT_ID  = local.project
    SERVICE_VERSION = local.service_version
  }

  labels              = local.labels
  invokers            = local.invokers
  source_path         = "${path.module}/../app"
  available_memory_mb = 512
  timeout             = 30
}

# tflint-ignore: granting_permission_to_non_organization_principal
resource "google_cloud_run_service_iam_member" "invoker_default_backend" {
  service  = module.function.function_name
  project  = local.project
  location = "europe-west1"
  role     = "roles/run.invoker"
  member   = "allUsers"

  depends_on = [module.function]
}

