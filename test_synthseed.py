"""Regression and golden test suite for SynthSeed (stdlib unittest & pytest compatible)."""
import csv
import errno
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import synthseed

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "synthseed.py"

GOLDEN_JSON = {
    "ja_JP": "6f353d3847417dade8ebd8ec50f5812cca1dab8078e100dfd11b7dab5d4ec13b",
    "vi_VN": "3ccbcfb3043c2d6d855001b0ad30a06b5f225244e044d203774e55a8f689d018",
    "en_US": "b15c954aefd8228b0c65520ed7e205121affc4e73f65c869ef1258cf47e2a7ab",
}
GOLDEN_CSV_VI = "95b10536e884dd70b9d854abd6afce0573376f7111b9e9b8e8fc0f26015ca556"
GOLDEN_100K_JA = "83d783ea1d457630fd95e0c7e5fa5abb8e9063d69ff40d70162c868b1c56520d"


def run_cli(args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True)


class TestSynthSeed(unittest.TestCase):
    def test_locales_deterministic_identities_cli_and_golden(self):
        for loc in synthseed.LOCALES:
            with self.subTest(locale=loc):
                a = synthseed.render(synthseed.generate(42, loc, 14, True))
                b = synthseed.render(synthseed.generate(42, loc, 14, True))
                rows = json.loads(a)
                self.assertEqual(a, b)
                self.assertEqual(len(rows), 14)
                self.assertEqual(len({r["id"] for r in rows}), 14)
                self.assertTrue(all(r["email"].endswith("@example.invalid") for r in rows))
                res = run_cli(["--seed", "42", "--locale", loc, "--count", "14", "--edge-cases"])
                self.assertEqual(res.returncode, 0)
                self.assertEqual(res.stdout, a)
                self.assertEqual(hashlib.sha256(a).hexdigest(), GOLDEN_JSON[loc])

    def test_different_seeds_and_boundaries(self):
        self.assertNotEqual(synthseed.render(synthseed.generate(0)), synthseed.render(synthseed.generate(1)))
        max_seed = (1 << 64) - 1
        row = next(iter(synthseed.generate(max_seed, "ja_JP", 1, True)))
        self.assertEqual(row["id"], "synthetic-ffffffffffffffff-000001")
        self.assertEqual(synthseed.render(synthseed.generate(0, "en_US", 0)), b"[]\n")
        self.assertEqual(
            synthseed.render(synthseed.generate(0, "en_US", 0), "csv"),
            b'"schema_version","id","locale","display_name","email","address","note"\n',
        )

    def test_api_type_and_bounds_validation(self):
        with self.assertRaises(ValueError):
            synthseed.SplitMix64(0).choose([])
        for bad_call in (
            lambda: synthseed.generate(True),
            lambda: synthseed.generate(False),
            lambda: synthseed.generate(-1),
            lambda: synthseed.generate(1 << 64),
            lambda: synthseed.generate(1.5),
            lambda: synthseed.generate(0, "ja_jp", 1),
            lambda: synthseed.generate(0, "en_US", True),
            lambda: synthseed.generate(0, "en_US", -1),
            lambda: synthseed.generate(0, "en_US", synthseed.MAX_COUNT + 1),
            lambda: synthseed.generate(0, "en_US", 1, 1),
        ):
            with self.assertRaises(ValueError):
                bad_call()

    def test_edge_case_roundtrip_and_unicode_preservation(self):
        rows = json.loads(synthseed.render(synthseed.generate(42, "ja_JP", 14, True)))
        self.assertEqual(tuple(r["note"] for r in rows), synthseed.EDGES)
        self.assertEqual(len(rows[1]["note"]), 2)
        self.assertEqual(len(rows[2]["note"]), 2)
        self.assertEqual(len(rows[3]["note"]), 3)
        self.assertEqual(len(rows[4]["note"]), 3)

    def test_csv_safe_and_golden(self):
        raw = synthseed.render(synthseed.generate(42, "vi_VN", 14, True), "csv")
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"), newline="")))
        self.assertEqual(len(rows), 14)
        self.assertEqual(rows[8]["note"], "'=1+1")
        self.assertEqual(rows[12]["note"], "'\t=TEST")
        self.assertEqual(rows[6]["note"], "line1\nline2")
        res = run_cli(["--seed", "42", "--locale", "vi_VN", "--count", "14", "--edge-cases", "--format", "csv"])
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), GOLDEN_CSV_VI)
        for trigger in ("=1+1", " =1+1", "\t=1", "\r=1", "\n=1", "\u3000=1", "\u00a0+1", "＝1", "＋1", "－1", "＠1"):
            self.assertEqual(synthseed.csv_safe(trigger), "'" + trigger)
        self.assertEqual(synthseed.csv_safe("normal"), "normal")
        self.assertEqual(synthseed.csv_safe(123), 123)

    def test_cli_rejects_invalid_args(self):
        for args in (
            ["--seed", "-1"],
            ["--seed", str(1 << 64)],
            ["--count", "100001"],
            ["--count", "-1"],
            ["--locale", "xx"],
            ["--format", "xml"],
        ):
            with self.subTest(args=args):
                r = run_cli(args)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(r.stdout, b"")

    def test_streaming_and_bounded_chunks(self):
        for fmt in ("json", "csv"):
            out = io.BytesIO()
            synthseed.write_records(synthseed.generate(42, "ja_JP", 14, True), out, fmt)
            self.assertEqual(out.getvalue(), synthseed.render(synthseed.generate(42, "ja_JP", 14, True), fmt))

        class CountingSink:
            def __init__(self):
                self.total = 0
                self.maximum = 0

            def write(self, data):
                self.total += len(data)
                self.maximum = max(self.maximum, len(data))
                return len(data)

        sink = CountingSink()
        synthseed.write_records(synthseed.generate(42, "ja_JP", 1000, True), sink, "json")
        self.assertGreater(sink.total, 200_000)
        self.assertLess(sink.maximum, 1024)

    def test_output_exclusive_and_error_cleanup(self):
        expected_json = synthseed.render(synthseed.generate(42, "ja_JP", 14, True))
        expected_csv = synthseed.render(synthseed.generate(42, "vi_VN", 14, True), "csv")
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            out = p / "fixture.json"
            cmd = ["--seed", "42", "--locale", "ja_JP", "--count", "14", "--edge-cases", "--output", str(out)]
            res = run_cli(cmd)
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout, b"")
            self.assertEqual(out.read_bytes(), expected_json)
            self.assertEqual(list(p.glob(".synthseed-*.tmp")), [])

            # Pre-existing file is never overwritten or deleted
            res2 = run_cli(cmd)
            self.assertEqual(res2.returncode, 2)
            self.assertEqual(out.read_bytes(), expected_json)
            self.assertEqual(list(p.glob(".synthseed-*.tmp")), [])

            # Invalid options create no file
            bad = p / "no-create.json"
            res3 = run_cli(["--count", "-1", "--output", str(bad)])
            self.assertEqual(res3.returncode, 2)
            self.assertFalse(bad.exists())

            # CSV exact bytes
            csv_out = p / "fixture.csv"
            res4 = run_cli(["--seed", "42", "--locale", "vi_VN", "--count", "14", "--edge-cases", "--format", "csv", "--output", str(csv_out)])
            self.assertEqual(res4.returncode, 0)
            self.assertEqual(csv_out.read_bytes(), expected_csv)

            # Mid-stream OSError: neither destination nor temp file remains
            partial = p / "partial_oserror.json"
            def fail_write(records, stream, fmt="json"):
                stream.write(b'[{"truncated":true')
                stream.flush()
                raise OSError(errno.ENOSPC, "No space left on device")

            with mock.patch.object(synthseed, "write_records", side_effect=fail_write):
                with mock.patch.object(sys, "stderr", io.StringIO()):
                    rc = synthseed.main(["--seed", "42", "--count", "1", "--output", str(partial)])
            self.assertEqual(rc, 2)
            self.assertFalse(partial.exists())
            self.assertEqual(list(p.glob(".synthseed-*.tmp")), [])

            # Mid-stream KeyboardInterrupt: neither destination nor temp file remains
            interrupted = p / "partial_kbint.json"
            def interrupt_write(records, stream, fmt="json"):
                stream.write(b'[{"interrupted":true')
                stream.flush()
                raise KeyboardInterrupt()

            with mock.patch.object(synthseed, "write_records", side_effect=interrupt_write):
                with self.assertRaises(KeyboardInterrupt):
                    synthseed.main(["--seed", "42", "--count", "1", "--output", str(interrupted)])
            self.assertFalse(interrupted.exists())
            self.assertEqual(list(p.glob(".synthseed-*.tmp")), [])

            # Existing directory / missing parent rejected cleanly
            self.assertEqual(run_cli(["--count", "1", "--output", str(p)]).returncode, 2)
            self.assertEqual(run_cli(["--count", "1", "--output", str(p / "missing" / "a.json")]).returncode, 2)

    def test_output_no_clobber_on_concurrent_creation_and_fail_closed_link(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)

            # Case 1: another process creates dest WHILE write_records is streaming -> os.link refuses overwrite
            raced = p / "raced_link.json"
            sentinel = b"EXISTING-CONCURRENT-FILE-DO-NOT-TOUCH"
            orig_write = synthseed.write_records

            def write_and_create_dest(records, stream, fmt="json"):
                orig_write(records, stream, fmt)
                raced.write_bytes(sentinel)

            with mock.patch.object(synthseed, "write_records", side_effect=write_and_create_dest):
                with mock.patch.object(sys, "stderr", io.StringIO()):
                    rc = synthseed.main(["--seed", "42", "--count", "2", "--output", str(raced)])
            self.assertEqual(rc, 2)
            self.assertTrue(raced.exists())
            self.assertEqual(raced.read_bytes(), sentinel)
            self.assertEqual(list(p.glob(".synthseed-*.tmp")), [])

            # Case 2: filesystem without os.link support -> fail closed, never create/touch dest, clean temp file
            unsupported = p / "unsupported_fs.json"
            err_buf = io.StringIO()
            with mock.patch.object(os, "link", side_effect=OSError(errno.EOPNOTSUPP, "Operation not supported")):
                with mock.patch.object(sys, "stderr", err_buf):
                    rc = synthseed.main(["--seed", "42", "--count", "2", "--output", str(unsupported)])
            self.assertEqual(rc, 2)
            self.assertFalse(unsupported.exists())
            self.assertIn("os.link", err_buf.getvalue())
            self.assertEqual(list(p.glob(".synthseed-*.tmp")), [])

            # Case 3: concurrent replacement + write failure -> dest is NEVER unlinked because only tmp_path is unlinked
            replaced = p / "concurrent_replace.json"
            replacement_bytes = b"REPLACED-BY-ANOTHER-PROCESS"

            def create_dest_and_fail(records, stream, fmt="json"):
                stream.write(b'[{"partial":true')
                stream.flush()
                replaced.write_bytes(replacement_bytes)
                raise OSError(errno.EIO, "simulated write failure")

            with mock.patch.object(synthseed, "write_records", side_effect=create_dest_and_fail):
                with mock.patch.object(sys, "stderr", io.StringIO()):
                    rc = synthseed.main(["--seed", "42", "--count", "2", "--output", str(replaced)])
            self.assertEqual(rc, 2)
            self.assertTrue(replaced.exists())
            self.assertEqual(replaced.read_bytes(), replacement_bytes)
            self.assertEqual(list(p.glob(".synthseed-*.tmp")), [])

    def test_broken_pipe_clean_exit(self):
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPT), "--seed", "42", "--locale", "ja_JP", "--count", "100000", "--edge-cases"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _ = proc.stdout.read(64)
        proc.stdout.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")
        proc.stderr.close()
        rc = proc.wait(timeout=15)
        self.assertEqual(rc, 1)
        self.assertEqual(stderr, "")

    def test_broken_pipe_windows_oserror_simulation(self):
        # Windows UCRT raises OSError(errno.EINVAL) or WinError 232/109 on closed stdout pipe
        class WinPipeError(OSError):
            def __init__(self, err, winerror):
                super().__init__(err, "pipe closed")
                self.winerror = winerror

        for label, exc, fake_os in (
            ("win_einval", OSError(errno.EINVAL, "Invalid argument"), "nt"),
            ("win_error_no_data", WinPipeError(errno.EINVAL, 232), "nt"),
            ("win_error_broken_pipe", WinPipeError(errno.EPIPE, 109), "nt"),
            ("posix_epipe", OSError(errno.EPIPE, "Broken pipe"), "posix"),
        ):
            with self.subTest(case=label):
                err_buf = io.StringIO()
                with mock.patch.object(synthseed.os, "name", fake_os), \
                     mock.patch.object(synthseed, "write_records", side_effect=exc), \
                     mock.patch.object(synthseed, "_silence_broken_stdout") as silence_mock, \
                     mock.patch.object(sys, "stderr", err_buf):
                    rc = synthseed.main(["--seed", "42", "--count", "1"])
                self.assertEqual(rc, 1)
                self.assertEqual(err_buf.getvalue(), "")
                silence_mock.assert_called_once()

        # EINVAL on --output (not stdout) must NOT be treated as broken pipe
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "einval_out.json"
            err_buf = io.StringIO()
            with mock.patch.object(synthseed.os, "name", "nt"), \
                 mock.patch.object(synthseed, "_write_output_no_clobber", side_effect=OSError(errno.EINVAL, "Invalid argument")), \
                 mock.patch.object(sys, "stderr", err_buf):
                rc = synthseed.main(["--seed", "42", "--count", "1", "--output", str(out)])
            self.assertEqual(rc, 2)
            self.assertIn("output error", err_buf.getvalue())

    def test_examples_fixtures_match_exact_bytes(self):
        fixtures = ROOT / "examples" / "fixtures"
        if not fixtures.exists():
            self.skipTest("examples/fixtures not present")
        for fname, loc, fmt in (
            ("ja_JP.json", "ja_JP", "json"),
            ("vi_VN.json", "vi_VN", "json"),
            ("en_US.json", "en_US", "json"),
            ("vi_VN.csv", "vi_VN", "csv"),
        ):
            expected = synthseed.render(synthseed.generate(42, loc, 14, True), fmt)
            self.assertEqual((fixtures / fname).read_bytes(), expected, fname)

    def test_100k_cli_golden(self):
        t0 = time.monotonic()
        r = run_cli(["--seed", "42", "--locale", "ja_JP", "--count", "100000", "--edge-cases"])
        elapsed = time.monotonic() - t0
        self.assertEqual(r.returncode, 0)
        self.assertLess(len(r.stdout), 40 * 1024 * 1024)
        self.assertEqual(len(json.loads(r.stdout)), 100_000)
        self.assertEqual(hashlib.sha256(r.stdout).hexdigest(), GOLDEN_100K_JA)
        print(f"BENCH {elapsed:.4f}s {len(r.stdout)} bytes {GOLDEN_100K_JA}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
