"""Cofres de segredos externos: o painel guarda só a REFERÊNCIA e busca o valor na hora de publicar.

Cada tipo de cofre é um adaptador com a mesma interface (`base.Provider`). O resto do painel não sabe de qual deles o valor veio.

    bitwarden   Bitwarden e Vaultwarden (gerenciador de senhas), falando o protocolo do aplicativo oficial
    bwsm        Bitwarden Secrets Manager, com um token de máquina
    openbao     OpenBao e HashiCorp Vault, motor KV versão 2
    simulado    cofre de mentira, para a demonstração e os testes
"""
from .base import Provider, Ref, SecretVaultError, is_ref, make_ref, parse_ref
from .bitwarden import BitwardenProvider
from .bwsm import SecretsManagerProvider
from .openbao import OpenBaoProvider
from .simulated import SimulatedProvider

PROVIDERS = {p.kind: p for p in (BitwardenProvider, SecretsManagerProvider, OpenBaoProvider, SimulatedProvider)}

__all__ = ["PROVIDERS", "Provider", "Ref", "SecretVaultError", "is_ref", "make_ref", "parse_ref"]
