# Laboratório local: tudo roda no emulador (Floci). Nenhum custo, nenhuma conta AWS.
use_emulator      = true
emulator_endpoint = "http://localhost:4566"
environment       = "lab"
ami_id            = "ami-0123456789abcdef0"
worker_count      = 1
# ssh_public_key vem de TF_VAR_ssh_public_key (scripts/scale-test.sh gera uma chave descartável)
