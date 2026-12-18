"""Handler por `activity_type` (Spec 059, US3, T041; FR-007).

Um template com tipo sem handler impede a inicialização com a mensagem
que nomeia template, atividade e tipo. Os templates versionados têm
handler para todos os tipos que usam.
"""

import pytest
from fastapi.testclient import TestClient

from pivma import app as app_module
from pivma.core.bootstrap.templates import bundled_templates
from pivma.core.errors import ValidationError
from pivma.core.services import ACTIVITY_HANDLERS
from pivma.core.workflow.definition import check_handlers

TEMPLATE = {
    'process_template': {'key': 'probe', 'name': 'Sonda', 'version': 1},
    'phases': [
        {
            'key': 'phase_1',
            'name': 'Fase 1',
            'order_index': 1,
            'activities': [
                {'key': 'sem_tipo', 'name': 'Sem tipo', 'order_index': 1},
                {
                    'key': 'nova',
                    'name': 'Atividade nova',
                    'order_index': 2,
                    'activity_type': 'laudo_externo',
                },
            ],
        }
    ],
}


def test_tipo_sem_handler_falha_nomeando_template_atividade_e_tipo():
    with pytest.raises(ValidationError) as error:
        check_handlers([TEMPLATE], ACTIVITY_HANDLERS)

    message = str(error.value)
    assert "'probe'" in message
    assert "'nova'" in message
    assert "'laudo_externo'" in message


def test_app_nao_sobe_com_tipo_sem_handler(monkeypatch):
    monkeypatch.setattr(app_module, 'bundled_templates', lambda: [TEMPLATE])

    with pytest.raises(ValidationError, match='laudo_externo'):
        with TestClient(app_module.app):
            pass


def test_atividade_sem_tipo_usa_o_handler_de_formulario():
    template = {
        **TEMPLATE,
        'phases': [
            {
                **TEMPLATE['phases'][0],
                'activities': [TEMPLATE['phases'][0]['activities'][0]],
            }
        ],
    }

    check_handlers([template], {'form': object()})


def test_templates_versionados_tem_handler_para_todos_os_tipos():
    check_handlers(bundled_templates(), ACTIVITY_HANDLERS)
