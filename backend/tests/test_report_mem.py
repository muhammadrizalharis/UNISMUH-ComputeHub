"""RAM per proses di Laporan: privat (tanpa berkas bersama) + berkas yang dikunci (mlock)."""

import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from app.services import report

MB = 1024 * 1024


class MemSplitTests(TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.proc = Path(tmp.name)
        for p in (patch.object(report, "_PROC", str(self.proc)), patch.object(report, "_PAGE_SIZE", 4096)):
            p.start()
            self.addCleanup(p.stop)

    def _proses(self, pid: int, resident_mb: int, shared_mb: int, status: str | None) -> None:
        d = self.proc / str(pid)
        d.mkdir()
        pages = lambda mb: mb * MB // 4096  # noqa: E731
        (d / "statm").write_text(f"999 {pages(resident_mb)} {pages(shared_mb)} 1 0 1 0\n")
        if status is not None:
            (d / "status").write_text(status)

    def test_berkas_bersama_tidak_dihitung(self) -> None:
        """Bobot model yang dipetakan bersama (mis. 2 instance ComfyUI) tak dihitung ganda."""
        self._proses(1, 40_000, 30_000, "Name:\tpython\nVmLck:\t       0 kB\nRssAnon:\t10240000 kB\n")
        self.assertEqual(report._mem_split_mb(1, 0.0), (10_000.0, 40_000.0))

    def test_berkas_terkunci_dihitung_atas_nama_pengunci(self) -> None:
        """`vmtouch -l` menahan model 52.7 GiB: sama seperti RES di htop, bukan ±0."""
        self._proses(2, 53_965, 53_961, "VmLck:\t55261016 kB\nRssAnon:\t    4400 kB\n")
        privat, rss = report._mem_split_mb(2, 0.0)
        self.assertAlmostEqual(privat, 53_965, delta=1)
        self.assertEqual(rss, 53_965.0)

    def test_kunci_anonim_tidak_dihitung_ganda(self) -> None:
        """mlock pada memori anonim sudah termasuk RAM privat -> tak ditambah lagi."""
        self._proses(3, 5_000, 1_000, "VmLck:\t4096000 kB\nRssAnon:\t4096000 kB\n")
        self.assertEqual(report._mem_split_mb(3, 0.0), (4_000.0, 5_000.0))

    def test_tambahan_tak_melebihi_halaman_bersama(self) -> None:
        self._proses(4, 2_000, 500, "VmLck:\t9999999 kB\nRssAnon:\t0 kB\n")
        self.assertEqual(report._mem_split_mb(4, 0.0), (2_000.0, 2_000.0))

    def test_status_tak_terbaca_kembali_ke_ram_privat(self) -> None:
        self._proses(5, 3_000, 1_000, None)
        self.assertEqual(report._mem_split_mb(5, 0.0), (2_000.0, 3_000.0))

    def test_proses_hilang_pakai_rss(self) -> None:
        self.assertEqual(report._mem_split_mb(999_999, 123.0), (123.0, 123.0))


class CgroupMemoryTests(TestCase):
    """Koreksi RAM per cgroup: anonim hasil fork dihitung sekali (1 Des 2026: training 18
    pekerja tampil 696 GiB, RAM server 251 GiB) dan shared memory ikut dihitung sekali."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.proc, self.cg = base / "proc", base / "cg"
        (self.proc / "1").mkdir(parents=True)
        self.cg.mkdir()
        (self.cg / "cgroup.controllers").write_text("memory\n")
        for p in (
            patch.object(report, "_PROC", str(self.proc)),
            patch.object(report, "_CGROUP_ROOTS", (str(self.cg),)),
        ):
            p.start()
            self.addCleanup(p.stop)
        for cache in (report._cgroup_path_cache, report._cgroup_ns_cache):
            cache.clear()
            self.addCleanup(cache.clear)

    def _cgroup(self, path: str, anon_gib: float, shmem_gib: float = 0.0) -> None:
        d = self.cg / path.strip("/")
        d.mkdir(parents=True, exist_ok=True)
        (d / "memory.stat").write_text(
            f"anon {int(anon_gib * 2**30)}\nfile 123\nshmem {int(shmem_gib * 2**30)}\n"
        )

    def _row(self, anon_gib: float, cgroup: str | None, locked_gib: float = 0.0, shm_gib: float = 0.0) -> dict:
        anon, locked = int(anon_gib * 2**30), int(locked_gib * 2**30)
        return {"_anon": anon, "_locked": locked, "_shm": int(shm_gib * 2**30), "_cgroup": cgroup,
                "memory_mb": round((anon + locked) / MB, 1)}

    def _gib(self, rows) -> list[float]:
        return [round(r["memory_mb"] / 1024, 2) for r in rows]

    def test_pekerja_fork_dihitung_sesuai_catatan_kernel(self) -> None:
        self._cgroup("/user.slice/user-1015.slice/session-1.scope", 51.5)
        rows = [self._row(18.0, "/user.slice/user-1015.slice/session-1.scope") for _ in range(38)]
        report._apply_cgroup_memory(rows)
        self.assertAlmostEqual(sum(r["memory_mb"] for r in rows) / 1024, 51.5, delta=0.1)
        self.assertEqual(len({r["memory_mb"] for r in rows}), 1, "dibagi proporsional")

    def test_shared_memory_dataloader_ikut_dihitung_sekali(self) -> None:
        """Pekerja DataLoader mengoper batch lewat shared memory (17 GiB): dulu tak terhitung."""
        cg = "/user.slice/user-1015.slice/session-1.scope"
        self._cgroup(cg, 54.0, shmem_gib=17.0)
        rows = [self._row(18.0, cg, shm_gib=6.0) for _ in range(19)]
        report._apply_cgroup_memory(rows)
        self.assertAlmostEqual(sum(r["memory_mb"] for r in rows) / 1024, 54.0 + 17.0, delta=0.1)

    def test_shmem_dibagi_menurut_pemetaan_proses(self) -> None:
        cg = "/system.slice/docker-pg.scope"
        self._cgroup(cg, 3.0, shmem_gib=4.0)
        rows = [self._row(1.0, cg, shm_gib=3.0), self._row(1.0, cg, shm_gib=1.0), self._row(1.0, cg)]
        report._apply_cgroup_memory(rows)
        self.assertEqual(self._gib(rows), [4.0, 2.0, 1.0])

    def test_shmem_tanpa_pemetaan_dibagi_menurut_anonim(self) -> None:
        cg = "/system.slice/tmpfs.service"
        self._cgroup(cg, 4.0, shmem_gib=2.0)
        rows = [self._row(3.0, cg), self._row(1.0, cg)]
        report._apply_cgroup_memory(rows)
        self.assertEqual(self._gib(rows), [4.5, 1.5])

    def test_tanpa_fork_dan_shmem_kecil_tidak_diubah(self) -> None:
        self._cgroup("/system.slice/a.service", 10.0, shmem_gib=0.03)
        rows = [self._row(4.0, "/system.slice/a.service"), self._row(5.0, "/system.slice/a.service")]
        report._apply_cgroup_memory(rows)
        self.assertEqual([r["memory_mb"] for r in rows], [4096.0, 5120.0])

    def test_root_cgroup_dilewati(self) -> None:
        self._cgroup("/", 200.0, shmem_gib=50.0)
        rows = [self._row(1.0, "/")]
        report._apply_cgroup_memory(rows)
        self.assertEqual(rows[0]["memory_mb"], 1024.0, "statistik root = seluruh server")

    def test_berkas_terkunci_tidak_ikut_dikecilkan(self) -> None:
        self._cgroup("/system.slice/kunci.service", 1.0)
        rows = [self._row(2.0, "/system.slice/kunci.service", locked_gib=50.0),
                self._row(2.0, "/system.slice/kunci.service")]
        report._apply_cgroup_memory(rows)
        self.assertAlmostEqual(rows[0]["memory_mb"] / 1024, 50.5, delta=0.01)
        self.assertAlmostEqual(rows[1]["memory_mb"] / 1024, 0.5, delta=0.01)

    def test_cgroup_tak_terbaca_atau_tanpa_root_dibiarkan(self) -> None:
        rows = [self._row(18.0, "/tidak/ada") for _ in range(3)] + [self._row(7.0, None)]
        sebelum = [r["memory_mb"] for r in rows]
        report._apply_cgroup_memory(rows)
        self.assertEqual([r["memory_mb"] for r in rows], sebelum)
        with patch.object(report, "_CGROUP_ROOTS", ("/tidak/ada/cgroup",)):
            report._apply_cgroup_memory(rows)
        self.assertEqual([r["memory_mb"] for r in rows], sebelum)

    def test_pemetaan_path_dari_dalam_container(self) -> None:
        """Container backend di /system.slice/docker-ch.scope (cgroupns pribadi)."""
        ctx = (True, "/system.slice/docker-ch.scope")
        cek = report._resolve_cgroup
        self.assertEqual(cek("/../../user.slice/user-1015.slice/session-9.scope", ctx),
                         "/user.slice/user-1015.slice/session-9.scope")
        self.assertEqual(cek("/../system-comfyui.slice/comfyui@0.service", ctx),
                         "/system.slice/system-comfyui.slice/comfyui@0.service")
        self.assertEqual(cek("/../docker-pg.scope", ctx), "/system.slice/docker-pg.scope")
        self.assertEqual(cek("/", ctx), "/system.slice/docker-ch.scope", "proses container sendiri")
        self.assertIsNone(cek("/../../../x", ctx), "naik melewati root")
        self.assertIsNone(cek("/../a", (True, None)), "root namespace tak diketahui")
        self.assertEqual(cek("/user.slice/x.scope", (False, None)), "/user.slice/x.scope", "di host apa adanya")

    def test_root_namespace_ditemukan_dari_cgroup_procs(self) -> None:
        (self.proc / "1" / "cgroup").write_text("0::/../../init.scope\n")
        for d, isi in (("system.slice/docker-lain.scope", "11\n"),
                       ("system.slice/docker-ch.scope", f"7\n{report.os.getpid()}\n"),
                       ("user.slice/user-1015.slice", "")):
            (self.cg / d).mkdir(parents=True)
            (self.cg / d / "cgroup.procs").write_text(isi)
        self.assertEqual(report._cgroup_context(str(self.cg)), (True, "/system.slice/docker-ch.scope"))
        report._cgroup_ns_cache.clear()
        (self.proc / "1" / "cgroup").write_text("0::/init.scope\n")
        self.assertEqual(report._cgroup_context(str(self.cg)), (False, None), "berjalan di host")

    def test_cgroup_proses_di_cache_per_waktu_mulai(self) -> None:
        (self.proc / "42").mkdir()
        (self.proc / "42" / "cgroup").write_text("0::/user.slice/a.scope\n")
        self.assertEqual(report._cgroup_of(42, 1.0, (False, None)), "/user.slice/a.scope")
        (self.proc / "42" / "cgroup").write_text("0::/user.slice/b.scope\n")
        self.assertEqual(report._cgroup_of(42, 1.0, (False, None)), "/user.slice/a.scope", "cache")
        self.assertEqual(report._cgroup_of(42, 2.0, (False, None)), "/user.slice/b.scope", "PID dipakai ulang")
