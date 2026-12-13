variable "use_emulator" {
  description = "true = aponta todos os serviços para o emulador (Floci/LocalStack); false = AWS real"
  type        = bool
  default     = true
}

variable "emulator_endpoint" {
  description = "URL do emulador AWS"
  type        = string
  default     = "http://localhost:4566"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "name" {
  description = "Prefixo dos recursos"
  type        = string
  default     = "terabits"
}

variable "environment" {
  type    = string
  default = "lab"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "az_count" {
  description = "Número de zonas de disponibilidade (mínimo 2 por causa do ALB)"
  type        = number
  default     = 2

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 3
    error_message = "az_count deve ser 2 ou 3."
  }
}

variable "admin_cidr" {
  description = "Quem pode acessar SSH e o painel (use seu IP/32 em produção)"
  type        = string
  default     = "0.0.0.0/0"
}

variable "ssh_public_key" {
  description = "Chave pública SSH do time (a privada correspondente fica no computador do painel (usuário terabits))"
  type        = string
}

variable "ami_id" {
  description = "AMI Ubuntu 24.04. Vazio = procura a mais recente na AWS real"
  type        = string
  default     = ""
}

variable "control_instance_type" {
  description = "Servidor do Terabits Panel (mínimo recomendado: 2 vCPU / 4 GB)"
  type        = string
  default     = "t3.medium"
}

variable "worker_instance_type" {
  type    = string
  default = "t3.small"
}

variable "worker_count" {
  description = "Quantidade de servidores de aplicação (workers). Alterar este número escala a plataforma."
  type        = number
  default     = 1

  validation {
    condition     = var.worker_count >= 0 && var.worker_count <= 10
    error_message = "worker_count deve estar entre 0 e 10."
  }
}

variable "tags" {
  type    = map(string)
  default = {}
}
