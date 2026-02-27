variable "project_id" {
  description = "The google cloud platform project id"
  type        = string
}

variable "labels" {
  description = "Environment labels"
  type        = map(string)
  default     = {}
}
