terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = ">= 5.34, < 7.0" }
  }
}
variable "cluster_name" { type = string }
variable "secret_arn" { type = string }
variable "kms_key_arn" {
  type    = string
  default = ""
}
data "aws_eks_cluster" "target" { name = var.cluster_name }
data "aws_region" "current" {}
resource "aws_iam_role" "portal" {
  name_prefix = "gitops-portal-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/eks-cluster-arn" = data.aws_eks_cluster.target.arn
          "aws:RequestTag/eks-cluster-name" = var.cluster_name
          "aws:RequestTag/kubernetes-namespace" = "gitops-portal"
          "aws:RequestTag/kubernetes-service-account" = "portal-api"
        }
      }
    }]
  })
}
resource "aws_iam_role_policy" "secret" {
  role = aws_iam_role.portal.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([{Effect="Allow", Action=["secretsmanager:GetSecretValue"], Resource=var.secret_arn}],
      var.kms_key_arn == "" ? [] : [{
        Effect="Allow", Action=["kms:Decrypt"], Resource=var.kms_key_arn,
        Condition={StringEquals={"kms:ViaService"="secretsmanager.${data.aws_region.current.name}.amazonaws.com","kms:EncryptionContext:SecretARN"=var.secret_arn}}
      }])
  })
}
resource "aws_eks_pod_identity_association" "portal" {
  cluster_name    = var.cluster_name
  namespace       = "gitops-portal"
  service_account = "portal-api"
  role_arn        = aws_iam_role.portal.arn
}
output "portal_role_arn" { value = aws_iam_role.portal.arn }

variable "allowed_client_cidrs" {
  type = set(string)
  validation {
    condition = length(var.allowed_client_cidrs) > 0 && alltrue([
      for cidr in var.allowed_client_cidrs : can(cidrnetmask(cidr)) && !endswith(cidr, "/0")
    ])
    error_message = "Supply specific corporate or VPN IPv4 CIDRs."
  }
}
data "aws_vpc" "cluster" {
  id = data.aws_eks_cluster.target.vpc_config[0].vpc_id
}
resource "aws_security_group" "alb" {
  name_prefix = "gitops-portal-alb-"
  description = "Internal portal HTTPS from approved client networks"
  vpc_id      = data.aws_vpc.cluster.id
  ingress {
    description = "Corporate/VPN clients"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = tolist(var.allowed_client_cidrs)
  }
  dynamic "egress" {
    for_each = toset(["8000", "8080"])
    content {
      description = "Portal target and health-check traffic"
      from_port   = tonumber(egress.value)
      to_port     = tonumber(egress.value)
      protocol    = "tcp"
      cidr_blocks = [for assoc in data.aws_vpc.cluster.cidr_block_associations : assoc.cidr_block]
    }
  }
}
output "alb_security_group_id" { value = aws_security_group.alb.id }
