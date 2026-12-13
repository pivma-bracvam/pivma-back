"""Carga, validação e regra da matriz de acesso (Spec 051, Foundational).

A carga falha alto quando o arquivo foge do contrato
(`contracts/access-matrix.md`), e a regra em Python responde por cargo,
atividade, nível e laboratório. A mesma regra em SQL é conferida contra esta
em `tests/integration/database/test_access_matrix_sql.py`.
"""

from uuid import uuid4

import pytest

from pivma.core.access.access_matrix import (
    ACTIVITY_CARGOS,
    LEVELS,
    AccessMatrixError,
    current_access_matrix,
    parse_access_matrix,
    read_access_matrix_file,
)

LAB_A, LAB_B = uuid4(), uuid4()


def _parse_with(change) -> None:
    raw = read_access_matrix_file()
    change(raw)
    parse_access_matrix(raw)


# ------------------------------------------------------------------ carga


def test_matriz_do_repositorio_carrega_com_o_fecho_dos_niveis():
    matrix = current_access_matrix()

    assert matrix.grants
    for key in matrix.grants:
        edit, view, track = (
            matrix.roles(key, level) for level in LEVELS[::-1]
        )
        assert edit <= view <= track, key


def test_fecho_completa_ver_e_acompanhar_de_quem_edita():
    raw = read_access_matrix_file()
    raw['activities']['statistical_plan'] = {'edit': ['statistician']}

    matrix = parse_access_matrix(raw)

    for level in LEVELS:
        assert matrix.roles('statistical_plan', level) == {'statistician'}


def test_carga_recusa_cargo_fora_do_vocabulario():
    def change(raw):
        raw['activities']['statistical_plan']['view'].append('x')

    with pytest.raises(AccessMatrixError) as error:
        _parse_with(change)

    assert str(error.value) == (
        "Matriz: cargo 'x' inválido em 'statistical_plan.view'."
    )


def test_carga_recusa_atividade_sem_edicao():
    def change(raw):
        raw['activities']['statistical_plan']['edit'] = []

    with pytest.raises(AccessMatrixError) as error:
        _parse_with(change)

    assert str(error.value) == (
        "Matriz: atividade 'statistical_plan' não concede edição a nenhum "
        'cargo.'
    )


def test_carga_recusa_todos_os_laboratorios_sem_a_concessao_do_nivel():
    def change(raw):
        everywhere = raw['activities']['sample_receipt']['all_laboratories']
        everywhere['view'].append('sponsor')

    with pytest.raises(AccessMatrixError) as error:
        _parse_with(change)

    assert str(error.value) == (
        "Matriz: 'sponsor' em 'sample_receipt.all_laboratories.view' sem a "
        'concessão do nível.'
    )


@pytest.mark.parametrize(
    'key', ['sample_definition', 'sample_receipt_resolution']
)
def test_carga_recusa_edicao_que_abre_a_identidade_quimica(key):
    """Constituição III: o Admin não vê nome químico, CAS nem SDS."""

    def change(raw):
        raw['activities'][key]['edit'].append('admin')

    with pytest.raises(AccessMatrixError) as error:
        _parse_with(change)

    assert str(error.value) == (
        f"Matriz: 'admin' em '{key}.edit' veria nome químico, CAS e SDS."
    )


def test_carga_recusa_cargo_sem_identidade():
    def change(raw):
        del raw['roles']['collaborator']

    with pytest.raises(AccessMatrixError) as error:
        _parse_with(change)

    assert str(error.value) == "Matriz: cargo 'collaborator' sem identidade."


@pytest.mark.parametrize(
    'change',
    [
        lambda raw: raw.update(owner='x'),
        lambda raw: raw['activities']['statistical_plan'].update(owner='x'),
        lambda raw: raw['roles']['sponsor'].update(owner='x'),
        lambda raw: raw['activities']['sample_receipt'][
            'all_laboratories'
        ].update(owner='x'),
    ],
    ids=['raiz', 'atividade', 'identidade', 'todos_os_laboratorios'],
)
def test_carga_recusa_chave_desconhecida(change):
    with pytest.raises(AccessMatrixError) as error:
        _parse_with(change)

    assert str(error.value) == "Matriz: chave 'owner' desconhecida."


def test_vocabulario_inteiro_tem_identidade():
    assert current_access_matrix().identifies.keys() == ACTIVITY_CARGOS


# ------------------------------------------------------------- regra


def test_regra_concede_pelo_cargo():
    matrix = current_access_matrix()

    assert matrix.allows({'statistician'}, 'statistical_plan', 'edit')


def test_regra_nega_cargo_ausente():
    matrix = current_access_matrix()

    assert not matrix.allows({'sponsor'}, 'statistical_plan', 'view')


def test_regra_nega_atividade_fora_da_matriz():
    matrix = current_access_matrix()

    assert not matrix.allows(ACTIVITY_CARGOS, 'atividade_nova', 'track')


def test_regra_faz_a_uniao_dos_cargos():
    matrix = current_access_matrix()

    assert not matrix.allows({'sponsor'}, 'statistical_plan', 'edit')
    assert matrix.allows(
        {'sponsor', 'statistician'}, 'statistical_plan', 'edit'
    )


@pytest.mark.parametrize('laboratory', [LAB_A, LAB_B])
def test_cargo_em_todos_os_laboratorios_alcanca_cada_um(laboratory):
    matrix = current_access_matrix()

    assert matrix.allows({'sponsor'}, 'sample_receipt', 'track', laboratory)


def test_cargo_fora_de_todos_os_laboratorios_alcanca_so_o_proprio():
    matrix = current_access_matrix()
    lab = {'participating_laboratory'}

    assert matrix.allows(lab, 'sample_receipt', 'edit', LAB_A, {LAB_A})
    assert not matrix.allows(lab, 'sample_receipt', 'edit', LAB_B, {LAB_A})


def test_execucao_unica_nao_tem_escopo_de_laboratorio():
    matrix = current_access_matrix()

    assert matrix.allows({'collaborator'}, 'statistical_plan', 'track', None)


# --------------------------------------------------------- identidade


def test_quem_identifica_todos_ve_todos():
    matrix = current_access_matrix()

    assert matrix.sees_person({'sponsor'}, set(), 'adhoc_evaluator', None)
    assert matrix.sees_person({'sponsor'}, set(), 'lead_laboratory', LAB_A)


def test_lista_identifica_so_os_cargos_listados_e_o_proprio():
    matrix = current_access_matrix()

    assert matrix.sees_role({'statistician'}, 'proponent')
    assert matrix.sees_role({'statistician'}, 'statistician')
    assert not matrix.sees_role({'statistician'}, 'collaborator')


def test_isolamento_esconde_ocupante_de_outro_laboratorio():
    matrix = current_access_matrix()
    lab = {'participating_laboratory'}

    assert matrix.sees_person(lab, {LAB_A}, 'participating_laboratory', LAB_A)
    assert not matrix.sees_person(
        lab, {LAB_A}, 'participating_laboratory', LAB_B
    )


def test_cegamento_esconde_outro_avaliador_e_o_proponente():
    matrix = current_access_matrix()
    blind = {'adhoc_evaluator'}

    assert matrix.sees_role(blind, 'adhoc_evaluator')
    assert not matrix.sees_person(blind, set(), 'adhoc_evaluator', None)
    assert not matrix.sees_role(blind, 'proponent')
