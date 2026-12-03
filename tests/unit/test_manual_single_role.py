"""O manual descreve um cargo por pessoa em cada processo (Spec 052, US6).

Jornada (exceção ao princípio V registrada no plano: o ator lê páginas do
manual, sem rota da API):

1. O desenvolvedor do front abre a referência de erros e encontra
   `role_already_held`; a linha de `duplicate` não cita designação.
2. Abre o guia de designação e encontra `role_already_held`, o e-mail da
   designação e o convite pendente, aceito pelo link, para quem já tem
   conta (research R11).
3. Abre a explicação da autorização e não encontra frase sobre mais de um
   cargo de processo para a mesma pessoa.
"""

from pathlib import Path

MANUAL = Path(__file__).parents[2] / 'manual'


def _page(path):
    return (MANUAL / path).read_text(encoding='utf-8')


def _row(page, code):
    return [line for line in page.splitlines() if f'`{code}`' in line]


def test_erros_tem_role_already_held_e_duplicate_sem_designacao():
    page = _page('referencia/erros.md')

    assert _row(page, 'role_already_held')
    [duplicate] = _row(page, 'duplicate')
    assert 'designação' not in duplicate


def test_guia_de_designacao_tem_regra_email_e_convite_pendente():
    page = _page('guias/designar-participantes.md')

    assert '`409 role_already_held`' in page
    assert '`409 duplicate`' not in page
    assert 'e-mail da designação' in page
    assert 'Quem já tem conta também recebe o convite `pending`' in page


def test_autorizacao_nao_fala_de_mais_de_um_cargo_de_processo():
    page = _page('explicacao/autorizacao.md').lower()

    assert 'mais de um cargo' not in page
    assert 'vários cargos' not in page
