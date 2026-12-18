"""Matriz de acesso central (Spec 051).

Fonte única de quem acompanha, vê e edita cada atividade do processo, com o
escopo de laboratório, e de quem vê o nome de quem. O arquivo
`access_matrix.yaml`, ao lado deste módulo, é lido e validado uma vez, ao
importar o módulo: um arquivo inválido impede a aplicação de subir. A
concessão é resolvida a cada consulta, então uma mudança vale para todos
os processos.

Este módulo tem a regra em Python. A mesma regra em SQL, para as listagens,
fica em `pivma.core.access.authorization` (`matrix_grant_clause` e
`matrix_laboratory_clause`), que importa este módulo.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, get_args
from uuid import UUID

import yaml

Level = Literal['track', 'view', 'edit']
LEVELS: tuple[Level, ...] = get_args(Level)

# Vocabulário de cargos de atividade: os cargos de processo
# (`ParticipantRole`, resolvidos por `Assignment`) mais os cargos globais
# `admin` e `bracvam`, que vêm do perfil (Spec 018).
ACTIVITY_CARGOS = frozenset({
    'admin',
    'bracvam',
    'group_manager',
    'study_manager',
    'statistician',
    'adhoc_evaluator',
    'peer_reviewer',
    'lead_laboratory',
    'participating_laboratory',
    'proponent',
    'sponsor',
    'sample_selection_group',
    'regulatory_observer',
    'collaborator',
})

# Constituição III: nome químico, CAS e SDS ficam com o BraCVAM e o Grupo de
# Seleção de Amostras. As rotas destas atividades os mostram a quem edita,
# então a carga recusa conceder edição nelas a outro cargo.
CHEMICAL_IDENTITY_ACTIVITIES = frozenset({
    'sample_definition',
    'sample_receipt_resolution',
})
CHEMICAL_IDENTITY_CARGOS = frozenset({'bracvam', 'sample_selection_group'})

MATRIX_FILE = Path(__file__).parent / 'access_matrix.yaml'
IDENTIFIES_ALL = 'all'
_TOP_KEYS = frozenset({
    'version',
    'participants',  # só âncora YAML
    'activities',
    'roles',
    'laboratory_isolated_roles',
    'blind_roles',
})
_ACTIVITY_KEYS = frozenset({*LEVELS, 'all_laboratories'})

Grants = Mapping[str, Mapping[Level, frozenset[str]]]
LevelGrants = dict[Level, frozenset[str]]


class AccessMatrixError(ValueError):
    """A matriz de acesso não segue o contrato."""


@dataclass(frozen=True)
class AccessMatrix:
    """A matriz carregada, com o fecho dos níveis aplicado.

    `grants[atividade][nível]` são os cargos com a concessão;
    `all_laboratories[atividade][nível]`, os que a têm em todos os
    laboratórios. `identifies[cargo]` são os cargos cujo ocupante ele
    identifica, e `identifies_all`, os cargos que identificam todos.
    """

    version: int
    grants: Grants
    all_laboratories: Grants
    identifies: Mapping[str, frozenset[str]]
    identifies_all: frozenset[str]
    laboratory_isolated_roles: frozenset[str]
    blind_roles: frozenset[str]

    def roles(self, activity_key: str, level: Level) -> frozenset[str]:
        """Cargos com a concessão. Atividade fora da matriz: nenhum."""
        return self.grants.get(activity_key, {}).get(level, frozenset())

    def grant_pairs(
        self, level: Level, *, all_laboratories: bool = False
    ) -> list[tuple[str, str]]:
        """Pares `(cargo, atividade)` com a concessão, para o SQL."""
        grants = self.all_laboratories if all_laboratories else self.grants
        return sorted(
            (cargo, key)
            for key, by_level in grants.items()
            for cargo in by_level[level]
        )

    def allows(  # noqa: PLR0913
        self,
        cargos: Collection[str],
        activity_key: str,
        level: Level,
        laboratory_id: UUID | None = None,
        laboratory_ids: Collection[UUID] = (),
    ) -> bool:
        """Algum cargo do usuário libera o nível na atividade.

        Na execução de um laboratório (`laboratory_id`), o cargo também
        precisa alcançar todos os laboratórios, ou o usuário tem de ser do
        laboratório da execução (`laboratory_ids`, onde ele é participante
        efetivo). Com mais de um cargo, vale a união.
        """
        if self.roles(activity_key, level).isdisjoint(cargos):
            return False
        if laboratory_id is None or laboratory_id in laboratory_ids:
            return True
        return self.reaches_all_laboratories(cargos, activity_key, level)

    def reaches_all_laboratories(
        self, cargos: Collection[str], activity_key: str, level: Level
    ) -> bool:
        """Algum cargo do usuário tem o nível em todos os laboratórios."""
        everywhere = self.all_laboratories.get(activity_key, {})
        return not everywhere.get(level, frozenset()).isdisjoint(cargos)

    def sees_role(self, cargos: Collection[str], role_key: str) -> bool:
        """Algum cargo do usuário identifica quem ocupa `role_key`."""
        return any(
            cargo == role_key
            or cargo in self.identifies_all
            or role_key in self.identifies.get(cargo, frozenset())
            for cargo in cargos
        )

    def sees_person(
        self,
        cargos: Collection[str],
        laboratory_ids: Collection[UUID],
        role_key: str,
        laboratory_id: UUID | None,
    ) -> bool:
        """O usuário identifica a pessoa designada em `role_key`.

        Quem identifica todos vê todos. Os demais não veem o ocupante de
        cargo cego, nem o de cargo isolado em outro laboratório. Ver a si
        mesmo fica com quem chama.
        """
        if not self.identifies_all.isdisjoint(cargos):
            return True
        if role_key in self.blind_roles:
            return False
        if (
            role_key in self.laboratory_isolated_roles
            and laboratory_id not in laboratory_ids
        ):
            return False
        return self.sees_role(cargos, role_key)


def _cargos(value: Any, where: str) -> frozenset[str]:
    if not isinstance(value, list):
        raise AccessMatrixError(f"Matriz: '{where}' deve ser uma lista.")
    for cargo in value:
        if cargo not in ACTIVITY_CARGOS:
            raise AccessMatrixError(
                f'Matriz: cargo {cargo!r} inválido em {where!r}.'
            )
    return frozenset(value)


def _known_keys(data: Mapping[str, Any], allowed: frozenset[str]) -> None:
    for key in data:
        if key not in allowed:
            raise AccessMatrixError(f'Matriz: chave {key!r} desconhecida.')


def _closed(levels: Any, where: str) -> LevelGrants:
    """Os três níveis com o fecho: quem edita vê, e quem vê acompanha."""
    if not isinstance(levels, dict):
        raise AccessMatrixError(f'Matriz: {where!r} deve ser um mapa.')
    _known_keys(levels, frozenset(LEVELS))
    edit = _cargos(levels.get('edit', []), f'{where}.edit')
    view = _cargos(levels.get('view', []), f'{where}.view') | edit
    track = _cargos(levels.get('track', []), f'{where}.track') | view
    return {'track': track, 'view': view, 'edit': edit}


def _activity(key: str, data: Any) -> tuple[LevelGrants, LevelGrants]:
    if not isinstance(data, dict):
        raise AccessMatrixError(f'Matriz: {key!r} deve ser um mapa.')
    _known_keys(data, _ACTIVITY_KEYS)
    grants = _closed(
        {k: v for k, v in data.items() if k != 'all_laboratories'}, key
    )
    if not grants['edit']:
        raise AccessMatrixError(
            f'Matriz: atividade {key!r} não concede edição a nenhum cargo.'
        )
    everywhere = _closed(
        data.get('all_laboratories', {}), f'{key}.all_laboratories'
    )
    for level in LEVELS:
        outside = sorted(everywhere[level] - grants[level])
        if outside:
            raise AccessMatrixError(
                f'Matriz: {outside[0]!r} em '
                f"'{key}.all_laboratories.{level}' sem a concessão do nível."
            )
    return grants, everywhere


def _keep_chemical_identity(key: str, edit: frozenset[str]) -> None:
    outside = sorted(edit - CHEMICAL_IDENTITY_CARGOS)
    if outside:
        raise AccessMatrixError(
            f"Matriz: {outside[0]!r} em '{key}.edit' veria nome químico, "
            'CAS e SDS.'
        )


def _identities(
    data: Any,
) -> tuple[dict[str, frozenset[str]], frozenset[str]]:
    if not isinstance(data, dict):
        raise AccessMatrixError("Matriz: 'roles' deve ser um mapa.")
    _cargos(list(data), 'roles')
    missing = sorted(ACTIVITY_CARGOS - data.keys())
    if missing:
        raise AccessMatrixError(
            f'Matriz: cargo {missing[0]!r} sem identidade.'
        )
    identifies: dict[str, frozenset[str]] = {}
    everyone: set[str] = set()
    for cargo, entry in data.items():
        if not isinstance(entry, dict) or 'identifies' not in entry:
            raise AccessMatrixError(
                f"Matriz: 'roles.{cargo}' precisa de 'identifies'."
            )
        _known_keys(entry, frozenset({'identifies'}))
        if entry['identifies'] == IDENTIFIES_ALL:
            everyone.add(cargo)
            identifies[cargo] = frozenset()
        else:
            identifies[cargo] = _cargos(
                entry['identifies'], f'roles.{cargo}.identifies'
            )
    return identifies, frozenset(everyone)


def parse_access_matrix(data: Any) -> AccessMatrix:
    """Valida o conteúdo do arquivo e devolve a matriz imutável."""
    if not isinstance(data, dict):
        raise AccessMatrixError('Matriz: o arquivo deve ser um mapa.')
    _known_keys(data, _TOP_KEYS)
    version = data.get('version')
    if type(version) is not int or version < 1:
        raise AccessMatrixError(
            "Matriz: 'version' deve ser um inteiro maior ou igual a 1."
        )
    activities = data.get('activities')
    if not isinstance(activities, dict):
        raise AccessMatrixError("Matriz: 'activities' deve ser um mapa.")
    grants: dict[str, LevelGrants] = {}
    everywhere: dict[str, LevelGrants] = {}
    for key, entry in activities.items():
        grants[key], everywhere[key] = _activity(key, entry)
        if key in CHEMICAL_IDENTITY_ACTIVITIES:
            _keep_chemical_identity(key, grants[key]['edit'])
    identifies, identifies_all = _identities(data.get('roles'))
    return AccessMatrix(
        version=version,
        grants=MappingProxyType({
            k: MappingProxyType(v) for k, v in grants.items()
        }),
        all_laboratories=MappingProxyType({
            k: MappingProxyType(v) for k, v in everywhere.items()
        }),
        identifies=MappingProxyType(identifies),
        identifies_all=identifies_all,
        laboratory_isolated_roles=_cargos(
            data.get('laboratory_isolated_roles', []),
            'laboratory_isolated_roles',
        ),
        blind_roles=_cargos(data.get('blind_roles', []), 'blind_roles'),
    )


def read_access_matrix_file(path: Path = MATRIX_FILE) -> Any:
    """O conteúdo do arquivo, sem validar (uma cópia nova a cada chamada)."""
    with open(path, encoding='utf-8') as file:
        return yaml.safe_load(file)


_current = parse_access_matrix(read_access_matrix_file())


def current_access_matrix() -> AccessMatrix:
    """A matriz em vigor. Os testes a trocam com `use_access_matrix`."""
    return _current
