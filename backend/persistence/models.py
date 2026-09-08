"""Relational schema shared by runtime repositories and Alembic."""

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, DateTime, ForeignKey,
    Index, Integer, LargeBinary, MetaData, String, Table, Text, UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

SCHEMA = "hidevideo"
metadata = MetaData()


def timestamps():
    return (
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
        Column("updated_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    )


users = Table(
    "users", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("username", Text, nullable=False),
    Column("normalized_username", Text, nullable=False, unique=True),
    Column("password_hash", Text, nullable=False),
    Column("role", String(16), nullable=False, server_default="user"),
    Column("active", Boolean, nullable=False, server_default=text("true")),
    Column("totp_secret_encrypted", LargeBinary),
    Column("totp_enabled", Boolean, nullable=False, server_default=text("false")),
    Column("deleted_at", DateTime(timezone=True)),
    *timestamps(),
    CheckConstraint("role in ('admin', 'user')", name="ck_users_role"),
    schema=SCHEMA,
)

user_module_permissions = Table(
    "user_module_permissions", metadata,
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), primary_key=True),
    Column("module_id", String(32), primary_key=True),
    UniqueConstraint("user_id", "module_id", name="uq_user_module_permissions"),
    schema=SCHEMA,
)

sessions = Table(
    "sessions", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
    Column("revoked_reason", Text),
    schema=SCHEMA,
)
Index("ix_sessions_user_id", sessions.c.user_id)
Index("ix_sessions_expiry", sessions.c.expires_at)

desktop_authorizations = Table(
    "desktop_authorizations", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("code_hash", String(64), nullable=False, unique=True),
    Column("pkce_challenge", String(128), nullable=False),
    Column("public_key", String(128), nullable=False),
    Column("state_hash", String(64), nullable=False),
    Column("callback_uri", Text, nullable=False),
    Column("client_name", String(128), nullable=False),
    Column("state", String(16), nullable=False, server_default="pending"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("consumed_at", DateTime(timezone=True)),
    CheckConstraint("state in ('pending','consumed','expired')", name="ck_desktop_authorizations_state"),
    schema=SCHEMA,
)
Index("ix_desktop_authorizations_expiry", desktop_authorizations.c.expires_at)
Index("ix_desktop_authorizations_user", desktop_authorizations.c.user_id)

desktop_sessions = Table(
    "desktop_sessions", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("family_id", UUID(as_uuid=True), nullable=False),
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("public_key", String(128), nullable=False),
    Column("client_name", String(128), nullable=False),
    Column("refresh_token_hash", String(64), nullable=False, unique=True),
    Column("refresh_history", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("refresh_count", Integer, nullable=False, server_default="0"),
    Column("state", String(16), nullable=False, server_default="active"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("last_used_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
    Column("revoked_reason", Text),
    CheckConstraint("state in ('active','revoked','expired')", name="ck_desktop_sessions_state"),
    schema=SCHEMA,
)
Index("ix_desktop_sessions_family", desktop_sessions.c.family_id)
Index("ix_desktop_sessions_user", desktop_sessions.c.user_id)
Index("ix_desktop_sessions_expiry", desktop_sessions.c.expires_at)

login_attempts = Table(
    "login_attempts", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("normalized_username", Text, nullable=False),
    Column("client_key", String(128), nullable=False),
    Column("failure_count", Integer, nullable=False, server_default="0"),
    Column("window_started_at", DateTime(timezone=True), nullable=False),
    Column("locked_until", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    UniqueConstraint("normalized_username", "client_key", name="uq_login_attempts_identity"),
    schema=SCHEMA,
)

uploads = Table(
    "uploads", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("owner_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id"), nullable=False),
    Column("kind", String(24), nullable=False),
    Column("original_filename", Text, nullable=False),
    Column("media_type", String(128), nullable=False),
    Column("storage_path", Text, nullable=False, unique=True),
    Column("object_key", Text, unique=True),
    Column("storage_backend", String(16)),
    Column("idempotency_key", String(128)),
    Column("multipart_upload_id", Text),
    Column("multipart_state", String(24)),
    Column("multipart_parts", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("validation_error", Text),
    Column("byte_size", BigInteger, nullable=False),
    Column("expected_size", BigInteger),
    Column("received_size", BigInteger, nullable=False, server_default="0"),
    Column("upload_completed_at", DateTime(timezone=True)),
    Column("content_hash", String(64), nullable=False),
    Column("media_facts", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("state", String(16), nullable=False, server_default="available"),
    Column("expires_at", DateTime(timezone=True)),
    *timestamps(),
    CheckConstraint("kind in ('video', 'image', 'face_reference')", name="ck_uploads_kind"),
    CheckConstraint("state in ('available', 'expired', 'deleted', 'missing')", name="ck_uploads_state"),
    CheckConstraint("byte_size >= 0", name="ck_uploads_byte_size"),
    CheckConstraint(
        "expected_size is null or expected_size between 0 and 314572800 "
        "or upload_completed_at is not null or state in ('deleted', 'expired')",
        name="ck_uploads_expected_size",
    ),
    CheckConstraint("received_size >= 0", name="ck_uploads_received_size"),
    CheckConstraint(
        "multipart_state is null or multipart_state in "
        "('multipart_pending','multipart_uploading','multipart_completing',"
        "'uploaded_unverified','available','rejected','deleted')",
        name="ck_uploads_multipart_state",
    ),
    UniqueConstraint("owner_id", "idempotency_key", name="uq_uploads_owner_idempotency"),
    schema=SCHEMA,
)
Index("ix_uploads_owner_id", uploads.c.owner_id)
Index("ix_uploads_expiring", uploads.c.expires_at, postgresql_where=text("state = 'available' and expires_at is not null"))
Index(
    "ix_uploads_active_multipart_expiry",
    uploads.c.expires_at,
    postgresql_where=text(
        "multipart_state in ('multipart_pending','multipart_uploading','multipart_completing') "
        "and expires_at is not null"
    ),
)

jobs = Table(
    "jobs", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("owner_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id"), nullable=False),
    Column("upload_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.uploads.id"), nullable=False),
    Column("module_id", String(32), nullable=False),
    Column("state", String(16), nullable=False, server_default="pending"),
    Column("priority", Integer, nullable=False, server_default="0"),
    Column("queue_sequence", BigInteger, nullable=False, autoincrement=True),
    Column("worker_id", Text),
    Column("lease_expires_at", DateTime(timezone=True)),
    Column("attempt_count", Integer, nullable=False, server_default="0"),
    Column("max_attempts", Integer, nullable=False, server_default="3"),
    Column("progress_percent", Integer, nullable=False, server_default="0"),
    Column("stage", Text), Column("processed_frames", Integer), Column("total_frames", Integer),
    Column("message", Text), Column("config", JSONB, nullable=False), Column("error_summary", Text),
    # Beam dispatch bookkeeping (0009). ``pool`` stays nullable while the
    # FastAPI enqueue path, which does not set it, is still in service.
    Column("external_task_id", Text), Column("dispatched_at", DateTime(timezone=True)),
    Column("pool", Text),
    Column("queued_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("started_at", DateTime(timezone=True)), Column("completed_at", DateTime(timezone=True)),
    Column("interrupted_at", DateTime(timezone=True)), *timestamps(),
    # Both sides of the merge added a state: 'queued' from Beam dispatch (0010)
    # and 'blocked' from HV5's content screening (0009). The constraint is
    # rewritten wholesale, so it has to carry both.
    CheckConstraint("state in ('pending','queued','processing','completed','failed','blocked','interrupted','expired','cancelled')", name="ck_jobs_state"),
    CheckConstraint("pool is null or pool in ('cpu', 'cuda', 'whisper')", name="ck_jobs_pool"),
    CheckConstraint("progress_percent between 0 and 100", name="ck_jobs_progress"),
    CheckConstraint("attempt_count >= 0 and attempt_count <= max_attempts", name="ck_jobs_attempt_count"),
    CheckConstraint("max_attempts between 1 and 10", name="ck_jobs_max_attempts"),
    CheckConstraint("config ? 'schema_version'", name="ck_jobs_config_schema_version"),
    schema=SCHEMA,
)
Index("ix_jobs_owner_id", jobs.c.owner_id)
Index("ix_jobs_upload_id", jobs.c.upload_id)
Index("ix_jobs_claimable", jobs.c.priority.desc(), jobs.c.queue_sequence, postgresql_where=text("state = 'pending'"))
Index("ix_jobs_expired_lease", jobs.c.lease_expires_at, postgresql_where=text("state = 'processing' and lease_expires_at is not null"))
Index("ix_jobs_dispatch_watchdog", jobs.c.dispatched_at, postgresql_where=text("state in ('queued', 'processing')"))

job_events = Table(
    "job_events", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("job_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.jobs.id", ondelete="CASCADE"), nullable=False),
    Column("event_type", String(64), nullable=False), Column("payload", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")), schema=SCHEMA,
)
Index("ix_job_events_job_id", job_events.c.job_id, job_events.c.id)

job_results = Table(
    "job_results", metadata,
    Column("job_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.jobs.id", ondelete="CASCADE"), primary_key=True),
    Column("payload", JSONB, nullable=False), Column("output_path", Text),
    Column("object_key", Text, unique=True), Column("storage_backend", String(16)),
    Column("byte_size", BigInteger),
    Column("checksum", String(64)), Column("artifact_state", String(16), nullable=False, server_default="available"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")), Column("expires_at", DateTime(timezone=True)),
    CheckConstraint("payload ? 'schema_version'", name="ck_job_results_payload_schema_version"),
    CheckConstraint("artifact_state in ('available','expired','deleted','missing')", name="ck_job_results_artifact_state"), schema=SCHEMA,
)
Index("ix_job_results_expiry", job_results.c.expires_at, postgresql_where=text("artifact_state = 'available' and expires_at is not null"))

# Short compute that is not a pipeline run: an ffmpeg re-encode, an export
# rescale, a reference-face embedding (0011). Written and read only by the Go
# control plane; it lives here because this metadata is what the migration
# contract checks against.
media_tasks = Table(
    "media_tasks", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("owner_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(24), nullable=False),
    Column("state", String(16), nullable=False, server_default="pending"),
    Column("pool", String(16), nullable=False),
    Column("upload_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.uploads.id", ondelete="CASCADE")),
    Column("job_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.jobs.id", ondelete="CASCADE")),
    Column("params", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("result", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("error_summary", Text), Column("external_task_id", Text),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("dedupe_key", Text, nullable=False),
    *timestamps(),
    Column("dispatched_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    CheckConstraint("state in ('pending','queued','completed','failed')", name="ck_media_tasks_state"),
    CheckConstraint("kind in ('compress','rescale','reference_face')", name="ck_media_tasks_kind"),
    CheckConstraint("pool in ('cpu', 'cuda', 'whisper')", name="ck_media_tasks_pool"),
    CheckConstraint("(upload_id is not null) <> (job_id is not null)", name="ck_media_tasks_one_subject"),
    CheckConstraint("attempts >= 0 and attempts <= 10", name="ck_media_tasks_attempts"),
    schema=SCHEMA,
)
Index("uq_media_tasks_dedupe", media_tasks.c.owner_id, media_tasks.c.dedupe_key, unique=True, postgresql_where=text("state <> 'failed'"))
Index("ix_media_tasks_owner", media_tasks.c.owner_id, media_tasks.c.created_at)
Index("ix_media_tasks_watchdog", media_tasks.c.updated_at, postgresql_where=text("state in ('pending', 'queued')"))


schema_imports = Table(
    "schema_imports", metadata,
    Column("name", Text, primary_key=True), Column("source_checksum", String(64), nullable=False),
    Column("imported_rows", Integer, nullable=False, server_default="0"),
    Column("started_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("completed_at", DateTime(timezone=True)), Column("result", JSONB, nullable=False, server_default=text("'{}'::jsonb")), schema=SCHEMA,
)

billing_plans = Table(
    "billing_plans", metadata,
    Column("slug", String(32), primary_key=True),
    Column("display_name", String(80), nullable=False),
    Column("price_cents", Integer, nullable=False),
    Column("currency", String(3), nullable=False, server_default="BRL"),
    Column("video_limit", Integer),
    Column("image_limit", Integer),
    Column("features", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("hubla_product_id", Text, unique=True),
    Column("active", Boolean, nullable=False, server_default=text("true")),
    *timestamps(),
    CheckConstraint("price_cents >= 0", name="ck_billing_plans_price"),
    CheckConstraint("video_limit is null or video_limit >= 0", name="ck_billing_plans_video_limit"),
    CheckConstraint("image_limit is null or image_limit >= 0", name="ck_billing_plans_image_limit"),
    schema=SCHEMA,
)

subscriptions = Table(
    "subscriptions", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("plan_slug", String(32), ForeignKey(f"{SCHEMA}.billing_plans.slug"), nullable=False),
    Column("provider", String(24), nullable=False, server_default="hubla"),
    Column("external_subscription_id", Text, nullable=False),
    Column("external_customer_id", Text),
    Column("status", String(20), nullable=False),
    Column("current_period_start", DateTime(timezone=True), nullable=False),
    Column("current_period_end", DateTime(timezone=True), nullable=False),
    Column("cancel_at_period_end", Boolean, nullable=False, server_default=text("false")),
    Column("last_event_at", DateTime(timezone=True), nullable=False),
    Column("provider_version", Integer, nullable=False, server_default="0"),
    *timestamps(),
    UniqueConstraint("provider", "external_subscription_id", name="uq_subscriptions_provider_external"),
    CheckConstraint("status in ('incomplete','active','cancelled','inactive')", name="ck_subscriptions_status"),
    CheckConstraint("current_period_end > current_period_start", name="ck_subscriptions_period"),
    schema=SCHEMA,
)
Index("ix_subscriptions_user_status_period", subscriptions.c.user_id, subscriptions.c.status, subscriptions.c.current_period_end)

billing_checkout_links = Table(
    "billing_checkout_links", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("plan_slug", String(32), ForeignKey(f"{SCHEMA}.billing_plans.slug"), nullable=False),
    Column("token_hash", String(64), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("consumed_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    UniqueConstraint("token_hash", name="uq_billing_checkout_links_token_hash"),
    schema=SCHEMA,
)
Index("ix_billing_checkout_links_user_expiry", billing_checkout_links.c.user_id, billing_checkout_links.c.expires_at)

billing_events = Table(
    "billing_events", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("provider", String(24), nullable=False, server_default="hubla"),
    Column("provider_event_id", Text, nullable=False),
    Column("event_type", String(96), nullable=False),
    Column("payload_hash", String(64), nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("processed_at", DateTime(timezone=True)),
    Column("state", String(16), nullable=False, server_default="received"),
    Column("error_summary", Text),
    UniqueConstraint("provider", "provider_event_id", name="uq_billing_events_provider_event"),
    CheckConstraint("state in ('received','processed','ignored','failed')", name="ck_billing_events_state"),
    schema=SCHEMA,
)

usage_periods = Table(
    "usage_periods", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("plan_slug", String(32), ForeignKey(f"{SCHEMA}.billing_plans.slug"), nullable=False),
    Column("period_start", DateTime(timezone=True), nullable=False),
    Column("period_end", DateTime(timezone=True), nullable=False),
    Column("video_used", Integer, nullable=False, server_default="0"),
    Column("image_used", Integer, nullable=False, server_default="0"),
    *timestamps(),
    UniqueConstraint("user_id", "period_start", "period_end", name="uq_usage_periods_user_period"),
    CheckConstraint("period_end > period_start", name="ck_usage_periods_period"),
    CheckConstraint("video_used >= 0 and image_used >= 0", name="ck_usage_periods_nonnegative"),
    schema=SCHEMA,
)
Index("ix_usage_periods_user_period", usage_periods.c.user_id, usage_periods.c.period_end)

usage_ledger = Table(
    "usage_ledger", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("period_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.usage_periods.id", ondelete="CASCADE"), nullable=False),
    Column("upload_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.uploads.id", ondelete="SET NULL")),
    Column("media_kind", String(16), nullable=False),
    Column("idempotency_key", String(128), nullable=False),
    Column("delta", Integer, nullable=False, server_default="1"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    UniqueConstraint("user_id", "idempotency_key", name="uq_usage_ledger_user_idempotency"),
    CheckConstraint("media_kind in ('video','image')", name="ck_usage_ledger_media_kind"),
    CheckConstraint("delta > 0", name="ck_usage_ledger_delta"),
    schema=SCHEMA,
)

billing_overrides = Table(
    "billing_overrides", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=False),
    Column("plan_slug", String(32), ForeignKey(f"{SCHEMA}.billing_plans.slug"), nullable=False),
    Column("reason", Text, nullable=False),
    Column("created_by", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id"), nullable=False),
    Column("starts_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint("expires_at > starts_at", name="ck_billing_overrides_period"),
    schema=SCHEMA,
)
Index("ix_billing_overrides_user_expiry", billing_overrides.c.user_id, billing_overrides.c.expires_at)

model_releases = Table(
    "model_releases", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("release", String(64), nullable=False, unique=True),
    Column("status", String(16), nullable=False, server_default="candidate"),
    Column("active", Boolean, nullable=False, server_default=text("false")),
    Column("manifest_sha256", String(64), nullable=False),
    Column("artifact_count", Integer, nullable=False),
    Column("total_size_bytes", BigInteger, nullable=False),
    Column("created_by", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="SET NULL")),
    Column("promoted_at", DateTime(timezone=True)),
    *timestamps(),
    CheckConstraint("status in ('candidate','approved','retired','rejected')", name="ck_model_releases_status"),
    CheckConstraint("artifact_count > 0 and total_size_bytes > 0", name="ck_model_releases_sizes"),
    schema=SCHEMA,
)
Index(
    "uq_model_releases_one_active",
    model_releases.c.active,
    unique=True,
    postgresql_where=text("active = true"),
)

model_artifacts = Table(
    "model_artifacts", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("release_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.model_releases.id", ondelete="CASCADE"), nullable=False),
    Column("model_key", String(96), nullable=False),
    Column("version", String(64), nullable=False),
    Column("r2_key", Text, nullable=False, unique=True),
    Column("sha256", String(64), nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("destination", Text, nullable=False),
    Column("required", Boolean, nullable=False, server_default=text("true")),
    Column("modules", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("runtime_constraint", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    UniqueConstraint("model_key", "version", name="uq_model_artifact_key_version"),
    CheckConstraint("size_bytes > 0", name="ck_model_artifacts_size"),
    schema=SCHEMA,
)
Index("ix_model_artifacts_release", model_artifacts.c.release_id)

worker_model_inventory = Table(
    "worker_model_inventory", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("worker_id", String(128), nullable=False),
    Column("release_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.model_releases.id", ondelete="CASCADE"), nullable=False),
    Column("model_key", String(96), nullable=False),
    Column("version", String(64), nullable=False),
    Column("observed_sha256", String(64)),
    Column("state", String(16), nullable=False),
    Column("message", String(500), nullable=False, server_default=""),
    Column("verified_at", DateTime(timezone=True)),
    Column("last_heartbeat", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    UniqueConstraint("worker_id", "model_key", name="uq_worker_model_inventory"),
    CheckConstraint("state in ('starting','syncing','verifying','warming','ready','degraded','blocked')", name="ck_worker_model_inventory_state"),
    schema=SCHEMA,
)
Index("ix_worker_model_inventory_release_state", worker_model_inventory.c.release_id, worker_model_inventory.c.state)

model_update_events = Table(
    "model_update_events", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("release_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.model_releases.id", ondelete="SET NULL")),
    Column("event_type", String(32), nullable=False),
    Column("actor_user_id", UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.users.id", ondelete="SET NULL")),
    Column("worker_id", String(128)),
    Column("payload", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    schema=SCHEMA,
)
Index("ix_model_update_events_release_created", model_update_events.c.release_id, model_update_events.c.created_at)
