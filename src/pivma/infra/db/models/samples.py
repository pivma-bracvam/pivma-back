"""Modelos de amostras: definição, recebimento e destinação."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    column,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from pivma.infra.db.base import AuditMixin, status_check, table_registry

# ---------------------------------------------------------------------------
# Spec 031 — Definição e Preparação das Amostras (estudo cego)
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class StudySubstance(AuditMixin):
    """Substância cadastrada num processo pelo Grupo de Seleção (Spec 031).

    O CAS é único entre as substâncias ativas do processo e pode se repetir
    em outro processo (FR-005). A SDS original vive num `Artifact`.
    """

    __tablename__ = 'study_substances'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    chemical_name: Mapped[str] = mapped_column(String(255))
    cas_number: Mapped[str] = mapped_column(String(12))
    lot: Mapped[str] = mapped_column(String(64))
    safe_handling_instructions: Mapped[str] = mapped_column(Text)
    purity: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    solubility: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    sds_artifact_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('artifacts.id'), nullable=True, default=None
    )
    # Spec 040. Gabarito do estudo: só o Grupo de Seleção lê.
    reference_classification: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    storage_temperature_regime: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default=None
    )
    storage_temperature_min: Mapped[float | None] = mapped_column(
        Float, nullable=True, default=None
    )
    storage_temperature_max: Mapped[float | None] = mapped_column(
        Float, nullable=True, default=None
    )
    vial_nominal_quantity: Mapped[float | None] = mapped_column(
        Float, nullable=True, default=None
    )
    vial_unit: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default=None
    )
    packaging_type: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None
    )
    expiration_date: Mapped[date | None] = mapped_column(
        Date, nullable=True, default=None
    )
    # Frascos de reserva; cada reenvio (Spec 040) debita um.
    reserve_vials_count: Mapped[int] = mapped_column(
        Integer, server_default='0', default=0
    )
    ghs_hazard_pictograms: Mapped[list[str]] = mapped_column(
        ARRAY(String(5)),
        server_default='{}',
        nullable=False,
        default_factory=list,
    )

    __table_args__ = (
        Index(
            'uq_study_substances_process_cas_active',
            'process_instance_id',
            'cas_number',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class BlindSampleCode(AuditMixin):
    """Frasco: a combinação substância × laboratório com o código cego.

    O código é opaco e único entre os códigos ativos do processo (FR-011);
    cada laboratório tem um único código ativo por substância (FR-012).
    """

    __tablename__ = 'blind_sample_codes'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    substance_id: Mapped[UUID] = mapped_column(
        ForeignKey('study_substances.id')
    )
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    code: Mapped[str] = mapped_column(String(8))
    # Código que este substitui, quando nasce de um reenvio (Spec 040). Só
    # o Grupo de Seleção vê o vínculo.
    replaces_code_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('blind_sample_codes.id'), nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_blind_sample_codes_process_code_active',
            'process_instance_id',
            'code',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'uq_blind_sample_codes_substance_lab_active',
            'substance_id',
            'laboratory_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class SampleReceipt(AuditMixin):
    """Registro de recebimento de um frasco pelo laboratório (Spec 040).

    Um por frasco, sem alteração depois de gravado (FR-022).
    """

    __tablename__ = 'sample_receipts'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    activity_run_id: Mapped[UUID] = mapped_column(
        ForeignKey('activity_runs.id')
    )
    blind_sample_code_id: Mapped[UUID] = mapped_column(
        ForeignKey('blind_sample_codes.id')
    )
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    opened_at: Mapped[datetime]
    temperature_celsius: Mapped[float] = mapped_column(Float)
    package_state: Mapped[str] = mapped_column(String(16))
    conforming: Mapped[bool] = mapped_column(Boolean)
    deviations: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), nullable=False, default_factory=list
    )
    notes: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_sample_receipts_code_active',
            'blind_sample_code_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class SampleReceiptNonconformity(AuditMixin):
    """Inconformidade de um registro fora de ordem (Spec 040).

    Decidida só pelo Grupo de Seleção de Amostras: aceitar com ressalva,
    reenviar ou desclassificar.
    """

    __tablename__ = 'sample_receipt_nonconformities'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    receipt_id: Mapped[UUID] = mapped_column(
        ForeignKey('sample_receipts.id'), unique=True
    )
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    status: Mapped[str] = mapped_column(String(16), default='OPEN')
    decision: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    justification: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    # Orientação visível ao laboratório, ao contrário da justificativa.
    lab_guidance: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    decided_by: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    replacement_code_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('blind_sample_codes.id'), nullable=True, default=None
    )

    __table_args__ = (
        status_check('sample_receipt_nonconformities', 'OPEN', 'RESOLVED'),
        Index(
            'ix_sample_receipt_nonconformities_process_status',
            'process_instance_id',
            'status',
        ),
    )


# ---------------------------------------------------------------------------
# Spec 055 — Fechamento da bancada (resultados e destinação das amostras)
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class SampleDisposal(AuditMixin):
    """Destinação dos frascos de um laboratório numa execução (Spec 055).

    Um por execução de ``sample_disposal``; não muda depois de gravado.
    Quem aceitou o termo é o ``created_by``.
    """

    __tablename__ = 'sample_disposals'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    activity_run_id: Mapped[UUID] = mapped_column(
        ForeignKey('activity_runs.id')
    )
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    term_version: Mapped[int] = mapped_column(Integer)
    term_text: Mapped[str] = mapped_column(Text)
    term_accepted_at: Mapped[datetime]
    mtr_artifact_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('artifacts.id'), nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_sample_disposals_run_active',
            'activity_run_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class SampleDisposalItem(AuditMixin):
    """Balanço de um frasco recebido na destinação (Spec 055)."""

    __tablename__ = 'sample_disposal_items'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    disposal_id: Mapped[UUID] = mapped_column(
        ForeignKey('sample_disposals.id')
    )
    blind_sample_code_id: Mapped[UUID] = mapped_column(
        ForeignKey('blind_sample_codes.id')
    )
    received_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    consumed_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    disposed_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    unit: Mapped[str] = mapped_column(String(16))
    method: Mapped[str] = mapped_column(String(32))
    tracking_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            'received_quantity >= 0',
            name='ck_sample_disposal_items_received',
        ),
        CheckConstraint(
            'consumed_quantity >= 0',
            name='ck_sample_disposal_items_consumed',
        ),
        CheckConstraint(
            'disposed_quantity >= 0',
            name='ck_sample_disposal_items_disposed',
        ),
        CheckConstraint(
            'consumed_quantity + disposed_quantity = received_quantity',
            name='ck_sample_disposal_items_balance',
        ),
        CheckConstraint(
            'length(trim(unit)) > 0', name='ck_sample_disposal_items_unit'
        ),
        CheckConstraint(
            "method IN ('certified_disposal', 'autoclaving', "
            "'incineration', 'return')",
            name='ck_sample_disposal_items_method',
        ),
        CheckConstraint(
            "method <> 'return' OR tracking_code IS NOT NULL",
            name='ck_sample_disposal_items_tracking_code',
        ),
        UniqueConstraint(
            'disposal_id',
            'blind_sample_code_id',
            name='uq_sample_disposal_items_code',
        ),
    )


# ---------------------------------------------------------------------------
# Spec 056 — Avaliação independente do Comitê ad hoc
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class BlindLabel(AuditMixin):
    """Rótulo cego de um laboratório ou de uma substância (Spec 056, R3).

    Nasce no primeiro acesso do comitê aos dados da avaliação aberta e não
    muda depois. `subject_id` aponta para `laboratories` ou
    `study_substances`, conforme `subject_type`, por isso fica sem FK.
    """

    __tablename__ = 'blind_labels'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    subject_type: Mapped[str] = mapped_column(String(16))
    subject_id: Mapped[UUID]
    number: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('laboratory', 'substance')",
            name='ck_blind_labels_subject_type',
        ),
        CheckConstraint('number >= 1', name='ck_blind_labels_number'),
        Index(
            'uq_blind_labels_subject_active',
            'process_instance_id',
            'subject_type',
            'subject_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'uq_blind_labels_number_active',
            'process_instance_id',
            'subject_type',
            'number',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )
