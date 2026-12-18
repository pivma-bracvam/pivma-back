"""Modelos de contas, perfis de acesso e permissões."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    ForeignKey,
    Index,
    String,
    column,
    func,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from pivma.infra.db.base import AuditMixin, table_registry


@table_registry.mapped_as_dataclass
class User(AuditMixin):
    __tablename__ = 'users'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )

    username: Mapped[str]
    email: Mapped[str] = mapped_column()
    password_hash: Mapped[str]
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        Index(
            'uq_users_username_ci',
            func.lower(column('username')),
            unique=True,
            postgresql_where=(column('deleted_at').is_(None)),
        ),
        Index(
            'uq_users_email_ci',
            func.lower(column('email')),
            unique=True,
            postgresql_where=(column('deleted_at').is_(None)),
        ),
    )


@table_registry.mapped_as_dataclass
class AccessProfile(AuditMixin):
    __tablename__ = 'access_profiles'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(500))
    system_key: Mapped[str | None] = mapped_column(
        String(64), unique=True, nullable=True, default=None
    )
    permissions: Mapped[list[AccessProfilePermission]] = relationship(
        back_populates='profile', init=False
    )
    assignments: Mapped[list[UserAccessProfile]] = relationship(
        back_populates='profile', init=False
    )

    __table_args__ = (
        Index(
            'uq_access_profiles_name_ci_active',
            func.lower(column('name')),
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class Permission(AuditMixin):
    __tablename__ = 'permissions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    code: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(500))
    profiles: Mapped[list[AccessProfilePermission]] = relationship(
        back_populates='permission', init=False
    )


@table_registry.mapped_as_dataclass
class AccessProfilePermission(AuditMixin):
    __tablename__ = 'access_profile_permissions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    profile_id: Mapped[UUID] = mapped_column(ForeignKey('access_profiles.id'))
    permission_id: Mapped[UUID] = mapped_column(ForeignKey('permissions.id'))
    profile: Mapped[AccessProfile] = relationship(
        back_populates='permissions', init=False
    )
    permission: Mapped[Permission] = relationship(
        back_populates='profiles', init=False
    )

    __table_args__ = (
        Index(
            'uq_access_profile_permissions_active',
            'profile_id',
            'permission_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class UserAccessProfile(AuditMixin):
    __tablename__ = 'user_access_profiles'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    profile_id: Mapped[UUID] = mapped_column(ForeignKey('access_profiles.id'))
    profile: Mapped[AccessProfile] = relationship(
        back_populates='assignments', init=False
    )

    __table_args__ = (
        Index(
            'uq_user_access_profiles_active',
            'user_id',
            'profile_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class RbacChange(AuditMixin):
    __tablename__ = 'rbac_changes'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    action: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[UUID]

    __table_args__ = (
        Index(
            'ix_rbac_changes_created_at_id_desc',
            column('created_at').desc(),
            column('id').desc(),
        ),
    )


@table_registry.mapped_as_dataclass
class PasswordResetToken(AuditMixin):
    """Token de redefinição de senha (Spec 039).

    Só o hash SHA-256 é persistido. O estado é derivado: válido enquanto
    `used_at`, `deleted_at` (substituído por um pedido mais recente) forem
    nulos e `expires_at` estiver no futuro.
    """

    __tablename__ = 'password_reset_tokens'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    token_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column()
    used_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_password_reset_tokens_token_hash', 'token_hash', unique=True
        ),
        Index('ix_password_reset_tokens_user_id', 'user_id'),
    )
