variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_allocated_storage" {
  type    = number
  default = 20
}

variable "domain_name" {
  type    = string
  default = "aera.prabhavak.in"
}

# Set to true only after the NS records exist at GoDaddy
variable "delegation_done" {
  type    = bool
  default = true
}