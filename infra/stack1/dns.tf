resource "aws_route53_zone" "main" {
  name    = var.domain_name
  comment = "AERA subdomain, delegated from GoDaddy via NS records"

  tags = { Name = "aera-zone" }
}

resource "aws_acm_certificate" "main" {
  domain_name               = var.domain_name
  subject_alternative_names = ["*.${var.domain_name}"]
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = { Name = "aera-cert" }
}

# The apex and the wildcard share the same validation record, so overwrite is allowed
resource "aws_route53_record" "cert_validation" {
  for_each = {
    for dvo in aws_acm_certificate.main.domain_validation_options : dvo.domain_name => {
      name   = dvo.resource_record_name
      record = dvo.resource_record_value
      type   = dvo.resource_record_type
    }
  }

  zone_id         = aws_route53_zone.main.zone_id
  name            = each.value.name
  type            = each.value.type
  records         = [each.value.record]
  ttl             = 60
  allow_overwrite = true
}

# Only waits for validation once the GoDaddy NS records exist (phase 2)
resource "aws_acm_certificate_validation" "main" {
  count                   = var.delegation_done ? 1 : 0
  certificate_arn         = aws_acm_certificate.main.arn
  validation_record_fqdns = [for r in aws_route53_record.cert_validation : r.fqdn]
}