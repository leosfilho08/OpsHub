# Modo emulador: credenciais fictícias e todos os endpoints no mesmo host.
# Modo AWS real: credenciais vêm do ambiente (AWS_PROFILE / OIDC do GitHub Actions).
provider "aws" {
  region = var.region

  access_key                  = var.use_emulator ? "test" : null
  secret_key                  = var.use_emulator ? "test" : null
  skip_credentials_validation = var.use_emulator
  skip_metadata_api_check     = var.use_emulator
  skip_requesting_account_id  = var.use_emulator
  s3_use_path_style           = var.use_emulator

  dynamic "endpoints" {
    for_each = var.use_emulator ? [1] : []
    content {
      ec2         = var.emulator_endpoint
      elbv2       = var.emulator_endpoint
      s3          = var.emulator_endpoint
      ecr         = var.emulator_endpoint
      iam         = var.emulator_endpoint
      sts         = var.emulator_endpoint
      autoscaling = var.emulator_endpoint
    }
  }

  default_tags {
    tags = merge({
      Project     = "terabits-plataforma-deploy"
      Environment = var.environment
      ManagedBy   = "opentofu"
    }, var.tags)
  }
}
