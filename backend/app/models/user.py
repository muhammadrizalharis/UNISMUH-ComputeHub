"""Model User & role."""

from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, Index, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class UserRole(str, enum.Enum):
    admin = "admin"
    dosen = "dosen"
    mahasiswa = "mahasiswa"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    # Username login, auto-generate "CH" + bagian lokal email saat admin buat user.
    # Nullable: akun lama (sebelum fitur ini) belum punya -> login tetap via email.
    username: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True, default=None
    )
    hashed_password: Mapped[str] = mapped_column(String(255))
    # Klaim `sub` dari SSO Unismuh (OIDC) = kunci stabil akun SSO. Nullable: akun lokal
    # (username/password) tak punya. Uniqueness ditegakkan di kode (sub global unik dari
    # Keycloak) — dibuat index (bukan UNIQUE constraint) agar aman utk ADD COLUMN migrasi.
    sso_sub: Mapped[str | None] = mapped_column(
        String(255), index=True, nullable=True, default=None
    )
    role: Mapped[UserRole] = mapped_column(
        SAEnum(UserRole, native_enum=False, length=20),
        default=UserRole.mahasiswa,
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Pintu /welcome/user terpisah dari akun SSO dan akun pengelola yang sudah ada.
    is_local: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    google_sub: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    access_approved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # IZIN PINTU ADMIN (mode satu pintu SSO): kolom `role` kini = "topi" sesi aktif
    # (bisa berubah mengikuti pintu masuk: SSO -> peran SSO, pintu admin -> admin),
    # sedangkan can_admin = HAK PERMANEN melewati pintu admin, hanya diatur super
    # admin. Dipisah supaya admin yang sedang bertopi mahasiswa tetap boleh kembali
    # lewat pintu admin.
    can_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    # Foto profil opsional sebagai data URL base64 terkompres (256px di klien).
    # Disimpan di DB agar SINKRON lintas perangkat & TERLIHAT admin
    # (kecil; bukan berkas di disk server).
    avatar: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    # Terakhir web ComputeHub terbuka (sinyal /auth/heartbeat tiap ±1 menit dari tab
    # yang terbuka) — dasar keterangan Online / Aktif X mnt lalu / Offline.
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    # Izin admin: devbox user ini tidak dihentikan otomatis (putus koneksi, menganggur,
    # umur maks) sampai waktu ini. Kuota GPU tetap berlaku. None/lewat = aturan biasa.
    devbox_hold_until: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    # Sesi tunggal (1 perangkat per akun, BERLAKU SEMUA PERAN) demi keamanan &
    # privasi: menyimpan ID sesi (sid) yang dibawa JWT login terakhir. Setiap login
    # baru menimpa nilai ini sehingga token di perangkat lama otomatis tidak sah lagi.
    session_token: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )

    # ---- 2FA / TOTP (opt-in, hanya untuk login username/password) ----
    # Rahasia base32 TOTP. Terisi saat mulai pendaftaran (pending) & tetap ada
    # selama 2FA aktif. mfa_enabled baru True setelah user memverifikasi 1 kode.
    totp_secret: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mfa_enrolled_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    # Daftar kode pemulihan sekali-pakai (disimpan sebagai HASH bcrypt, bukan teks).
    mfa_recovery_codes: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)

    # JANGAN pakai eager-load di sini. Objek User dimuat pada SETIAP request
    # (cek token), jadi "selectin" akan ikut menarik SELURUH job milik user itu
    # tiap kali -- padahal koleksi ini tak pernah dipakai. Karena arsip job
    # disimpan permanen, biayanya bertambah selamanya & pernah menghabiskan
    # kolam koneksi. "raise" = kalau suatu saat ada yang memakainya, langsung
    # ketahuan saat uji, bukan diam-diam jadi lambat di produksi.
    # passive_deletes: penghapusan anak diserahkan ke ON DELETE CASCADE di DB.
    jobs: Mapped[list["Job"]] = relationship(  # noqa: F821
        back_populates="owner",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )

    @property
    def is_superadmin(self) -> bool:
        """True bila akun ini = administrator utama (FIRST_ADMIN_EMAIL).

        Administrator utama DILINDUNGI: tidak bisa dihapus, diturunkan rolenya,
        atau dinonaktifkan oleh admin lain. Hanya ia yang boleh mengelola admin lain.
        """
        from app.core.config import settings  # lazy: hindari import siklik

        target = (settings.FIRST_ADMIN_EMAIL or "").strip().lower()
        return bool(target) and (self.email or "").strip().lower() == target

    @property
    def is_sso(self) -> bool:
        """True bila akun login via SSO Unismuh (punya klaim `sub`).

        User SSO TIDAK punya password lokal (dikelola SSO/Google/SIMAK) -> fitur
        "Ganti Password" di aplikasi disembunyikan (FE) & endpoint-nya ditolak.
        """
        return bool(self.sso_sub)

    @property
    def features_locked(self) -> bool:
        return self.is_local and not self.access_approved

    @property
    def is_google(self) -> bool:
        return bool(self.google_sub)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<User id={self.id} email={self.email!r} role={self.role.value}>"


google_subject_index = Index("uq_users_google_sub", User.google_sub, unique=True)
