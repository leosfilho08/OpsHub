data "aws_availability_zones" "available" {
  state = "available"
}

# Em AWS real, procura a AMI Ubuntu 24.04 mais recente; no emulador usa var.ami_id.
data "aws_ami" "ubuntu" {
  count       = var.ami_id == "" ? 1 : 0
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }
}

locals {
  prefix = "${var.name}-${var.environment}"
  azs    = slice(data.aws_availability_zones.available.names, 0, var.az_count)
  ami    = var.ami_id != "" ? var.ami_id : data.aws_ami.ubuntu[0].id
}

# ------------------------------------------------------------------ rede
resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  tags                 = { Name = "${local.prefix}-vpc" }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${local.prefix}-igw" }
}

resource "aws_subnet" "public" {
  count                   = var.az_count
  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, count.index)
  availability_zone       = local.azs[count.index]
  map_public_ip_on_launch = true
  tags                    = { Name = "${local.prefix}-public-${count.index}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = { Name = "${local.prefix}-public-rt" }
}

resource "aws_route_table_association" "public" {
  count          = var.az_count
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

# ------------------------------------------------------- security groups
resource "aws_security_group" "alb" {
  name        = "${local.prefix}-alb"
  description = "Balanceador publico"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "HTTP"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "control" {
  name        = "${local.prefix}-control"
  description = "Servidor da Opsteira"
  vpc_id      = aws_vpc.main.id

  lifecycle {
    ignore_changes = [description] # a AWS não edita a descrição: mudar o texto recriaria o grupo de um servidor no ar
  }

  ingress {
    description = "SSH (somente admin)"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.admin_cidr]
  }

  ingress {
    description = "Opsteira (somente admin)"
    from_port   = 8090
    to_port     = 8090
    protocol    = "tcp"
    cidr_blocks = [var.admin_cidr]
  }

  ingress {
    description = "HTTP/HTTPS das aplicacoes hospedadas no proprio servidor"
    from_port   = 80
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "worker" {
  name        = "${local.prefix}-worker"
  description = "Servidores de aplicacao"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "SSH vindo do servidor do painel"
    from_port       = 22
    to_port         = 22
    protocol        = "tcp"
    security_groups = [aws_security_group.control.id]
  }

  ingress {
    description     = "Portas das replicas das apps, vindas do servidor do painel"
    from_port       = 13100
    to_port         = 14999
    protocol        = "tcp"
    security_groups = [aws_security_group.control.id]
  }

  ingress {
    description     = "HTTP vindo do balanceador"
    from_port       = 80
    to_port         = 80
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# --------------------------------------------------------------- servidores
resource "aws_key_pair" "team" {
  key_name   = "${local.prefix}-team"
  public_key = var.ssh_public_key
}

resource "aws_instance" "control" {
  ami                    = local.ami
  instance_type          = var.control_instance_type
  subnet_id              = aws_subnet.public[0].id
  vpc_security_group_ids = [aws_security_group.control.id]
  key_name               = aws_key_pair.team.key_name
  user_data              = templatefile("${path.module}/templates/control.sh.tftpl", {})

  lifecycle {
    ignore_changes = [user_data] # só roda no primeiro boot, e mudar o texto pararia a máquina
  }

  root_block_device {
    volume_size = 40
    volume_type = "gp3"
    encrypted   = true
  }

  metadata_options {
    http_tokens = "required" # IMDSv2
  }

  tags = { Name = "${local.prefix}-panel-control", Role = "control" }
}

resource "aws_instance" "worker" {
  count                  = var.worker_count
  ami                    = local.ami
  instance_type          = var.worker_instance_type
  subnet_id              = aws_subnet.public[count.index % var.az_count].id
  vpc_security_group_ids = [aws_security_group.worker.id]
  key_name               = aws_key_pair.team.key_name
  user_data              = templatefile("${path.module}/templates/worker.sh.tftpl", {})

  lifecycle {
    ignore_changes = [user_data] # só roda no primeiro boot, e mudar o texto pararia a máquina
  }

  root_block_device {
    volume_size = 30
    volume_type = "gp3"
    encrypted   = true
  }

  metadata_options {
    http_tokens = "required"
  }

  tags = { Name = "${local.prefix}-worker-${count.index + 1}", Role = "worker" }
}

# ------------------------------------------------- balanceador (escala horizontal)
resource "aws_lb" "apps" {
  name               = "${local.prefix}-alb"
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = aws_subnet.public[*].id
}

resource "aws_lb_target_group" "workers" {
  name     = "${local.prefix}-workers"
  port     = 80
  protocol = "HTTP"
  vpc_id   = aws_vpc.main.id

  health_check {
    path    = "/"
    matcher = "200-404" # o proxy Caddy do painel responde 404 quando nenhum dominio casa; basta estar vivo
  }
}

resource "aws_lb_target_group_attachment" "workers" {
  count            = var.worker_count
  target_group_arn = aws_lb_target_group.workers.arn
  target_id        = aws_instance.worker[count.index].id
  port             = 80
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.apps.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.workers.arn
  }
}

# --------------------------------------------------------- backups e registry
resource "aws_s3_bucket" "backups" {
  bucket = "${local.prefix}-panel-backups"
}

resource "aws_s3_bucket_versioning" "backups" {
  bucket = aws_s3_bucket.backups.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "backups" {
  bucket                  = aws_s3_bucket.backups.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Registry próprio (alternativa futura ao GHCR, conforme item 21 do contexto do cliente)
resource "aws_ecr_repository" "apps" {
  name                 = "${var.name}/apps"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "apps" {
  repository = aws_ecr_repository.apps.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Manter as 30 imagens mais recentes (base para rollback)"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 30 }
      action       = { type = "expire" }
    }]
  })
}
