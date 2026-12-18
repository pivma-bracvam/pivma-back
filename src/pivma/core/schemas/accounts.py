"""Schemas de contas, perfis de acesso e permissões."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from pivma.core.schemas.common import (
    CatalogAuditRefs,
    LaboratoryRef,
    ListPage,
    NoFilters,
    ProcessLifecycle,
    ProcessRef,
    ProfileRef,
    UserRef,
    audit_ref,
    obsolete,
    obsolete_audit,
    plain_email,
)

USERNAME_PATTERN = r'^[A-Za-z0-9._-]+$'

FullNameValue = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
]


class UserSchema(BaseModel):
    model_config = ConfigDict(extra='forbid')

    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=3,
            max_length=64,
            pattern=USERNAME_PATTERN,
        ),
    ]
    email: Annotated[str, Field(json_schema_extra={'format': 'email'})]
    full_name: FullNameValue
    password: Annotated[str, StringConstraints(min_length=8, max_length=128)]

    @field_validator('email', mode='before')
    @classmethod
    def validate_email_preserving_case(cls, value):
        return plain_email(value)

    @field_validator('password')
    @classmethod
    def reject_password_whitespace(cls, value):
        if any(character.isspace() for character in value):
            raise ValueError('Senha inválida.')
        return value


class UserPublic(BaseModel):
    id: UUID
    username: str
    email: Annotated[str, Field(json_schema_extra={'format': 'email'})]
    full_name: str | None
    model_config = ConfigDict(from_attributes=True)


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=3,
            max_length=64,
            pattern=USERNAME_PATTERN,
        ),
    ] = None
    email: Annotated[str, Field(json_schema_extra={'format': 'email'})] = None
    full_name: FullNameValue = None
    password: Annotated[
        str, StringConstraints(min_length=8, max_length=128)
    ] = None

    @field_validator('email', mode='before')
    @classmethod
    def validate_email_preserving_case(cls, value):
        return plain_email(value)

    @field_validator('password')
    @classmethod
    def reject_password_whitespace(cls, value):
        if any(character.isspace() for character in value):
            raise ValueError('Senha inválida.')
        return value

    @model_validator(mode='after')
    def require_update_field(self):
        if not self.model_fields_set:
            raise ValueError('Informe ao menos um campo.')
        if any(
            getattr(self, field) is None for field in self.model_fields_set
        ):
            raise ValueError('Campos de atualização não podem ser nulos.')
        return self


class SelfUserUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    full_name: FullNameValue = None
    current_password: Annotated[
        str, StringConstraints(min_length=1, max_length=128)
    ] = None
    new_password: Annotated[
        str, StringConstraints(min_length=8, max_length=128)
    ] = None

    @field_validator('new_password')
    @classmethod
    def reject_password_whitespace(cls, value):
        if any(character.isspace() for character in value):
            raise ValueError('Senha inválida.')
        return value

    @model_validator(mode='after')
    def require_update_field(self):
        if self.current_password is not None and self.new_password is None:
            raise ValueError('Informe a nova senha.')
        if self.new_password is not None and self.current_password is None:
            raise ValueError('Informe a senha atual para trocar a senha.')
        if self.full_name is None and self.new_password is None:
            raise ValueError('Informe o nome completo ou a nova senha.')
        return self


class AdminUser(UserPublic):
    active: bool
    profiles: list[ProfileRef]
    model_config = ConfigDict(extra='forbid', from_attributes=True)


class LoginCredentials(BaseModel):
    model_config = ConfigDict(extra='forbid')

    identifier: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=320),
    ]
    password: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal['bearer']
    expires_in: int


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    email: Annotated[str, Field(json_schema_extra={'format': 'email'})]

    @field_validator('email', mode='before')
    @classmethod
    def validate_email_preserving_case(cls, value):
        return plain_email(value)


class ForgotPasswordResponse(BaseModel):
    message: str


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    token: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    new_password: Annotated[
        str, StringConstraints(min_length=8, max_length=128)
    ]

    @field_validator('new_password')
    @classmethod
    def reject_password_whitespace(cls, value):
        if any(character.isspace() for character in value):
            raise ValueError('Senha inválida.')
        return value


class UserIdentity(UserPublic):
    pass


class AccessScope(BaseModel):
    process_id: UUID
    institution_id: UUID | None
    laboratory_id: UUID | None
    roles: list[str]
    model_config = ConfigDict(extra='forbid')


class CurrentUserAccess(BaseModel):
    profiles: list[ProfileRef]
    global_permissions: list[str]
    scopes: list[AccessScope]
    model_config = ConfigDict(extra='forbid')


class CurrentUserResponse(BaseModel):
    user: UserIdentity
    access: CurrentUserAccess
    model_config = ConfigDict(extra='forbid')


PermissionCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
ProfileName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=64)
]
ProfileDescription = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class PermissionPublic(BaseModel):
    code: str
    description: str
    model_config = ConfigDict(from_attributes=True)


class ProfileCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: ProfileName
    description: ProfileDescription
    permission_codes: list[PermissionCode] = Field(default_factory=list)

    @field_validator('permission_codes')
    @classmethod
    def unique_permission_codes(cls, value):
        if len(value) != len(set(value)):
            raise ValueError('As permissões não podem se repetir.')
        return value


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: ProfileName | None = None
    description: ProfileDescription | None = None
    permission_codes: list[PermissionCode] | None = None

    @field_validator('permission_codes')
    @classmethod
    def unique_permission_codes(cls, value):
        if value is not None and len(value) != len(set(value)):
            raise ValueError('As permissões não podem se repetir.')
        return value

    def model_post_init(self, __context) -> None:
        if not self.model_fields_set:
            raise ValueError('Informe ao menos um campo.')


class ProfilePublic(BaseModel):
    id: UUID
    name: str
    description: str
    active: bool
    official: bool
    permission_codes: list[str]
    created_by: UUID | None = obsolete_audit('created_by')
    created_at: datetime
    updated_by: UUID | None = obsolete_audit('updated_by')
    updated_at: datetime | None
    deleted_by: UUID | None = obsolete_audit('deleted_by')
    deleted_at: datetime | None
    model_config = ConfigDict(extra='forbid')


class ProfileDetail(ProfilePublic, CatalogAuditRefs):
    """Perfil numa resposta de um objeto só, com a auditoria com nome."""


class UserAccess(BaseModel):
    user_id: UUID
    profiles: list[ProfileRef]
    effective_permissions: list[str]
    model_config = ConfigDict(extra='forbid')


class ProfileAssignmentPublic(BaseModel):
    id: UUID
    user_id: UUID = obsolete('user.id')
    user: UserRef = Field(description='Pessoa que recebeu o perfil')
    profile_id: UUID = obsolete('profile.id')
    profile: ProfileRef = Field(description='Perfil atribuído')
    created_by: UUID | None = obsolete_audit('created_by')
    created_by_user: UserRef | None = audit_ref('atribuiu')
    created_at: datetime
    active: bool
    deleted_by: UUID | None = obsolete_audit('deleted_by')
    deleted_by_user: UserRef | None = audit_ref('revogou')
    deleted_at: datetime | None
    model_config = ConfigDict(extra='forbid')


class RbacChangePublic(BaseModel):
    id: UUID
    action: str
    target_type: str
    target_id: UUID
    actor_user_id: UUID | None = obsolete('actor.id')
    actor: UserRef | None = Field(
        description='Quem fez a alteração; nulo nas feitas pelo sistema'
    )
    occurred_at: datetime
    model_config = ConfigDict(extra='forbid')


# ==========================================
# RESPOSTAS DE LISTAGEM (Spec 033)
# ==========================================
# Uma classe nomeada por listagem, para o OpenAPI ter um schema legível.


class UserListFilters(BaseModel):
    search: str | None = Field(
        description='Busca por nome de usuário ou e-mail'
    )
    active: bool = Field(description='Contas ativas (true) ou inativas')
    profile_id: UUID | None = Field(description='Contas com este perfil')


class UserListResponse(ListPage[AdminUser, UserListFilters]):
    """Usuários da administração."""


# ==========================================
# PERFIL DO USUÁRIO (Spec 045)
# ==========================================


class GlobalProfileAssignment(BaseModel):
    id: UUID = Field(description='Identificador do perfil de acesso')
    name: str = Field(description='Nome do perfil de acesso')
    assigned_at: datetime = Field(description='Data da atribuição vigente')
    model_config = ConfigDict(extra='forbid')


class UserProfile(BaseModel):
    """Perfil de uma conta. Nunca traz username nem hash de senha."""

    id: UUID = Field(description='Identificador do usuário')
    full_name: str | None = Field(description='Nome completo')
    email: str = Field(
        description='E-mail', json_schema_extra={'format': 'email'}
    )
    active: bool = Field(description='Conta ativa')
    created_at: datetime = Field(description='Data de criação da conta')
    global_profiles: list[GlobalProfileAssignment] = Field(
        description='Cargos globais vigentes'
    )
    model_config = ConfigDict(extra='forbid')


class UserProcessRef(ProcessRef):
    status: ProcessLifecycle = Field(description='Status do processo')
    model_config = ConfigDict(extra='forbid')


class UserProcessRole(BaseModel):
    id: UUID = Field(description='Identificador da designação')
    role_key: str = Field(description='Cargo no processo')
    laboratory: LaboratoryRef | None = Field(
        description='Laboratório do cargo, quando houver'
    )
    assigned_at: datetime = Field(description='Data da designação')
    revoked_at: datetime | None = Field(description='Data da revogação')
    model_config = ConfigDict(extra='forbid')


class UserProcessRoles(BaseModel):
    process: UserProcessRef = Field(description='Processo')
    roles: list[UserProcessRole] = Field(description='Cargos no processo')
    model_config = ConfigDict(extra='forbid')


class UserProcessRoleFilters(BaseModel):
    active: bool = Field(description='Cargos vigentes (true) ou revogados')
    model_config = ConfigDict(extra='forbid')


class UserProcessRoleListResponse(
    ListPage[UserProcessRoles, UserProcessRoleFilters]
):
    """Cargos locais de uma conta, um item por processo."""


# ==========================================
# RESPOSTAS DE LISTAGEM (Spec 033)
# ==========================================


class PermissionListResponse(ListPage[PermissionPublic, NoFilters]):
    """Catálogo de permissões."""


class ProfileListResponse(ListPage[ProfilePublic, NoFilters]):
    """Perfis de acesso."""


class RbacChangeListResponse(ListPage[RbacChangePublic, NoFilters]):
    """Trilha de alterações do RBAC."""
