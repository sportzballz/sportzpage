data "archive_file" "publish_watchdog" {
  type        = "zip"
  source_file = "${path.module}/functions/publish_watchdog.py"
  output_path = "${path.module}/publish-watchdog.zip"
}

resource "aws_secretsmanager_secret" "github_workflow_dispatch" {
  name        = "thedailysportspage/github-workflow-dispatch-token"
  description = "Fine-grained GitHub token with Actions write access to sportzballz/sportzpage."

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_cloudwatch_log_group" "publish_watchdog" {
  name              = "/aws/lambda/thedailysportspage-publish-watchdog"
  retention_in_days = 30
}

resource "aws_iam_role" "publish_watchdog" {
  name = "thedailysportspage-publish-watchdog"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "publish_watchdog" {
  name = "dispatch-tdsp-publish-and-write-logs"
  role = aws_iam_role.publish_watchdog.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.github_workflow_dispatch.arn
      },
      {
        Effect = "Allow"
        Action = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = [
          "${aws_cloudwatch_log_group.publish_watchdog.arn}:*",
        ]
      },
    ]
  })
}

resource "aws_lambda_function" "publish_watchdog" {
  function_name    = "thedailysportspage-publish-watchdog"
  role             = aws_iam_role.publish_watchdog.arn
  handler          = "publish_watchdog.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.publish_watchdog.output_path
  source_code_hash = data.archive_file.publish_watchdog.output_base64sha256
  timeout          = 45
  memory_size      = 128

  environment {
    variables = {
      GITHUB_REPOSITORY          = var.github_repository
      GITHUB_DISPATCH_SECRET_ARN = aws_secretsmanager_secret.github_workflow_dispatch.arn
    }
  }

  depends_on = [aws_cloudwatch_log_group.publish_watchdog]
}

resource "aws_iam_role" "publish_watchdog_scheduler" {
  name = "thedailysportspage-publish-watchdog-scheduler"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "publish_watchdog_scheduler" {
  name = "invoke-publish-watchdog"
  role = aws_iam_role.publish_watchdog_scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = aws_lambda_function.publish_watchdog.arn
    }]
  })
}

resource "aws_scheduler_schedule" "publish_watchdog" {
  name                         = "thedailysportspage-hourly-publish-watchdog"
  schedule_expression          = "cron(27 2-23 * * ? *)"
  schedule_expression_timezone = "America/New_York"
  state                        = var.enable_publish_watchdog ? "ENABLED" : "DISABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.publish_watchdog.arn
    role_arn = aws_iam_role.publish_watchdog_scheduler.arn

    retry_policy {
      maximum_event_age_in_seconds = 3600
      maximum_retry_attempts       = 2
    }
  }
}
