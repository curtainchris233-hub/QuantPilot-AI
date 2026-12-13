#!/usr/bin/env python3
"""Generate QuantPilot AI 2.0 Apple-HIG macOS App Icon assets.

Renders an Apple Finance Pro macOS Sequoia/Big Sur superellipse squircle SVG at
2x supersampling (2048x2048) via Playwright headless Chromium, downsamples to a
crisp 1024x1024 master PNG, builds all 10 macOS `.iconset` resolutions via
native `sips`, packages `desktop/build/icon.icns` via native `iconutil`, and
exports a 256x256 PNG copy to `frontend/public/images/quantpilot-app-icon.png`.
"""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
DESKTOP_BUILD_DIR = REPO_ROOT / "desktop" / "build"
FRONTEND_IMAGES_DIR = REPO_ROOT / "frontend" / "public" / "images"

MASTER_PNG_PATH = DESKTOP_BUILD_DIR / "icon.png"
ICNS_PATH = DESKTOP_BUILD_DIR / "icon.icns"
FRONTEND_ICON_PATH = FRONTEND_IMAGES_DIR / "quantpilot-app-icon.png"

# Standard Apple macOS .iconset matrix (10 required PNG assets).
ICONSET_SPECS: List[Tuple[str, int]] = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]


def build_squircle_path(
    cx: float = 512.0,
    cy: float = 512.0,
    half_size: float = 412.0,
    corner_ratio: float = 0.225,
    smoothing: float = 0.60,
) -> str:
    """Return an SVG path for an Apple HIG macOS continuous-curvature squircle.

    Matches Apple's official macOS Big Sur / Sequoia 1024x1024 App Icon grid
    (824x824 icon tile, 100px safe margin on each side, 22.5% corner radius,
    60% continuous G2 corner smoothing with genuine flat straight side spans).
    """
    size = half_size * 2.0
    x0 = cx - half_size
    y0 = cy - half_size
    r = size * corner_ratio

    # Continuous corner transition parameters (Apple/Figma 60% corner smoothing):
    # Central circular arc spans beta = 90*(1 - smoothing) degrees around 45 deg;
    # symmetric G1/G2 cubic Bezier bridges connect each flat side to the arc.
    p = min((1.0 + smoothing) * r, half_size)
    beta = math.radians(90.0 * (1.0 - smoothing))
    alpha = math.radians(45.0 * smoothing)

    # Arc start point in local corner coords (vertex at (0, 0), +u along side, +v inward)
    arc_u = r * (1.0 - math.sin(alpha))
    arc_v = r * (1.0 - math.cos(alpha))

    # Tangent at arc start intersects the flat edge v=0 at u_int:
    u_int = arc_u + arc_v / math.tan(alpha)
    seg_a = max(0.0, p - u_int)
    seg_b = math.hypot(u_int - arc_u, arc_v)

    # Smooth cubic Bezier control points from (p, 0) -> (arc_u, arc_v)
    c1_u, c1_v = p - seg_a * 0.52, 0.0
    c2_u = arc_u + (seg_b * 0.64) * math.cos(alpha)
    c2_v = arc_v - (seg_b * 0.64) * math.sin(alpha)

    # Mirror points for the outgoing Bezier from the arc end (arc_v, arc_u) -> (0, p)
    arc2_u, arc2_v = arc_v, arc_u
    c3_u, c3_v = c2_v, c2_u
    c4_u, c4_v = c1_v, c1_u

    # Circular arc cubic Bezier approximation for central angle beta
    k_arc = (4.0 / 3.0) * math.tan(beta / 4.0) * r
    ac1_u = arc_u - k_arc * math.cos(alpha)
    ac1_v = arc_v + k_arc * math.sin(alpha)
    ac2_u = arc2_u + k_arc * math.sin(alpha)
    ac2_v = arc2_v - k_arc * math.cos(alpha)

    def map_corner(corner_idx: int, u: float, v: float) -> Tuple[float, float]:
        # Corners traversed clockwise:
        # 0: top-right    (vertex x0+size, y0;    incoming top edge -x, outgoing right edge +y)
        # 1: bottom-right (vertex x0+size, y0+size; incoming right -y, outgoing bottom -x)
        # 2: bottom-left  (vertex x0, y0+size;   incoming bottom +x, outgoing left -y)
        # 3: top-left     (vertex x0, y0;        incoming left +y, outgoing top +x)
        if corner_idx == 0:
            return (x0 + size - u, y0 + v)
        if corner_idx == 1:
            return (x0 + size - v, y0 + size - u)
        if corner_idx == 2:
            return (x0 + u, y0 + size - v)
        return (x0 + v, y0 + u)

    def fmt(pt: Tuple[float, float]) -> str:
        return f"{pt[0]:.2f} {pt[1]:.2f}"

    cmds: List[str] = []
    start_pt = map_corner(0, p, 0.0)
    cmds.append(f"M {fmt(start_pt)}")

    for idx in range(4):
        if idx > 0:
            cmds.append(f"L {fmt(map_corner(idx, p, 0.0))}")
        cmds.append(
            f"C {fmt(map_corner(idx, c1_u, c1_v))}, "
            f"{fmt(map_corner(idx, c2_u, c2_v))}, "
            f"{fmt(map_corner(idx, arc_u, arc_v))}"
        )
        cmds.append(
            f"C {fmt(map_corner(idx, ac1_u, ac1_v))}, "
            f"{fmt(map_corner(idx, ac2_u, ac2_v))}, "
            f"{fmt(map_corner(idx, arc2_u, arc2_v))}"
        )
        cmds.append(
            f"C {fmt(map_corner(idx, c3_u, c3_v))}, "
            f"{fmt(map_corner(idx, c4_u, c4_v))}, "
            f"{fmt(map_corner(idx, 0.0, p))}"
        )

    cmds.append("Z")
    return " ".join(cmds)


def build_icon_svg() -> str:
    """Build the 1024x1024 QuantPilot AI Apple Finance Pro squircle SVG."""
    outer_squircle = build_squircle_path(cx=512.0, cy=512.0, half_size=412.0)
    inner_rim_squircle = build_squircle_path(cx=512.0, cy=512.0, half_size=410.5)
    inner_top_rim = build_squircle_path(cx=512.0, cy=512.0, half_size=410.75)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024" fill="none">
  <defs>
    <!-- Apple HIG macOS Sequoia ambient + contact drop shadow (zero canvas clipping) -->
    <filter id="squircleShadow" x="-14%" y="-12%" width="128%" height="132%" color-interpolation-filters="sRGB">
      <feDropShadow dx="0" dy="18" stdDeviation="18" flood-color="#020612" flood-opacity="0.44"/>
      <feDropShadow dx="0" dy="5" stdDeviation="6" flood-color="#000000" flood-opacity="0.28"/>
    </filter>

    <!-- Luminous aura blur for compass vector and top-right focal node -->
    <filter id="vectorGlow" x="-30%" y="-30%" width="160%" height="160%" color-interpolation-filters="sRGB">
      <feGaussianBlur stdDeviation="16"/>
    </filter>
    <filter id="nodeGlow" x="-100%" y="-100%" width="300%" height="300%" color-interpolation-filters="sRGB">
      <feGaussianBlur stdDeviation="20"/>
    </filter>

    <!-- Clipping mask matching exact 824x824 squircle silhouette -->
    <clipPath id="squircleClip">
      <path d="{outer_squircle}"/>
    </clipPath>

    <!-- Deep midnight obsidian slate top-to-bottom lighting gradient -->
    <linearGradient id="bgSlate" x1="512" y1="100" x2="512" y2="924" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0D1320"/>
      <stop offset="52%" stop-color="#111A2B"/>
      <stop offset="100%" stop-color="#172236"/>
    </linearGradient>

    <!-- Subtle top glass studio sheen -->
    <linearGradient id="topSheen" x1="512" y1="100" x2="512" y2="420" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.08"/>
      <stop offset="45%" stop-color="#CBD5E1" stop-opacity="0.02"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>

    <!-- Ambient sapphire-cyan atmospheric wash behind upper-right focal node -->
    <radialGradient id="ambientFocusGlow" cx="738" cy="284" r="460" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.25"/>
      <stop offset="42%" stop-color="#0A84FF" stop-opacity="0.11"/>
      <stop offset="100%" stop-color="#0D1320" stop-opacity="0"/>
    </radialGradient>

    <!-- Subtle bottom-left depth vignette -->
    <radialGradient id="bottomVignette" cx="270" cy="830" r="520" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#070B14" stop-opacity="0.34"/>
      <stop offset="100%" stop-color="#070B14" stop-opacity="0"/>
    </radialGradient>

    <!-- Razor-thin 1.5px inner top glass rim highlight rgba(255,255,255,0.16) -->
    <linearGradient id="topGlassRim" x1="512" y1="100" x2="512" y2="300" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.24"/>
      <stop offset="32%" stop-color="#FFFFFF" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>

    <!-- Full-perimeter machined glass bevel stroke -->
    <linearGradient id="bevelStroke" x1="512" y1="100" x2="512" y2="924" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.16"/>
      <stop offset="50%" stop-color="#94A3B8" stop-opacity="0.07"/>
      <stop offset="100%" stop-color="#7DD3FC" stop-opacity="0.08"/>
    </linearGradient>

    <!-- Translucent candlestick/signal bar wicks, fills & borders -->
    <linearGradient id="wickGrad1" x1="336" y1="472" x2="336" y2="764" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#E2E8F0" stop-opacity="0.54"/>
      <stop offset="55%" stop-color="#94A3B8" stop-opacity="0.32"/>
      <stop offset="100%" stop-color="#94A3B8" stop-opacity="0.14"/>
    </linearGradient>
    <linearGradient id="wickGrad2" x1="506" y1="362" x2="506" y2="736" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#BAE6FD" stop-opacity="0.62"/>
      <stop offset="55%" stop-color="#38BDF8" stop-opacity="0.36"/>
      <stop offset="100%" stop-color="#0A84FF" stop-opacity="0.16"/>
    </linearGradient>
    <linearGradient id="wickGrad3" x1="676" y1="302" x2="676" y2="704" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#E0F2FE" stop-opacity="0.68"/>
      <stop offset="55%" stop-color="#38BDF8" stop-opacity="0.40"/>
      <stop offset="100%" stop-color="#0A84FF" stop-opacity="0.18"/>
    </linearGradient>

    <linearGradient id="barFill1" x1="336" y1="524" x2="336" y2="728" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#E2E8F0" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="#94A3B8" stop-opacity="0.10"/>
    </linearGradient>
    <linearGradient id="barStroke1" x1="336" y1="524" x2="336" y2="728" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.36"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.09"/>
    </linearGradient>

    <linearGradient id="barFill2" x1="506" y1="414" x2="506" y2="694" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#BAE6FD" stop-opacity="0.32"/>
      <stop offset="100%" stop-color="#0A84FF" stop-opacity="0.12"/>
    </linearGradient>
    <linearGradient id="barStroke2" x1="506" y1="414" x2="506" y2="694" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#E0F2FE" stop-opacity="0.44"/>
      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.11"/>
    </linearGradient>

    <linearGradient id="barFill3" x1="676" y1="352" x2="676" y2="656" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#7DD3FC" stop-opacity="0.38"/>
      <stop offset="100%" stop-color="#0A84FF" stop-opacity="0.15"/>
    </linearGradient>
    <linearGradient id="barStroke3" x1="676" y1="352" x2="676" y2="656" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#F0F9FF" stop-opacity="0.52"/>
      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.14"/>
    </linearGradient>

    <!-- Ascending Apple-blue to ice-cyan compass vector gradient -->
    <linearGradient id="vectorGrad" x1="246" y1="696" x2="750" y2="274" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0A84FF"/>
      <stop offset="56%" stop-color="#38BDF8"/>
      <stop offset="100%" stop-color="#7DD3FC"/>
    </linearGradient>

    <!-- Inner optical highlight thread along the vector curve -->
    <linearGradient id="vectorSpec" x1="250" y1="690" x2="748" y2="272" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#93C5FD" stop-opacity="0.34"/>
      <stop offset="62%" stop-color="#E0F2FE" stop-opacity="0.66"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.90"/>
    </linearGradient>

    <!-- Luminous focal node core gradient -->
    <radialGradient id="focalCore" cx="742" cy="266" r="38" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="46%" stop-color="#E0F2FE"/>
      <stop offset="78%" stop-color="#7DD3FC"/>
      <stop offset="100%" stop-color="#38BDF8"/>
    </radialGradient>

    <!-- Soft area wash below the compass trajectory -->
    <linearGradient id="curveWash" x1="512" y1="292" x2="512" y2="792" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.16"/>
      <stop offset="65%" stop-color="#0A84FF" stop-opacity="0.04"/>
      <stop offset="100%" stop-color="#0A84FF" stop-opacity="0"/>
    </linearGradient>
  </defs>

  <!-- 1. Squircle silhouette with macOS Dock drop shadow -->
  <g filter="url(#squircleShadow)">
    <path d="{outer_squircle}" fill="url(#bgSlate)"/>
  </g>

  <!-- 2. Clipped interior composition -->
  <g clip-path="url(#squircleClip)">
    <!-- Lighting and atmospheric depth layers -->
    <rect x="100" y="100" width="824" height="824" fill="url(#ambientFocusGlow)"/>
    <rect x="100" y="100" width="824" height="824" fill="url(#topSheen)"/>
    <rect x="100" y="100" width="824" height="824" fill="url(#bottomVignette)"/>

    <!-- Whisper-subtle quantitative datum lines (visible at large sizes, clean at 16px) -->
    <line x1="176" y1="418" x2="848" y2="418" stroke="#94A3B8" stroke-opacity="0.075" stroke-width="1.5"/>
    <line x1="176" y1="578" x2="848" y2="578" stroke="#94A3B8" stroke-opacity="0.075" stroke-width="1.5"/>
    <line x1="176" y1="738" x2="848" y2="738" stroke="#94A3B8" stroke-opacity="0.075" stroke-width="1.5"/>

    <!-- Subtle luminous ribbon wash beneath the ascending curve -->
    <path d="M 248 696 C 430 676, 582 528, 750 274 L 750 792 L 248 792 Z" fill="url(#curveWash)"/>

    <!-- 3. Three refined translucent vertical candlestick / signal bars -->
    <!-- Bar 1 (Left) -->
    <line x1="336" y1="478" x2="336" y2="764" stroke="url(#wickGrad1)" stroke-width="10" stroke-linecap="round"/>
    <rect x="288" y="524" width="96" height="204" rx="24" fill="url(#barFill1)" stroke="url(#barStroke1)" stroke-width="2.5"/>

    <!-- Bar 2 (Center) -->
    <line x1="506" y1="366" x2="506" y2="734" stroke="url(#wickGrad2)" stroke-width="10" stroke-linecap="round"/>
    <rect x="458" y="414" width="96" height="280" rx="24" fill="url(#barFill2)" stroke="url(#barStroke2)" stroke-width="2.5"/>

    <!-- Bar 3 (Right) -->
    <line x1="676" y1="306" x2="676" y2="700" stroke="url(#wickGrad3)" stroke-width="10" stroke-linecap="round"/>
    <rect x="628" y="352" width="96" height="304" rx="24" fill="url(#barFill3)" stroke="url(#barStroke3)" stroke-width="2.5"/>

    <!-- 4. Crisp ascending Apple-blue-to-ice-cyan curved compass vector line -->
    <!-- Soft outer optical bloom -->
    <path
      d="M 248 696 C 430 676, 582 528, 750 274"
      stroke="url(#vectorGrad)"
      stroke-width="60"
      stroke-linecap="round"
      opacity="0.28"
      filter="url(#vectorGlow)"
    />
    <!-- Subtle dark separation moat for foreground lift over frosted glass bars -->
    <path
      d="M 248 696 C 430 676, 582 528, 750 274"
      stroke="#0A101E"
      stroke-width="58"
      stroke-linecap="round"
      opacity="0.54"
    />
    <!-- Primary vector trajectory -->
    <path
      d="M 248 696 C 430 676, 582 528, 750 274"
      stroke="url(#vectorGrad)"
      stroke-width="38"
      stroke-linecap="round"
    />
    <!-- Precision optical glass highlight along trajectory -->
    <path
      d="M 250 692 C 430 672, 580 524, 748 272"
      stroke="url(#vectorSpec)"
      stroke-width="7.5"
      stroke-linecap="round"
    />

    <!-- 5. Single luminous focal node at top-right with precision compass halo -->
    <circle cx="750" cy="274" r="78" fill="#38BDF8" opacity="0.28" filter="url(#nodeGlow)"/>
    <circle cx="750" cy="274" r="58" stroke="#7DD3FC" stroke-opacity="0.36" stroke-width="3"/>
    <!-- Subtle cardinal compass micro-ticks -->
    <line x1="750" y1="201" x2="750" y2="213" stroke="#BAE6FD" stroke-opacity="0.62" stroke-width="3.5" stroke-linecap="round"/>
    <line x1="823" y1="274" x2="811" y2="274" stroke="#BAE6FD" stroke-opacity="0.62" stroke-width="3.5" stroke-linecap="round"/>
    <line x1="750" y1="347" x2="750" y2="335" stroke="#BAE6FD" stroke-opacity="0.48" stroke-width="3.5" stroke-linecap="round"/>
    <line x1="677" y1="274" x2="689" y2="274" stroke="#BAE6FD" stroke-opacity="0.48" stroke-width="3.5" stroke-linecap="round"/>

    <!-- Solid luminous focal jewel -->
    <circle cx="750" cy="274" r="34" fill="url(#focalCore)"/>
    <circle cx="750" cy="274" r="34" stroke="#FFFFFF" stroke-opacity="0.76" stroke-width="2.5"/>

    <!-- 6. Machined inner bevel & razor-thin 1.5px inner top glass rim highlight -->
    <path d="{inner_rim_squircle}" stroke="url(#bevelStroke)" stroke-width="2"/>
    <path d="{inner_top_rim}" stroke="url(#topGlassRim)" stroke-width="1.5"/>
  </g>

  <!-- Crisp dark outer hairline so the squircle separates cleanly on Light & Dark macOS Docks -->
  <path d="{outer_squircle}" stroke="#000000" stroke-opacity="0.42" stroke-width="1.5"/>
</svg>
"""


def render_svg_with_playwright(svg_markup: str, raw_png_path: Path) -> None:
    """Render the SVG at 2048x2048 (2x supersampled) via Playwright headless Chromium."""
    html_doc = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<style>html,body{margin:0;padding:0;width:1024px;height:1024px;"
        "background:transparent;overflow:hidden;}svg{display:block;width:1024px;height:1024px;}</style>"
        f"</head><body>{svg_markup}</body></html>"
    )

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _render_svg_via_node_playwright(html_doc, raw_png_path)
        return

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                viewport={"width": 1024, "height": 1024},
                device_scale_factor=2,
            )
            page = context.new_page()
            page.set_content(html_doc, wait_until="load")
            page.screenshot(path=str(raw_png_path), omit_background=True)
        finally:
            browser.close()


def _render_svg_via_node_playwright(html_doc: str, raw_png_path: Path) -> None:
    """Fallback renderer using frontend/node_modules/playwright via Node.js."""
    node_bin = shutil.which("node")
    frontend_dir = REPO_ROOT / "frontend"
    if not node_bin:
        raise RuntimeError("Neither Python playwright nor Node.js is available to render SVG.")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(html_doc)
        html_path = Path(tf.name)

    script = (
        "const { chromium } = require('playwright');\n"
        "(async () => {\n"
        "  const browser = await chromium.launch({ headless: true });\n"
        "  try {\n"
        "    const context = await browser.newContext({ viewport: { width: 1024, height: 1024 }, deviceScaleFactor: 2 });\n"
        "    const page = await context.newPage();\n"
        "    await page.goto('file://' + process.argv[1], { waitUntil: 'load' });\n"
        "    await page.screenshot({ path: process.argv[2], omitBackground: true });\n"
        "  } finally {\n"
        "    await browser.close();\n"
        "  }\n"
        "})().catch((err) => { console.error(err); process.exit(1); });\n"
    )
    try:
        subprocess.run(
            [node_bin, "-e", script, str(html_path), str(raw_png_path)],
            cwd=frontend_dir,
            check=True,
        )
    finally:
        html_path.unlink(missing_ok=True)


def run_sips_resize(src: Path, dst: Path, size: int) -> None:
    """Resize PNG cleanly to size x size using native macOS sips."""
    sips_bin = shutil.which("sips")
    if not sips_bin:
        raise RuntimeError("Native macOS `sips` tool not found in PATH.")
    subprocess.run(
        [sips_bin, "-z", str(size), str(size), str(src), "--out", str(dst)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def build_icns_from_master(master_png: Path, icns_out: Path) -> None:
    """Create all 10 .iconset resolutions with sips and compile .icns with iconutil."""
    iconutil_bin = shutil.which("iconutil")
    if not iconutil_bin:
        raise RuntimeError("Native macOS `iconutil` tool not found in PATH.")

    with tempfile.TemporaryDirectory(prefix="quantpilot-iconset-") as tmp_dir:
        iconset_dir = Path(tmp_dir) / "QuantPilot.iconset"
        iconset_dir.mkdir(parents=True, exist_ok=True)

        for filename, size in ICONSET_SPECS:
            target = iconset_dir / filename
            if size == 1024:
                shutil.copy2(master_png, target)
            else:
                run_sips_resize(master_png, target, size)

        subprocess.run(
            [iconutil_bin, "-c", "icns", str(iconset_dir), "-o", str(icns_out)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )


def main() -> int:
    DESKTOP_BUILD_DIR.mkdir(parents=True, exist_ok=True)
    FRONTEND_IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    svg_markup = build_icon_svg()

    with tempfile.TemporaryDirectory(prefix="quantpilot-icon-render-") as tmp_dir:
        supersampled_png = Path(tmp_dir) / "icon_2048.png"
        render_svg_with_playwright(svg_markup, supersampled_png)

        # Downsample 2048x2048 supersampled render to crisp 1024x1024 master PNG.
        run_sips_resize(supersampled_png, MASTER_PNG_PATH, 1024)

    # Generate all 10 macOS .iconset sizes via sips and package into icon.icns via iconutil.
    build_icns_from_master(MASTER_PNG_PATH, ICNS_PATH)

    # Export crisp 256x256 app icon copy for README / About / App Shell.
    run_sips_resize(MASTER_PNG_PATH, FRONTEND_ICON_PATH, 256)

    print(f"Generated 1024x1024 master PNG: {MASTER_PNG_PATH.relative_to(REPO_ROOT)}")
    print(f"Generated Apple ICNS bundle:    {ICNS_PATH.relative_to(REPO_ROOT)}")
    print(f"Generated 256x256 UI icon PNG:  {FRONTEND_ICON_PATH.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
