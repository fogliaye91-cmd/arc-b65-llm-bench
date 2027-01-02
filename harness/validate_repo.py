#!/usr/bin/env python3
"""Validate repository scripts, JSON data, fixture checksums, and generated site assets.

Checks performed (pure Python 3 standard library only):
  1. Compile all harness/*.py and tests/*.py files with py_compile.
  2. Parse every .json file across data/, fixtures/, profiles/, prompts/, and results/.
  3. Validate core JSON structures (including legacy results.json formats).
  4. Verify every SHA-256 checksum listed in fixtures/SHA256SUMS using hashlib.
  5. Run harness/build_site.py --check to confirm docs/assets/{data,prompts}.js are up to date.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import py_compile
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PY_COMPILE_DIRS = ("harness", "tests")
JSON_DIRS = ("data", "fixtures", "profiles", "prompts", "results")
SUMMARY_REQUIRED_FIELDS = ("date", "model", "engine", "version", "gpu_count")
DIORAMA_REQUIRED_FIELDS = (
    "no",
    "title",
    "difficulty",
    "chars",
    "paragraphs",
    "source",
    "prompt",
)
SANITY_REQUIRED_FIELDS = (
    "id",
    "kind",
    "expected",
    "content",
    "category",
    "content_sha256",
)
PARITY_REQUIRED_FIELDS = ("id", "prompt", "sha256")
IDENTITY_REQUIRED_DICTS = (
    "hardware",
    "engine",
    "model",
    "quant_disclosure",
    "runtime",
    "protocol",
)
SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")


def relpath(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def is_pos_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def check_py_compile(root: Path) -> tuple[int, list[str]]:
    errors: list[str] = []
    py_files: list[Path] = []
    for dirname in PY_COMPILE_DIRS:
        target_dir = root / dirname
        if not target_dir.is_dir():
            errors.append(f"{relpath(target_dir, root)}: directory not found")
            continue
        dir_py_files = sorted(target_dir.glob("*.py"))
        if not dir_py_files:
            errors.append(f"{relpath(target_dir, root)}: no Python files found")
            continue
        py_files.extend(dir_py_files)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        for index, py_file in enumerate(py_files):
            cfile = tmp_path / f"{index}_{py_file.stem}.pyc"
            try:
                py_compile.compile(str(py_file), cfile=str(cfile), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"{relpath(py_file, root)}: {exc.msg}")
            except OSError as exc:
                errors.append(f"{relpath(py_file, root)}: {exc}")

    return len(py_files), errors


def parse_all_json(root: Path) -> tuple[dict[Path, object], list[str]]:
    parsed: dict[Path, object] = {}
    errors: list[str] = []

    for dirname in JSON_DIRS:
        base = root / dirname
        if not base.is_dir():
            errors.append(f"{dirname}/: directory not found")
            continue
        for json_file in sorted(base.rglob("*.json")):
            try:
                with json_file.open("r", encoding="utf-8") as fh:
                    parsed[json_file] = json.load(fh)
            except (UnicodeDecodeError, json.JSONDecodeError, OSError) as exc:
                errors.append(f"{relpath(json_file, root)}: {exc}")

    return parsed, errors


def validate_summary_schema(path: Path, data: object, root: Path) -> list[str]:
    label = relpath(path, root)
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{label}: top-level value must be an object"]

    for lang in ("zh", "en"):
        records = data.get(lang)
        if not isinstance(records, list) or not records:
            errors.append(f"{label}: '{lang}' must be a non-empty list")
            continue
        for idx, record in enumerate(records):
            if not isinstance(record, dict):
                errors.append(f"{label}: {lang}[{idx}] must be an object")
                continue
            missing = [k for k in SUMMARY_REQUIRED_FIELDS if k not in record]
            if missing:
                errors.append(
                    f"{label}: {lang}[{idx}] missing required field(s): "
                    + ", ".join(missing)
                )

    zh = data.get("zh")
    en = data.get("en")
    if isinstance(zh, list) and isinstance(en, list) and len(zh) != len(en):
        errors.append(f"{label}: len(zh)={len(zh)} != len(en)={len(en)}")

    translations = data.get("translations_en")
    if not isinstance(translations, list):
        errors.append(f"{label}: 'translations_en' must be a list of [zh, en] pairs")
    else:
        for idx, pair in enumerate(translations):
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(isinstance(item, str) for item in pair)
            ):
                errors.append(
                    f"{label}: translations_en[{idx}] must be a [zh, en] string pair"
                )

    return errors


def validate_diorama_schema(path: Path, data: object, root: Path) -> list[str]:
    label = relpath(path, root)
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{label}: top-level value must be an object"]

    prompts = data.get("prompts")
    if not isinstance(prompts, list) or not prompts:
        errors.append(f"{label}: 'prompts' must be a non-empty list")
        return errors

    count = data.get("count")
    if count is not None and (not is_pos_int(count) or count != len(prompts)):
        errors.append(f"{label}: count={count!r} does not match len(prompts)={len(prompts)}")

    for idx, item in enumerate(prompts):
        if not isinstance(item, dict):
            errors.append(f"{label}: prompts[{idx}] must be an object")
            continue
        missing = [k for k in DIORAMA_REQUIRED_FIELDS if k not in item]
        if missing:
            errors.append(
                f"{label}: prompts[{idx}] missing required field(s): " + ", ".join(missing)
            )

    return errors


def validate_profile_schema(path: Path, data: object, root: Path) -> list[str]:
    label = relpath(path, root)
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{label}: top-level value must be an object"]

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append(f"{label}: 'name' must be a non-empty string")

    hardware = data.get("hardware")
    if not isinstance(hardware, dict):
        errors.append(f"{label}: 'hardware' must be an object")
    else:
        if not isinstance(hardware.get("gpu_model"), str) or not hardware["gpu_model"].strip():
            errors.append(f"{label}: hardware.gpu_model must be a non-empty string")
        if not is_pos_int(hardware.get("gpu_count")):
            errors.append(f"{label}: hardware.gpu_count must be a positive integer")

    for section in ("runtime_defaults", "protocol"):
        if not isinstance(data.get(section), dict):
            errors.append(f"{label}: '{section}' must be an object")

    return errors


def validate_sanity_schema(path: Path, data: object, root: Path) -> list[str]:
    label = relpath(path, root)
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{label}: top-level value must be an object"]

    if "schema" not in data:
        errors.append(f"{label}: missing 'schema' field")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        errors.append(f"{label}: 'name' must be a non-empty string")

    items = data.get("items")
    if not isinstance(items, list) or len(items) != 12:
        errors.append(
            f"{label}: 'items' must be a list of 12 items (got {len(items) if isinstance(items, list) else type(items).__name__})"
        )
        return errors

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{label}: items[{idx}] must be an object")
            continue
        missing = [k for k in SANITY_REQUIRED_FIELDS if k not in item]
        if missing:
            errors.append(
                f"{label}: items[{idx}] missing required field(s): " + ", ".join(missing)
            )

    return errors


def validate_parity_prompts_schema(path: Path, data: object, root: Path) -> list[str]:
    label = relpath(path, root)
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{label}: top-level value must be an object"]

    if "schema" not in data:
        errors.append(f"{label}: missing 'schema' field")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        errors.append(f"{label}: 'name' must be a non-empty string")

    items = data.get("items")
    if not isinstance(items, list) or len(items) < 20:
        errors.append(
            f"{label}: 'items' must be a list of at least 20 items "
            f"(got {len(items) if isinstance(items, list) else type(items).__name__})"
        )
        return errors

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{label}: items[{idx}] must be an object")
            continue
        missing = [k for k in PARITY_REQUIRED_FIELDS if k not in item]
        if missing:
            errors.append(
                f"{label}: items[{idx}] missing required field(s): " + ", ".join(missing)
            )

    return errors


def validate_results_file_schema(path: Path, data: object, root: Path) -> list[str]:
    label = relpath(path, root)
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{label}: top-level value must be an object"]

    if "suites" in data:
        suites = data.get("suites")
        if not isinstance(suites, dict):
            return [f"{label}: 'suites' must be an object"]
        speed = suites.get("speed")
        if not isinstance(speed, dict):
            return [f"{label}: 'suites.speed' must be an object"]
        cells = speed.get("cells")
    elif "cells" in data:
        # Legacy flat results.json format supported by harness/compile_report.py
        cells = data.get("cells")
    else:
        return [f"{label}: must contain either 'suites.speed.cells' or legacy flat 'cells'"]

    if not isinstance(cells, dict) or not cells:
        return [f"{label}: speed cells must be a non-empty object"]

    for cell_name, cell in cells.items():
        if not isinstance(cell, dict):
            errors.append(f"{label}: cell '{cell_name}' must be an object")
            continue
        has_standard = isinstance(cell.get("median"), dict)
        has_legacy = "median_post_tps" in cell or "median_prefill_tps" in cell
        if not (has_standard or has_legacy):
            errors.append(
                f"{label}: cell '{cell_name}' must contain 'median' object "
                "or legacy 'median_post_tps'/'median_prefill_tps'"
            )

    return errors


def validate_identity_schema(path: Path, data: object, root: Path) -> list[str]:
    label = relpath(path, root)
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{label}: top-level value must be an object"]

    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        errors.append(f"{label}: 'run_id' must be a non-empty string")

    for section in IDENTITY_REQUIRED_DICTS:
        if not isinstance(data.get(section), dict):
            errors.append(f"{label}: '{section}' must be an object")

    return errors


def validate_parity_summary_schema(path: Path, data: object, root: Path) -> list[str]:
    label = relpath(path, root)
    if not isinstance(data, dict):
        return [f"{label}: top-level value must be an object"]

    spec_parity = data.get("spec_parity")
    if not isinstance(spec_parity, dict):
        return [f"{label}: 'spec_parity' must be an object"]

    status = spec_parity.get("status")
    if not isinstance(status, str) or not status.strip():
        return [f"{label}: 'spec_parity.status' must be a non-empty string"]

    return []


def check_json_schemas(root: Path, parsed: dict[Path, object]) -> tuple[int, list[str]]:
    errors: list[str] = []
    checked = 0

    required_files = (
        (root / "data" / "summary.json", validate_summary_schema),
        (root / "prompts" / "diorama-100.json", validate_diorama_schema),
        (root / "fixtures" / "sanity-12.json", validate_sanity_schema),
        (root / "fixtures" / "parity-prompts.json", validate_parity_prompts_schema),
    )

    for path, validator in required_files:
        if not path.is_file():
            errors.append(f"{relpath(path, root)}: required file not found")
            continue
        if path in parsed:
            checked += 1
            errors.extend(validator(path, parsed[path], root))

    profiles_dir = root / "profiles"
    if profiles_dir.is_dir():
        profile_files = sorted(profiles_dir.glob("*.json"))
        if not profile_files:
            errors.append("profiles/: no profile JSON files found")
        for path in profile_files:
            if path in parsed:
                checked += 1
                errors.extend(validate_profile_schema(path, parsed[path], root))

    results_dir = root / "results"
    if results_dir.is_dir():
        for path in sorted(results_dir.glob("*/*.json")):
            if path not in parsed:
                continue
            if path.name == "results.json":
                checked += 1
                errors.extend(validate_results_file_schema(path, parsed[path], root))
            elif path.name == "identity.json":
                checked += 1
                errors.extend(validate_identity_schema(path, parsed[path], root))
            elif path.name == "parity-summary.json":
                checked += 1
                errors.extend(validate_parity_summary_schema(path, parsed[path], root))

    return checked, errors


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_fixture_checksums(root: Path) -> tuple[int, list[str]]:
    fixtures_dir = root / "fixtures"
    sums_path = fixtures_dir / "SHA256SUMS"
    errors: list[str] = []

    if not sums_path.is_file():
        return 0, [f"{relpath(sums_path, root)}: file not found"]

    try:
        lines = sums_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return 0, [f"{relpath(sums_path, root)}: {exc}"]

    checked = 0
    resolved_fixtures = fixtures_dir.resolve()
    for lineno, raw_line in enumerate(lines, 1):
        line = raw_line.strip()
        if not line:
            continue
        match = SHA256_LINE_RE.match(raw_line.rstrip("\r\n"))
        if not match:
            errors.append(
                f"{relpath(sums_path, root)}:{lineno}: invalid SHA256SUMS entry format"
            )
            continue

        expected_hash = match.group(1).lower()
        target_rel = match.group(2)
        target_path = fixtures_dir / target_rel
        try:
            resolved_target = target_path.resolve()
            if not resolved_target.is_relative_to(resolved_fixtures):
                errors.append(
                    f"{relpath(sums_path, root)}:{lineno}: path escapes fixtures/: {target_rel}"
                )
                continue
        except OSError as exc:
            errors.append(f"{relpath(sums_path, root)}:{lineno}: {exc}")
            continue

        if not target_path.is_file():
            errors.append(f"{relpath(target_path, root)}: missing fixture listed in SHA256SUMS")
            continue

        checked += 1
        actual_hash = sha256_file(target_path)
        if actual_hash != expected_hash:
            errors.append(
                f"{relpath(target_path, root)}: SHA-256 mismatch "
                f"(expected {expected_hash}, got {actual_hash})"
            )

    if checked == 0 and not errors:
        errors.append(f"{relpath(sums_path, root)}: no checksum entries found")

    return checked, errors


def check_build_site(root: Path) -> list[str]:
    build_site = root / "harness" / "build_site.py"
    if not build_site.is_file():
        return [f"{relpath(build_site, root)}: script not found"]

    proc = subprocess.run(
        [sys.executable, str(build_site), "--check"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.stdout:
        print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="", file=sys.stderr)

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        summary = detail[-1] if detail else f"exit status {proc.returncode}"
        return [f"harness/build_site.py --check failed (exit {proc.returncode}): {summary}"]

    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate harness scripts, JSON files, fixtures, and generated site assets."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root directory (default: auto-detected from script location)",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()

    all_errors: list[str] = []

    py_count, py_errors = check_py_compile(root)
    if py_errors:
        all_errors.extend(py_errors)
        print(f"[FAIL] py_compile: {len(py_errors)} error(s) across {py_count} script(s)")
    else:
        print(f"[OK]   py_compile: {py_count} harness and test script(s) compiled cleanly")

    parsed_json, json_errors = parse_all_json(root)
    if json_errors:
        all_errors.extend(json_errors)
        print(
            f"[FAIL] json_parse: {len(json_errors)} error(s) "
            f"({len(parsed_json)} valid JSON file(s) parsed)"
        )
    else:
        print(f"[OK]   json_parse: {len(parsed_json)} JSON file(s) parsed as valid UTF-8 JSON")

    schema_count, schema_errors = check_json_schemas(root, parsed_json)
    if schema_errors:
        all_errors.extend(schema_errors)
        print(f"[FAIL] json_schema: {len(schema_errors)} error(s) across {schema_count} file(s)")
    else:
        print(f"[OK]   json_schema: {schema_count} core JSON file(s) passed schema checks")

    fixture_count, fixture_errors = check_fixture_checksums(root)
    if fixture_errors:
        all_errors.extend(fixture_errors)
        print(f"[FAIL] fixtures_sha256: {len(fixture_errors)} error(s)")
    else:
        print(f"[OK]   fixtures_sha256: {fixture_count} fixture checksum(s) verified")

    site_errors = check_build_site(root)
    if site_errors:
        all_errors.extend(site_errors)
        print("[FAIL] build_site: generated docs/assets files failed --check")
    else:
        print("[OK]   build_site: docs/assets/data.js and docs/assets/prompts.js are up to date")

    if all_errors:
        print("\nValidation failed:", file=sys.stderr)
        for err in all_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("\nAll repository checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
