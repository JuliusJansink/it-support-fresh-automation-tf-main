locals {
  project = "kg-it-support-fresh-auto-prd"
  # Commented out: Not used since module.function is disabled
  # component = "cloud-run-function-vtwo"

  # Commented out: Not used since module.function is disabled
  # labels = {
  #   owner     = "team-it-support"
  #   component = local.component
  #   tenant    = "kramp"
  #   env       = "prd"
  #   system    = "kg-it-support-fresh-auto-prd"
  # }

  service_version = "0.2.48"

  invokers = [
    "group:team-it-support@kramphub.com",
  ]
}

# Commented out: Using microservices architecture instead (cloud_run_services.tf)
# module "function" {
#   source = "git::https://github.com/kramphub/gcp-cloud-functions-v2-tf.git?ref=v3.4.0"
#
#   project_id        = local.project
#   function_name     = local.component
#   function_location = "europe-west1"
#
#   runtime    = "python312"
#   entrypoint = "main"
#
#   environment_variables = {
#     GCP_PROJECT_ID  = local.project
#     SERVICE_VERSION = local.service_version
#   }
#
#   labels              = local.labels
#   invokers            = local.invokers
#   source_path         = "${path.module}/../app"
#   available_memory_mb = 512 # upgraded to 512 on 01/12
#   timeout             = 30
# }
#
# # tflint-ignore: granting_permission_to_non_organization_principal
# resource "google_cloud_run_service_iam_member" "invoker_default_backend" {
#   service  = module.function.function_name
#   project  = local.project
#   location = "europe-west1"
#
#   role   = "roles/run.invoker"
#   member = "allUsers"
#
#   depends_on = [module.function]
# }
