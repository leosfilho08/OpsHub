"""Estado de uma aplicação em uma palavra só. É a única fonte da verdade: API, visão geral, lista e página da aplicação leem daqui.

  new        nunca foi publicada
  failed     nunca foi publicada e o último pipeline falhou
  waiting    pipeline pausado, esperando um administrador aprovar
  running    pipeline em execução
  scheduled  cron publicado: não tem container permanente, roda nos horários marcados
  checking   publicada agora; a primeira medição ainda não chegou
  live       no ar e respondendo
  stopped    parada de propósito por alguém; não é problema
  down       publicada, mas sem resposta
"""
ATTENTION = ("failed", "down")


def app_state(*, kind, current, running, awaiting_approval, last_status, healthy, stopped=False) -> str:
    """`healthy`: True/False da última medição, ou None quando ainda não houve nenhuma."""
    if awaiting_approval:
        return "waiting"
    if running:
        return "running"
    if not current:
        return "failed" if last_status == "failed" else "new"
    if stopped:
        return "stopped"
    if kind == "cron":
        return "scheduled"
    if healthy is None:
        return "checking"
    return "live" if healthy else "down"
