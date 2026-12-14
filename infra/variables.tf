variable "project_id" {
  type = string
}

variable "billing_account" {
  description = "Like 01ABCD-23EF45-6789AB"
  type        = string
}

variable "region" {
  type    = string
  default = "europe-west2" # London
}

variable "monthly_budget_pounds" {
  type    = number
  default = 5
}

variable "image" {
  description = "The container to run. Deploys from GitHub change it outside Terraform."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "github_repository" {
  description = "owner/name, allowed to deploy without keys"
  type        = string
  default     = "rnm35/house-prices"
}

variable "alert_email" {
  description = "Where scorecard alerts are emailed. Kept in terraform.tfvars, out of git."
  type        = string
}
