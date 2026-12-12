# Database access: only from the private subnets (where EKS nodes will run)
resource "aws_security_group" "rds" {
  name        = "aera-rds"
  description = "PostgreSQL access from the private subnets"
  vpc_id      = aws_vpc.main.id

  tags = { Name = "aera-rds-sg" }
}

resource "aws_vpc_security_group_ingress_rule" "rds_postgres" {
  count             = 2
  security_group_id = aws_security_group.rds.id
  description       = "PostgreSQL from private subnet ${count.index}"
  cidr_ipv4         = aws_subnet.private[count.index].cidr_block
  from_port         = 5432
  to_port           = 5432
  ip_protocol       = "tcp"
}