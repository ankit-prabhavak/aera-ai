locals {
  ecr_repos = toset(["aera-api", "aera-worker", "aera-frontend"])
}

resource "aws_ecr_repository" "app" {
  for_each = local.ecr_repos

  name                 = each.key
  image_tag_mutability = "MUTABLE"

  # Learning setup: lets terraform destroy remove repositories that still hold images
  force_delete = true

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = { Name = each.key }
}

resource "aws_ecr_lifecycle_policy" "app" {
  for_each   = aws_ecr_repository.app
  repository = each.value.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Keep only the last 10 images"
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = 10
        }
        action = { type = "expire" }
      }
    ]
  })
}