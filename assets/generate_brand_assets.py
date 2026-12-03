"""Deterministic TNS brand asset generator driven by assets/tns-logo.png.

Cleans the bottom-right sparkle watermark on the source wordmark without
modifying assets/tns-logo.png on disk, vectorizes the silhouette into pure
vector SVGs (tns-logo.svg, safari-pinned-tab.svg), removes legacy static
viseron-logo.svg, and generates aspect-ratio-preserving PNG/ICO derivatives.
"""

from __future__ import annotations

import argparse
from collections import deque
import math
import os
from typing import Iterable

from PIL import Image

BRAND_RGB = (10, 111, 183)
BRAND_HEX = "#0A6FB7"
BRAND_RGBA = (10, 111, 183, 255)
MIN_COMPONENT_PIXELS = 150

Point = tuple[float, float]
EdgeKey = tuple[str, int, int]

_MS_TABLE: dict[int, list[tuple[int, int]]] = {
    0: [],
    15: [],
    1: [(3, 2)],
    14: [(2, 3)],
    2: [(2, 1)],
    13: [(1, 2)],
    3: [(3, 1)],
    12: [(1, 3)],
    4: [(1, 0)],
    11: [(0, 1)],
    6: [(2, 0)],
    9: [(0, 2)],
    7: [(3, 0)],
    8: [(0, 3)],
}


def _repo_paths() -> dict[str, str]:
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    frontend_dir = os.path.join(root_dir, "viseron", "frontend")
    static_dir = os.path.join(frontend_dir, "public", "static")
    return {
        "root": root_dir,
        "source_png": os.path.join(root_dir, "assets", "tns-logo.png"),
        "src_svg": os.path.join(frontend_dir, "src", "svg", "tns-logo.svg"),
        "static_svg": os.path.join(static_dir, "tns-logo.svg"),
        "safari_svg": os.path.join(static_dir, "safari-pinned-tab.svg"),
        "legacy_static_svg": os.path.join(static_dir, "viseron-logo.svg"),
        "static_dir": static_dir,
    }


def _remove_small_components(img: Image.Image, min_pixels: int = MIN_COMPONENT_PIXELS) -> None:
    """Clear disconnected alpha > 128 islands smaller than min_pixels."""
    w, h = img.size
    px = img.load()
    visited = bytearray(w * h)

    for y in range(h):
        for x in range(w):
            idx = y * w + x
            if visited[idx] or px[x, y][3] <= 128:
                continue
            queue: deque[tuple[int, int]] = deque([(x, y)])
            visited[idx] = 1
            component: list[tuple[int, int]] = []
            while queue:
                cx, cy = queue.popleft()
                component.append((cx, cy))
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < w and 0 <= ny < h:
                        nidx = ny * w + nx
                        if not visited[nidx] and px[nx, ny][3] > 128:
                            visited[nidx] = 1
                            queue.append((nx, ny))
            if len(component) < min_pixels:
                for cx, cy in component:
                    px[cx, cy] = (0, 0, 0, 0)


def load_cleaned_logo(source_path: str) -> Image.Image:
    """Load assets/tns-logo.png and return a cleaned RGBA copy in memory."""
    with Image.open(source_path) as src:
        cleaned = src.convert("RGBA")

    w, h = cleaned.size
    px = cleaned.load()

    # Pass 1: remove the bottom-right sparkle watermark on the "S" curve
    # (x >= 865, y >= 240) by filling interior lighter-blue pixels with #0A6FB7.
    # Keep the outer 1-2px white-matted fringe (r > 125) for pass-2 un-matting so
    # the curve boundary at y=240 stays flush without a step artifact.
    for y in range(240, h):
        for x in range(865, w):
            r, g, _b, a = px[x, y]
            if a >= 160 and (r > 28 or g > 128) and r <= 125:
                px[x, y] = BRAND_RGBA

    # Pass 2: remove any isolated < 150px islands on the alpha > 128 mask.
    _remove_small_components(cleaned)

    # Pass 3: normalize solid pixels to #0A6FB7 and un-matte any remaining
    # white-halo perimeter pixels into clean #0A6FB7 alpha coverage.
    for y in range(h):
        for x in range(w):
            r, _g, _b, a = px[x, y]
            if a == 0:
                continue
            if r <= 60:
                px[x, y] = (*BRAND_RGB, a)
            else:
                coverage = max(0.0, min(1.0, (255.0 - r) / 245.0))
                new_alpha = round(a * coverage)
                px[x, y] = (*BRAND_RGB, new_alpha) if new_alpha > 0 else (0, 0, 0, 0)

    return cleaned


def _extract_contours(cleaned: Image.Image) -> list[list[Point]]:
    """Extract closed marching-squares contours from a 2x supersampled alpha mask."""
    w, h = cleaned.size
    pad = 2
    alpha = cleaned.getchannel("A")
    padded = Image.new("L", (w + 2 * pad, h + 2 * pad), 0)
    padded.paste(alpha, (pad, pad))
    supersampled = padded.resize(
        ((w + 2 * pad) * 2, (h + 2 * pad) * 2),
        Image.Resampling.BILINEAR,
    )
    gw, gh = supersampled.size
    spx = supersampled.load()
    grid = [[spx[x, y] / 255.0 for x in range(gw)] for y in range(gh)]

    def interp(v0: float, v1: float) -> float:
        delta = v1 - v0
        if abs(delta) < 1e-9:
            return 0.5
        return max(0.001, min(0.999, (0.5 - v0) / delta))

    def edge_point(ek: EdgeKey) -> Point:
        kind, gx, gy = ek
        if kind == "h":
            t = interp(grid[gy][gx], grid[gy][gx + 1])
            return ((gx + t + 0.5) / 2.0 - pad, (gy + 0.5) / 2.0 - pad)
        t = interp(grid[gy][gx], grid[gy + 1][gx])
        return ((gx + 0.5) / 2.0 - pad, (gy + t + 0.5) / 2.0 - pad)

    adj: dict[EdgeKey, EdgeKey] = {}
    for gy in range(gh - 1):
        for gx in range(gw - 1):
            v_tl = grid[gy][gx]
            v_tr = grid[gy][gx + 1]
            v_br = grid[gy + 1][gx + 1]
            v_bl = grid[gy + 1][gx]
            idx = (
                (8 if v_tl >= 0.5 else 0)
                | (4 if v_tr >= 0.5 else 0)
                | (2 if v_br >= 0.5 else 0)
                | (1 if v_bl >= 0.5 else 0)
            )
            if idx in (0, 15):
                continue
            if idx == 5:
                avg = 0.25 * (v_tl + v_tr + v_br + v_bl)
                pairs = [(3, 0), (1, 2)] if avg >= 0.5 else [(3, 2), (1, 0)]
            elif idx == 10:
                avg = 0.25 * (v_tl + v_tr + v_br + v_bl)
                pairs = [(0, 1), (2, 3)] if avg >= 0.5 else [(0, 3), (2, 1)]
            else:
                pairs = _MS_TABLE[idx]
            edges: tuple[EdgeKey, EdgeKey, EdgeKey, EdgeKey] = (
                ("h", gx, gy),
                ("v", gx + 1, gy),
                ("h", gx, gy + 1),
                ("v", gx, gy),
            )
            for e0, e1 in pairs:
                adj[edges[e0]] = edges[e1]

    loops: list[list[Point]] = []
    visited: set[EdgeKey] = set()
    for start in adj:
        if start in visited:
            continue
        loop: list[Point] = []
        cur = start
        while cur not in visited:
            visited.add(cur)
            loop.append(edge_point(cur))
            cur = adj[cur]
        if len(loop) >= 3:
            loops.append(loop)

    loops.sort(key=lambda pts: (min(p[0] for p in pts), min(p[1] for p in pts)))
    return loops


def _dist(a: Point, b: Point) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _pt_seg_dist(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    len_sq = dx * dx + dy * dy
    if len_sq == 0.0:
        return _dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len_sq))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _rdp_open(pts: list[Point], eps: float) -> list[Point]:
    if len(pts) <= 2:
        return pts
    a, b = pts[0], pts[-1]
    max_d = -1.0
    split_idx = 0
    for i in range(1, len(pts) - 1):
        d = _pt_seg_dist(pts[i], a, b)
        if d > max_d:
            max_d = d
            split_idx = i
    if max_d > eps:
        left = _rdp_open(pts[: split_idx + 1], eps)
        right = _rdp_open(pts[split_idx:], eps)
        return left[:-1] + right
    return [a, b]


def _turn_deg(a: Point, b: Point, c: Point) -> float:
    v1x, v1y = b[0] - a[0], b[1] - a[1]
    v2x, v2y = c[0] - b[0], c[1] - b[1]
    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
    if l1 < 1e-9 or l2 < 1e-9:
        return 0.0
    cos_val = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
    return math.degrees(math.acos(cos_val))


def _line_intersection(p1: Point, p2: Point, p3: Point, p4: Point) -> Point | None:
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-6:
        return None
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / denom
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / denom
    return (px, py)


def _simplify_contour(pts: list[Point], eps: float = 0.7) -> list[Point]:
    """Simplify a closed contour while preserving sharp corners on straight strokes."""
    p0 = min(range(len(pts)), key=lambda i: (pts[i][0], pts[i][1]))
    p1 = max(
        range(len(pts)),
        key=lambda i: (pts[i][0] - pts[p0][0]) ** 2 + (pts[i][1] - pts[p0][1]) ** 2,
    )
    if p0 > p1:
        p0, p1 = p1, p0
    coarse = _rdp_open(pts[p0 : p1 + 1], 1.2)[:-1] + _rdp_open(
        pts[p1:] + pts[: p0 + 1], 1.2
    )[:-1]
    sharpest_coarse = max(
        range(len(coarse)),
        key=lambda i: _turn_deg(coarse[i - 1], coarse[i], coarse[(i + 1) % len(coarse)]),
    )
    anchor = min(
        range(len(pts)),
        key=lambda i: (pts[i][0] - coarse[sharpest_coarse][0]) ** 2
        + (pts[i][1] - coarse[sharpest_coarse][1]) ** 2,
    )
    ordered = pts[anchor:] + pts[:anchor] + [pts[anchor]]
    simplified = _rdp_open(ordered, eps)[:-1]

    # Collapse sub-4.5px anti-aliased bevels between long straight edges.
    changed = True
    while changed and len(simplified) > 4:
        changed = False
        n = len(simplified)
        for i in range(n):
            a = simplified[(i - 1) % n]
            b = simplified[i]
            c = simplified[(i + 1) % n]
            d = simplified[(i + 2) % n]
            if _dist(b, c) < 4.5 and _dist(a, b) > 15.0 and _dist(c, d) > 15.0:
                inter = _line_intersection(a, b, c, d)
                if inter and _dist(inter, b) < 5.0 and _dist(inter, c) < 5.0:
                    simplified[i] = inter
                    simplified.pop((i + 1) % n)
                    changed = True
                    break

    filtered: list[Point] = []
    n = len(simplified)
    for i, b in enumerate(simplified):
        a = simplified[(i - 1) % n]
        c = simplified[(i + 1) % n]
        if _turn_deg(a, b, c) > 6.5 or _pt_seg_dist(b, a, c) > 0.9:
            filtered.append(b)
    return filtered if len(filtered) >= 3 else simplified


def _contour_to_svg_subpath(pts: list[Point]) -> str:
    """Convert simplified closed loop to mixed L (corners) and C (smooth curves)."""
    n = len(pts)
    corners = {
        i
        for i in range(n)
        if _turn_deg(pts[(i - 1) % n], pts[i], pts[(i + 1) % n]) >= 42.0
    }
    cmds = [f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"]

    for i in range(n):
        p0 = pts[(i - 1) % n]
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        p3 = pts[(i + 2) % n]
        seg_len = _dist(p1, p2)
        next_idx = (i + 1) % n

        if i in corners and next_idx in corners:
            cmds.append(f"L{p2[0]:.2f},{p2[1]:.2f}")
            continue

        if i in corners:
            t1x = (p2[0] - p1[0]) / 3.0
            t1y = (p2[1] - p1[1]) / 3.0
        else:
            d01 = max(1e-6, _dist(p0, p1))
            d12 = max(1e-6, seg_len)
            vx = (p2[0] - p0[0]) / (d01 + d12)
            vy = (p2[1] - p0[1]) / (d01 + d12)
            t1x = vx * d12 / 3.0
            t1y = vy * d12 / 3.0

        if next_idx in corners:
            t2x = (p2[0] - p1[0]) / 3.0
            t2y = (p2[1] - p1[1]) / 3.0
        else:
            d12 = max(1e-6, seg_len)
            d23 = max(1e-6, _dist(p2, p3))
            vx = (p3[0] - p1[0]) / (d12 + d23)
            vy = (p3[1] - p1[1]) / (d12 + d23)
            t2x = vx * d12 / 3.0
            t2y = vy * d12 / 3.0

        c1x, c1y = p1[0] + t1x, p1[1] + t1y
        c2x, c2y = p2[0] - t2x, p2[1] - t2y
        cmds.append(f"C{c1x:.2f},{c1y:.2f} {c2x:.2f},{c2y:.2f} {p2[0]:.2f},{p2[1]:.2f}")

    cmds.append("Z")
    return " ".join(cmds)


def vectorize_logo_path(cleaned: Image.Image) -> str:
    """Vectorize the cleaned logo RGBA image into a single SVG path `d` string."""
    contours = _extract_contours(cleaned)
    subpaths = [_contour_to_svg_subpath(_simplify_contour(loop)) for loop in contours]
    return " ".join(subpaths)


def write_svg_assets(cleaned: Image.Image, paths: dict[str, str]) -> None:
    """Write tns-logo.svg (src + static), safari-pinned-tab.svg, and drop legacy SVG."""
    w, h = cleaned.size
    path_d = vectorize_logo_path(cleaned)

    brand_svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        'preserveAspectRatio="xMidYMid meet">\n'
        f'  <path fill="{BRAND_HEX}" fill-rule="evenodd" d="{path_d}" />\n'
        "</svg>\n"
    )
    for target in (paths["src_svg"], paths["static_svg"]):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(brand_svg)

    y_offset = (w - h) // 2
    safari_svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}pt" height="{w}pt" '
        f'viewBox="0 0 {w} {w}" preserveAspectRatio="xMidYMid meet">\n'
        f'  <g transform="translate(0, {y_offset})" fill="#000000" stroke="none">\n'
        f'    <path fill="#000000" fill-rule="evenodd" d="{path_d}" />\n'
        "  </g>\n"
        "</svg>\n"
    )
    with open(paths["safari_svg"], "w", encoding="utf-8", newline="\n") as fh:
        fh.write(safari_svg)

    if os.path.exists(paths["legacy_static_svg"]):
        os.remove(paths["legacy_static_svg"])


TRANSPARENT_BG = (0, 0, 0, 0)
WHITE_BG = (255, 255, 255, 255)


def _render_centered_icon(
    cleaned: Image.Image,
    canvas_size: tuple[int, int],
    logo_width: int,
    bg_color: tuple[int, int, int, int],
) -> Image.Image:
    """Scale cleaned wordmark proportionally and center it onto a padded canvas."""
    src_w, src_h = cleaned.size
    target_w = max(1, logo_width)
    target_h = max(1, round(target_w * src_h / src_w))

    # Scale the alpha mask cleanly and fill uniform brand RGB so transparent edges
    # never pick up dark pre-multiplied RGB halos during LANCZOS downsampling.
    scaled_alpha = cleaned.getchannel("A").resize(
        (target_w, target_h),
        Image.Resampling.LANCZOS,
    )
    scaled_logo = Image.new("RGBA", (target_w, target_h), (*BRAND_RGB, 0))
    scaled_logo.putalpha(scaled_alpha)

    canvas_w, canvas_h = canvas_size
    offset_x = (canvas_w - target_w) // 2
    offset_y = (canvas_h - target_h) // 2

    canvas = Image.new("RGBA", canvas_size, bg_color)
    layer = Image.new("RGBA", canvas_size, TRANSPARENT_BG)
    layer.paste(scaled_logo, (offset_x, offset_y))
    return Image.alpha_composite(canvas, layer)


def write_core_raster_assets(cleaned: Image.Image, static_dir: str) -> None:
    """Write favicon PNGs, multi-size favicon.ico, and Apple/Android PWA icons."""
    os.makedirs(static_dir, exist_ok=True)

    favicon_16 = _render_centered_icon(cleaned, (16, 16), 14, TRANSPARENT_BG)
    favicon_32 = _render_centered_icon(cleaned, (32, 32), 28, TRANSPARENT_BG)
    favicon_48 = _render_centered_icon(cleaned, (48, 48), 44, TRANSPARENT_BG)

    favicon_16.save(os.path.join(static_dir, "favicon-16x16.png"), format="PNG")
    favicon_32.save(os.path.join(static_dir, "favicon-32x32.png"), format="PNG")
    favicon_48.save(
        os.path.join(static_dir, "favicon.ico"),
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48)],
        append_images=[favicon_32, favicon_16],
    )

    apple_touch = _render_centered_icon(
        cleaned, (180, 180), round(180 * 0.78), WHITE_BG
    )
    android_192 = _render_centered_icon(
        cleaned, (192, 192), round(192 * 0.72), WHITE_BG
    )
    android_512 = _render_centered_icon(
        cleaned, (512, 512), int(512 * 0.72), WHITE_BG
    )

    apple_touch.save(os.path.join(static_dir, "apple-touch-icon.png"), format="PNG")
    android_192.save(
        os.path.join(static_dir, "android-chrome-192x192.png"), format="PNG"
    )
    android_512.save(
        os.path.join(static_dir, "android-chrome-512x512.png"), format="PNG"
    )


def write_tile_raster_assets(cleaned: Image.Image, static_dir: str) -> None:
    """Write Windows/Edge browserconfig mstile PNG assets."""
    os.makedirs(static_dir, exist_ok=True)
    tile_specs: tuple[tuple[str, tuple[int, int], int], ...] = (
        ("mstile-70x70.png", (70, 70), round(70 * 0.78)),
        ("mstile-144x144.png", (144, 144), round(144 * 0.76)),
        ("mstile-150x150.png", (150, 150), round(150 * 0.76)),
        ("mstile-310x150.png", (310, 150), round(310 * 0.78)),
        ("mstile-310x310.png", (310, 310), round(310 * 0.76)),
    )
    for filename, canvas_size, logo_width in tile_specs:
        tile = _render_centered_icon(cleaned, canvas_size, logo_width, WHITE_BG)
        tile.save(os.path.join(static_dir, filename), format="PNG")


def generate_assets(groups: Iterable[str]) -> None:
    """Generate requested asset groups ('core', 'tiles')."""
    selected = set(groups)
    paths = _repo_paths()
    cleaned = load_cleaned_logo(paths["source_png"])

    if "core" in selected:
        write_svg_assets(cleaned, paths)
        write_core_raster_assets(cleaned, paths["static_dir"])
    if "tiles" in selected:
        write_tile_raster_assets(cleaned, paths["static_dir"])


def main() -> None:
    """CLI entrypoint for deterministic TNS brand asset generation."""
    parser = argparse.ArgumentParser(description="Generate TNS brand SVG/PNG/ICO assets.")
    parser.add_argument(
        "--group",
        choices=("core", "tiles", "all"),
        default="all",
        help="Asset group to generate (default: all).",
    )
    args = parser.parse_args()
    groups = ("core", "tiles") if args.group == "all" else (args.group,)
    generate_assets(groups)


if __name__ == "__main__":
    main()
