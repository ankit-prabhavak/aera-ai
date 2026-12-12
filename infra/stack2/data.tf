# Reads stack 1's outputs (network ids, bucket, secrets) from its remote state
data "terraform_remote_state" "stack1" {
  backend = "s3"

  config = {
    bucket = "aera-tfstate-625552167867-aps1"
    key    = "stack1/terraform.tfstate"
    region = "ap-south-1"
  }
}

locals {
  vpc_id                 = data.terraform_remote_state.stack1.outputs.vpc_id
  public_subnet_ids      = data.terraform_remote_state.stack1.outputs.public_subnet_ids
  private_subnet_ids     = data.terraform_remote_state.stack1.outputs.private_subnet_ids
  private_route_table_id = data.terraform_remote_state.stack1.outputs.private_route_table_id

  files_bucket          = data.terraform_remote_state.stack1.outputs.files_bucket
  app_secret_arns       = data.terraform_remote_state.stack1.outputs.app_secret_arns
  rds_master_secret_arn = data.terraform_remote_state.stack1.outputs.rds_master_secret_arn
}