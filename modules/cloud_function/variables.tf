variable "project_id" {
  description = "The google cloud platform project id"
  type        = string
}

variable "labels" {
  description = "Environment labels"
  type        = map(string)
  default     = {}
}

variable "enable_schedulers" {
  description = "Whether Cloud Scheduler jobs should be active"
  type        = bool
  default     = true
}
