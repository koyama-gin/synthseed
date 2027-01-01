# SynthSeed

Deterministic, zero-dependency synthetic QA fixture generator for **Japanese (`ja_JP`)**, **Vietnamese (`vi_VN`)**, and **English (`en_US`)** — built on the Python 3.11+ standard library.

## Features

- **Cross-platform deterministic PRNG**: Fixed unsigned 64-bit `SplitMix64` (no dependency on Python's `random` module or `PYTHONHASHSEED`). Not a cryptographic RNG.
- **Multilingual & Unicode edge cases**: Fullwidth characters (`ＡＢＣ１２３`), NFD combining marks (`é`, `が`, `ắ`), ZWJ emoji (`👩‍💻`), leading whitespace, embedded newlines, quotes, and spreadsheet formula strings.
- **Synthetic labels & `.invalid` emails**: Uses fictional labels, test-only addresses, and RFC 2606 `.invalid` email addresses (`@example.invalid`) to avoid real domains, with no network calls or telemetry. (Using `.invalid` is a standard safeguard, not a guarantee against misconfigured local mail relays or custom sinks.)
- **Streaming JSON & CSV with fail-closed no-clobber `--output`**: Streams one record at a time as UTF-8 LF without BOM. `--output` writes to a private same-directory temporary file and publishes no-clobber via `os.link`, never modifying or unlinking the destination path if publishing fails. **Filesystem requirement**: `--output` requires a filesystem supporting hard links (`os.link`) in the target directory (standard on Linux ext4/xfs/tmpfs, macOS APFS, and Windows NTFS); on filesystems without hard-link support (such as FAT32/exFAT or restricted network mounts), `--output` fails closed without touching the destination path. Temporary-file cleanup on normal Python I/O errors or `KeyboardInterrupt` is **best-effort** and cannot be guaranteed on `SIGKILL`, sudden crashes, power loss, or concurrent external filesystem mutations.
- **CSV formula mitigation**: Quotes all fields (`QUOTE_ALL`) and prefixes an apostrophe (`'`) for common leading ASCII/fullwidth formula triggers (`=`, `+`, `-`, `@`, `＝`, `＋`, `－`, `＠`, including after leading whitespace) and leading `\t`, `\r`, `\n`. This is a basic mitigation, not a universal defense for every input or spreadsheet import mode; use JSON for raw, source-faithful fixtures.

## Quick Start

SynthSeed is **not** published on PyPI. Run it directly from source or install from a local checkout or local wheel path:

```bash
# Run directly with Python 3.11+ (stdlib only)
python synthseed.py --seed 42 --locale ja_JP --count 14 --edge-cases --output fixture.json
python synthseed.py --seed 42 --locale vi_VN --count 14 --edge-cases --format csv --output fixture.csv

# Install from local source checkout (requires setuptools)
python -m pip install --no-deps .
synthseed --seed 42 --locale en_US --count 14 --edge-cases

# Or install offline from a local wheel file
python -m pip install --no-index --no-deps dist/synthseed-0.1.2-py3-none-any.whl
```

### Python API

```python
from synthseed import generate, render, write_records

data = render(generate(seed=42, locale="en_US", count=14, edge_cases=True), format="json")

with open("fixture.json", "xb") as fh:
    write_records(generate(seed=42, locale="ja_JP", count=1000, edge_cases=True), fh, format="json")
```

### Limits & Schema v1

- **Seed**: unsigned 64-bit integer (`0` to `2^64 - 1`). Not suitable for cryptographic use.
- **Count**: `0` to `100,000` records per run.
- **Schema v1 fields**: `schema_version` (`1`), `id`, `locale`, `display_name`, `email`, `address`, `note`.
- **ID uniqueness**: Unique within a single seed/run (`synthetic-<16-hex-seed>-<6-digit-index>`). Combine `locale + id` if merging multiple locales.
- **Windows PowerShell 5.x note**: Use `--output <path>` instead of `>` redirection so PowerShell 5.x does not re-encode UTF-8 bytes as UTF-16LE.

## Testing

```bash
python -m unittest -v test_synthseed.py
# or
pytest -v test_synthseed.py
```

Optional Playwright form roundtrip demo (`examples/playwright_form_check.py`) tests a local offline synthetic HTML form and requires Playwright plus a Chromium binary.

## Tiếng Việt (VI)

Sinh dữ liệu QA giả lập tái lập theo `seed` cố định bằng thư viện chuẩn Python 3.11+ (chưa xuất bản lên PyPI — chạy trực tiếp từ source hoặc cài qua `python -m pip install --no-deps .` / đường dẫn wheel cục bộ). Hỗ trợ `ja_JP`, `vi_VN`, `en_US` cùng 14 edge case Unicode (NFD, fullwidth, ZWJ emoji, xuống dòng, dấu phẩy/nháy kép, chuỗi công thức). JSON giữ nguyên dữ liệu gốc; CSV bọc ngoặc toàn bộ trường và chèn dấu `'` trước các ký tự kích hoạt công thức phổ biến (chỉ là biện pháp giảm thiểu cơ bản, không bảo vệ mọi input hay mọi chế độ nhập bảng tính). `--output` ghi vào tệp tạm cùng thư mục và xuất bản không ghi đè (no-clobber) qua `os.link` (yêu cầu hệ thống tệp hỗ trợ hard link như Linux ext4/tmpfs, macOS APFS, Windows NTFS; nếu không hỗ trợ sẽ fail closed và không chạm tới tệp đích); việc dọn tệp tạm khi lỗi Python thông thường mang tính best-effort, không bảo đảm khi tiến trình bị kill/crash. Không dùng dữ liệu cá nhân thật, dùng tên miền `.invalid` (RFC 2606), không kết nối mạng.

## 日本語 (JA)

Python 3.11+ 標準ライブラリのみで動作する、固定シード対応の架空QAテストデータ生成CLIです（PyPI未公開のため、ソースから直接実行するかローカルパス／wheelファイルからインストールしてください）。`ja_JP` / `vi_VN` / `en_US` と結合文字・全角文字・ZWJ絵文字・改行・数式文字列などの境界値に対応しています。JSONは元の値を保持し、CSVは一般的な数式開始文字に対する基本的な緩和策として先頭に `'` を付与しますが、すべての入力や表計算ソフトの読み込み設定に対する完全な防御ではありません。`--output` は同一ディレクトリの一時ファイルに書き出した後、`os.link` による上書き防止（no-clobber）で公開します（ext4/APFS/NTFS等のハードリンク対応ファイルシステムが必要、非対応環境では宛先ファイルに触れず fail closed）。通常のPython例外時の一時ファイル削除はベストエフォートであり、強制終了・クラッシュ時は保証されません。実在の個人情報やネットワーク通信は使用しません（暗号用途には非対応）。

## License

Released under the [MIT License](LICENSE).
