output "bucket_name" {
  description = "Private S3 origin bucket used by the deployment workflow."
  value       = aws_s3_bucket.site.id
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution invalidated after each deployment."
  value       = aws_cloudfront_distribution.site.id
}

output "cloudfront_domain_name" {
  description = "CloudFront hostname available before registrar delegation completes."
  value       = aws_cloudfront_distribution.site.domain_name
}

output "github_deploy_role_arn" {
  description = "OIDC role assumed by the SportzPage GitHub Actions workflow."
  value       = aws_iam_role.github_deploy.arn
}

output "route53_name_servers" {
  description = "Set these nameservers at the domain registrar."
  value       = aws_route53_zone.site.name_servers
}

output "site_urls" {
  value = {
    baseball = "https://${var.domain_name}/"
    football = "https://${var.domain_name}/football/"
    nhl      = "https://${var.domain_name}/nhl/"
    nba      = "https://${var.domain_name}/nba/"
  }
}

output "feedback_table_name" {
  description = "DynamoDB table containing anonymous reader feedback."
  value       = aws_dynamodb_table.feedback.name
}

output "subscriber_auth_enforced" {
  description = "Whether CloudFront currently requires verified subscriber cookies."
  value       = var.enforce_subscriber_auth
}

output "subscriber_access_endpoint" {
  value = {
    apple  = "https://${var.domain_name}/api/access/apple"
    google = "https://${var.domain_name}/api/access/google"
  }
}

output "google_play_credentials_secret_arn" {
  description = "Populate this secret with the Google Play Android Publisher service account JSON before enforcing subscriber auth."
  value       = aws_secretsmanager_secret.google_play_credentials.arn
}

output "github_workflow_dispatch_secret_arn" {
  description = "Store a fine-grained token with Actions write access to the sportzpage repo in this secret."
  value       = aws_secretsmanager_secret.github_workflow_dispatch.arn
}
