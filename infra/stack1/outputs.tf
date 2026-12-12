output "vpc_id" {
  value = aws_vpc.main.id
}

output "vpc_cidr" {
  value = aws_vpc.main.cidr_block
}

output "public_subnet_ids" {
  value = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  value = aws_subnet.private[*].id
}

output "private_route_table_id" {
  value = aws_route_table.private.id
}

output "rds_endpoint" {
  value = aws_db_instance.main.address
}

output "rds_master_secret_arn" {
  value = aws_db_instance.main.master_user_secret[0].secret_arn
}

output "files_bucket" {
  value = aws_s3_bucket.files.bucket
}

output "ecr_repository_urls" {
  value = { for name, repo in aws_ecr_repository.app : name => repo.repository_url }
}

output "app_secret_arns" {
  value = { for name, secret in aws_secretsmanager_secret.app : name => secret.arn }
}

output "name_servers" {
  description = "Add these as NS records for host 'aera' at GoDaddy"
  value       = aws_route53_zone.main.name_servers
}

output "certificate_arn" {
  value = aws_acm_certificate.main.arn
}