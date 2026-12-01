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
