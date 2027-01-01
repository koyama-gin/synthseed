"""SynthSeed: deterministic synthetic multilingual QA fixture generator."""
import argparse
import csv
import errno
import io
import json
import os
import shutil
import sys
import tempfile

VERSION = "0.1.2"
MASK = (1 << 64) - 1
MAX_COUNT = 100_000
LOCALES = ("ja_JP", "vi_VN", "en_US")
FIELDS = ("schema_version", "id", "locale", "display_name", "email", "address", "note")

# Fictional labels only: no contacts, actual postal addresses or sourced PII.
WORDS = {
    "ja_JP": (("架空", "試験", "サンプル", "仮想"), ("青", "紅", "星", "月"), "架空テスト地区"),
    "vi_VN": (("Mẫu", "Thử", "Giả lập", "Kiểm thử"), ("Mây", "Sao", "Trăng", "Nắng"), "Khu kiểm thử giả lập"),
    "en_US": (("Fixture", "Sample", "Synthetic", "Test"), ("Cloud", "Star", "Moon", "Sun"), "Fictional Test District"),
}
EDGES = ("ＡＢＣ１２３", "e\u0301", "か\u3099", "a\u0306\u0301", "👩\u200d💻",
         " leading space", "line1\nline2", 'comma,"quote"', "=1+1", "+TEST", "-TEST", "@TEST", "\t=TEST", "")

_LINK_UNSUPPORTED_ERRNOS = frozenset(
    getattr(errno, name)
    for name in ("EOPNOTSUPP", "ENOTSUP", "EPERM", "EXDEV", "ENOSYS", "EMLINK", "EACCES")
    if hasattr(errno, name)
)


class SplitMix64:
    """Fixed unsigned-64-bit SplitMix64; no Python random dependency."""
    def __init__(self, seed):
        if type(seed) is not int or not 0 <= seed <= MASK:
            raise ValueError("seed must be an unsigned 64-bit integer")
        self.state = seed

    def next(self):
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def choose(self, values):
        n = len(values)
        if n == 0:
            raise ValueError("values must not be empty")
        cutoff = (1 << 64) - ((1 << 64) % n)
        while True:
            r = self.next()
            if r < cutoff:
                return values[r % n]


def generate(seed=0, locale="en_US", count=10, edge_cases=False):
    """Yield schema v1 records in stable order; edge values rotate predictably."""
    rng = SplitMix64(seed)
    if locale not in LOCALES:
        raise ValueError("unsupported locale")
    if type(count) is not int or not 0 <= count <= MAX_COUNT:
        raise ValueError(f"count must be 0..{MAX_COUNT}")
    if type(edge_cases) is not bool:
        raise ValueError("edge_cases must be boolean")
    first, second, district = WORDS[locale]

    def rows():
        for i in range(count):
            key = f"synthetic-{seed:016x}-{i+1:06d}"
            yield dict(schema_version=1, id=key, locale=locale,
                       display_name=f"{rng.choose(first)} {rng.choose(second)} {i+1:06d}",
                       email=key + "@example.invalid",
                       address=f"{district} / TEST-ONLY-{i+1:06d}",
                       note=EDGES[i % len(EDGES)] if edge_cases else "synthetic-only")
    return rows()


def csv_safe(value):
    """Neutralize ASCII/fullwidth spreadsheet formula triggers incl leading whitespace."""
    if not isinstance(value, str):
        return value
    stripped = value.lstrip()
    if value.startswith(("\t", "\r", "\n")) or stripped.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + value
    return value


def write_records(records, stream, format="json"):
    """Write stable UTF-8 bytes to a binary stream, one record at a time."""
    if format == "json":
        stream.write(b"[")
        first = True
        for record in records:
            if not first:
                stream.write(b",")
            stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            first = False
        stream.write(b"]\n")
        return
    if format != "csv":
        raise ValueError("format must be json or csv")
    row_buffer = io.StringIO(newline="")
    writer = csv.DictWriter(row_buffer, fieldnames=FIELDS, lineterminator="\n", quoting=csv.QUOTE_ALL)

    def flush_row():
        stream.write(row_buffer.getvalue().encode("utf-8"))
        row_buffer.seek(0)
        row_buffer.truncate(0)

    writer.writeheader()
    flush_row()
    for record in records:
        writer.writerow({k: csv_safe(v) for k, v in record.items()})
        flush_row()


def render(records, format="json"):
    """Return bytes in memory; for large output prefer write_records."""
    output = io.BytesIO()
    write_records(records, output, format)
    return output.getvalue()


def _unlink_if_same_inode(path, expected_stat):
    """Best-effort unlink only if path still refers to the exact file we created."""
    if expected_stat is None or expected_stat.st_ino == 0:
        return
    try:
        current_stat = os.lstat(path)
        if os.path.samestat(current_stat, expected_stat):
            os.unlink(path)
    except OSError:
        pass


def _copy_to_exclusive_output(src_path, dest_path):
    """Fallback when os.link is unsupported: exclusive 'xb' write with inode-checked cleanup."""
    created_stat = None
    try:
        with open(dest_path, "xb") as dst_stream:
            created_stat = os.fstat(dst_stream.fileno())
            with open(src_path, "rb") as src_stream:
                shutil.copyfileobj(src_stream, dst_stream, length=65536)
            dst_stream.flush()
    except BaseException:
        _unlink_if_same_inode(dest_path, created_stat)
        raise


def _write_output_no_clobber(records, dest_path, format="json"):
    """Stream to a same-directory temp file, then publish no-clobber via os.link (or 'xb' fallback)."""
    if os.path.lexists(dest_path):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), dest_path)
    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=dest_dir, prefix=".synthseed-", suffix=".tmp", delete=False
        ) as tmp_stream:
            tmp_path = tmp_stream.name
            write_records(records, tmp_stream, format)
            tmp_stream.flush()
        try:
            os.link(tmp_path, dest_path)
        except OSError as exc:
            if exc.errno in _LINK_UNSUPPORTED_ERRNOS and not os.path.lexists(dest_path):
                _copy_to_exclusive_output(tmp_path, dest_path)
            else:
                raise
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _silence_broken_stdout():
    """Redirect stdout fd to os.devnull so Python shutdown does not print BrokenPipeError."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, sys.stdout.fileno())
        finally:
            os.close(devnull)
    except (OSError, AttributeError, io.UnsupportedOperation):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="Reproducible fictional QA fixture generator")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--locale", choices=LOCALES, default="en_US")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--edge-cases", action="store_true")
    parser.add_argument("--format", choices=("json", "csv"), default="json")
    parser.add_argument("--output", help="Write exact UTF-8 to new file; refuse overwrite")
    parser.add_argument("--version", action="version", version=VERSION)
    args = parser.parse_args(argv)
    try:
        records = generate(args.seed, args.locale, args.count, args.edge_cases)
    except ValueError as e:
        parser.error(str(e))
    try:
        if args.output:
            _write_output_no_clobber(records, args.output, args.format)
        else:
            write_records(records, sys.stdout.buffer, args.format)
            sys.stdout.buffer.flush()
    except BrokenPipeError:
        _silence_broken_stdout()
        return 1
    except OSError as exc:
        print(f"synthseed: output error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
