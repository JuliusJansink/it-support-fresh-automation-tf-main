# Build Docker images for Cloud Run Jobs
resource "null_resource" "build_export_image" {
  triggers = {
    always_run = timestamp()
  }

  provisioner "local-exec" {
    command     = "gcloud builds submit --tag gcr.io/${var.project_id}/fresh-service-export:latest --project ${var.project_id} --async"
    working_dir = "${path.module}/../../freshservice_export"
  }
}

resource "null_resource" "build_tickets_image" {
  triggers = {
    always_run = timestamp()
  }

  provisioner "local-exec" {
    command     = "gcloud builds submit --tag gcr.io/${var.project_id}/fresh-service-tickets:latest --project ${var.project_id} --async"
    working_dir = "${path.module}/../../freshservice_notes_script"
  }
}
