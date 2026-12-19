"""Cómo se escribe lo que identifica a un usuario (FQA-H-27)"""


def normalize_identifier(value: str) -> str:
    """El nombre de usuario o el email sin espacios alrededor y en minúsculas.
    `Cajero1` y `cajero1` son la misma persona: se guardan, se buscan y se
    bloquean así, y el `CHECK` de `users` es la última barrera."""
    return value.strip().lower()
