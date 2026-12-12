variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "cluster_name" {
  type    = string
  default = "aera"
}

# No default on purpose: pass the newest supported version, e.g. -var="kubernetes_version=1.xx"
variable "kubernetes_version" {
  type = string
}

# Free-plan accounts can only launch free-tier-eligible types; m7i-flex.large has 8 GiB
variable "node_instance_type" {
  type    = string
  default = "m7i-flex.large"
}

variable "node_desired_size" {
  type    = number
  default = 2
}