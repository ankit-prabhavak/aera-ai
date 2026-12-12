# NAT gateway: lets nodes in the private subnets reach the internet (image pulls, AWS APIs).
# This is the part that bills by the hour, so it lives in the on-demand stack.
resource "aws_eip" "nat" {
  domain = "vpc"

  tags = { Name = "aera-nat-eip" }
}

resource "aws_nat_gateway" "main" {
  allocation_id = aws_eip.nat.id
  subnet_id     = local.public_subnet_ids[0]

  tags = { Name = "aera-nat" }
}

# Adds the default route to stack 1's private route table. Destroying stack 2 removes it again.
resource "aws_route" "private_nat" {
  route_table_id         = local.private_route_table_id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.main.id
}