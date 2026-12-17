output "vpc_id" {
  value = aws_vpc.main.id
}

output "control_public_ip" {
  description = "IP do servidor do painel (http://IP:8090)"
  value       = aws_instance.control.public_ip
}

output "worker_ids" {
  value = aws_instance.worker[*].id
}

output "worker_public_ips" {
  description = "Cadastre estes IPs em Servidores no Terabits Panel"
  value       = aws_instance.worker[*].public_ip
}

output "alb_dns_name" {
  description = "Endereço do balanceador (aponte o DNS dos domínios para ele)"
  value       = aws_lb.apps.dns_name
}

output "target_group_arn" {
  value = aws_lb_target_group.workers.arn
}

output "backup_bucket" {
  value = aws_s3_bucket.backups.bucket
}

output "ecr_repository_url" {
  value = aws_ecr_repository.apps.repository_url
}
