"""Textos para leitura humana: a quantidade com a palavra certa, no singular ou no plural."""


def count(n, one, many) -> str:
    """count(1, "erro", "erros") devolve "1 erro"."""
    return f"{n} {one if n == 1 else many}"
