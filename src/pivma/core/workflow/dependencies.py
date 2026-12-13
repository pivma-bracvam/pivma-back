"""Grafo de pré-requisitos entre atividades (`ActivityDependency`)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.infra.db.models import ActivityDependency, ActivityInstance


async def dependency_satisfied(
    session: AsyncSession, dependency: ActivityDependency
) -> bool:
    if dependency.required_activity_id is None:
        return True
    # Lê do banco, não do objeto em memória: sob a trava do dependente, a
    # conclusão confirmada por outra transação precisa aparecer (R12).
    required_act = await session.scalar(
        select(ActivityInstance)
        .where(ActivityInstance.id == dependency.required_activity_id)
        .execution_options(populate_existing=True)
    )
    return (
        required_act is not None
        and required_act.status == dependency.required_status
    )


async def activity_dependencies(
    session: AsyncSession, act: ActivityInstance
) -> list[tuple[ActivityDependency, ActivityInstance]]:
    """Pré-requisitos de `act`, cada um com a atividade relida do banco."""
    deps = (
        await session.scalars(
            select(ActivityDependency).where(
                ActivityDependency.dependent_activity_id == act.id,
                ActivityDependency.deleted_at.is_(None),
                ActivityDependency.required_activity_id.is_not(None),
            )
        )
    ).all()
    pairs = []
    for dep in deps:
        required = await session.scalar(
            select(ActivityInstance)
            .where(ActivityInstance.id == dep.required_activity_id)
            .execution_options(populate_existing=True)
        )
        pairs.append((dep, required))
    return pairs


async def all_dependents(
    session: AsyncSession, act: ActivityInstance
) -> list[ActivityInstance]:
    """Atividades que dependem de `act`, relidas do banco, sem repetição."""
    dependent_ids = (
        await session.scalars(
            select(ActivityDependency.dependent_activity_id).where(
                ActivityDependency.required_activity_id == act.id,
                ActivityDependency.deleted_at.is_(None),
            )
        )
    ).all()
    dependents = []
    for dependent_id in dict.fromkeys(dependent_ids):
        dependent = await session.scalar(
            select(ActivityInstance)
            .where(ActivityInstance.id == dependent_id)
            .execution_options(populate_existing=True)
        )
        if dependent is not None:
            dependents.append(dependent)
    return dependents
