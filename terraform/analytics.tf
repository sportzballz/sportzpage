data "archive_file" "analytics" {
  type        = "zip"
  source_file = "${path.module}/functions/analytics.js"
  output_path = "${path.module}/analytics.zip"
}

data "archive_file" "analytics_digest" {
  type        = "zip"
  source_file = "${path.module}/functions/analytics_digest.py"
  output_path = "${path.module}/analytics-digest.zip"
}

resource "aws_dynamodb_table" "subscriber_analytics" {
  name         = "thedailysportspage-subscriber-analytics"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "subscriber_id"
  range_key    = "event_id"

  attribute {
    name = "subscriber_id"
    type = "S"
  }

  attribute {
    name = "event_id"
    type = "S"
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  point_in_time_recovery {
    enabled = true
  }
}

resource "aws_iam_role" "analytics" {
  name = "thedailysportspage-analytics-lambda"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "analytics" {
  name = "subscriber-analytics-write-and-logs"
  role = aws_iam_role.analytics.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem"]
        Resource = aws_dynamodb_table.subscriber_analytics.arn
      },
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.subscriber_cookie_private_key.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.analytics.arn}:*"
      },
    ]
  })
}

resource "aws_cloudwatch_log_group" "analytics" {
  name              = "/aws/lambda/thedailysportspage-subscriber-analytics"
  retention_in_days = 30
}

resource "aws_lambda_function" "analytics" {
  function_name    = "thedailysportspage-subscriber-analytics"
  role             = aws_iam_role.analytics.arn
  handler          = "analytics.handler"
  runtime          = "nodejs22.x"
  filename         = data.archive_file.analytics.output_path
  source_code_hash = data.archive_file.analytics.output_base64sha256
  timeout          = 5
  memory_size      = 128

  environment {
    variables = {
      ANALYTICS_TABLE           = aws_dynamodb_table.subscriber_analytics.name
      COOKIE_PRIVATE_KEY_SECRET = aws_secretsmanager_secret.subscriber_cookie_private_key.arn
      RETENTION_DAYS            = "180"
    }
  }

  depends_on = [aws_cloudwatch_log_group.analytics]
}

resource "aws_apigatewayv2_integration" "analytics" {
  api_id                 = aws_apigatewayv2_api.feedback.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.analytics.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "analytics" {
  api_id    = aws_apigatewayv2_api.feedback.id
  route_key = "POST /api/analytics"
  target    = "integrations/${aws_apigatewayv2_integration.analytics.id}"
}

resource "aws_lambda_permission" "analytics" {
  statement_id  = "AllowAnalyticsApi"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.analytics.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.feedback.execution_arn}/*/*"
}

resource "aws_iam_role" "analytics_digest" {
  name = "thedailysportspage-analytics-digest-lambda"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "analytics_digest" {
  name = "subscriber-analytics-read-email-and-logs"
  role = aws_iam_role.analytics_digest.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["dynamodb:Scan"]
        Resource = aws_dynamodb_table.subscriber_analytics.arn
      },
      {
        Effect   = "Allow"
        Action   = ["ses:SendEmail"]
        Resource = aws_sesv2_email_identity.feedback.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.analytics_digest.arn}:*"
      },
    ]
  })
}

resource "aws_cloudwatch_log_group" "analytics_digest" {
  name              = "/aws/lambda/thedailysportspage-subscriber-analytics-digest"
  retention_in_days = 30
}

resource "aws_lambda_function" "analytics_digest" {
  function_name    = "thedailysportspage-subscriber-analytics-digest"
  role             = aws_iam_role.analytics_digest.arn
  handler          = "analytics_digest.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.analytics_digest.output_path
  source_code_hash = data.archive_file.analytics_digest.output_base64sha256
  timeout          = 30
  memory_size      = 128

  environment {
    variables = {
      ANALYTICS_TABLE = aws_dynamodb_table.subscriber_analytics.name
      REPORT_DAYS     = "30"
      REPORT_EMAIL    = aws_sesv2_email_identity.feedback.email_identity
    }
  }

  depends_on = [aws_cloudwatch_log_group.analytics_digest]
}

resource "aws_iam_role" "analytics_digest_scheduler" {
  name = "thedailysportspage-analytics-digest-scheduler"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "analytics_digest_scheduler" {
  name = "invoke-analytics-digest"
  role = aws_iam_role.analytics_digest_scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = aws_lambda_function.analytics_digest.arn
    }]
  })
}

resource "aws_scheduler_schedule" "analytics_digest" {
  name                         = "thedailysportspage-daily-subscriber-analytics"
  schedule_expression          = "cron(0 8 * * ? *)"
  schedule_expression_timezone = "America/New_York"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.analytics_digest.arn
    role_arn = aws_iam_role.analytics_digest_scheduler.arn

    retry_policy {
      maximum_event_age_in_seconds = 3600
      maximum_retry_attempts       = 2
    }
  }
}
