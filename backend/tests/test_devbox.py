import asyncio
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase, main, skipUnless
from unittest.mock import AsyncMock, Mock, patch

from app.core.config import settings
from app.services import devbox
from app.services import gpu as gpu_svc


class DevboxGpuMetricsTests(TestCase):
    def setUp(self) -> None:
        self.nvml = Mock()
        self.nvml.nvmlDeviceGetComputeRunningProcesses_v3.return_value = []
        self.nvml.nvmlDeviceGetGraphicsRunningProcesses_v3.return_value = []
        self.nvml.nvmlDeviceGetProcessUtilization.return_value = []
        override = patch.object(gpu_svc, "_try_nvml", return_value=self.nvml)
        override.start()
        self.addCleanup(override.stop)
        clock = patch.object(gpu_svc.time, "time", return_value=100)
        clock.start()
        self.addCleanup(clock.stop)

    def test_idle_gpu_is_measured_zero_and_other_users_are_excluded(self) -> None:
        self.nvml.nvmlDeviceGetComputeRunningProcesses_v3.return_value = [
            SimpleNamespace(pid=999, usedGpuMemory=8192 * 1024**2),
        ]
        self.assertEqual(gpu_svc.process_gpu_metrics(0, {42, 43}), (0.0, 0.0))
        self.nvml.nvmlDeviceGetUtilizationRates.assert_not_called()

    def test_own_memory_is_deduplicated_and_utilization_uses_latest_own_sample(self) -> None:
        process = SimpleNamespace(pid=42, usedGpuMemory=128 * 1024**2)
        self.nvml.nvmlDeviceGetComputeRunningProcesses_v3.return_value = [process]
        self.nvml.nvmlDeviceGetGraphicsRunningProcesses_v3.return_value = [process]
        self.nvml.nvmlDeviceGetProcessUtilization.return_value = [
            SimpleNamespace(pid=42, timeStamp=96_000_000, smUtil=80),
            SimpleNamespace(pid=42, timeStamp=99_000_000, smUtil=12),
            SimpleNamespace(pid=999, timeStamp=99_000_000, smUtil=100),
        ]
        self.assertEqual(gpu_svc.process_gpu_metrics(0, {42, 43}), (128.0, 12.0))

    def test_nvml_or_pid_failure_is_not_zero(self) -> None:
        with patch.object(gpu_svc, "_try_nvml", return_value=False):
            self.assertEqual(gpu_svc.process_gpu_metrics(0, {42}), (None, None))
        self.assertEqual(gpu_svc.process_gpu_metrics(0, set()), (None, None))
        self.nvml.nvmlDeviceGetHandleByIndex.side_effect = RuntimeError("GPU unavailable")
        self.assertEqual(gpu_svc.process_gpu_metrics(0, {42}), (None, None))

    def test_unsupported_or_stale_utilization_remains_unknown(self) -> None:
        self.nvml.nvmlDeviceGetComputeRunningProcesses_v3.return_value = [
            SimpleNamespace(pid=42, usedGpuMemory=64 * 1024**2),
        ]
        self.nvml.nvmlDeviceGetProcessUtilization.side_effect = RuntimeError("Not supported")
        self.assertEqual(gpu_svc.process_gpu_metrics(0, {42}), (64.0, None))
        self.nvml.nvmlDeviceGetProcessUtilization.side_effect = None
        self.nvml.nvmlDeviceGetProcessUtilization.return_value = [
            SimpleNamespace(pid=42, timeStamp=10_000_000, smUtil=99),
        ]
        self.assertEqual(gpu_svc.process_gpu_metrics(0, {42}), (64.0, None))

    def test_unavailable_memory_is_not_an_enormous_allocation(self) -> None:
        self.nvml.nvmlDeviceGetComputeRunningProcesses_v3.return_value = [
            SimpleNamespace(pid=42, usedGpuMemory=2**64 - 1),
        ]
        self.assertEqual(gpu_svc.process_gpu_metrics(0, {42}), (None, None))


class DevboxResourceMetricsTests(IsolatedAsyncioTestCase):
    def test_container_stats_units_zero_and_unknown(self) -> None:
        self.assertEqual(devbox._parse_container_metrics({"CPUPerc": "114.25%", "MemUsage": "1.5GiB / 32GiB"}), {
            "cpu_percent": 114.25, "memory_used_mb": 1536.0, "memory_total_mb": 32768.0,
        })
        self.assertEqual(devbox._parse_container_metrics({"CPUPerc": "0.00%", "MemUsage": "0B / 512MiB"}), {
            "cpu_percent": 0.0, "memory_used_mb": 0.0, "memory_total_mb": 512.0,
        })
        self.assertEqual(devbox._parse_container_metrics({"CPUPerc": "NaN%", "MemUsage": "--"}), {
            "cpu_percent": None, "memory_used_mb": None, "memory_total_mb": None,
        })

    async def test_only_requested_containers_are_sampled(self) -> None:
        output = '\n'.join([
            '{"Name":"ch-devbox-24","CPUPerc":"0.0%","MemUsage":"672MiB / 32GiB"}',
            '{"Name":"other-container","CPUPerc":"99%","MemUsage":"1GiB / 2GiB"}',
            'not json',
        ])
        with patch.object(devbox, "_run", AsyncMock(return_value=(0, output))):
            result = await devbox.DevboxManager()._resource_stats(["ch-devbox-24"])
        self.assertEqual(list(result), ["ch-devbox-24"])
        self.assertEqual(result["ch-devbox-24"]["memory_used_mb"], 672.0)
        with patch.object(devbox, "_run", AsyncMock(return_value=(1, "unavailable"))):
            self.assertEqual(await devbox.DevboxManager()._resource_stats(["ch-devbox-24"]), {})

    async def test_docker_exec_pids_are_included_without_global_gpu_usage(self) -> None:
        manager = devbox.DevboxManager()
        box = devbox.Devbox(user_id=24, gpu_index=1, job_id=1186, state=devbox.STATE_RUNNING)
        manager._boxes[24] = box
        with (
            patch.object(devbox, "_run", AsyncMock(return_value=(0, "PID\n42\n99\n"))),
            patch.object(gpu_svc, "process_gpu_metrics", return_value=(128.0, 0.0)) as read_gpu,
            patch.object(devbox, "_record_devbox_sample", AsyncMock()) as record,
            patch.object(devbox.reservations, "update_usage") as usage,
        ):
            await manager._sample_resources([box], {box.container: {"cpu_percent": 2.0, "memory_used_mb": 672.0}})
        read_gpu.assert_called_once_with(1, {42, 99})
        self.assertEqual(record.await_args.args[1]["gpu_util_percent"], 0.0)
        usage.assert_called_once_with("devbox:24", 128.0)

    async def test_samples_update_peaks_and_average_including_zero(self) -> None:
        box = devbox.Devbox(user_id=24, gpu_index=0, job_id=1186)
        job = SimpleNamespace(id=1186, user_id=24, status=devbox.JobStatus.running,
                              peak_ram_mb=None, peak_cpu_percent=None, peak_vram_mb=None,
                              avg_gpu_util_percent=None, gpu_util_sample_count=0)
        session = SimpleNamespace(get=AsyncMock(return_value=job), add=Mock(), commit=AsyncMock())
        context = AsyncMock()
        context.__aenter__.return_value = session
        with patch.object(devbox, "AsyncSessionLocal", return_value=context):
            await devbox._record_devbox_sample(box, {"cpu_percent": 10.0, "memory_used_mb": 672.0, "gpu_mem_used_mb": 0.0, "gpu_util_percent": 0.0})
            self.assertEqual((job.peak_vram_mb, job.avg_gpu_util_percent), (0.0, 0.0))
            await devbox._record_devbox_sample(box, {"cpu_percent": 0.0, "memory_used_mb": 400.0, "gpu_mem_used_mb": 32.0, "gpu_util_percent": 20.0})
            await devbox._record_devbox_sample(box, {"cpu_percent": 1.0, "memory_used_mb": 500.0, "gpu_util_percent": None})
        self.assertEqual((job.peak_ram_mb, job.peak_vram_mb, job.peak_cpu_percent), (672.0, 32.0, 10.0))
        self.assertEqual((job.avg_gpu_util_percent, job.gpu_util_sample_count), (10.0, 2))
        self.assertEqual(session.add.call_count, 3)
        self.assertIn("gpu_util_percent", session.add.call_args.args[0].unavailable_metrics)

    async def test_finished_or_wrong_owner_job_is_not_written(self) -> None:
        box = devbox.Devbox(user_id=24, gpu_index=0, job_id=1186)
        for job in (
            None,
            SimpleNamespace(status=devbox.JobStatus.succeeded, user_id=24),
            SimpleNamespace(status=devbox.JobStatus.running, user_id=25),
        ):
            session = SimpleNamespace(get=AsyncMock(return_value=job), add=Mock(), commit=AsyncMock())
            context = AsyncMock()
            context.__aenter__.return_value = session
            with patch.object(devbox, "AsyncSessionLocal", return_value=context):
                await devbox._record_devbox_sample(box, {"cpu_percent": 0.0})
            session.add.assert_not_called()
            session.commit.assert_not_awaited()

    def test_unknown_sample_is_null_in_api_but_real_zero_is_preserved(self) -> None:
        from app.schemas.monitoring import ResourceSampleOut

        sample = ResourceSampleOut.model_validate({
            "id": 1, "ts": "2026-09-24T12:00:00Z", "scope": "job", "job_id": 1186,
            "cpu_percent": 0, "memory_used_mb": 672, "memory_total_mb": 32768,
            "gpu_index": 0, "gpu_util_percent": 0, "gpu_mem_used_mb": 0,
            "gpu_mem_total_mb": 0, "gpu_temperature_c": 0, "gpu_power_w": 0,
            "unavailable_metrics": ["gpu_util_percent", "gpu_power_w"],
        })
        self.assertEqual(sample.cpu_percent, 0.0)
        self.assertEqual(sample.gpu_mem_used_mb, 0.0)
        self.assertIsNone(sample.gpu_util_percent)
        self.assertIsNone(sample.gpu_power_w)


class DevboxMetricsDatabaseTests(IsolatedAsyncioTestCase):
    def test_additive_migration_preserves_existing_jobs_and_samples(self) -> None:
        from sqlalchemy import Column, MetaData, Table, create_engine, text
        from sqlalchemy.dialects import postgresql
        from app.core.schema_sync import _column_ddl, sync_additive_schema

        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        legacy = MetaData()
        omitted = {"gpu_util_sample_count", "unavailable_metrics"}
        for original in (devbox.Job.__table__, devbox.ResourceSample.__table__):
            Table(original.name, legacy, *[
                Column(column.name, column.type, primary_key=column.primary_key, nullable=True)
                for column in original.columns if column.name not in omitted
            ])
        with engine.begin() as connection:
            legacy.create_all(connection)
            connection.execute(text("INSERT INTO jobs (id) VALUES (1186)"))
            connection.execute(text("INSERT INTO resource_samples (id, job_id) VALUES (1, 1186)"))
            applied = sync_additive_schema(connection, devbox.Job.metadata)
            self.assertEqual(set(applied), {"jobs.gpu_util_sample_count", "resource_samples.unavailable_metrics"})
            self.assertEqual(connection.execute(text("SELECT id, gpu_util_sample_count FROM jobs")).one(), (1186, 0))
            self.assertEqual(connection.execute(text("SELECT id, job_id, unavailable_metrics FROM resource_samples")).one(), (1, 1186, None))
            self.assertEqual(sync_additive_schema(connection, devbox.Job.metadata), [])
        self.assertIn("DEFAULT 0 NOT NULL", _column_ddl(devbox.Job.__table__.c.gpu_util_sample_count, postgresql.dialect()))
        self.assertIn("JSON", _column_ddl(devbox.ResourceSample.__table__.c.unavailable_metrics, postgresql.dialect()))

    async def test_samples_history_peaks_average_and_latest_report_survive_adoption(self) -> None:
        from sqlalchemy import func, select
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from app.models.user import UserRole
        from app.schemas.monitoring import ResourceSampleOut
        from app.schemas.report import RunningJob
        from app.services.report import _running_job_metrics

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as connection:
            await connection.run_sync(lambda connection: devbox.Job.metadata.create_all(
                connection, tables=[devbox.User.__table__, devbox.Job.__table__, devbox.ResourceSample.__table__],
            ))
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as session:
            session.add(devbox.User(id=24, name="QA", email="qa@local.invalid", hashed_password="unused", role=UserRole.dosen))
            session.add(devbox.Job(id=1186, user_id=24, name="Devbox VS Code", status=devbox.JobStatus.running))
            await session.commit()

        with patch.object(devbox, "AsyncSessionLocal", sessions):
            await devbox._record_devbox_sample(
                devbox.Devbox(user_id=24, gpu_index=0, job_id=1186),
                {"cpu_percent": 2.0, "memory_used_mb": 672.0, "gpu_mem_used_mb": 0.0, "gpu_util_percent": 0.0},
            )
            await devbox._record_devbox_sample(
                devbox.Devbox(user_id=24, gpu_index=0, job_id=1186),
                {"cpu_percent": 4.0, "memory_used_mb": 512.0, "gpu_mem_used_mb": 128.0, "gpu_util_percent": 20.0},
            )
            await devbox._record_devbox_sample(
                devbox.Devbox(user_id=24, gpu_index=0, job_id=1186),
                {"cpu_percent": 0.0, "memory_used_mb": 256.0, "gpu_mem_used_mb": 64.0, "gpu_util_percent": None},
            )

        async with sessions() as session:
            job = await session.get(devbox.Job, 1186)
            self.assertEqual((job.peak_ram_mb, job.peak_vram_mb, job.peak_cpu_percent), (672.0, 128.0, 4.0))
            self.assertEqual((job.avg_gpu_util_percent, job.gpu_util_sample_count), (10.0, 2))
            self.assertEqual(await session.scalar(select(func.count()).select_from(devbox.ResourceSample)), 3)
            now = devbox.dt.datetime.now(devbox.dt.timezone.utc)
            metrics = await _running_job_metrics(session, [1186], now)
            latest = metrics[1186]["resource_sample"]
            self.assertEqual((latest["cpu_percent"], latest["memory_used_mb"], latest["gpu_mem_used_mb"]), (0.0, 256.0, 64.0))
            self.assertIsNone(latest["gpu_util_percent"])
            self.assertFalse(metrics[1186]["metrics_stale"])
            output = RunningJob.model_validate({
                "id": 1186, "name": job.name, "owner_name": "QA", "owner_email": "qa@local.invalid",
                "role": "dosen", "gpu_index": 0, "pid": None, "source_type": "paste",
                "runtime_seconds": 120, "peak_ram_mb": job.peak_ram_mb, "peak_vram_mb": job.peak_vram_mb,
                "avg_gpu_util_percent": job.avg_gpu_util_percent, "started_at": None,
                "is_devbox": True, **metrics[1186],
            })
            self.assertEqual(output.resource_sample["memory_used_mb"], 256.0)
            old = await _running_job_metrics(session, [1186], now + devbox.dt.timedelta(hours=1))
            self.assertTrue(old[1186]["metrics_stale"])
            history = (await session.scalars(select(devbox.ResourceSample).order_by(devbox.ResourceSample.id))).all()
            self.assertEqual([ResourceSampleOut.model_validate(sample).gpu_util_percent for sample in history], [0.0, 20.0, None])


def connection_event(connection_id: str, message: str) -> str:
    return f"2026-09-20 00:00:00.000 [info] [<unknown>][{connection_id}][ManagementConnection] {message}\n"


class ConnectedClientsTests(TestCase):
    def test_graceful_disconnect(self) -> None:
        lines = [connection_event("client-a", "New connection established.")]
        self.assertEqual(devbox._connected_clients(lines), 1)
        lines.append(connection_event(
            "client-a",
            "The client has disconnected gracefully, so the connection will be disposed.",
        ))
        self.assertEqual(devbox._connected_clients(lines), 0)

    def test_network_disconnect_and_reconnect(self) -> None:
        lines = [
            connection_event("client-a", "New connection established."),
            connection_event(
                "client-a",
                "The client has disconnected, will wait for reconnection 3h before disposing...",
            ),
        ]
        self.assertEqual(devbox._connected_clients(lines), 0)
        lines.append(connection_event("client-a", "The client has reconnected."))
        self.assertEqual(devbox._connected_clients(lines), 1)

    def test_other_window_remains_connected(self) -> None:
        lines = [
            connection_event("client-a", "New connection established."),
            connection_event("client-b", "New connection established."),
            connection_event(
                "client-a",
                "The client has disconnected gracefully, so the connection will be disposed.",
            ),
            connection_event(
                "client-a",
                "The reconnection short grace time of 5m has expired, so the connection will be disposed.",
            ),
        ]
        self.assertEqual(devbox._connected_clients(lines), 1)

    def test_missing_or_unknown_events_are_not_a_disconnect(self) -> None:
        self.assertIsNone(devbox._connected_clients([]))
        self.assertIsNone(devbox._connected_clients([
            "[ExtensionHostConnection] New connection established.",
            connection_event("client-a", "Unknown future event."),
        ]))


class ConnectionLogTests(TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        override = patch.object(settings, "DEVBOX_HOME_ROOT", str(self.root))
        override.start()
        self.addCleanup(override.stop)
        self.logs = self.root / "24" / "server" / "data" / "logs"

    def write_log(self, folder: str, text: str, name: str = "remoteagent.log") -> Path:
        target = self.logs / folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def test_old_container_log_is_ignored(self) -> None:
        target = self.write_log("20260919T100000", connection_event(
            "client-a", "The client has disconnected gracefully, so the connection will be disposed.",
        ))
        os.utime(target, (10, 10))
        self.assertIsNone(devbox._read_client_connection(24, 20))

    def test_latest_server_log_and_rotations(self) -> None:
        self.write_log("20260919T100000", connection_event("old-client", "New connection established."))
        self.write_log("20260920T100000", connection_event("client-a", "New connection established."), "remoteagent.1.log")
        self.write_log("20260920T100000", connection_event("client-b", "New connection established.") + connection_event(
            "client-b", "The client has disconnected gracefully, so the connection will be disposed.",
        ))
        self.assertTrue(devbox._read_client_connection(24, 0))
        self.write_log("20260920T100000", connection_event(
            "client-a", "The client has disconnected gracefully, so the connection will be disposed.",
        ))
        self.assertFalse(devbox._read_client_connection(24, 0))

    def test_missing_or_unreadable_log_is_unknown(self) -> None:
        self.assertIsNone(devbox._read_client_connection(24, 0))
        self.write_log("20260920T100000", connection_event("client-a", "New connection established."))
        with patch.object(Path, "open", side_effect=PermissionError("unreadable")):
            self.assertIsNone(devbox._read_client_connection(24, 0))

    def test_web_server_log_counts_too(self) -> None:
        """Jalur browser (server-web) & tunnel (server) dijumlahkan: satu masih
        tersambung di mana pun = devbox tidak dianggap terputus."""
        web = self.root / "24" / "server-web" / "data" / "logs" / "20260921T100000" / "remoteagent.log"
        web.parent.mkdir(parents=True)
        web.write_text(connection_event("browser", "New connection established."), encoding="utf-8")
        self.assertTrue(devbox._read_client_connection(24, 0))
        self.write_log("20260921T090000", connection_event("desktop", "New connection established.")
                       + connection_event("desktop", "The client has disconnected, will wait for reconnection 3h before disposing..."))
        self.assertTrue(devbox._read_client_connection(24, 0))
        web.write_text(
            connection_event("browser", "New connection established.")
            + connection_event("browser", "The client has disconnected gracefully, so the connection will be disposed."),
            encoding="utf-8",
        )
        self.assertFalse(devbox._read_client_connection(24, 0))


class WebAccessTests(TestCase):
    """Tiket sekali-pakai -> cookie sesi IDE; hanya pemilik; header proxy bersih."""

    def setUp(self) -> None:
        from app.api.routers import devbox_web

        self.web = devbox_web
        devbox_web._used_tickets.clear()

    def test_ticket_is_single_use_and_owner_bound(self) -> None:
        ticket = self.web.make_ticket(24, "sid-24")
        self.assertIsNone(self.web.consume_ticket(ticket, 25), "tiket user lain harus ditolak")
        claims = self.web.consume_ticket(ticket, 24)
        self.assertEqual((claims["uid"], claims["sid"]), (24, "sid-24"))
        self.assertIsNone(self.web.consume_ticket(ticket, 24), "tiket tidak boleh dipakai dua kali")

    def test_session_cookie_is_not_a_ticket_and_vice_versa(self) -> None:
        cookie = self.web.make_session_cookie(24, "sid-24")
        self.assertEqual(self.web.verify_session_cookie(cookie, 24)["uid"], 24)
        self.assertIsNone(self.web.verify_session_cookie(cookie, 25))
        self.assertIsNone(self.web.consume_ticket(cookie, 24), "cookie sesi bukan tiket")
        self.assertIsNone(self.web.verify_session_cookie(self.web.make_ticket(24, "s"), 24))
        self.assertIsNone(self.web.verify_session_cookie("bukan.jwt.sah", 24))
        with patch.object(settings, "SECRET_KEY", "kunci-lain"):
            self.assertIsNone(self.web.verify_session_cookie(cookie, 24), "tanda tangan salah")

    def test_upstream_headers_strip_hop_by_hop_and_swap_cookies(self) -> None:
        out = dict(self.web.build_upstream_headers(
            [("Host", "computehub.lab"), ("Connection", "keep-alive"), ("Upgrade", "websocket"),
             ("Cookie", "ch_devbox_web=rahasia; vscode-tkn=basi; lain=1"), ("Accept", "*/*")],
            token="TOKEN", host="computehub.lab", scheme="https", client_ip="xx.xx.xx.xx",
        ))
        self.assertNotIn("Host", out)
        self.assertNotIn("Connection", out)
        self.assertNotIn("Upgrade", out)
        self.assertEqual(out["cookie"], "lain=1; vscode-tkn=TOKEN")
        self.assertEqual(out["x-forwarded-proto"], "https")
        self.assertEqual(out["Accept"], "*/*")

    def test_workbench_html_disables_workspace_trust(self) -> None:
        html = (b'<meta id="vscode-workbench-web-configuration" data-settings="{&quot;a&quot;:1,'
                b'&quot;enableWorkspaceTrust&quot;:true,&quot;b&quot;:true}">')
        out = self.web.disable_workspace_trust(html)
        self.assertIn(b"&quot;enableWorkspaceTrust&quot;:false", out)
        self.assertIn(b"&quot;b&quot;:true", out)
        self.assertEqual(self.web.disable_workspace_trust(b"<p>lain</p>"), b"<p>lain</p>")

    def test_response_headers_drop_upstream_token_cookie(self) -> None:
        import httpx

        headers = httpx.Headers([
            ("set-cookie", "vscode-tkn=TOKEN; Max-Age=604800; SameSite=Lax"),
            ("set-cookie", "vscode-cli-secret-half=abc; HttpOnly; Path=/"),
            ("transfer-encoding", "chunked"), ("content-type", "text/html"),
        ])
        out = self.web.filter_response_headers(headers)
        self.assertEqual([v for k, v in out if k == "set-cookie"], ["vscode-cli-secret-half=abc; HttpOnly; Path=/"])
        self.assertNotIn("transfer-encoding", [k for k, _ in out])
        self.assertIn(("content-type", "text/html"), out)

    def test_web_base_path_and_cookie_path(self) -> None:
        self.assertEqual(devbox.web_base_path(19), "/devbox-ide/19/")
        self.assertEqual(self.web.cookie_path(19), "/devbox-ide/19")
        with patch.object(settings, "DEVBOX_WEB_PATH", "ide/"):
            self.assertEqual(devbox.web_base_path(7), "/ide/7/")


class WebTokenTests(TestCase):
    def test_token_file_is_reused_and_private(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            first = devbox._ensure_web_token(home)
            self.assertGreaterEqual(len(first), 32)
            self.assertEqual(oct((home / "web.token").stat().st_mode & 0o777), "0o600")
            self.assertEqual(devbox._ensure_web_token(home), first, "token tetap setelah backend restart")
            (home / "web.token").write_text("pendek", encoding="utf-8")
            self.assertNotEqual(devbox._ensure_web_token(home), "pendek", "token tak sah diganti")

    def test_pid_server_tunnel_basi_dibersihkan(self) -> None:
        """Container dibuat ulang -> pid.txt lama menunjuk proses hantu; klien VS Code
        dilempar ke sana dan gagal "Connection closed". Harus disapu sebelum tunnel start."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            srv = home / "cli" / "servers" / "Stable-abc123"
            srv.mkdir(parents=True)
            (srv / "pid.txt").write_text("240")
            (srv / "log.txt").write_text("lama")
            (srv / "server").mkdir()  # bundle server harus TETAP (720 MB, jangan diunduh ulang)
            (home / "cli" / "servers" / ".locks").mkdir()
            (home / "cli" / "servers" / "lru.json").write_text("{}")

            self.assertEqual(devbox._sapu_pid_server_basi(home), 2)
            self.assertFalse((srv / "pid.txt").exists())
            self.assertFalse((srv / "log.txt").exists())
            self.assertTrue((srv / "server").is_dir(), "bundle server tidak boleh ikut terhapus")
            self.assertTrue((home / "cli" / "servers" / "lru.json").exists())
            self.assertEqual(devbox._sapu_pid_server_basi(home), 0, "idempoten")
        self.assertEqual(devbox._sapu_pid_server_basi(Path(tmp) / "tidak-ada"), 0)


class DesktopSetupTests(TestCase):
    """Kunci SSH + pemasang sekali-klik (user tidak menyentuh konfigurasi apa pun)."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        override = patch.object(settings, "DEVBOX_HOME_ROOT", temporary.name)
        override.start()
        self.addCleanup(override.stop)
        self.uid = 4242

    def test_key_is_private_and_rotation_revokes_old(self) -> None:
        from app.services import devbox_keys

        priv1, pub1 = devbox_keys.generate(self.uid)
        self.assertTrue(priv1.startswith("-----BEGIN OPENSSH PRIVATE KEY-----"))
        self.assertTrue(pub1.startswith("ssh-ed25519 "))
        self.assertEqual(
            oct(devbox_keys.private_path(self.uid).stat().st_mode & 0o777), "0o600"
        )
        self.assertEqual(devbox_keys.ensure(self.uid), pub1, "kunci yang ada dipakai ulang")
        priv2, pub2 = devbox_keys.generate(self.uid)
        self.assertNotEqual(priv1, priv2)
        self.assertNotEqual(pub1, pub2)
        self.assertEqual(
            devbox_keys.public_path(self.uid).read_text().strip(), pub2,
            "hanya kunci terbaru yang tersimpan -> laptop lama kehilangan akses",
        )

    def test_sshd_config_menolak_password_dan_root(self) -> None:
        home = devbox.home_dir(self.uid)
        home.mkdir(parents=True, exist_ok=True)
        devbox._prepare_ssh(self.uid, home, 1015, 1015, "CH-uji")
        conf = (home / "ssh" / "sshd_config").read_text()
        for wajib in (
            "PasswordAuthentication no",
            "PermitRootLogin no",
            "UsePAM no",
            "AuthorizedKeysFile /home/dev/ssh/authorized_keys",
            "SetEnv HOME=/CH-uji",
        ):
            self.assertIn(wajib, conf)
        auth = home / "ssh" / "authorized_keys"
        self.assertEqual(oct(auth.stat().st_mode & 0o777), "0o600")
        self.assertTrue(auth.read_text().startswith("ssh-ed25519 "))
        self.assertTrue((home / "ssh" / "ssh_host_ed25519_key").is_file())
        # Dipanggil ulang (rotasi kunci): host key TIDAK berubah supaya klien tidak
        # menuduh server berganti identitas.
        sidik = (home / "ssh" / "ssh_host_ed25519_key").read_bytes()
        devbox._prepare_ssh(self.uid, home, 1015, 1015, "CH-uji")
        self.assertEqual((home / "ssh" / "ssh_host_ed25519_key").read_bytes(), sidik)

    def test_pemasang_memuat_kunci_config_dan_proxy(self) -> None:
        from app.services import devbox_keys, devbox_setup

        priv, _ = devbox_keys.generate(self.uid)
        alias = devbox.ssh_host_alias(self.uid)
        for teks, penanda in (
            (devbox_setup.build_windows(self.uid, alias, priv, "TOK", "CH-uji"), "powershell"),
            (devbox_setup.build_unix(self.uid, alias, priv, "TOK", "CH-uji"), "python3"),
        ):
            self.assertIn(priv.strip().splitlines()[1], teks, "kunci privat ikut dalam pemasang")
            self.assertIn(f"Host {alias}", teks)
            self.assertIn("IdentitiesOnly yes", teks)
            self.assertIn("ProxyCommand", teks)
            self.assertIn("TOK", teks)
            self.assertIn(penanda, teks.lower())
            self.assertIn("ComputeHub devbox", teks, "blok config ditandai -> aman ditulis ulang")
            self.assertNotIn("devbox-ide", teks, "pemasang hanya untuk jalur SSH")
        # Pemasang Windows harus siap dobel-klik: dibungkus batch & ASCII murni.
        win = devbox_setup.build_windows(self.uid, alias, priv, "TOK", "CH-uji")
        self.assertTrue(win.startswith("@echo off"))
        self.assertIn("#PSSTART", win)
        self.assertTrue(win.isascii(), "cmd.exe tidak bisa diandalkan membaca non-ASCII")
        # Platform host diset -> VS Code tidak menanyakan Linux/Windows saat connect.
        self.assertIn("remote.SSH.remotePlatform", win)
        unix = devbox_setup.build_unix(self.uid, alias, priv, "TOK", "CH-uji")
        self.assertIn("devbox_vscode_platform.py", unix)

    def test_token_ssh_terikat_pemilik_dan_kunci(self) -> None:
        from app.api.routers import devbox_ssh
        from app.services import devbox_keys

        devbox_keys.generate(self.uid)
        token = devbox_ssh.make_token(self.uid, devbox_keys.fingerprint(self.uid))
        self.assertIsNotNone(devbox_ssh.verify_token(token, self.uid))
        self.assertIsNone(devbox_ssh.verify_token(token, self.uid + 1), "milik user lain")
        self.assertIsNone(devbox_ssh.verify_token("bukan.jwt", self.uid))
        with patch.object(settings, "SECRET_KEY", "kunci-lain"):
            self.assertIsNone(devbox_ssh.verify_token(token, self.uid), "tanda tangan salah")
        devbox_keys.generate(self.uid)  # "laptop hilang" -> kunci & token lama dicabut
        self.assertIsNone(devbox_ssh.verify_token(token, self.uid), "token lama harus mati")


class DisconnectReaperTests(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.manager = devbox.DevboxManager()
        self.box = devbox.Devbox(user_id=24, gpu_index=0, state=devbox.STATE_RUNNING)
        self.manager._boxes[24] = self.box
        self.manager._stop_and_notify = AsyncMock()
        # Izin admin dibaca dari DB tiap siklus reaper; tes ini tanpa izin.
        self.manager._read_holds = AsyncMock(return_value={})
        override = patch.object(settings, "DEVBOX_DISCONNECT_TIMEOUT_SECONDS", 120)
        override.start()
        self.addCleanup(override.stop)
        audit = patch.object(devbox, "_audit")
        audit.start()
        self.addCleanup(audit.stop)

    async def test_docker_nanosecond_timestamp_is_supported(self) -> None:
        stamp = "2026-09-19T09:13:39.762603759Z\n"
        with (
            patch.object(devbox, "_run", AsyncMock(return_value=(0, stamp))),
            patch.object(devbox, "_read_client_connection", return_value=True) as read_connection,
        ):
            self.assertTrue(await self.manager._client_connected(self.box))
            read_connection.assert_called_once()

    async def test_sesi_ssh_aktif_menahan_penghentian(self) -> None:
        """Remote-SSH tidak menulis remoteagent.log yang dibaca reaper; tanpa hitungan
        sesi proxy, devbox milik pemakai VS Code Desktop akan dimatikan saat bekerja."""
        devbox.ssh_session_open(self.box.user_id)
        self.addCleanup(devbox.ssh_session_close, self.box.user_id)
        with (
            patch.object(devbox, "_run", AsyncMock(return_value=(0, "x"))) as run,
            patch.object(devbox, "_read_client_connection", return_value=False) as read_connection,
        ):
            self.assertTrue(await self.manager._client_connected(self.box))
            read_connection.assert_not_called()
            run.assert_not_called()

        devbox.ssh_session_close(self.box.user_id)
        self.assertEqual(devbox.ssh_sessions(self.box.user_id), 0)
        stamp = "2026-09-19T09:13:39.762603759Z\n"
        with (
            patch.object(devbox, "_run", AsyncMock(return_value=(0, stamp))),
            patch.object(devbox, "_read_client_connection", return_value=False),
        ):
            self.assertFalse(await self.manager._client_connected(self.box))

    async def test_stop_only_after_grace(self) -> None:
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 100))
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 219))
        self.assertTrue(await self.manager._reap_disconnected(self.box, False, 220))
        self.manager._stop_and_notify.assert_awaited_once()
        self.assertIn("koneksi VS Code terputus", self.manager._stop_and_notify.call_args.args[1])

    async def test_reconnect_cancels_countdown(self) -> None:
        await self.manager._reap_disconnected(self.box, False, 100)
        self.assertFalse(await self.manager._reap_disconnected(self.box, True, 219))
        self.assertIsNone(self.box._disconnected_at)
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 220))
        self.manager._stop_and_notify.assert_not_awaited()

    async def test_unknown_state_never_causes_shutdown(self) -> None:
        await self.manager._reap_disconnected(self.box, False, 100)
        self.assertFalse(await self.manager._reap_disconnected(self.box, None, 300))
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 301))
        self.manager._stop_and_notify.assert_not_awaited()

    async def test_disabled_setting(self) -> None:
        with patch.object(settings, "DEVBOX_DISCONNECT_TIMEOUT_SECONDS", 0):
            await self.manager._reap_disconnected(self.box, False, 100)
            self.assertFalse(await self.manager._reap_disconnected(self.box, False, 1000))
        self.manager._stop_and_notify.assert_not_awaited()

    async def test_pemilik_online_menahan_hitung_mundur(self) -> None:
        """26 Nov 2026: devbox #57 dimatikan saat pemiliknya sedang login GitHub di
        halaman Devbox. Selama ComputeHub terbuka, putus koneksi tidak menghitung mundur."""
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 100, online=True))
        self.assertTrue(self.box._disconnect_held)
        self.assertIsNone(self.box._disconnected_at)
        self.assertTrue(self.box.info()["disconnect_held_online"])
        self.assertIsNone(self.box.info()["disconnect_remaining_seconds"])
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 5000, online=True))
        self.manager._stop_and_notify.assert_not_awaited()

        # ComputeHub ditutup -> hitung mundur penuh dimulai sejak saat itu.
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 6000))
        self.assertFalse(self.box._disconnect_held)
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 6119))
        self.assertTrue(await self.manager._reap_disconnected(self.box, False, 6120))
        self.manager._stop_and_notify.assert_awaited_once()

    async def test_tersambung_lagi_melepas_penahan(self) -> None:
        await self.manager._reap_disconnected(self.box, False, 100, online=True)
        self.assertFalse(await self.manager._reap_disconnected(self.box, True, 200))
        self.assertFalse(self.box._disconnect_held)
        self.assertFalse(self.box.info()["disconnect_held_online"])

    def test_heartbeat_baru_terlihat(self) -> None:
        now = devbox.dt.datetime(2026, 11, 26, 12, 0, tzinfo=devbox.dt.timezone.utc)
        self.assertTrue(devbox._baru_terlihat(now - devbox.dt.timedelta(seconds=60), 180, now))
        self.assertTrue(devbox._baru_terlihat(
            (now - devbox.dt.timedelta(seconds=60)).replace(tzinfo=None), 180, now), "naif = UTC")
        self.assertFalse(devbox._baru_terlihat(now - devbox.dt.timedelta(seconds=181), 180, now))
        self.assertFalse(devbox._baru_terlihat(None, 180, now))
        self.assertFalse(devbox._baru_terlihat(now, 0, now))

    async def test_penahan_online_nonaktif_tanpa_membaca_db(self) -> None:
        with (
            patch.object(settings, "DEVBOX_DISCONNECT_ONLINE_GRACE_SECONDS", 0),
            patch.object(devbox, "AsyncSessionLocal") as sesi,
        ):
            self.assertFalse(await self.manager._owner_online(24))
            sesi.assert_not_called()

    async def test_reaper_menahan_saat_pemilik_online(self) -> None:
        self.box.client_connected = False
        self.box._disconnected_at = 100
        with (
            patch.object(devbox.asyncio, "sleep", AsyncMock(side_effect=[None, asyncio.CancelledError()])),
            patch.object(devbox.time, "time", return_value=220),
            patch.object(self.manager, "_resource_stats", AsyncMock(return_value={})),
            patch.object(self.manager, "_sample_resources", AsyncMock()),
            patch.object(self.manager, "_gpu_busy", AsyncMock(return_value=False)),
            patch.object(self.manager, "_is_container_running", AsyncMock(return_value=True)),
            patch.object(self.manager, "_client_connected", AsyncMock(return_value=False)),
            patch.object(self.manager, "_owner_online", AsyncMock(return_value=True)) as online,
            patch.object(devbox, "_adopt_jobs", AsyncMock()),
            patch.object(self.manager, "_sweep_stale", AsyncMock()),
        ):
            await self.manager._reap_loop()
        online.assert_awaited_once_with(24)
        self.manager._stop_and_notify.assert_not_awaited()
        self.assertTrue(self.box._disconnect_held)

    async def test_reaper_stops_despite_busy_cpu_and_gpu(self) -> None:
        self.box.client_connected = False
        self.box._disconnected_at = 100
        with (
            patch.object(devbox.asyncio, "sleep", AsyncMock(side_effect=[None, asyncio.CancelledError()])),
            patch.object(devbox.time, "time", return_value=220),
            patch.object(self.manager, "_resource_stats", AsyncMock(return_value={self.box.container: {"cpu_percent": 99.0}})),
            patch.object(self.manager, "_gpu_busy", AsyncMock(return_value=True)),
            patch.object(self.manager, "_quota_habis", AsyncMock(return_value=False)),
            patch.object(self.manager, "_is_container_running", AsyncMock(return_value=True)),
            patch.object(self.manager, "_client_connected", AsyncMock(return_value=False)),
            patch.object(self.manager, "_owner_online", AsyncMock(return_value=False)),
            patch.object(devbox, "_adopt_jobs", AsyncMock()),
            patch.object(self.manager, "_sweep_stale", AsyncMock()),
        ):
            await self.manager._reap_loop()
        self.manager._stop_and_notify.assert_awaited_once()

    async def test_failed_docker_stop_keeps_reservation_and_session(self) -> None:
        with (
            patch.object(devbox, "_run", AsyncMock(return_value=(1, "Docker unavailable"))),
            patch.object(self.manager, "_forget", AsyncMock()) as forget,
        ):
            with self.assertRaises(devbox.DevboxError):
                await self.manager.shutdown_user(24)
            forget.assert_not_awaited()
        self.assertIs(self.manager._boxes[24], self.box)

    async def test_stop_happens_before_release_without_delete(self) -> None:
        calls: list[str] = []

        async def stop_container(argv: list[str], **kwargs) -> tuple[int, str]:
            self.assertIn("stop", argv)
            self.assertNotIn("rm", argv)
            calls.append("stop")
            return 0, self.box.container

        async def forget_box(*args) -> None:
            calls.append("release")

        with (
            patch.object(devbox, "_run", side_effect=stop_container),
            patch.object(self.manager, "_forget", side_effect=forget_box),
        ):
            self.assertTrue(await self.manager.shutdown_user(24))
        self.assertEqual(calls, ["stop", "release"])


class DevboxHoldTests(IsolatedAsyncioTestCase):
    """Izin admin 'jalan terus' (8 Des 2026: training CPU ±12 jam di devbox #36 akan
    terpotong umur maks 12 jam dan putus koneksi saat laptop ditutup)."""

    def setUp(self) -> None:
        self.manager = devbox.DevboxManager()
        self.box = devbox.Devbox(user_id=36, state=devbox.STATE_RUNNING)
        self.manager._boxes[36] = self.box
        self.manager._stop_and_notify = AsyncMock()
        for name, value in (
            ("DEVBOX_DISCONNECT_TIMEOUT_SECONDS", 1800),
            ("DEVBOX_MAX_LIFETIME_SECONDS", 43200),
            ("DEVBOX_IDLE_TIMEOUT_SECONDS", 3600),
            ("DEVBOX_HOLD_WARN_SECONDS", 1800),
        ):
            override = patch.object(settings, name, value)
            override.start()
            self.addCleanup(override.stop)
        for name in ("_audit", "_kirim_notifikasi"):
            p = patch.object(devbox, name, AsyncMock() if name == "_kirim_notifikasi" else Mock())
            p.start()
            self.addCleanup(p.stop)

    async def _reap_once(self, now: float, holds, *, connected=False, cpu=0.0) -> AsyncMock:
        online = AsyncMock(return_value=False)
        with (
            patch.object(devbox.asyncio, "sleep", AsyncMock(side_effect=[None, asyncio.CancelledError()])),
            patch.object(devbox.time, "time", return_value=now),
            patch.object(self.manager, "_resource_stats", AsyncMock(
                return_value={self.box.container: {"cpu_percent": cpu}})),
            patch.object(self.manager, "_sample_resources", AsyncMock()),
            patch.object(self.manager, "_gpu_busy", AsyncMock(return_value=False)),
            patch.object(self.manager, "_is_container_running", AsyncMock(return_value=True)),
            patch.object(self.manager, "_client_connected", AsyncMock(return_value=connected)),
            patch.object(self.manager, "_owner_online", online),
            patch.object(self.manager, "_read_holds", AsyncMock(return_value=holds)),
            patch.object(self.manager, "_log_touched", Mock(return_value=False)),
            patch.object(devbox, "_adopt_jobs", AsyncMock()),
            patch.object(self.manager, "_sweep_stale", AsyncMock()),
        ):
            await self.manager._reap_loop()
        return online

    async def test_izin_menahan_putus_umur_maks_dan_menganggur(self) -> None:
        start = 1_000_000.0
        self.box.created_at = start
        self.box.last_active = start
        self.box.client_connected = False
        self.box._disconnected_at = start
        now = start + 50_000  # > 12 jam menyala, > 30 mnt terputus, > 1 jam menganggur
        online = await self._reap_once(now, {36: now + 7200})
        self.manager._stop_and_notify.assert_not_awaited()
        online.assert_not_awaited()  # izin cukup; tak perlu membaca heartbeat
        self.assertIsNone(self.box._disconnected_at)
        self.assertEqual(self.box.hold_until, now + 7200)
        with patch.object(devbox.time, "time", return_value=now):
            info = self.box.info()
        self.assertIsNotNone(info["hold_until"])
        self.assertEqual(info["hold_remaining_seconds"], 7200)

    async def test_izin_berakhir_umur_maks_berlaku_lagi(self) -> None:
        start = 1_000_000.0
        self.box.created_at = start
        self.box.last_active = start
        self.box.hold_until = start + 49_000  # sudah lewat pada siklus ini
        await self._reap_once(start + 50_000, {}, connected=True, cpu=50.0)
        self.manager._stop_and_notify.assert_awaited_once()
        self.assertIn("Izin admin", self.manager._stop_and_notify.call_args.args[2])
        self.assertIsNone(self.box.hold_until)

    async def test_izin_berakhir_menganggur_dihitung_ulang(self) -> None:
        start = 1_000_000.0
        self.box.created_at = start + 40_000  # masih di bawah umur maks
        self.box.last_active = start
        self.box.hold_until = start + 49_000
        now = start + 50_000
        await self._reap_once(now, {}, connected=True)
        self.manager._stop_and_notify.assert_not_awaited()
        self.assertEqual(self.box.last_active, now)
        self.assertTrue(self.box._hold_ended)

    async def test_peringatan_sebelum_izin_berakhir_sekali_saja(self) -> None:
        now = 1_000_000.0
        self.box.created_at = now
        holds = {36: now + 600}
        await self._reap_once(now, holds, connected=True)
        await self._reap_once(now + 60, holds, connected=True)
        devbox._kirim_notifikasi.assert_awaited_once()
        self.assertEqual(devbox._kirim_notifikasi.call_args.args[1], "devbox_hold_ending")

    async def test_db_gagal_izin_di_memori_tetap_berlaku(self) -> None:
        start = 1_000_000.0
        self.box.created_at = start
        self.box.last_active = start
        now = start + 50_000
        self.box.hold_until = now + 3600
        await self._reap_once(now, None)
        self.manager._stop_and_notify.assert_not_awaited()
        self.assertEqual(self.box.hold_until, now + 3600)

    async def test_putus_dengan_izin_tidak_menghitung_mundur(self) -> None:
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 100, izin=True))
        self.assertIsNone(self.box._disconnected_at)
        self.assertFalse(self.box._disconnect_held)
        # Izin berakhir -> hitung mundur penuh mulai dari saat itu.
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 5000))
        self.assertFalse(await self.manager._reap_disconnected(self.box, False, 6799))
        self.assertTrue(await self.manager._reap_disconnected(self.box, False, 6800))

    async def test_grant_dan_cabut_izin(self) -> None:
        now = devbox.time.time()
        self.box._disconnected_at = now - 100
        await self.manager.grant_hold(36, now + 3600, "admin id=19")
        self.assertTrue(self.box.held())
        self.assertIsNone(self.box._disconnected_at)
        self.assertEqual(devbox._kirim_notifikasi.call_args.args[1], "devbox_hold")
        self.box.last_active = 0
        await self.manager.grant_hold(36, None, "admin id=19")
        self.assertFalse(self.box.held())
        self.assertTrue(self.box._hold_ended)
        self.assertGreater(self.box.last_active, 0)
        self.assertIsNone(self.box.info()["hold_until"])

    async def test_router_izin_hanya_admin_dan_dibatasi(self) -> None:
        from fastapi import HTTPException

        from app.api.routers import devbox as router
        from app.models.user import UserRole

        target = SimpleNamespace(devbox_hold_until=None)
        session = SimpleNamespace(get=AsyncMock(return_value=target), commit=AsyncMock())
        admin = SimpleNamespace(id=19, role=UserRole.admin, username="admin", email="a@x")
        mhs = SimpleNamespace(id=36, role=UserRole.mahasiswa, username="m", email="m@x")
        with (
            patch.object(router.audit_svc, "log", AsyncMock()) as audit_log,
            patch.object(router.devbox_manager, "grant_hold", AsyncMock()) as grant,
            patch.object(router.devbox_manager, "status", AsyncMock(return_value={"user_id": 36})),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await router.hold_user_devbox(36, router.DevboxHoldIn(hours=24), session, mhs)
            self.assertEqual(ctx.exception.status_code, 403)
            with self.assertRaises(HTTPException) as ctx:
                await router.hold_user_devbox(36, router.DevboxHoldIn(hours=10_000), session, admin)
            self.assertEqual(ctx.exception.status_code, 400)
            grant.assert_not_awaited()

            await router.hold_user_devbox(36, router.DevboxHoldIn(hours=24), session, admin)
            self.assertIsNotNone(target.devbox_hold_until)
            sisa = (target.devbox_hold_until - devbox.dt.datetime.now(devbox.dt.timezone.utc))
            self.assertAlmostEqual(sisa.total_seconds(), 24 * 3600, delta=60)
            self.assertEqual(audit_log.call_args.args[2], "devbox.hold")
            self.assertEqual(grant.call_args.args[1], target.devbox_hold_until.timestamp())

            await router.release_user_devbox_hold(36, session, admin)
            self.assertIsNone(target.devbox_hold_until)
            self.assertIsNone(grant.call_args.args[1])
            self.assertEqual(session.commit.await_count, 2)

    def test_daftar_pengguna_memuat_izin(self) -> None:
        """Halaman Pengguna menampilkan izin walau devbox pemiliknya sedang mati."""
        import datetime as dt

        from app.models.user import UserRole
        from app.schemas.user import UserOut

        until = dt.datetime(2026, 12, 9, 4, 34, tzinfo=dt.timezone.utc)
        row = SimpleNamespace(
            id=36, name="Mhs", email="mhs@unismuh.ac.id", username=None,
            role=UserRole.mahasiswa, is_active=True, created_at=until, devbox_hold_until=until,
        )
        self.assertEqual(UserOut.model_validate(row).devbox_hold_until, until)


@skipUnless(os.environ.get("CH_DEVBOX_DOCKER_SMOKE") == "1", "Docker smoke test is opt-in")
class DockerDisconnectSmokeTests(IsolatedAsyncioTestCase):
    async def test_container_stops_without_losing_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            persist = root / "persist"
            persist.mkdir()
            sentinel = persist / "keep.txt"
            sentinel.write_text("unchanged", encoding="utf-8")
            with (
                patch.object(settings, "DEVBOX_HOME_ROOT", str(root / "homes")),
                patch.object(settings, "DEVBOX_DISCONNECT_TIMEOUT_SECONDS", 120),
                patch.object(devbox, "CONTAINER_PREFIX", "ch-qa-disconnect-"),
                patch.object(devbox, "_audit"),
                patch.object(devbox, "_kirim_notifikasi", AsyncMock()) as notify,
            ):
                box = devbox.Devbox(user_id=os.getpid(), state=devbox.STATE_RUNNING)
                manager = devbox.DevboxManager()
                claim = f"devbox:{box.user_id}"
                rc, container_id = await devbox._run(devbox._docker_argv(
                    "create", "--pull=never", "--name", box.container,
                    "--label", "computehub.test=devbox-auto-stop",
                    "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
                    "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                    "--memory", "128m", "--cpus", "0.25",
                    "-v", f"{persist}:/persist:ro", "busybox",
                    "httpd", "-f", "-p", "8080", "-h", "/persist",
                ))
                self.assertEqual(rc, 0, container_id)
                container_id = container_id.strip()
                try:
                    rc, output = await devbox._run(devbox._docker_argv("start", container_id))
                    self.assertEqual(rc, 0, output)
                    manager._boxes[box.user_id] = box
                    devbox.reservations.reserve(claim, 0, 512, kind="interactive")
                    log = devbox.home_dir(box.user_id) / "server/data/logs/20260920T000000/remoteagent.log"
                    log.parent.mkdir(parents=True)
                    log.write_text(connection_event("client-a", "New connection established."), encoding="utf-8")
                    self.assertTrue(await manager._client_connected(box))
                    with log.open("a", encoding="utf-8") as stream:
                        stream.write(connection_event(
                            "client-a",
                            "The client has disconnected gracefully, so the connection will be disposed.",
                        ))
                    connected = await manager._client_connected(box)
                    self.assertFalse(connected)
                    self.assertFalse(await manager._reap_disconnected(box, connected, 100))
                    self.assertTrue(await manager._is_container_running(box.container))
                    self.assertTrue(await manager._reap_disconnected(box, connected, 220))
                    rc, state = await devbox._run(devbox._docker_argv(
                        "inspect", "-f", "{{.Id}} {{.State.Status}}", box.container,
                    ))
                    self.assertEqual(rc, 0, state)
                    self.assertEqual(state.strip(), f"{container_id} exited")
                    self.assertEqual(sentinel.read_text(encoding="utf-8"), "unchanged")
                    self.assertNotIn(box.user_id, manager._boxes)
                    self.assertEqual(devbox.reservations.count(0), 0)
                    notify.assert_awaited_once()
                finally:
                    devbox.reservations.release(claim)
                    await devbox._run(devbox._docker_argv("rm", "-f", container_id))


if __name__ == "__main__":
    main()

class ImageOutdatedTest(IsolatedAsyncioTestCase):
    async def _cek(self, container_img, current_img, rc=0):
        async def fake_run(argv, timeout=None):
            if "image" in argv:
                return rc, current_img
            return 0, container_img

        with patch.object(devbox, "_run", side_effect=fake_run):
            return await devbox.DevboxManager()._image_outdated("ch-devbox-1")

    async def test_image_sama(self):
        self.assertFalse(await self._cek("sha256:aaa\n", "sha256:aaa\n"))

    async def test_image_dibangun_ulang(self):
        self.assertTrue(await self._cek("sha256:aaa\n", "sha256:bbb\n"))

    async def test_image_tidak_terbaca_tidak_dibuat_ulang(self):
        self.assertFalse(await self._cek("sha256:aaa\n", "", rc=1))


class HomeSweepTests(IsolatedAsyncioTestCase):
    """19 Nov 2026: HOME 11 user aktif terhapus (login GitHub hilang) karena umur diukur dari
    mtime folder. Kini: login disimpan selama akun ada & aktif; hanya bundel server dibuang."""

    UID = 4242
    LOGIN = ("cli/token.json", "cli/code_tunnel.json", "cli/serve-web-key-half", "ssh/authorized_keys")
    BUNDEL = ("cli/serve-web/abc123/bin/code-server", "cli/servers/Stable-abc123/server/node")

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.audit = self.root / "audit"
        for p in (
            patch.object(settings, "DEVBOX_HOME_ROOT", str(self.root / "homes")),
            patch.object(settings, "DEVBOX_HOME_RETENTION_DAYS", 30),
            patch.object(settings, "DEVBOX_CONTAINER_RETENTION_DAYS", 0),
            patch.object(devbox, "_audit_path", lambda uid: self.audit / f"{uid}.log"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.manager = devbox.DevboxManager()
        self.manager._container_exists = AsyncMock(return_value=False)
        self.manager._is_container_running = AsyncMock(return_value=False)

    def _home(self, uid: int = UID, umur_hari: float = 40.0) -> Path:
        home = devbox.home_dir(uid)
        for rel in (*self.LOGIN, *self.BUNDEL, "server/data/Machine/settings.json", "tunnel.log"):
            f = home / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x", encoding="utf-8")
        lama = devbox.time.time() - umur_hari * 86400
        for p in sorted(home.rglob("*"), reverse=True) + [home]:
            os.utime(p, (lama, lama))
        return home

    def _ada(self, home: Path, rels) -> list[bool]:
        return [(home / r).exists() for r in rels]

    def test_prune_hanya_membuang_bundel_server(self) -> None:
        home = self._home()
        self.assertTrue(devbox._prune_home(home))
        self.assertEqual(self._ada(home, self.LOGIN), [True] * len(self.LOGIN))
        self.assertFalse((home / "cli/serve-web").exists())
        self.assertFalse((home / "cli/servers").exists())
        self.assertTrue((home / "server/data/Machine/settings.json").exists())
        self.assertFalse(devbox._prune_home(home), "tak ada lagi yang dibuang")

    def test_terakhir_dipakai_dari_jejak_audit_bukan_mtime_folder(self) -> None:
        home = self._home()
        self.audit.mkdir(parents=True, exist_ok=True)
        (self.audit / f"{self.UID}.log").write_text("SESI MULAI", encoding="utf-8")
        umur = devbox.time.time() - devbox._home_last_used(self.UID, home)
        self.assertLess(umur, 60)

    async def test_akun_aktif_lama_tak_dipakai_login_tetap(self) -> None:
        home = self._home()
        self.manager._account_status = AsyncMock(return_value={self.UID: True})
        await self.manager._sweep_stale()
        self.assertEqual(self._ada(home, self.LOGIN), [True] * len(self.LOGIN))
        self.assertEqual(self._ada(home, self.BUNDEL), [False] * len(self.BUNDEL))

    async def test_akun_aktif_baru_dipakai_tidak_disentuh(self) -> None:
        home = self._home()
        self.audit.mkdir(parents=True, exist_ok=True)
        (self.audit / f"{self.UID}.log").write_text("SESI SELESAI", encoding="utf-8")
        self.manager._account_status = AsyncMock(return_value={self.UID: True})
        await self.manager._sweep_stale()
        self.assertEqual(self._ada(home, self.BUNDEL), [True] * len(self.BUNDEL))

    async def test_akun_nonaktif_atau_dihapus_home_dibuang(self) -> None:
        nonaktif, dihapus = self._home(1), self._home(2, umur_hari=1)
        self.manager._account_status = AsyncMock(return_value={1: False, 99: True})
        await self.manager._sweep_stale()
        self.assertFalse(nonaktif.exists())
        self.assertFalse(dihapus.exists())

    async def test_retensi_nol_tetap_membuang_home_akun_nonaktif(self) -> None:
        aktif, nonaktif = self._home(1), self._home(2)
        self.manager._account_status = AsyncMock(return_value={1: True, 2: False})
        with patch.object(settings, "DEVBOX_HOME_RETENTION_DAYS", 0):
            await self.manager._sweep_stale()
        self.assertEqual(self._ada(aktif, self.BUNDEL), [True] * len(self.BUNDEL))
        self.assertFalse(nonaktif.exists())

    async def test_db_gagal_tidak_pernah_menghapus_login(self) -> None:
        home = self._home()
        self.manager._account_status = AsyncMock(return_value=None)
        await self.manager._sweep_stale()
        self.assertEqual(self._ada(home, self.LOGIN), [True] * len(self.LOGIN))

    async def test_devbox_menyala_dan_container_ada_dilewati(self) -> None:
        jalan, ada_container = self._home(1), self._home(2)
        self.manager._boxes[1] = devbox.Devbox(user_id=1, state=devbox.STATE_RUNNING)
        self.manager._container_exists = AsyncMock(side_effect=lambda name: name.endswith("-2"))
        self.manager._account_status = AsyncMock(return_value={1: False, 2: True})
        await self.manager._sweep_stale()
        self.assertTrue(jalan.exists(), "devbox menyala tidak boleh disentuh")
        self.assertEqual(self._ada(ada_container, self.BUNDEL), [True] * len(self.BUNDEL))

    def test_prepare_dirs_menandai_home_dipakai(self) -> None:
        home = self._home()
        # Semua isi langsung sudah ada -> hanya os.utime yang bisa memperbarui mtime folder.
        for sub in ("extensions", "server-web"):
            (home / sub).mkdir(exist_ok=True)
        (home / "server-web" / "extensions").symlink_to("../extensions")
        lama = devbox.time.time() - 40 * 86400
        os.utime(home, (lama, lama))
        with (
            patch.object(settings, "DEVBOX_SEED_SERVER", False),
            patch.object(settings, "DEVBOX_WEB_ENABLED", False),
            patch.object(settings, "DEVBOX_SSH_ENABLED", False),
            patch.object(devbox.workspace_svc, "ensure_root", return_value=self.root / "persist"),
            patch.object(devbox, "_seed_copilot_skills"),
        ):
            self.manager._prepare_dirs(self.UID)
        self.assertLess(devbox.time.time() - home.stat().st_mtime, 60)


class WebProxyCookieTests(IsolatedAsyncioTestCase):
    async def test_set_cookie_ganda_tidak_digabung(self) -> None:
        """Respons non-HTML serve-web (mis. mint-key) membawa beberapa Set-Cookie kunci login
        VS Code browser; semuanya harus sampai ke browser (dulu dict() menyisakan satu)."""
        import httpx
        from starlette.requests import Request

        from app.api.routers import devbox_web

        async def isi_kunci():
            yield b"kunci"

        def upstream(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, headers=[
                ("content-type", "application/octet-stream"),
                ("set-cookie", "vscode-secret-key-path=/devbox-ide/24/_vscode-cli/mint-key; Path=/"),
                ("set-cookie", "vscode-cli-secret-half=abc; HttpOnly; Path=/"),
                ("set-cookie", "vscode-tkn=TOKEN; Path=/"),
            ], content=isi_kunci())

        klien = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        self.addAsyncCleanup(klien.aclose)
        scope = {
            "type": "http", "method": "GET", "scheme": "https", "path": "/devbox-ide/24/_vscode-cli/mint-key",
            "raw_path": b"/devbox-ide/24/_vscode-cli/mint-key", "query_string": b"",
            "headers": [(b"host", b"computehub.lab"), (b"accept", b"*/*")],
            "client": ("xx.xx.xx.xx", 1234), "server": ("computehub.lab", 443),
        }
        with (
            patch.object(devbox_web, "_authorize", AsyncMock(return_value={"uid": 24, "sid": "s"})),
            patch.object(devbox_web, "_http", return_value=klien),
            patch.object(devbox.devbox_manager, "web_target", return_value=("127.0.0.1", 9631, "TOKEN")),
        ):
            resp = await devbox_web._proxy_http(Request(scope), 24)
            isi = b"".join([chunk async for chunk in resp.body_iterator])
            await resp.background()
        cookies = resp.headers.getlist("set-cookie")
        self.assertEqual(isi, b"kunci")
        self.assertEqual(len(cookies), 2)
        self.assertTrue(any(c.startswith("vscode-secret-key-path=") for c in cookies))
        self.assertTrue(any(c.startswith("vscode-cli-secret-half=") for c in cookies))


class SeedBundleTests(TestCase):
    """27 Nov 2026: devbox #19 menunggu ±2 menit ("...Server is downloading") karena VS Code
    1.148.0 diunduh ulang dari Microsoft, padahal sudah ada di devbox #84/#51/#57. Semaian
    dulu dilewati bila user sudah punya versi APA PUN, dan pernah menyalin folder .staging."""

    LAMA, BARU, LEBIH_BARU = "a" * 40, "b" * 40, "c" * 40

    def setUp(self) -> None:
        import json

        self.json = json
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "homes"
        p = patch.object(settings, "DEVBOX_HOME_ROOT", str(self.root))
        p.start()
        self.addCleanup(p.stop)
        self.user = devbox.home_dir(1)
        (self.user / "cli").mkdir(parents=True)

    def _bundel(self, uid: int, nama: str, tanggal: str, server: bool = False) -> Path:
        induk = devbox.home_dir(uid) / "cli" / ("servers" if server else "serve-web")
        paket = induk / nama
        isi = paket / "server" if server else paket
        (isi / "bin").mkdir(parents=True)
        (isi / "bin" / "code-server").write_text("x", encoding="utf-8")
        (isi / "product.json").write_text(self.json.dumps({"date": tanggal}), encoding="utf-8")
        if server:
            (paket / "pid.txt").write_text("123", encoding="utf-8")
            (paket / "log.txt").write_text("log", encoding="utf-8")
        return paket

    def _lru(self, sub: str = "serve-web") -> list:
        return self.json.loads((self.user / "cli" / sub / "lru.json").read_text(encoding="utf-8"))

    def test_punya_versi_lama_tetap_dapat_versi_terbaru(self) -> None:
        self._bundel(1, self.LAMA, "2026-11-17T02:46:11.000Z")
        lru = self.user / "cli" / "serve-web" / "lru.json"
        lru.write_text(self.json.dumps([self.LAMA]), encoding="utf-8")
        donor = self._bundel(2, self.BARU, "2026-11-24T11:26:34.000Z")
        self._bundel(2, self.LAMA, "2026-11-17T02:46:11.000Z")

        self.assertEqual(devbox._seed_web_bundle(1, self.user), self.BARU)
        hasil = self.user / "cli" / "serve-web" / self.BARU / "bin" / "code-server"
        self.assertEqual(hasil.stat().st_ino, (donor / "bin" / "code-server").stat().st_ino, "hardlink")
        self.assertEqual(self._lru(), [self.BARU, self.LAMA])
        self.assertEqual(devbox._seed_web_bundle(1, self.user), "", "sudah terbaru -> tak disemai lagi")

    def test_user_punya_versi_lebih_baru_tidak_diturunkan(self) -> None:
        self._bundel(1, self.LEBIH_BARU, "2026-12-01T00:00:00.000Z")
        self._bundel(2, self.BARU, "2026-11-24T11:26:34.000Z")
        self.assertEqual(devbox._seed_web_bundle(1, self.user), "")
        self.assertFalse((self.user / "cli" / "serve-web" / self.BARU).exists())

    def test_staging_dan_partial_bukan_donor(self) -> None:
        self._bundel(2, self.LAMA, "2026-11-17T02:46:11.000Z")
        self._bundel(2, f"{self.BARU}.staging-a6645967", "2026-11-24T11:26:34.000Z")
        self._bundel(3, f".{self.LEBIH_BARU}.partial", "2026-12-01T00:00:00.000Z")
        self.assertEqual(devbox._seed_web_bundle(1, self.user), self.LAMA)
        self.assertEqual(sorted(p.name for p in (self.user / "cli" / "serve-web").iterdir()),
                         [self.LAMA, "lru.json"])

    def test_tanggal_rilis_mengalahkan_mtime_folder(self) -> None:
        baru = self._bundel(2, self.BARU, "2026-11-24T11:26:34.000Z")
        self._bundel(3, self.LAMA, "2026-11-17T02:46:11.000Z")
        os.utime(baru, (1, 1))  # diunduh lama sekali (mtime tua) tapi rilisnya lebih baru
        self.assertEqual(devbox._seed_web_bundle(1, self.user), self.BARU)

    def test_server_tunnel_hanya_folder_server_tanpa_pid(self) -> None:
        self._bundel(1, f"Stable-{self.LAMA}", "2026-11-17T02:46:11.000Z", server=True)
        self._bundel(2, f"Stable-{self.BARU}", "2026-11-24T11:26:34.000Z", server=True)
        with patch.object(devbox, "_donor_server_dirs",
                          return_value=[devbox.home_dir(2) / "cli" / "servers"]):
            self.assertEqual(devbox._seed_server_bundle(1, self.user), f"Stable-{self.BARU}")
        hasil = self.user / "cli" / "servers" / f"Stable-{self.BARU}"
        self.assertTrue((hasil / "server" / "bin" / "code-server").exists())
        self.assertFalse((hasil / "pid.txt").exists(), "pid container lain tak boleh ikut")
        self.assertFalse((hasil / "log.txt").exists())
        self.assertEqual(self._lru("servers"), [f"Stable-{self.BARU}"])

    def test_donor_beda_filesystem_dilewati(self) -> None:
        self._bundel(2, self.BARU, "2026-11-24T11:26:34.000Z")
        asli = devbox._fs_id
        lain = devbox.home_dir(2) / "cli" / "serve-web"
        with patch.object(devbox, "_fs_id", side_effect=lambda p: -1 if p == lain else asli(p)):
            self.assertEqual(devbox._seed_web_bundle(1, self.user), "")

    def test_lru_rusak_diganti_daftar_baru(self) -> None:
        (self.user / "cli" / "serve-web").mkdir()
        (self.user / "cli" / "serve-web" / "lru.json").write_text("{rusak", encoding="utf-8")
        self._bundel(2, self.BARU, "2026-11-24T11:26:34.000Z")
        self.assertEqual(devbox._seed_web_bundle(1, self.user), self.BARU)
        self.assertEqual(self._lru(), [self.BARU])

    def test_tanpa_donor_tidak_berbuat_apa_pun(self) -> None:
        self.assertEqual(devbox._seed_web_bundle(1, self.user), "")
        self.assertFalse((self.user / "cli" / "serve-web").exists())


class StuckDevboxReaperTests(IsolatedAsyncioTestCase):
    """Kode GitHub berlaku 15 menit: menunggu otorisasi tak boleh dipotong 5 menit, tapi
    devbox yang macet saat menyala/galat tetap dilepas ±7 menit agar GPU cepat kembali."""

    async def _reap(self, state: str, umur: float) -> AsyncMock:
        manager = devbox.DevboxManager()
        sekarang = 10_000.0
        box = devbox.Devbox(user_id=24, state=state)
        box.created_at = sekarang - umur
        manager._boxes[24] = box
        manager._stop_and_notify = AsyncMock()
        with (
            patch.object(settings, "DEVBOX_LOGIN_TIMEOUT_SECONDS", 900.0),
            patch.object(settings, "DEVBOX_START_TIMEOUT_SECONDS", 120.0),
            patch.object(devbox.asyncio, "sleep", AsyncMock(side_effect=[None, asyncio.CancelledError()])),
            patch.object(devbox.time, "time", return_value=sekarang),
            patch.object(manager, "_resource_stats", AsyncMock(return_value={})),
            patch.object(manager, "_sample_resources", AsyncMock()),
            patch.object(devbox, "_adopt_jobs", AsyncMock()),
            patch.object(manager, "_sweep_stale", AsyncMock()),
        ):
            await manager._reap_loop()
        return manager._stop_and_notify

    async def test_menunggu_kode_github_diberi_15_menit(self) -> None:
        (await self._reap(devbox.STATE_NEEDS_LOGIN, 600)).assert_not_awaited()
        stop = await self._reap(devbox.STATE_NEEDS_LOGIN, 1100)
        stop.assert_awaited_once()
        self.assertIn("Otorisasi", stop.call_args.args[2])

    async def test_macet_saat_menyala_tetap_7_menit(self) -> None:
        (await self._reap(devbox.STATE_STARTING, 400)).assert_not_awaited()
        for state in (devbox.STATE_STARTING, devbox.STATE_ERROR):
            stop = await self._reap(state, 450)
            stop.assert_awaited_once()
            self.assertIn("tidak kunjung siap", stop.call_args.args[2])
