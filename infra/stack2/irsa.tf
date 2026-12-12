locals {
  oidc_host = replace(aws_eks_cluster.main.identity[0].oidc[0].issuer, "https://", "")

  # role name suffix => the one Kubernetes service account allowed to assume it
  irsa_subjects = {
    "app"              = "system:serviceaccount:aera:aera-app"
    "lb-controller"    = "system:serviceaccount:kube-system:aws-load-balancer-controller"
    "external-secrets" = "system:serviceaccount:external-secrets:external-secrets"
  }
}

data "aws_iam_policy_document" "irsa_assume" {
  for_each = local.irsa_subjects

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.eks.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:sub"
      values   = [each.value]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "irsa" {
  for_each = local.irsa_subjects

  name               = "aera-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.irsa_assume[each.key].json
}

# ---------- App (API and worker): files bucket only ----------
data "aws_iam_policy_document" "app_s3" {
  statement {
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = ["arn:aws:s3:::${local.files_bucket}"]
  }

  statement {
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:AbortMultipartUpload",
      "s3:ListMultipartUploadParts",
    ]
    resources = ["arn:aws:s3:::${local.files_bucket}/*"]
  }
}

resource "aws_iam_role_policy" "app_s3" {
  name   = "files-bucket-access"
  role   = aws_iam_role.irsa["app"].id
  policy = data.aws_iam_policy_document.app_s3.json
}

# ---------- AWS Load Balancer Controller: AWS's official policy ----------
resource "aws_iam_policy" "lb_controller" {
  name   = "aera-lb-controller"
  policy = file("${path.module}/lb-controller-policy.json")
}

resource "aws_iam_role_policy_attachment" "lb_controller" {
  role       = aws_iam_role.irsa["lb-controller"].name
  policy_arn = aws_iam_policy.lb_controller.arn
}

# ---------- External Secrets: read-only on exactly these secrets ----------
data "aws_iam_policy_document" "external_secrets" {
  statement {
    actions   = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"]
    resources = concat(values(local.app_secret_arns), [local.rds_master_secret_arn])
  }
}

resource "aws_iam_role_policy" "external_secrets" {
  name   = "read-aera-secrets"
  role   = aws_iam_role.irsa["external-secrets"].id
  policy = data.aws_iam_policy_document.external_secrets.json
}