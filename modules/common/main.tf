module "cloudfunction" {
  source = "../cloud_function"

  project_id        = var.project_id
  labels            = var.labels
  enable_schedulers = var.enable_schedulers
}

output "service_account_email" {
  value       = module.cloudfunction.service_account_email
  description = "Email of the service account used by Cloud Run Jobs"
}
