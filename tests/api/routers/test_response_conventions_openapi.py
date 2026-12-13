"""Spec 053, US5 - convenção de schemas das respostas, lida do OpenAPI.

Jornada de quem mantém a API: ao acrescentar a um schema de resposta um
identificador solto (UUID além do `id`) sem motivo registrado, ou um campo de
auditoria no item de uma listagem que tem resposta de detalhe, a suíte falha
e diz qual schema e qual campo. A convenção está em
`manual/referencia/listagens-e-referencias.md#formato-das-respostas`.
"""

import pytest

from pivma.app import app

OWN = 'identificador do próprio recurso devolvido'
PARENT = 'o pai já está na URL ou no objeto ao redor'
FILTER = 'eco de filtro pedido'
SCOPE = 'escopo de acesso: o frontend só compara identificadores'
POLYMORPHIC = 'alvo polimórfico da trilha de alteração'
RUN = 'execução de atividade: não há referência pública de execução'
DEBT = 'dívida registrada na Spec 053 (R10), para uma spec futura'
VERSION = 'versão que o cliente devolve para confirmar o que revisou'
NAVIGATION = (
    'destino de navegação do alerta; código e título do processo vêm em '
    '`params`'
)

ALLOWED = {
    'AccessScope.institution_id': SCOPE,
    'AccessScope.laboratory_id': SCOPE,
    'AccessScope.process_id': SCOPE,
    'ActivityCompletionResponse.artifact_id': OWN,
    'AlertTarget.process_id': NAVIGATION,
    'AttachmentMetadata.artifact_id': OWN,
    'ConflictDeclarationPublic.assignment_id': PARENT,
    'CriterionTestResult.criterion_id': DEBT,
    'EvaluationAssignmentPublic.definition_id': DEBT,
    'EvaluationAssignmentPublic.pinned_version_id': DEBT,
    'FormInstanceResponse.form_instance_id': OWN,
    'InstitutionalChangePublic.target_id': POLYMORPHIC,
    'InviteAcceptResponse.assignment_id': OWN,
    'InviteAcceptResponse.process_id': PARENT,
    'LaboratoryWaiverPublic.process_id': PARENT,
    'PreEvaluationItemPublic.criterion_id': DEBT,
    'PreEvaluationItemPublic.item_id': OWN,
    'PreEvaluationResponse.correlation_id': OWN,
    'PreEvaluationResponse.run_id': OWN,
    'ProcessInstanceDetail.collection_template_id': DEBT,
    'ProcessListItem.collection_template_id': DEBT,
    'ProcessCollectionTemplatePublic.process_id': PARENT,  # Spec 055
    'ProcessProgress.process_id': PARENT,
    'ProcessSubmissionResponse.form_instance_id': OWN,
    'RbacChangePublic.target_id': POLYMORPHIC,
    'ResultsDraftPublic.file_id': VERSION,  # Spec 055
    'ReferenceImpactVersion.definition_id': DEBT,
    'StructureDecisionResponse.decision_id': OWN,
    'StructureDesignation.assignment_id': OWN,
    'TaskFiltersApplied.process_id': FILTER,
    'TimelineEvent.activity_run_id': RUN,
    'TriageDecisionResponse.decision_id': OWN,
    'TriageDecisionResponse.process_id': PARENT,
    'UserAccess.user_id': PARENT,
    'UserListFilters.profile_id': FILTER,
}

AUDIT_FIELDS = ('created_by', 'updated_by', 'deleted_by')

# Entidades sem resposta de detalhe: a listagem é a única resposta, e a
# auditoria fica no item.
LIST_AUDIT_ALLOWED = {
    'InvitePublic.created_by': 'convite não tem rota de detalhe',
}


def _name(ref: str) -> str:
    return ref.rsplit('/', 1)[-1]


def _refs(node, schemas, seen):
    if isinstance(node, dict):
        if '$ref' in node:
            name = _name(node['$ref'])
            if name not in seen:
                seen.add(name)
                _refs(schemas[name], schemas, seen)
        for value in node.values():
            _refs(value, schemas, seen)
    elif isinstance(node, list):
        for value in node:
            _refs(value, schemas, seen)


def _response_schemas(spec) -> set[str]:
    schemas = spec['components']['schemas']
    names = set()
    for operations in spec['paths'].values():
        for operation in operations.values():
            for code, response in operation.get('responses', {}).items():
                if code.startswith('2'):
                    _refs(response, schemas, names)
    return names


def _is_uuid(prop) -> bool:
    options = [prop, *prop.get('anyOf', [])]
    return any(
        option.get('format') == 'uuid'
        or option.get('items', {}).get('format') == 'uuid'
        for option in options
    )


def _list_items(spec, names) -> set[str]:
    schemas = spec['components']['schemas']
    items = set()
    for name in names:
        props = schemas[name].get('properties', {})
        data = props.get('data', {}).get('items', {})
        if {'data', 'pagination'} <= set(props) and '$ref' in data:
            items.add(_name(data['$ref']))
    return items


def violations(spec, allowed=ALLOWED, list_allowed=LIST_AUDIT_ALLOWED):
    """Desvios da convenção, como `Schema.campo: motivo`."""
    schemas = spec['components']['schemas']
    names = _response_schemas(spec)
    found = []
    for name in sorted(names):
        for field, prop in schemas[name].get('properties', {}).items():
            key = f'{name}.{field}'
            if (
                field != 'id'
                and _is_uuid(prop)
                and not prop.get('deprecated')
                and key not in allowed
            ):
                found.append(f'{key}: identificador solto sem motivo')
    for name in sorted(_list_items(spec, names)):
        props = schemas[name].get('properties', {})
        for field in AUDIT_FIELDS:
            key = f'{name}.{field}'
            if (
                field in props
                and not props[field].get('deprecated')
                and key not in list_allowed
            ):
                found.append(f'{key}: auditoria em item de listagem')
    for key in sorted({**allowed, **list_allowed}):
        name, field = key.split('.')
        if field not in schemas.get(name, {}).get('properties', {}):
            found.append(f'{key}: exceção sem campo correspondente')
    return found


def test_api_follows_response_conventions():
    assert violations(app.openapi()) == []


def _spec(**schemas):
    """OpenAPI mínimo com uma listagem de `Item` e um detalhe `Detail`."""
    return {
        'paths': {
            '/items': {
                'get': {
                    'responses': {
                        '200': {'$ref': '#/components/schemas/ItemList'}
                    }
                }
            },
            '/items/{id}': {
                'get': {
                    'responses': {
                        '200': {'$ref': '#/components/schemas/Detail'}
                    }
                }
            },
        },
        'components': {
            'schemas': {
                'ItemList': {
                    'properties': {
                        'data': {
                            'items': {'$ref': '#/components/schemas/Item'}
                        },
                        'pagination': {},
                    }
                },
                **schemas,
            }
        },
    }


UUID_PROP = {'type': 'string', 'format': 'uuid'}


@pytest.mark.parametrize(
    ('schemas', 'expected'),
    [
        (
            {
                'Item': {'properties': {}},
                'Detail': {'properties': {'owner_id': UUID_PROP}},
            },
            ['Detail.owner_id: identificador solto sem motivo'],
        ),
        (
            {
                'Item': {'properties': {}},
                'Detail': {
                    'properties': {
                        'tags': {'type': 'array', 'items': UUID_PROP}
                    }
                },
            },
            ['Detail.tags: identificador solto sem motivo'],
        ),
        (
            {
                'Item': {'properties': {'created_by': {'type': 'string'}}},
                'Detail': {'properties': {}},
            },
            ['Item.created_by: auditoria em item de listagem'],
        ),
    ],
    ids=['uuid-solto', 'lista-de-uuid', 'auditoria-na-listagem'],
)
def test_convention_check_reports_each_violation(schemas, expected):
    assert (
        violations(_spec(**schemas), allowed={}, list_allowed={}) == expected
    )


def test_convention_check_accepts_id_deprecated_and_allowed_fields():
    spec = _spec(
        Item={
            'properties': {
                'id': UUID_PROP,
                'created_by': {**UUID_PROP, 'deprecated': True},
            }
        },
        Detail={'properties': {'owner_id': UUID_PROP}},
    )

    assert (
        violations(
            spec, allowed={'Detail.owner_id': 'motivo'}, list_allowed={}
        )
        == []
    )


def test_convention_check_reports_stale_exception():
    spec = _spec(Item={'properties': {}}, Detail={'properties': {}})

    assert violations(
        spec, allowed={'Detail.gone_id': 'motivo'}, list_allowed={}
    ) == ['Detail.gone_id: exceção sem campo correspondente']


OBSOLETE = {
    'TimelineEvent': ('user_id',),
    'TaskDetail': ('process_id',),
    'SampleBlindCode': ('laboratory_id', 'laboratory_name'),
    'ProfileAssignmentPublic': (
        'user_id',
        'profile_id',
        'created_by',
        'deleted_by',
    ),
    'RbacChangePublic': ('actor_user_id',),
    'InstitutionalChangePublic': ('actor_user_id',),
    'ParticipantAssignmentPublic': ('assigned_by',),
    'InvitePublic': ('created_by', 'accepted_by', 'revoked_by'),
    'InstitutionPublic': AUDIT_FIELDS,
    'LaboratoryPublic': AUDIT_FIELDS,
    'ProfilePublic': AUDIT_FIELDS,
    'AffiliationPublic': AUDIT_FIELDS,
    'CollectionTemplateSummary': ('created_by', 'updated_by'),
}


def test_obsolete_fields_are_deprecated_and_point_to_spec_054():
    schemas = app.openapi()['components']['schemas']

    marked = [
        f'{name}.{field}'
        for name, fields in OBSOLETE.items()
        for field in fields
        if schemas[name]['properties'][field].get('deprecated')
        and 'Spec 054' in schemas[name]['properties'][field]['description']
    ]

    expected_count = 28
    assert len(marked) == expected_count
