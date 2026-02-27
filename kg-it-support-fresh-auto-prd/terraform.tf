# GENERATED FILE, DO NOT MODIFY
terraform {
  required_version = "~> 1.8"

  backend "gcs" {}

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}