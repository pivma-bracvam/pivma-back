"""Definição e Preparação das Amostras — estudo cego (Spec 031).

Só o Grupo de Seleção de Amostras do processo acessa estas rotas; a regra
vive em ``samples.definition._sample_activity``.
"""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import (
    APIRouter,
    Depends,
    Query,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse

from pivma.api.deps import (
    CurrentUser,
    PageQuery,
    PerPageQuery,
    Session,
    SettingsDependency,
    TrustedOrigin,
)
from pivma.api.errors import api_error
from pivma.core.listing import build_pagination
from pivma.core.schemas.common import NoFilters, SortApplied
from pivma.core.schemas.samples import (
    BlindVial,
    SampleCompletionResponse,
    SampleLabelListResponse,
    SampleLookupResponse,
    SampleSubstance,
    SampleSubstanceCreate,
    SampleSubstanceList,
    SampleSubstanceUpdate,
)
from pivma.core.services.samples import definition as svc
from pivma.infra import pubchem
from pivma.infra.storage import attachment_abspath, remove_file_best_effort

router = APIRouter(prefix='/processes', tags=['Samples'])


def pubchem_transport() -> httpx.AsyncBaseTransport | None:
    """Transporte HTTP do PubChem; os testes o trocam por um simulado."""
    return None


PubChemTransport = Annotated[
    httpx.AsyncBaseTransport | None, Depends(pubchem_transport)
]


@router.get('/{id}/samples', response_model=SampleSubstanceList)
async def list_samples(id: UUID, session: Session, current_user: CurrentUser):
    return await svc.list_substances(session, id, current_user.id)


@router.get('/{id}/samples/labels', response_model=SampleLabelListResponse)
async def list_sample_labels(  # noqa: PLR0913, PLR0917
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    labels, total = await svc.list_labels(
        session,
        settings,
        id,
        current_user.id,
        page=page,
        per_page=per_page,
    )
    return SampleLabelListResponse(
        data=labels,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='laboratory', order='asc'),
    )


@router.get('/{id}/samples/lookup', response_model=SampleLookupResponse)
async def lookup_sample(  # noqa: PLR0913, PLR0917
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    transport: PubChemTransport,
    cas: str = Query(min_length=1, max_length=32),
):
    """Sugestões do PubChem para o CAS; nada é gravado (Spec 040, US2)."""
    await svc.require_sample_editor(session, id, current_user.id)
    cas = svc.validate_cas(cas)
    try:
        return await pubchem.lookup_by_cas(cas, settings, transport)
    except pubchem.CompoundNotFoundError as exc:
        raise api_error(
            HTTPStatus.NOT_FOUND,
            'compound_not_found',
            'O PubChem não encontrou composto para este CAS.',
        ) from exc
    except pubchem.LookupUnavailableError as exc:
        raise api_error(
            HTTPStatus.SERVICE_UNAVAILABLE,
            'lookup_unavailable',
            'A consulta ao PubChem está indisponível. Preencha à mão.',
        ) from exc


@router.get('/{id}/samples/vials/{code}', response_model=BlindVial)
async def get_sample_vial(
    id: UUID, code: str, session: Session, current_user: CurrentUser
):
    return await svc.get_blind_vial(session, id, code, current_user.id)


@router.get(
    '/{id}/samples/vials/{code}/qr.svg',
    response_class=Response,
    responses={
        200: {
            'content': {'image/svg+xml': {}},
            'description': 'Imagem SVG do QR do frasco, para a etiqueta.',
        }
    },
)
async def get_sample_vial_qr(
    id: UUID,
    code: str,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
):
    svg = await svc.vial_qr_svg(session, settings, id, code, current_user.id)
    # A imagem só muda se o código mudar; a sessão continua exigida.
    return Response(
        content=svg,
        media_type='image/svg+xml',
        headers={'Cache-Control': 'private, max-age=3600'},
    )


@router.post(
    '/{id}/samples',
    response_model=SampleSubstance,
    status_code=HTTPStatus.CREATED,
)
async def create_sample(
    id: UUID,
    body: SampleSubstanceCreate,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    result = await svc.create_substance(
        session, id, current_user.id, body.model_dump()
    )
    await session.commit()
    return result


@router.patch('/{id}/samples/{substance_id}', response_model=SampleSubstance)
async def update_sample(  # noqa: PLR0913, PLR0917
    id: UUID,
    substance_id: UUID,
    body: SampleSubstanceUpdate,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    result = await svc.update_substance(
        session,
        id,
        substance_id,
        current_user.id,
        body.model_dump(exclude_unset=True),
    )
    await session.commit()
    return result


@router.delete(
    '/{id}/samples/{substance_id}', status_code=HTTPStatus.NO_CONTENT
)
async def delete_sample(  # noqa: PLR0913, PLR0917
    id: UUID,
    substance_id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    removed = await svc.delete_substance(
        session, id, substance_id, current_user.id
    )
    await session.commit()
    if removed:
        remove_file_best_effort(attachment_abspath(settings, removed))
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.post('/{id}/samples/complete', response_model=SampleCompletionResponse)
async def complete_samples(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    result = await svc.complete_sample_definition(session, id, current_user.id)
    await session.commit()
    return result


@router.put('/{id}/samples/{substance_id}/sds', response_model=SampleSubstance)
async def upload_sample_sds(  # noqa: PLR0913, PLR0917
    id: UUID,
    substance_id: UUID,
    file: UploadFile,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    result, replaced = await svc.upload_sds(
        session, settings, id, substance_id, current_user.id, file
    )
    await session.commit()
    if replaced:
        remove_file_best_effort(attachment_abspath(settings, replaced))
    return result


@router.get('/{id}/samples/{substance_id}/sds')
async def download_sample_sds(
    id: UUID,
    substance_id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
):
    artifact, path = await svc.get_sds(
        session, settings, id, substance_id, current_user.id
    )
    await session.commit()
    meta = artifact.metadata_payload or {}
    return FileResponse(
        path=path,
        media_type='application/pdf',
        filename=meta.get('original_filename') or artifact.name,
        headers={'ETag': f'"{artifact.checksum_sha256 or ""}"'},
    )
