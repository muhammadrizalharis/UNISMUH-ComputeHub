"""Uji Hosting Web pengguna ("Web Saya").

Tidak menyentuh Docker, iptables, maupun DB produksi: semua perintah host di-mock,
database = SQLite sementara.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.models.user import UserRole
from app.models.web_app import (
    RUN_ERROR,
    RUN_RUNNING,
    STATUS_APPROVED,
    STATUS_EXPIRED,
    STATUS_PENDING,
    WebApp,
)
from app.services import policy as policy_svc
from app.services import user_policy as user_policy_svc
from app.services import web_secrets
from app.services import webapps as web_svc

REPO = Path(__file__).resolve().parents[2]


def _app(**kw) -> WebApp:
    base = dict(
        id=7, user_id=36, name="Toko", slug="toko", runtime="node", source_dir="Web/toko",
        install_cmd="npm install", start_cmd="npm start", app_port=8080, lan_enabled=True,
        lan_port=21003, tunnel_enabled=False, cpu=1.0, ram_mb=1024.0, status=STATUS_APPROVED,
        tunnel_token_enc="", env_enc="",
    )
    base.update(kw)
    return WebApp(**base)


class PureTests(unittest.TestCase):
    def test_slugify(self) -> None:
        self.assertEqual(web_svc.slugify("Toko Online 2!"), "toko-online-2")
        self.assertEqual(web_svc.slugify("   "), "web")
        self.assertLessEqual(len(web_svc.slugify("x" * 100)), 40)

    def test_validate_source_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch(
            "app.services.workspace.user_root", lambda uid: Path(tmp) / str(uid)
        ):
            self.assertEqual(web_svc.validate_source_dir(36, "/Web/toko/"), "Web/toko")
            for bad in ("", "../x", "Web/../../etc", ".ssh", "Web/.git", "~/x", "a\\b"):
                with self.assertRaises(web_svc.WebError, msg=bad):
                    web_svc.validate_source_dir(36, bad)

    def test_validate_env(self) -> None:
        self.assertEqual(web_svc.validate_env({"API_KEY": "abc"}), {"API_KEY": "abc"})
        for bad in ({"PORT": "1"}, {"home": "x"}, {"1A": "x"}, {"A-B": "x"}, {"K": "a\nb"}):
            with self.assertRaises(web_svc.WebError, msg=str(bad)):
                web_svc.validate_env(bad)

    def test_app_argv_hardened_no_gpu_lan_bound(self) -> None:
        argv = web_svc.app_run_argv(_app(), Path("/data/36/Web/toko"), "/x/.env", "xx.xx.xx.xx")
        joined = " ".join(argv)
        for needle in ("--cap-drop ALL", "--security-opt no-new-privileges", "--read-only",
                       "--network ch-web-7", "--network-alias app", "--restart no",
                       "--memory 1024m --memory-swap 1024m", "--cpus 1", "--env-file /x/.env",
                       "-p xx.xx.xx.xx:21003:8080", "-v /data/36/Web/toko:/app", "computehub.web=7"):
            self.assertIn(needle, joined)
        self.assertIn("--user", argv)
        self.assertNotIn("--gpus", argv)
        self.assertNotIn("nvidia", joined)
        self.assertEqual(argv[-2:], ["-c", "npm start"])

    def test_app_argv_without_lan_and_static(self) -> None:
        argv = web_svc.app_run_argv(
            _app(runtime="static", lan_enabled=False), Path("/d"), None, "xx.xx.xx.xx")
        self.assertNotIn("-p", argv)
        self.assertNotIn("--env-file", argv)
        self.assertIn(settings.WEB_IMAGE_STATIC, argv)
        self.assertEqual(argv[-6:], ["caddy", "file-server", "--root", "/app", "--listen", ":8080"])
        # IP kosong (akses kampus nonaktif) -> tidak pernah publikasi ke semua antarmuka.
        self.assertNotIn("-p", web_svc.app_run_argv(_app(), Path("/d"), None, ""))

    def test_tunnel_argv_keeps_token_out_of_argv(self) -> None:
        argv = web_svc.tunnel_run_argv(_app(), "/x/.tunnel")
        self.assertIn("--env-file", argv)
        self.assertIn("--cap-drop", argv)
        self.assertEqual(argv[-2:], ["tunnel", "run"])
        self.assertFalse(any("TUNNEL_TOKEN" in a for a in argv))

    def test_firewall_whitelist(self) -> None:
        with patch.object(settings, "WEB_FIREWALL_SCRIPT", "/usr/local/sbin/ch-web-firewall"):
            self.assertEqual(web_svc.firewall_host_cmd(False, [7, 3, 7]),
                             ["/usr/local/sbin/ch-web-firewall", "sync", "0", "3,7"])
            self.assertEqual(web_svc.firewall_host_cmd(True, [])[2:], ["1", "-"])
            ok = web_svc.firewall_cmd_allowed
            self.assertTrue(ok(web_svc.firewall_host_cmd(False, [1, 2])))
            self.assertTrue(ok(["/usr/local/sbin/ch-web-firewall", "status"]))
            for bad in (
                ["/bin/sh", "sync", "0", "-"],
                ["/usr/local/sbin/ch-web-firewall", "sync", "2", "-"],
                ["/usr/local/sbin/ch-web-firewall", "sync", "0", "1;rm -rf /"],
                ["/usr/local/sbin/ch-web-firewall", "sync", "0", "-", "x"],
                ["/usr/local/sbin/ch-web-firewall", "flush"],
            ):
                self.assertFalse(ok(bad), bad)
        with patch.object(settings, "WEB_FIREWALL_SCRIPT", ""):
            self.assertFalse(web_svc.firewall_cmd_allowed(["", "status"]))

    def test_firewall_helper_enters_host_net_namespace(self) -> None:
        argv = web_svc.firewall_helper_argv("h", ["/s", "status"])
        joined = " ".join(argv)
        self.assertIn("--network none", joined)
        self.assertIn("--cap-add NET_ADMIN", joined)
        self.assertIn("-t 1 -m -u -i -n -- /s status", joined)

    def test_secrets_roundtrip_and_unreadable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            settings, "WEB_SECRETS_KEY_FILE", f"{tmp}/k.key"
        ):
            web_secrets.reset_cache()
            self.addCleanup(web_secrets.reset_cache)
            enc = web_secrets.encrypt("rahasia")
            self.assertNotIn("rahasia", enc)
            self.assertEqual(web_secrets.decrypt(enc), "rahasia")
            self.assertEqual(oct(os.stat(f"{tmp}/k.key").st_mode & 0o777), "0o600")
            self.assertEqual(web_secrets.decrypt("bukan-token"), "")
            self.assertEqual(web_secrets.decrypt_env(web_secrets.encrypt_env({"A": "1"})), {"A": "1"})
            self.assertEqual(web_secrets.encrypt(""), "")
            # Berkas kunci terhapus saat berjalan -> ditulis ulang dengan kunci yang SAMA.
            os.unlink(f"{tmp}/k.key")
            enc2 = web_secrets.encrypt("lagi")
            self.assertTrue(os.path.exists(f"{tmp}/k.key"))
            web_secrets.reset_cache()
            self.assertEqual(web_secrets.decrypt(enc), "rahasia")
            self.assertEqual(web_secrets.decrypt(enc2), "lagi")


class FirewallScriptTests(unittest.TestCase):
    SCRIPT = REPO / "scripts" / "ch-web-firewall"

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.SCRIPT), *args], capture_output=True, text=True,
            env={**os.environ, "CH_WEB_FW_DRYRUN": "1"},
        )

    def test_blocks_private_and_smtp_with_exceptions(self) -> None:
        out = self._run("sync", "0", "3").stdout.splitlines()
        rules = [l for l in out if l.startswith("-A ")]
        idx = {r: i for i, r in enumerate(rules)}
        bridged = "-A CH-WEB-FWD -m physdev --physdev-is-bridged -j RETURN"
        smtp = "-A CH-WEB-FWD -p tcp --dport 25 -j REJECT --reject-with tcp-reset"
        exc = "-A CH-WEB-FWD -i chweb3 -j RETURN"
        block = "-A CH-WEB-FWD -d 10.0.0.0/8 -j REJECT --reject-with icmp-port-unreachable"
        self.assertLess(idx[bridged], idx[smtp])
        self.assertLess(idx[smtp], idx[exc], "SMTP tetap diblokir walau dikecualikan")
        self.assertLess(idx[exc], idx[block])
        self.assertIn("-A CH-WEB-IN -j REJECT --reject-with icmp-port-unreachable", rules)
        self.assertTrue(any("DOCKER-USER" in l and "chweb+" in l for l in out))

    def test_allow_lan_drops_private_blocks_only(self) -> None:
        out = self._run("sync", "1", "-").stdout
        self.assertNotIn("-d 10.0.0.0/8", out)
        self.assertNotIn("-A CH-WEB-IN -j REJECT", out)
        self.assertIn("--dport 25 -j REJECT", out)

    def test_rejects_bad_arguments(self) -> None:
        for args in (("sync", "2", "-"), ("sync", "0", "1;x"), ("sync", "0"), ("hapus",)):
            self.assertNotEqual(self._run(*args).returncode, 0, args)


class PolicyTests(unittest.TestCase):
    def test_role_defaults_and_overrides(self) -> None:
        glob = policy_svc.get()
        eff = user_policy_svc._merge(glob, None, UserRole.mahasiswa)
        self.assertEqual(eff.max_web_apps, glob.student_max_web_apps)
        self.assertEqual(eff.web_valid_days, glob.web_valid_days)
        ov = SimpleNamespace(max_web_apps=5, web_cpu=2.0, web_ram_mb=None, web_valid_days=0)
        eff = user_policy_svc._merge(glob, ov, UserRole.dosen)
        self.assertEqual((eff.max_web_apps, eff.web_cpu, eff.web_valid_days), (5, 2.0, 0))
        self.assertEqual(eff.web_ram_mb, glob.web_ram_mb)
        self.assertEqual(user_policy_svc._merge(glob, None, UserRole.admin, True).max_web_apps, 0)
        self.assertEqual(
            user_policy_svc._merge(glob, None, UserRole.dosen).max_web_apps, glob.dosen_max_web_apps)


class _DbCase(unittest.TestCase):
    def setUp(self) -> None:
        from app.core.database import Base
        from app import models  # noqa: F401

        tmp = tempfile.TemporaryDirectory(prefix="ch-web-test-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{tmp.name}/w.db", poolclass=NullPool)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

        async def siapkan() -> None:
            async with self.engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
        asyncio.run(siapkan())

        for target, value in (
            ("app.services.workspace.user_root", lambda uid: self.tmp / "ws" / str(uid)),
            ("app.services.webapps.notify", AsyncMock()),
            ("app.services.webapps.notify_admins", AsyncMock()),
            ("app.services.webapps.port_free", lambda ip, port: True),
            # Jejak per web ditulis ke folder sementara, bukan folder jejak server.
            ("app.services.webapps._web_dir", lambda app_id: self.tmp / "web" / str(app_id)),
        ):
            p = patch(target, value)
            p.start()
            self.addCleanup(p.stop)
        for name, value in (
            ("WEB_LAN_BIND_IP", "xx.xx.xx.xx"),
            ("WEB_SECRETS_KEY_FILE", f"{tmp.name}/k.key"),
        ):
            p = patch.object(settings, name, value)
            p.start()
            self.addCleanup(p.stop)
        web_secrets.reset_cache()
        self.addCleanup(web_secrets.reset_cache)

    def add_user(self, uid: int, role: UserRole, email: str) -> None:
        from app.models.user import User

        async def go() -> None:
            async with self.sessions() as s:
                s.add(User(id=uid, name=f"U{uid}", email=email, hashed_password="x", role=role,
                           is_active=True))
                await s.commit()
        asyncio.run(go())


class RouterTests(_DbCase):
    def setUp(self) -> None:
        super().setUp()
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.api import deps
        from app.api.routers import web_apps
        from app.core.database import get_db

        self.add_user(36, UserRole.mahasiswa, "mhs@unismuh.ac.id")
        self.add_user(40, UserRole.mahasiswa, "lain@unismuh.ac.id")
        self.add_user(19, UserRole.admin, "admin@unismuh.ac.id")
        self.current = SimpleNamespace(id=36, role=UserRole.mahasiswa, name="U36", is_superadmin=False)
        self.admin = SimpleNamespace(id=19, role=UserRole.admin, name="Admin", is_superadmin=True,
                                     email="admin@unismuh.ac.id", username="admin")

        async def get_test_db():
            async with self.sessions() as session:
                yield session

        app = FastAPI()
        app.include_router(web_apps.router, prefix="/web-apps")
        app.include_router(web_apps.admin_router, prefix="/admin/web-apps")
        app.dependency_overrides[get_db] = get_test_db
        app.dependency_overrides[deps.get_current_active_user] = lambda: self.current
        app.dependency_overrides[deps.require_admin] = lambda: self.admin
        self.mgr = patch.multiple(
            web_apps.web_manager, stats=AsyncMock(return_value={}), stop_app=AsyncMock(),
            remove_app=AsyncMock(), sync_firewall=AsyncMock(return_value=True),
            deploy=unittest.mock.Mock(), apply_limits=AsyncMock(),
        )
        self.mgr.start()
        self.addCleanup(self.mgr.stop)
        maint = patch("app.services.maintenance.state",
                      lambda: SimpleNamespace(active=False, message=""))
        maint.start()
        self.addCleanup(maint.stop)
        self.client = TestClient(app)
        self.web_apps = web_apps

    def create(self, **kw):
        body = {"name": "Toko Saya", "runtime": "node", "accept_terms": True}
        body.update(kw)
        return self.client.post("/web-apps", json=body)

    def test_terms_required_and_pending_request(self) -> None:
        self.assertEqual(self.create(accept_terms=False).status_code, 400)
        r = self.create()
        self.assertEqual(r.status_code, 201, r.text)
        body = r.json()
        self.assertEqual(body["status"], STATUS_PENDING)
        self.assertEqual(body["source_dir"], "Web/toko-saya")
        self.assertEqual(body["start_cmd"], "npm start")
        self.assertIsNone(body["lan_port"])
        web_svc.notify_admins.assert_awaited()

    def test_quota_per_user(self) -> None:
        self.assertEqual(self.create().status_code, 201)
        r = self.create(name="Kedua")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Batas jumlah web", r.json()["detail"])

    def test_owner_only(self) -> None:
        app_id = self.create().json()["id"]
        self.current = SimpleNamespace(id=40, role=UserRole.mahasiswa, name="U40", is_superadmin=False)
        self.assertEqual(self.client.get(f"/web-apps/{app_id}").status_code, 404)
        self.assertEqual(self.client.post(f"/web-apps/{app_id}/stop").status_code, 404)

    def test_approve_sets_port_limits_expiry_then_deploy(self) -> None:
        app_id = self.create().json()["id"]
        self.assertEqual(self.client.post(f"/web-apps/{app_id}/deploy").status_code, 409)
        r = self.client.post(f"/admin/web-apps/{app_id}/approve", json={"valid_days": 30})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["status"], STATUS_APPROVED)
        self.assertEqual(body["lan_port"], settings.WEB_PORT_MIN)
        self.assertEqual(body["lan_url"], f"http://xx.xx.xx.xx:{settings.WEB_PORT_MIN}")
        exp = dt.datetime.fromisoformat(body["expires_at"])
        self.assertAlmostEqual((exp - dt.datetime.now(dt.timezone.utc)).days, 29, delta=1)
        self.assertEqual(body["cpu"], policy_svc.get().web_cpu)
        self.assertEqual(self.client.post(f"/web-apps/{app_id}/deploy").status_code, 200)
        self.web_apps.web_manager.deploy.assert_called_once_with(app_id, install=True)

    def test_secrets_are_write_only(self) -> None:
        app_id = self.create(tunnel_enabled=True).json()["id"]
        r = self.client.patch(f"/web-apps/{app_id}", json={
            "tunnel_token": "eyJhIjoiYWJjZGVmZ2hpamtsbW5vcCJ9", "env_set": {"API_KEY": "s3cret"},
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("s3cret", r.text)
        self.assertNotIn("eyJhIjoi", r.text)
        self.assertTrue(r.json()["tunnel_configured"])
        self.assertEqual(r.json()["env_keys"], ["API_KEY"])
        r = self.client.patch(f"/web-apps/{app_id}", json={"env_unset": ["API_KEY"], "tunnel_token": ""})
        self.assertEqual(r.json()["env_keys"], [])
        self.assertFalse(r.json()["tunnel_configured"])
        self.assertEqual(self.client.patch(
            f"/web-apps/{app_id}", json={"env_set": {"PORT": "1"}}).status_code, 400)

    def test_lan_egress_exception_superadmin_only(self) -> None:
        app_id = self.create().json()["id"]
        self.admin = SimpleNamespace(id=19, role=UserRole.admin, name="A", is_superadmin=False)
        r = self.client.patch(f"/admin/web-apps/{app_id}", json={"allow_lan_egress": True})
        self.assertEqual(r.status_code, 403)
        self.admin = SimpleNamespace(id=19, role=UserRole.admin, name="A", is_superadmin=True)
        r = self.client.patch(f"/admin/web-apps/{app_id}", json={"allow_lan_egress": True})
        self.assertEqual(r.status_code, 200)
        self.web_apps.web_manager.sync_firewall.assert_awaited()

    def test_suspend_stops_and_admin_auto_approve(self) -> None:
        self.current = SimpleNamespace(id=19, role=UserRole.admin, name="Admin", is_superadmin=True)
        body = self.create().json()
        self.assertEqual(body["status"], STATUS_APPROVED)
        r = self.client.post(f"/admin/web-apps/{body['id']}/suspend", json={"note": "uji"})
        self.assertEqual(r.json()["status"], "suspended")
        self.web_apps.web_manager.stop_app.assert_awaited()


class SupervisorTests(_DbCase):
    def setUp(self) -> None:
        super().setUp()
        self.add_user(36, UserRole.mahasiswa, "mhs@unismuh.ac.id")
        p = patch.object(web_svc, "AsyncSessionLocal", self.sessions)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(web_svc, "event", lambda *a, **k: None)
        p.start()
        self.addCleanup(p.stop)
        self.mgr = web_svc.WebAppManager()

    def put(self, **kw) -> int:
        async def go() -> int:
            async with self.sessions() as s:
                app = _app(id=None, **kw)
                s.add(app)
                await s.commit()
                return app.id
        return asyncio.run(go())

    def get(self, app_id: int) -> WebApp:
        async def go():
            async with self.sessions() as s:
                return await s.get(WebApp, app_id)
        return asyncio.run(go())

    def test_expired_app_is_stopped_and_owner_notified(self) -> None:
        past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
        app_id = self.put(want_running=True, run_state=RUN_RUNNING, expires_at=past)

        async def go() -> None:
            with patch.object(self.mgr, "_containers",
                              AsyncMock(return_value={f"ch-web-{app_id}": "running"})), \
                 patch.object(self.mgr, "stop_app", AsyncMock()) as stop:
                await self.mgr.supervise()
                stop.assert_awaited()
        asyncio.run(go())
        self.assertEqual(self.get(app_id).status, STATUS_EXPIRED)
        web_svc.notify.assert_awaited()

    def test_crash_restart_then_give_up(self) -> None:
        app_id = self.put(want_running=True, run_state=RUN_RUNNING)

        async def go() -> None:
            deploy = AsyncMock()
            with patch.object(self.mgr, "_containers", AsyncMock(return_value={})), \
                 patch.object(self.mgr, "_deploy", deploy), \
                 patch.object(settings, "WEB_RESTART_MAX_PER_HOUR", 2):
                for _ in range(2):
                    await self.mgr.supervise()
                    await asyncio.gather(*self.mgr._tasks.values())
                self.assertEqual(deploy.await_count, 2)
                await self.mgr.supervise()
                self.assertEqual(deploy.await_count, 2, "batas restart per jam dihormati")
        asyncio.run(go())
        self.assertEqual(self.get(app_id).run_state, RUN_ERROR)

    def test_inactive_owner_or_unapproved_is_stopped(self) -> None:
        app_id = self.put(status=STATUS_PENDING, want_running=True)

        async def go() -> None:
            with patch.object(self.mgr, "_containers",
                              AsyncMock(return_value={f"ch-web-{app_id}": "running"})), \
                 patch.object(self.mgr, "stop_app", AsyncMock()) as stop:
                await self.mgr.supervise()
                stop.assert_awaited_once()
        asyncio.run(go())

    def test_deploy_refused_when_firewall_inactive(self) -> None:
        app_id = self.put(want_running=False)

        async def go() -> None:
            with patch.object(self.mgr, "sync_firewall", AsyncMock(return_value=False)), \
                 patch.object(web_svc, "_run", AsyncMock(return_value=(0, ""))) as run:
                await self.mgr._deploy(app_id, install=True, reason="uji")
                run.assert_not_awaited()
        asyncio.run(go())
        app = self.get(app_id)
        self.assertEqual(app.run_state, RUN_ERROR)
        self.assertIn("Penyaringan", app.last_error)


if __name__ == "__main__":
    unittest.main()
