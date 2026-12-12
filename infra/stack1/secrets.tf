locals {
  app_secrets = toset([
    "jwt-secret-key",
    "bff-shared-secret",
    "mfa-encryption-key",
    "openrouter-api-key",
    "resend-api-key",
  ])
}

# Slots only: values are entered later from your own machine, never through Terraform
resource "aws_secretsmanager_secret" "app" {
  for_each = local.app_secrets

  name                    = "aera/${each.key}"
  description             = "AERA application secret: ${each.key}"
  recovery_window_in_days = 0
}