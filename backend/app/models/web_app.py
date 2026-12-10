"""Web/API/bot milik pengguna yang dijalankan terus ("Web Saya").

Satu baris = satu web. `status` = keputusan admin/masa berlaku; `run_state` = kondisi
container; `want_running` = keinginan pemilik (supervisor backend menyelaraskannya).
Rahasia (token tunnel, env) disimpan TERENKRIPSI (services/web_secrets.py).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_SUSPENDED = "suspended"
STATUS_EXPIRED = "expired"

RUN_STOPPED = "stopped"
RUN_DEPLOYING = "deploying"
RUN_RUNNING = "running"
RUN_ERROR = "error"

RUNTIMES = ("node", "python", "static")


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class WebApp(Base):
    __tablename__ = "web_apps"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(64))
    slug: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(Text, default="")
    runtime: Mapped[str] = mapped_column(String(16), default="node")
    # Folder sumber RELATIF terhadap ruang kerja pemilik (mis. "Web/toko").
    source_dir: Mapped[str] = mapped_column(String(255))
    install_cmd: Mapped[str] = mapped_column(Text, default="")
    start_cmd: Mapped[str] = mapped_column(Text, default="")
    app_port: Mapped[int] = mapped_column(Integer, default=8080)

    lan_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Port tetap di jaringan kampus (unik); diisi saat disetujui.
    lan_port: Mapped[int | None] = mapped_column(Integer, nullable=True, unique=True)
    tunnel_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    tunnel_token_enc: Mapped[str] = mapped_column(Text, default="")
    env_enc: Mapped[str] = mapped_column(Text, default="")

    cpu: Mapped[float] = mapped_column(Float, default=1.0)
    ram_mb: Mapped[float] = mapped_column(Float, default=1024.0)
    # Pengecualian admin: web ini boleh menghubungi jaringan kampus/layanan internal.
    allow_lan_egress: Mapped[bool] = mapped_column(Boolean, default=False)

    status: Mapped[str] = mapped_column(String(16), default=STATUS_PENDING, index=True)
    run_state: Mapped[str] = mapped_column(String(16), default=RUN_STOPPED)
    want_running: Mapped[bool] = mapped_column(Boolean, default=False)
    admin_note: Mapped[str] = mapped_column(Text, default="")
    last_error: Mapped[str] = mapped_column(Text, default="")

    terms_accepted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expiry_warned_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    extension_requested_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_deploy_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
