import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from pivma.api.errors import install_openapi, register_error_handlers
from pivma.api.routers.accounts import admin_logs, auth, rbac, users
from pivma.api.routers.catalog import (
    ai_evaluations,
    collection_templates,
    institutional,
    process_templates,
)
from pivma.api.routers.conclusion import (
    adhoc_evaluation,
    consolidation,
    deliberation,
)
from pivma.api.routers.execution import laboratory_runs, results
from pivma.api.routers.governance import (
    invites,
    participants,
    structure_approval,
)
from pivma.api.routers.notifications import alerts, preferences
from pivma.api.routers.processes import forms, processes, tasks
from pivma.api.routers.samples import disposal, receipt, samples
from pivma.api.routers.submission import (
    pre_evaluation,
    return_review,
    submission_versions,
    triage,
)
from pivma.core.bootstrap.templates import bundled_templates
from pivma.core.services import ACTIVITY_HANDLERS, register_workflow
from pivma.core.services.submission.pre_evaluation import sweep_stale_runs
from pivma.core.workflow.definition import check_handlers
from pivma.infra.logging import setup_logging
from pivma.infra.settings import Settings

setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Sem handler para um tipo usado nos templates, o app não sobe (FR-007).
    check_handlers(bundled_templates(), ACTIVITY_HANDLERS)
    register_workflow()
    try:
        await sweep_stale_runs()
    except Exception:  # noqa: BLE001 - startup nunca deve quebrar por isso
        logger.exception('startup.sweep_stale_runs failed')
    yield


app = FastAPI(
    swagger_ui_parameters={'withCredentials': True},
    lifespan=lifespan,
)
settings = Settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.AUTH_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
    allow_headers=['Content-Type'],
)


register_error_handlers(app)
install_openapi(app)

app.include_router(users.router)
app.include_router(auth.router)
app.include_router(rbac.router)
app.include_router(institutional.router)
# Antes de `processes`: `/processes/templates` casa antes de `/processes/{id}`.
app.include_router(process_templates.router)
app.include_router(processes.router)
app.include_router(submission_versions.router)
app.include_router(participants.router)
app.include_router(invites.router)
app.include_router(forms.router)
app.include_router(admin_logs.router)
app.include_router(triage.router)
app.include_router(tasks.router)
app.include_router(ai_evaluations.router)
app.include_router(ai_evaluations.templates_router)
app.include_router(pre_evaluation.router)
app.include_router(pre_evaluation.admin_router)
app.include_router(return_review.router)
app.include_router(samples.router)
app.include_router(receipt.router)
app.include_router(results.router)
app.include_router(disposal.router)
app.include_router(adhoc_evaluation.router)
app.include_router(consolidation.router)
app.include_router(deliberation.router)
app.include_router(deliberation.public_router)
app.include_router(structure_approval.router)
app.include_router(laboratory_runs.router)
app.include_router(collection_templates.router)
app.include_router(alerts.router)
app.include_router(preferences.router)


@app.get('/')
def read_root():
    return {'message': 'Hello World!'}
