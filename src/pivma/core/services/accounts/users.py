"""Contas: login, sessão atual, listagem, perfil e cargos locais."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.authorization import (
    USERS_READ,
    active_profiles_for_user,
    active_profiles_for_users,
    compute_effectiveness_map,
    effective_permission_codes,
    has_permission,
)
from pivma.core.errors import AuthorizationError, NotFoundError
from pivma.core.listing import build_pagination, paginate_query
from pivma.core.references import laboratory_refs
from pivma.core.schemas.accounts import (
    AccessScope,
    AdminUser,
    CurrentUserAccess,
    CurrentUserResponse,
    GlobalProfileAssignment,
    UserIdentity,
    UserListFilters,
    UserListResponse,
    UserProcessRef,
    UserProcessRole,
    UserProcessRoleFilters,
    UserProcessRoleListResponse,
    UserProcessRoles,
    UserProfile,
    UserSchema,
    UserUpdate,
)
from pivma.core.schemas.common import ProfileRef, SortApplied
from pivma.infra.db.models import (
    AccessProfile,
    Assignment,
    Laboratory,
    ProcessInstance,
    User,
    UserAccessProfile,
)


async def find_active_user(
    session: AsyncSession,
    identifier: str,
) -> User | None:
    return await session.scalar(
        select(User).where(
            or_(
                func.lower(User.username) == func.lower(identifier),
                func.lower(User.email) == func.lower(identifier),
            ),
            User.deleted_at.is_(None),
        )
    )


async def current_user_response(
    session: AsyncSession, current_user: User
) -> CurrentUserResponse:
    assignments = list(
        await session.scalars(
            select(Assignment)
            .join(
                ProcessInstance,
                ProcessInstance.id == Assignment.process_instance_id,
            )
            .where(
                Assignment.user_id == current_user.id,
                Assignment.revoked_at.is_(None),
                Assignment.deleted_at.is_(None),
                ProcessInstance.deleted_at.is_(None),
            )
        )
    )
    effectiveness = await compute_effectiveness_map(session, assignments)
    laboratories = {}
    laboratory_ids = {
        assignment.laboratory_id
        for assignment in assignments
        if assignment.laboratory_id is not None
    }
    if laboratory_ids:
        laboratories = {
            laboratory.id: laboratory.institution_id
            for laboratory in await session.scalars(
                select(Laboratory).where(Laboratory.id.in_(laboratory_ids))
            )
        }

    grouped_scopes = {}
    for assignment in assignments:
        if not effectiveness.get(assignment.id, False):
            continue
        institution_id = (
            laboratories.get(assignment.laboratory_id)
            if assignment.laboratory_id is not None
            else None
        )
        key = (
            assignment.process_instance_id,
            institution_id,
            assignment.laboratory_id,
        )
        grouped_scopes.setdefault(key, set()).add(assignment.role_key)

    scopes = [
        AccessScope(
            process_id=process_id,
            institution_id=institution_id,
            laboratory_id=laboratory_id,
            roles=sorted(roles),
        )
        for (
            process_id,
            institution_id,
            laboratory_id,
        ), roles in sorted(grouped_scopes.items(), key=lambda item: item[0])
    ]
    profiles = await active_profiles_for_user(session, current_user.id)
    identity = UserIdentity.model_validate(current_user)
    return CurrentUserResponse(
        user=identity,
        access=CurrentUserAccess(
            profiles=[
                ProfileRef(id=profile.id, name=profile.name, active=True)
                for profile in profiles
            ],
            global_permissions=await effective_permission_codes(
                session, current_user.id
            ),
            scopes=scopes,
        ),
    )


async def find_conflict(
    session: AsyncSession,
    user: UserSchema | UserUpdate,
    *,
    exclude_user_id: UUID | None = None,
):
    for column, value, message in (
        (User.username, user.username, 'Nome de usuário já em uso.'),
        (User.email, user.email, 'E-mail já em uso.'),
    ):
        if value is None:
            continue
        predicates = [
            func.lower(column) == func.lower(value),
            User.deleted_at.is_(None),
        ]
        if exclude_user_id is not None:
            predicates.append(User.id != exclude_user_id)
        if await session.scalar(select(User.id).where(*predicates)):
            return message
    return None


async def persist_user(
    session: AsyncSession, user: UserSchema, password_hash: str
) -> User:
    db_user = User(
        email=user.email,
        username=user.username,
        password_hash=password_hash,
        full_name=user.full_name,
    )
    session.add(db_user)
    await session.flush()
    await session.refresh(db_user)
    return db_user


async def list_users(  # noqa: PLR0913
    session: AsyncSession,
    *,
    search: str | None,
    active: bool,
    profile_id: UUID | None,
    page: int,
    per_page: int,
) -> UserListResponse:
    predicates = [
        User.deleted_at.is_(None) if active else User.deleted_at.is_not(None)
    ]
    search_term = search.strip() if search is not None else ''
    if search_term:
        predicates.append(
            or_(
                User.username.icontains(search_term, autoescape=True),
                User.email.icontains(search_term, autoescape=True),
            )
        )
    if profile_id is not None:
        predicates.append(
            select(UserAccessProfile.id)
            .join(
                AccessProfile,
                AccessProfile.id == UserAccessProfile.profile_id,
            )
            .where(
                UserAccessProfile.user_id == User.id,
                UserAccessProfile.profile_id == profile_id,
                UserAccessProfile.deleted_at.is_(None),
                AccessProfile.deleted_at.is_(None),
            )
            .exists()
        )
    users, total = await paginate_query(
        session,
        select(User)
        .where(*predicates)
        # `active=false` lista contas inativas por desenho; ignora o
        # filtro global de soft-delete (Spec 022), que do contrário
        # esconderia essas mesmas contas por padrão.
        .execution_options(skip_soft_delete_filter=True),
        order_by=(func.lower(User.username).asc(), User.id.asc()),
        page=page,
        per_page=per_page,
    )
    profiles_by_user = await active_profiles_for_users(
        session, [user.id for user in users]
    )
    return UserListResponse(
        data=[
            AdminUser(
                id=user.id,
                username=user.username,
                email=user.email,
                full_name=user.full_name,
                active=user.deleted_at is None,
                profiles=[
                    ProfileRef(id=profile.id, name=profile.name, active=True)
                    for profile in profiles_by_user.get(user.id, [])
                ],
            )
            for user in users
        ],
        pagination=build_pagination(page, per_page, total),
        filters_applied=UserListFilters(
            search=search, active=active, profile_id=profile_id
        ),
        sort=SortApplied(by='username', order='asc'),
    )


async def authorize_profile_read(
    session: AsyncSession, actor: User, user_id: UUID
) -> None:
    """Ponto único de acesso ao perfil e aos cargos de uma conta (Spec 045).

    A própria pessoa ou quem tem users.read. Roda antes de qualquer leitura
    da conta consultada: o 403 não revela se ela existe.
    """
    if actor.id == user_id or await has_permission(
        session, actor.id, USERS_READ
    ):
        return
    raise AuthorizationError('Sem permissão para esta ação.')


async def get_user_or_404(session: AsyncSession, user_id: UUID) -> User:
    # A administração consulta também contas desativadas.
    user = await session.scalar(
        select(User)
        .where(User.id == user_id)
        .execution_options(skip_soft_delete_filter=True)
    )
    if user is None:
        raise NotFoundError('Usuário não encontrado.')
    return user


async def get_user_profile(
    session: AsyncSession, actor: User, user_id: UUID
) -> UserProfile:
    await authorize_profile_read(session, actor, user_id)
    user = await get_user_or_404(session, user_id)
    rows = await session.execute(
        select(
            AccessProfile.id, AccessProfile.name, UserAccessProfile.created_at
        )
        .join(AccessProfile, AccessProfile.id == UserAccessProfile.profile_id)
        .where(UserAccessProfile.user_id == user_id)
        .order_by(UserAccessProfile.created_at.asc(), AccessProfile.id.asc())
    )
    return UserProfile(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        active=user.deleted_at is None,
        created_at=user.created_at,
        global_profiles=[
            GlobalProfileAssignment(
                id=profile_id, name=name, assigned_at=assigned_at
            )
            for profile_id, name, assigned_at in rows
        ],
    )


async def list_user_process_roles(  # noqa: PLR0913
    session: AsyncSession,
    actor: User,
    user_id: UUID,
    *,
    active: bool,
    page: int,
    per_page: int,
) -> UserProcessRoleListResponse:
    await authorize_profile_read(session, actor, user_id)
    await get_user_or_404(session, user_id)
    predicates = (
        Assignment.user_id == user_id,
        Assignment.revoked_at.is_(None)
        if active
        else Assignment.revoked_at.is_not(None),
    )
    process_ids, total = await paginate_query(
        session,
        select(Assignment.process_instance_id)
        .join(
            ProcessInstance,
            ProcessInstance.id == Assignment.process_instance_id,
        )
        .where(*predicates)
        .group_by(Assignment.process_instance_id),
        order_by=(
            func.max(Assignment.assigned_at).desc(),
            Assignment.process_instance_id.asc(),
        ),
        page=page,
        per_page=per_page,
    )
    assignments = list(
        await session.scalars(
            select(Assignment)
            .where(
                *predicates, Assignment.process_instance_id.in_(process_ids)
            )
            .order_by(Assignment.assigned_at.desc(), Assignment.id.asc())
        )
    )
    # Os ids já saíram filtrados da página; ignorar o filtro aqui evita
    # perder um processo excluído entre as duas consultas.
    processes = {
        process.id: process
        for process in await session.scalars(
            select(ProcessInstance)
            .where(ProcessInstance.id.in_(process_ids))
            .execution_options(skip_soft_delete_filter=True)
        )
    }
    laboratories = await laboratory_refs(
        session, (assignment.laboratory_id for assignment in assignments)
    )
    roles_by_process = defaultdict(list)
    for assignment in assignments:
        roles_by_process[assignment.process_instance_id].append(
            UserProcessRole(
                id=assignment.id,
                role_key=assignment.role_key,
                laboratory=laboratories.get(assignment.laboratory_id),
                assigned_at=assignment.assigned_at,
                revoked_at=assignment.revoked_at,
            )
        )
    return UserProcessRoleListResponse(
        data=[
            UserProcessRoles(
                process=UserProcessRef(
                    id=process_id,
                    code=processes[process_id].code,
                    title=processes[process_id].title,
                    status=processes[process_id].status,
                ),
                roles=roles_by_process[process_id],
            )
            for process_id in process_ids
        ],
        pagination=build_pagination(page, per_page, total),
        filters_applied=UserProcessRoleFilters(active=active),
        sort=SortApplied(by='last_assigned_at', order='desc'),
    )
