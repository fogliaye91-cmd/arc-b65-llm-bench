#!/usr/bin/env python3
"""Verify WCAG 2.2 Level AA contrast ratios for all dashboard palettes.

Parses `:root` CSS variables and the `PALETTES` array in `docs/index.html`,
computes WCAG 2.2 relative luminance contrast ratios (including alpha-blended
`--accent-soft` surfaces), and exits non-zero if any pair fails:
  - Normal text: >= 4.5:1 (WCAG 2.2 SC 1.4.3 / Technique G18)
  - Large text:  >= 3.0:1 (WCAG 2.2 SC 1.4.3 / Technique G145)
  - Non-text UI & chart graphics: >= 3.0:1 (WCAG 2.2 SC 1.4.11 / G207 / G209)

Pure Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HTML_PATH = ROOT / "docs" / "index.html"
DEFAULT_PALETTE_ID = "04"

NORMAL_TEXT_MIN = 4.5
LARGE_TEXT_MIN = 3.0
NON_TEXT_MIN = 3.0

ROOT_TO_PALETTE_KEYS = {
    "--primary": "primary",
    "--secondary": "secondary",
    "--secondary-text": "secondaryText",
    "--on-secondary": "onSecondary",
    "--accent": "accent",
    "--accent-text": "accentText",
    "--accent-soft": "accentSoft",
    "--bg-page": "bgPage",
    "--bg-surface": "bgSurface",
    "--bg-subtle": "bgSubtle",
    "--text-main": "textMain",
    "--text-muted": "textMuted",
    "--border": "border",
    "--control-border": "controlBorder",
    "--dual-bar": "dualBar",
    "--single-bar": "singleBar",
}

REQUIRED_PALETTE_KEYS = tuple(ROOT_TO_PALETTE_KEYS.values()) + ("id", "name", "colorScheme")
VALID_COLOR_SCHEMES = ("light", "dark")


def parse_hex(color: str) -> tuple[float, float, float]:
    value = color.strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError(f"Expected 6-digit hex color, got: {color!r}")
    return (
        int(value[1:3], 16),
        int(value[3:5], 16),
        int(value[5:7], 16),
    )


def parse_rgba(color: str) -> tuple[tuple[float, float, float], float]:
    value = color.strip()
    if value.startswith("#"):
        return parse_hex(value), 1.0
    match = re.fullmatch(
        r"rgba\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d*(?:\.\d+)?)\s*\)",
        value,
    )
    if not match:
        raise ValueError(f"Expected rgba(r, g, b, a) or #RRGGBB color, got: {color!r}")
    r, g, b, a = (float(group) for group in match.groups())
    if not (0.0 <= a <= 1.0):
        raise ValueError(f"Alpha out of range [0, 1]: {color!r}")
    return (r, g, b), a


def composite_over(
    fg_rgb: tuple[float, float, float],
    alpha: float,
    bg_rgb: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        fg_rgb[0] * alpha + bg_rgb[0] * (1.0 - alpha),
        fg_rgb[1] * alpha + bg_rgb[1] * (1.0 - alpha),
        fg_rgb[2] * alpha + bg_rgb[2] * (1.0 - alpha),
    )


def relative_luminance(rgb: tuple[float, float, float]) -> float:
    def linearize(channel: float) -> float:
        srgb = channel / 255.0
        if srgb <= 0.04045:
            return srgb / 12.92
        return ((srgb + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * linearize(r) + 0.7152 * linearize(g) + 0.0722 * linearize(b)


def contrast_ratio(
    c1: tuple[float, float, float],
    c2: tuple[float, float, float],
) -> float:
    l1 = relative_luminance(c1)
    l2 = relative_luminance(c2)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def parse_root_vars(html: str) -> dict[str, str]:
    match = re.search(r":root\s*\{([^}]*)\}", html, re.DOTALL)
    if not match:
        raise ValueError("Could not find `:root { ... }` block in HTML")
    block = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.DOTALL)
    variables: dict[str, str] = {}
    for prop, val in re.findall(r"(--[a-zA-Z0-9-]+)\s*:\s*([^;]+);", block):
        variables[prop.strip()] = val.strip()
    return variables


def parse_root_color_scheme(html: str) -> str | None:
    match = re.search(r":root\s*\{([^}]*)\}", html, re.DOTALL)
    if not match:
        raise ValueError("Could not find `:root { ... }` block in HTML")
    block = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.DOTALL)
    scheme_match = re.search(r"\bcolor-scheme\s*:\s*([^;]+);", block)
    return scheme_match.group(1).strip() if scheme_match else None


def check_placeholder_rule(html: str) -> list[str]:
    style_blocks = re.findall(r"<style\b[^>]*>(.*?)</style>", html, re.DOTALL | re.IGNORECASE)
    css = "\n".join(style_blocks) if style_blocks else html
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    rules = re.findall(r"::placeholder\s*\{([^}]*)\}", css, re.DOTALL | re.IGNORECASE)
    if not rules:
        return ["Missing `::placeholder` CSS rule in docs/index.html"]

    has_color = any(
        re.search(r"\bcolor\s*:\s*var\(\s*--text-muted\s*\)\s*(?:;|$)", body, re.IGNORECASE)
        for body in rules
    )
    has_opacity = any(
        re.search(r"\bopacity\s*:\s*1(?:\.0+)?\s*(?:;|$)", body, re.IGNORECASE)
        for body in rules
    )
    errors: list[str] = []
    if not has_color:
        errors.append("`::placeholder` CSS rule must set `color: var(--text-muted)`")
    if not has_opacity:
        errors.append("`::placeholder` CSS rule must set `opacity: 1`")
    return errors


def parse_palettes(html: str) -> list[dict[str, str]]:
    match = re.search(
        r"const\s+PALETTES\s*=\s*\[(.*?)\];",
        html,
        re.DOTALL,
    )
    if not match:
        raise ValueError("Could not find `const PALETTES = [...];` in HTML")

    palettes: list[dict[str, str]] = []
    for obj_body in re.findall(r"\{([^{}]*)\}", match.group(1)):
        entry: dict[str, str] = {}
        for key, val in re.findall(r'(\w+)\s*:\s*"([^"]*)"', obj_body):
            entry[key] = val.strip()
        if entry:
            palettes.append(entry)

    if not palettes:
        raise ValueError("Parsed zero entries from `PALETTES`")
    return palettes


def check_root_sync(
    root_vars: dict[str, str],
    palettes: list[dict[str, str]],
    root_color_scheme: str | None = None,
) -> list[str]:
    errors: list[str] = []
    default_palette = next(
        (p for p in palettes if p.get("id") == DEFAULT_PALETTE_ID),
        None,
    )
    if default_palette is None:
        return [f"Default palette id={DEFAULT_PALETTE_ID!r} not found in PALETTES"]

    for css_var, js_key in ROOT_TO_PALETTE_KEYS.items():
        root_val = root_vars.get(css_var)
        palette_val = default_palette.get(js_key)
        if root_val is None:
            errors.append(f":root missing {css_var}")
        elif palette_val is None:
            errors.append(f"Palette {DEFAULT_PALETTE_ID} missing {js_key}")
        elif root_val.lower() != palette_val.lower():
            errors.append(
                f":root {css_var}={root_val!r} does not match "
                f"Palette {DEFAULT_PALETTE_ID} {js_key}={palette_val!r}"
            )

    expected_scheme = default_palette.get("colorScheme")
    if root_color_scheme is None:
        errors.append(":root missing color-scheme")
    elif expected_scheme is None:
        errors.append(f"Palette {DEFAULT_PALETTE_ID} missing colorScheme")
    elif root_color_scheme.lower() != expected_scheme.lower():
        errors.append(
            f":root color-scheme={root_color_scheme!r} does not match "
            f"Palette {DEFAULT_PALETTE_ID} colorScheme={expected_scheme!r}"
        )
    return errors


def check_palette(palette: dict[str, str]) -> tuple[list[str], float, float]:
    pid = palette.get("id", "?")
    missing = [key for key in REQUIRED_PALETTE_KEYS if key not in palette]
    if missing:
        return ([f"Palette {pid}: missing required key(s): {', '.join(missing)}"], 0.0, 0.0)

    color_scheme = palette["colorScheme"].lower()
    if color_scheme not in VALID_COLOR_SCHEMES:
        return (
            [f"Palette {pid}: invalid colorScheme={palette['colorScheme']!r} (expected one of {VALID_COLOR_SCHEMES})"],
            0.0,
            0.0,
        )

    primary = parse_hex(palette["primary"])
    secondary = parse_hex(palette["secondary"])
    secondary_text = parse_hex(palette["secondaryText"])
    on_secondary = parse_hex(palette["onSecondary"])
    accent_text = parse_hex(palette["accentText"])
    bg_page = parse_hex(palette["bgPage"])
    bg_surface = parse_hex(palette["bgSurface"])
    bg_subtle = parse_hex(palette["bgSubtle"])
    text_main = parse_hex(palette["textMain"])
    text_muted = parse_hex(palette["textMuted"])
    control_border = parse_hex(palette["controlBorder"])
    dual_bar = parse_hex(palette["dualBar"])
    single_bar = parse_hex(palette["singleBar"])

    soft_rgb, soft_alpha = parse_rgba(palette["accentSoft"])
    accent_soft_over_subtle = composite_over(soft_rgb, soft_alpha, bg_subtle)
    accent_soft_over_surface = composite_over(soft_rgb, soft_alpha, bg_surface)

    checks: list[tuple[str, tuple[float, float, float], tuple[float, float, float], float, str]] = [
        # Normal text pairs (SC 1.4.3 / G18 >= 4.5:1)
        ("textMain on primary (header)", text_main, primary, NORMAL_TEXT_MIN, "normal-text"),
        ("textMain on bgPage", text_main, bg_page, NORMAL_TEXT_MIN, "normal-text"),
        ("textMain on bgSurface", text_main, bg_surface, NORMAL_TEXT_MIN, "normal-text"),
        ("textMain on bgSubtle", text_main, bg_subtle, NORMAL_TEXT_MIN, "normal-text"),
        ("textMuted on primary (subtitle/header)", text_muted, primary, NORMAL_TEXT_MIN, "normal-text"),
        ("textMuted on bgPage (tabs/footer)", text_muted, bg_page, NORMAL_TEXT_MIN, "normal-text"),
        ("textMuted on bgSurface", text_muted, bg_surface, NORMAL_TEXT_MIN, "normal-text"),
        ("textMuted on bgSubtle", text_muted, bg_subtle, NORMAL_TEXT_MIN, "normal-text"),
        ("textMuted on bgSurface (input::placeholder)", text_muted, bg_surface, NORMAL_TEXT_MIN, "normal-text"),
        ("textMuted on bgSubtle (promptSearch::placeholder)", text_muted, bg_subtle, NORMAL_TEXT_MIN, "normal-text"),
        ("secondaryText on primary (h1/badge-single)", secondary_text, primary, NORMAL_TEXT_MIN, "normal-text"),
        ("secondaryText on bgPage (active tab)", secondary_text, bg_page, NORMAL_TEXT_MIN, "normal-text"),
        ("secondaryText on bgSurface (titles/buttons)", secondary_text, bg_surface, NORMAL_TEXT_MIN, "normal-text"),
        ("secondaryText on bgSubtle (th/code/chart-head)", secondary_text, bg_subtle, NORMAL_TEXT_MIN, "normal-text"),
        ("accentText on bgSurface (kpi/badge-star)", accent_text, bg_surface, NORMAL_TEXT_MIN, "normal-text"),
        ("accentText on bgSubtle (prompt-no)", accent_text, bg_subtle, NORMAL_TEXT_MIN, "normal-text"),
        ("accentText on accentSoft@bgSubtle (d-普通)", accent_text, accent_soft_over_subtle, NORMAL_TEXT_MIN, "normal-text"),
        ("accentText on accentSoft@bgSurface (d-普通 active)", accent_text, accent_soft_over_surface, NORMAL_TEXT_MIN, "normal-text"),
        ("onSecondary on secondary (buttons/badges/toast)", on_secondary, secondary, NORMAL_TEXT_MIN, "normal-text"),
        # Large text pairs (SC 1.4.3 / G145 >= 3.0:1)
        ("secondaryText on primary (1.75rem h1)", secondary_text, primary, LARGE_TEXT_MIN, "large-text"),
        ("secondaryText on bgSurface (1.55rem kpi-value)", secondary_text, bg_surface, LARGE_TEXT_MIN, "large-text"),
        ("accentText on bgSurface (1.55rem kpi-value.accent)", accent_text, bg_surface, LARGE_TEXT_MIN, "large-text"),
        # Non-text graphics & UI components (SC 1.4.11 / G207 / G209 >= 3.0:1)
        ("dualBar on bgSubtle (bar chart)", dual_bar, bg_subtle, NON_TEXT_MIN, "non-text"),
        ("singleBar on bgSubtle (bar chart)", single_bar, bg_subtle, NON_TEXT_MIN, "non-text"),
        ("dualBar on bgSurface (line chart)", dual_bar, bg_surface, NON_TEXT_MIN, "non-text"),
        ("accentText on bgSurface (line chart)", accent_text, bg_surface, NON_TEXT_MIN, "non-text"),
        ("secondary on bgSurface (active button/focus border)", secondary, bg_surface, NON_TEXT_MIN, "non-text"),
        ("secondary on bgSubtle (active seg-btn/focus border)", secondary, bg_subtle, NON_TEXT_MIN, "non-text"),
        ("secondaryText on bgPage (active tab border)", secondary_text, bg_page, NON_TEXT_MIN, "non-text"),
        ("secondaryText on bgSurface (action-btn border)", secondary_text, bg_surface, NON_TEXT_MIN, "non-text"),
        ("controlBorder on bgSurface (form control border)", control_border, bg_surface, NON_TEXT_MIN, "non-text"),
        ("controlBorder on bgSubtle (promptSearch border)", control_border, bg_subtle, NON_TEXT_MIN, "non-text"),
    ]

    failures: list[str] = []
    min_text = float("inf")
    min_nontext = float("inf")

    for label, fg, bg, threshold, kind in checks:
        ratio = contrast_ratio(fg, bg)
        if kind == "normal-text":
            min_text = min(min_text, ratio)
        elif kind == "non-text":
            min_nontext = min(min_nontext, ratio)
        if ratio < threshold:
            failures.append(
                f"Palette {pid} [{kind}] {label}: {ratio:.2f}:1 < {threshold:.1f}:1"
            )

    return failures, min_text, min_nontext


def run(html_path: Path) -> int:
    html = html_path.read_text(encoding="utf-8")
    root_vars = parse_root_vars(html)
    root_color_scheme = parse_root_color_scheme(html)
    palettes = parse_palettes(html)

    all_failures: list[str] = []
    sync_errors = check_root_sync(root_vars, palettes, root_color_scheme)
    all_failures.extend(sync_errors)

    placeholder_errors = check_placeholder_rule(html)
    all_failures.extend(placeholder_errors)

    for palette in palettes:
        pid = palette.get("id", "?")
        name = palette.get("name", "")
        failures, min_text, min_nontext = check_palette(palette)
        all_failures.extend(failures)
        status = "OK" if not failures else f"FAIL ({len(failures)} issue(s))"
        print(
            f"Palette {pid} ({name}): "
            f"min_normal_text={min_text:.2f}:1, min_non_text={min_nontext:.2f}:1 -> {status}"
        )

    if sync_errors:
        print(":root sync check: FAIL")
    else:
        print(f":root sync check: OK (matches Palette {DEFAULT_PALETTE_ID})")

    if placeholder_errors:
        print("::placeholder CSS check: FAIL")
    else:
        print("::placeholder CSS check: OK")

    if all_failures:
        print("\nContrast check FAILED:", file=sys.stderr)
        for item in all_failures:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print(f"\nContrast check PASSED ({len(palettes)} palettes verified against WCAG 2.2 AA).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify WCAG 2.2 AA contrast ratios for all dashboard palettes in docs/index.html"
    )
    parser.add_argument(
        "--html",
        type=Path,
        default=DEFAULT_HTML_PATH,
        help="Path to dashboard HTML file (default: docs/index.html)",
    )
    args = parser.parse_args(argv)
    try:
        return run(args.html)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
