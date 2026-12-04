"""Posse do e-mail da conta (placeholder, Spec 052).

O cadastro não confirma que a pessoa é dona do e-mail informado. Por isso o
convite para o e-mail de uma conta só designa na hora quando esta função
confirma a posse; nos demais casos ele fica pendente, e o aceite pelo link
do convite serve de prova.

Nenhum canal comprova a posse hoje (SMTP, WhatsApp e Telegram estão em
análise), então a resposta é sempre `False`.

- Para adotar um canal: troque o corpo pela consulta à verificação.
- Para desistir da designação imediata: apague este módulo e o ramo que o
  chama em `invite_service.create_invite`.
"""

from pivma.core.database.models import User


def email_ownership_verified(user: User) -> bool:  # noqa: ARG001
    """Se a conta comprovou a posse do próprio e-mail. Hoje, nunca."""
    return False
