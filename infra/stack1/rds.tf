resource "aws_db_subnet_group" "main" {
  name       = "aera-db"
  subnet_ids = aws_subnet.private[*].id

  tags = { Name = "aera-db-subnets" }
}

resource "aws_db_instance" "main" {
  identifier     = "aera-db"
  engine         = "postgres"
  engine_version = "16"
  instance_class = var.db_instance_class

  allocated_storage = var.db_allocated_storage
  storage_type      = "gp3"
  storage_encrypted = true

  db_name  = "aera"
  username = "aera_admin"

  # RDS generates the master password and keeps it in Secrets Manager
  manage_master_user_password = true

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.rds.id]
  publicly_accessible    = false
  multi_az               = false

  # Free plan allows at most 1 day of automated backups.
  # Raise this (for example to 7) after upgrading the account plan.
  backup_retention_period    = 1
  auto_minor_version_upgrade = true
  copy_tags_to_snapshot      = true

  # Learning setup: destroying the database does NOT keep a final snapshot.
  # Before real production use, set deletion_protection = true and
  # skip_final_snapshot = false (with a final_snapshot_identifier).
  deletion_protection = false
  skip_final_snapshot = true

  tags = { Name = "aera-db" }
}