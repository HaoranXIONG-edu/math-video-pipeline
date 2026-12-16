#!/usr/bin/env python3
"""Unified declarative vector geometry engine (Single Source of Truth).

Generates BOTH:
  1. 600 DPI pure-B&W textbook-grade static PNGs (via PyMuPDF) for bank cards & PDFs.
  2. 2x-supersampled animated RGBA frames for video/paper_renderer.py.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF

PT_PER_CM = 72.0 / 2.54

FONT_DIR = Path(os.environ.get('DAILY_VIDEO_FONTS', '/System/Library/Fonts/Supplemental'))
TNR_REG = str(FONT_DIR / 'Times New Roman.ttf')
TNR_ITA = str(FONT_DIR / 'Times New Roman Italic.ttf')
SONGTI = str(FONT_DIR / 'Songti.ttc')


def _load_pil_font(size: int, kind: str = 'it'):
    from PIL import ImageFont
    if kind == 'it' and Path(TNR_ITA).is_file():
        return ImageFont.truetype(TNR_ITA, size)
    if kind == 'num' and Path(TNR_REG).is_file():
        return ImageFont.truetype(TNR_REG, size)
    if Path(SONGTI).is_file():
        return ImageFont.truetype(SONGTI, size, index=6)
    return ImageFont.load_default()


def _dist_pt_to_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-9:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def smart_label_point(
    px: float,
    py: float,
    segments: list[tuple[float, float, float, float]],
    placed_boxes: list[tuple[float, float, float, float]],
    dist: float = 12.0,
    box_w: float = 10.0,
    box_h: float = 10.0,
    preferred_deg: float | None = None,
) -> tuple[float, float]:
    """Find the label center around (px, py) with maximum clearance from segments & placed labels."""
    best_score = -1e9
    best_xy = (px, py - dist)
    angles = list(range(0, 360, 15))
    if preferred_deg is not None:
        angles.insert(0, int(preferred_deg) % 360)
    for deg in angles:
        rad = math.radians(deg)
        cx = px + math.cos(rad) * dist
        cy = py + math.sin(rad) * dist
        min_seg = min((_dist_pt_to_seg(cx, cy, *s) for s in segments), default=99.0)
        # Penalize overlap with already placed label boxes
        overlap = 0.0
        bx0, by0, bx1, by1 = cx - box_w / 2, cy - box_h / 2, cx + box_w / 2, cy + box_h / 2
        for ox0, oy0, ox1, oy1 in placed_boxes:
            ix = max(0.0, min(bx1, ox1) - max(bx0, ox0))
            iy = max(0.0, min(by1, oy1) - max(by0, oy0))
            overlap += ix * iy
        pref_bonus = 0.0
        if preferred_deg is not None:
            diff = abs(((deg - preferred_deg + 180) % 360) - 180)
            pref_bonus = max(0.0, 1.5 - diff / 60.0)
        score = min_seg - overlap * 2.0 + pref_bonus
        if score > best_score:
            best_score = score
            best_xy = (cx, cy)
    return best_xy


def _right_angle_pts(vx, vy, ax, ay, bx, by, size):
    dx1, dy1 = ax - vx, ay - vy
    dx2, dy2 = bx - vx, by - vy
    n1, n2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
    if n1 < 1e-6 or n2 < 1e-6:
        return None
    ux, uy = dx1 / n1 * size, dy1 / n1 * size
    wx, wy = dx2 / n2 * size, dy2 / n2 * size
    return (vx + ux, vy + uy), (vx + ux + wx, vy + uy + wy), (vx + wx, vy + wy)


def _draw_dashed_pil(draw, p1, p2, color, width, dash=24, gap=14):
    x1, y1 = p1
    x2, y2 = p2
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        end = min(dist, pos + dash)
        draw.line([(x1 + ux * pos, y1 + uy * pos), (x1 + ux * end, y1 + uy * end)], fill=color, width=width)
        pos += dash + gap


def _draw_glow_dot(draw, x, y, color_rgb, radius=8):
    r1 = round(radius * 2.2)
    r2 = round(radius * 1.45)
    draw.ellipse((x - r1, y - r1, x + r1, y + r1), fill=(*color_rgb, 42))
    draw.ellipse((x - r2, y - r2, x + r2, y + r2), fill=(*color_rgb, 95))
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(*color_rgb, 240))


def _visible_in_mode(item: dict[str, Any], mode: str, active_layers: set[str] | None = None) -> bool:
    layer = item.get('layer')
    if active_layers is not None:
        return (layer is None) or (layer in active_layers)
    if mode == 'question':
        return layer is None or item.get('in_question', False)
    return True  # 'solution' shows all layers


def _world_transform(pts: dict[str, list[float]], w: float, h: float, pad_x: float, pad_top: float, pad_bot: float):
    xs = [p[0] for p in pts.values()]
    ys = [p[1] for p in pts.values()]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(1e-4, max_x - min_x)
    span_y = max(1e-4, max_y - min_y)
    usable_w = max(10.0, w - 2 * pad_x)
    usable_h = max(10.0, h - pad_top - pad_bot)
    scale = min(usable_w / span_x, usable_h / span_y)
    cx_m = (min_x + max_x) / 2.0
    cy_m = (min_y + max_y) / 2.0
    cx_p = w / 2.0
    cy_p = pad_top + usable_h / 2.0

    def mp(pt):
        return (cx_p + (pt[0] - cx_m) * scale, cy_p - (pt[1] - cy_m) * scale)

    return {k: mp(v) for k, v in pts.items()}, scale


def render_static(spec: dict[str, Any], out_png: str | Path, mode: str = 'question', dpi: int = 600) -> Path:
    """Render 600 DPI pure-B&W textbook-grade PNG using PyMuPDF vector paths."""
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    width_cm = float(spec.get('width_cm', 5.2))
    height_cm = float(spec.get('height_cm', 3.4))
    w_pt = width_cm * PT_PER_CM
    h_pt = height_cm * PT_PER_CM
    pad = 16.0

    doc = fitz.open()
    page = doc.new_page(width=w_pt + 2 * pad, height=h_pt + 2 * pad)
    if Path(TNR_ITA).is_file():
        page.insert_font(fontname='F_ITA', fontfile=TNR_ITA)
    if Path(TNR_REG).is_file():
        page.insert_font(fontname='F_REG', fontfile=TNR_REG)

    pts = spec['points']
    M, scale = _world_transform(pts, w_pt + 2 * pad, h_pt + 2 * pad, pad + 10.0, pad + 10.0, pad + 10.0)

    main_lw = 0.85
    aux_lw = 0.55
    font_pt = 9.0
    black = (0, 0, 0)

    all_segs = []
    sh = page.new_shape()

    # 1. Base solid segments
    for a, b in spec.get('base_segments', []):
        p1, p2 = M[a], M[b]
        sh.draw_line(fitz.Point(*p1), fitz.Point(*p2))
        all_segs.append((*p1, *p2))
    sh.finish(color=black, width=main_lw, lineCap=1, lineJoin=0, closePath=False)
    sh.commit()

    # 2. Auxiliary dashed segments (finish per segment so dashes never bleed/skip)
    for s in spec.get('aux_segments', []):
        if not _visible_in_mode(s, mode):
            continue
        p1, p2 = M[s['a']], M[s['b']]
        sh_aux = page.new_shape()
        sh_aux.draw_line(fitz.Point(*p1), fitz.Point(*p2))
        sh_aux.finish(color=black, width=aux_lw, dashes='[3 2] 0', lineCap=0, lineJoin=0, closePath=False)
        sh_aux.commit()
        all_segs.append((*p1, *p2))

    # 3. Right angles (draw two separate segments per corner, never closePath)
    for r in spec.get('right_angles', []):
        if not _visible_in_mode(r, mode):
            continue
        v, a, b = M[r['v']], M[r['a']], M[r['b']]
        tri = _right_angle_pts(*v, *a, *b, size=5.5)
        if tri:
            sh_ra = page.new_shape()
            sh_ra.draw_line(fitz.Point(*tri[0]), fitz.Point(*tri[1]))
            sh_ra.draw_line(fitz.Point(*tri[1]), fitz.Point(*tri[2]))
            sh_ra.finish(color=black, width=aux_lw, lineCap=0, lineJoin=0, closePath=False)
            sh_ra.commit()

    # 4. Angle arcs (finish per arc so PyMuPDF never connects/closes across arcs)
    for arc in spec.get('angle_arcs', []):
        if not _visible_in_mode(arc, mode):
            continue
        v = M[arc['v']]
        pa, pb = M[arc['a']], M[arc['b']]
        ang1 = math.atan2(pa[1] - v[1], pa[0] - v[0])
        ang2 = math.atan2(pb[1] - v[1], pb[0] - v[0])
        diff = (ang2 - ang1 + math.pi) % (2 * math.pi) - math.pi
        rad = float(arc.get('radius_pt', 9.0))
        sh_arc = page.new_shape()
        for k in range(16):
            p_k0 = fitz.Point(v[0] + math.cos(ang1 + diff * k / 16) * rad, v[1] + math.sin(ang1 + diff * k / 16) * rad)
            p_k1 = fitz.Point(v[0] + math.cos(ang1 + diff * (k + 1) / 16) * rad, v[1] + math.sin(ang1 + diff * (k + 1) / 16) * rad)
            sh_arc.draw_line(p_k0, p_k1)
        sh_arc.finish(color=black, width=aux_lw, lineCap=1, lineJoin=0, closePath=False)
        sh_arc.commit()
        if arc.get('label'):
            mid = ang1 + diff * 0.5
            lr = rad + 6.0
            lx = v[0] + math.cos(mid) * lr - 2.2
            ly = v[1] + math.sin(mid) * lr + 3.0
            page.insert_text(fitz.Point(lx, ly), str(arc['label']), fontname='F_REG', fontsize=8.0, color=black)

    # 5. Labels (zero vertex dots! Smart clearance placement)
    placed_boxes: list[tuple[float, float, float, float]] = []
    for name, lcfg in spec.get('labels', {}).items():
        if not _visible_in_mode(lcfg, mode):
            continue
        pt_ref = lcfg.get('at_point', name)
        if pt_ref not in M:
            continue
        px, py = M[pt_ref]
        text_str = lcfg.get('text', name)
        pref = lcfg.get('preferred_deg')
        if 'offset_pt' in lcfg:
            cx, cy = px + lcfg['offset_pt'][0], py + lcfg['offset_pt'][1]
        else:
            cx, cy = smart_label_point(px, py, all_segs, placed_boxes, dist=float(lcfg.get('dist_pt', 9.0)), preferred_deg=pref)
        fname = 'F_REG' if text_str.isdigit() else 'F_ITA'
        page.insert_text(fitz.Point(cx - 3.0, cy + 3.0), text_str, fontname=fname, fontsize=font_pt, color=black)
        placed_boxes.append((cx - 4.5, cy - 4.5, cx + 4.5, cy + 4.5))

    pix = page.get_pixmap(dpi=dpi, alpha=False)
    # Trim excess white margin using PyMuPDF clip (zero PIL dependency for .venv/CI)
    w, h, stride = pix.width, pix.height, pix.stride
    samples = pix.samples
    # Find tight non-white bbox by scanning rows/cols
    top, bot, left, right = h, -1, w, -1
    row_white = b'\xff' * (w * 3)
    for y in range(h):
        row = samples[y * stride:y * stride + w * 3]
        if row != row_white:
            if y < top:
                top = y
            bot = y
    if bot >= top:
        for y in range(top, bot + 1):
            row = samples[y * stride:y * stride + w * 3]
            for x in range(w):
                idx = x * 3
                if row[idx] < 252 or row[idx + 1] < 252 or row[idx + 2] < 252:
                    if x < left:
                        left = x
                    if x > right:
                        right = x
        pad_px = 18
        x0 = max(0, left - pad_px) * 72.0 / dpi
        y0 = max(0, top - pad_px) * 72.0 / dpi
        x1 = min(w, right + 1 + pad_px) * 72.0 / dpi
        y1 = min(h, bot + 1 + pad_px) * 72.0 / dpi
        pix = page.get_pixmap(dpi=dpi, clip=fitz.Rect(x0, y0, x1, y1), alpha=False)
    pix.save(str(out_png))
    doc.close()
    return out_png


def render_video_frame(
    spec: dict[str, Any],
    box_w: int,
    box_h: int,
    active_layers: set[str],
    progress_map: dict[str, float] | None = None,
    trace_segments: list[tuple[str, str, tuple[int, int, int], float]] | None = None,
    highlight_polys: list[tuple[list[str], tuple[int, int, int], float]] | None = None,
    segment_labels: list[tuple[str, str, str, tuple[int, int, int], float, float]] | None = None,
    pulse_elements: list[tuple[str, Any, tuple[int, int, int], float]] | None = None,
):
    """Render 2x-supersampled anti-aliased RGBA diagram frame for video."""
    from PIL import Image, ImageDraw
    progress_map = progress_map or {}
    dw, dh = box_w * 2, box_h * 2
    im = Image.new('RGBA', (dw, dh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    pts = spec['points']
    M, scale = _world_transform(pts, dw, dh, dw * 0.11, dh * 0.12, dh * 0.14)
    u = scale / 260.0

    # Optional polygon fills
    for poly_pts, rgb, alpha_f in (highlight_polys or []):
        if alpha_f > 0.02:
            d.polygon([M[p] for p in poly_pts], fill=(*rgb, int(28 * alpha_f)))

    # Base black segments (zero vertex dots)
    all_segs = []
    for a, b in spec.get('base_segments', []):
        p1, p2 = M[a], M[b]
        d.line([p1, p2], fill=(17, 24, 39, 255), width=max(5, round(6.5 * u)))
        all_segs.append((*p1, *p2))

    # Active segment trace with glow dot
    for a, b, rgb, p_tr in (trace_segments or []):
        if p_tr > 0.01:
            p1, p2 = M[a], M[b]
            end_pt = (p1[0] + (p2[0] - p1[0]) * p_tr, p1[1] + (p2[1] - p1[1]) * p_tr)
            d.line([p1, end_pt], fill=(*rgb, 235), width=max(7, round(10 * u)))
            if p_tr < 0.98:
                _draw_glow_dot(d, end_pt[0], end_pt[1], rgb, radius=max(8, round(10 * u)))

    # Progressive auxiliary dashed lines
    blue_rgb = (29, 78, 216)
    green_rgb = (21, 128, 61)
    for s in spec.get('aux_segments', []):
        layer = s.get('layer')
        if layer and layer not in active_layers:
            continue
        p = progress_map.get(layer, 1.0) if layer else 1.0
        if p <= 0.01:
            continue
        p1, p2 = M[s['a']], M[s['b']]
        end_pt = (p1[0] + (p2[0] - p1[0]) * p, p1[1] + (p2[1] - p1[1]) * p)
        _draw_dashed_pil(d, p1, end_pt, (*blue_rgb, 255), width=max(5, round(6.5 * u)), dash=round(24 * u), gap=round(14 * u))
        if 0.01 < p < 0.99:
            _draw_glow_dot(d, end_pt[0], end_pt[1], blue_rgb, radius=max(8, round(10 * u)))
        all_segs.append((*p1, *p2))

    # Right angles
    for r in spec.get('right_angles', []):
        layer = r.get('layer')
        if layer and layer not in active_layers:
            continue
        p = progress_map.get(layer, 1.0) if layer else 1.0
        if p <= 0.05:
            continue
        tri = _right_angle_pts(*M[r['v']], *M[r['a']], *M[r['b']], size=max(24, round(32 * u)))
        if tri:
            col = (*blue_rgb, int(255 * p)) if layer else (*green_rgb, int(255 * p))
            d.line(list(tri), fill=col, width=max(4, round(5 * u)), joint='curve')

    # Angle arcs
    f_arc_num = _load_pil_font(max(30, round(38 * u)), 'num')
    for arc in spec.get('angle_arcs', []):
        layer = arc.get('layer')
        if layer and layer not in active_layers:
            continue
        p = progress_map.get(layer, 1.0) if layer else 1.0
        if p <= 0.05:
            continue
        v, pa, pb = M[arc['v']], M[arc['a']], M[arc['b']]
        ang1 = math.degrees(math.atan2(pa[1] - v[1], pa[0] - v[0]))
        ang2 = math.degrees(math.atan2(pb[1] - v[1], pb[0] - v[0]))
        diff = (ang2 - ang1 + 180) % 360 - 180
        rad = max(28, round(float(arc.get('radius_pt', 9.0)) * 4.5 * u))
        s_ang, e_ang = (ang1, ang1 + diff) if diff >= 0 else (ang1 + diff, ang1)
        d.arc((v[0] - rad, v[1] - rad, v[0] + rad, v[1] + rad), start=s_ang, end=e_ang, fill=(*green_rgb, int(255 * p)), width=max(4, round(5 * u)))
        if arc.get('label'):
            mid = math.radians((s_ang + e_ang) * 0.5)
            lr = rad + max(20, round(26 * u))
            lx = v[0] + math.cos(mid) * lr
            ly = v[1] + math.sin(mid) * lr
            d.text((lx, ly), str(arc['label']), font=f_arc_num, fill=(*green_rgb, int(255 * p)), anchor='mm')

    # Dynamic algebraic/length segment labels
    if segment_labels:
        f_seg_ita = _load_pil_font(max(30, round(36 * u)), 'it')
        f_seg_num = _load_pil_font(max(30, round(36 * u)), 'num')
        for a_pt, b_pt, ltxt, rgb, lp, side_sign in segment_labels:
            if lp <= 0.05 or a_pt not in M or b_pt not in M:
                continue
            x0, y0 = M[a_pt]
            x1, y1 = M[b_pt]
            dx, dy = x1 - x0, y1 - y0
            seg_len = math.hypot(dx, dy)
            if seg_len < 1e-6:
                continue
            nx, ny = (-dy / seg_len) * side_sign, (dx / seg_len) * side_sign
            off = max(32, round(40 * u))
            lx = (x0 + x1) * 0.5 + nx * off
            ly = (y0 + y1) * 0.5 + ny * off
            f_seg = f_seg_num if ltxt.replace('/', '').replace(' ', '').isdigit() else f_seg_ita
            bbox = d.textbbox((lx, ly), ltxt, font=f_seg, anchor='mm')
            pad_x, pad_y = round(10 * u), round(5 * u)
            d.rounded_rectangle(
                (bbox[0] - pad_x, bbox[1] - pad_y, bbox[2] + pad_x, bbox[3] + pad_y),
                radius=round(8 * u),
                fill=(255, 255, 255, int(235 * lp)),
            )
            d.text((lx, ly), ltxt, font=f_seg, fill=(*rgb, int(255 * lp)), anchor='mm')

    # Euler-style pulsing / color-shift visual focus on geometry elements
    for pkind, payload, rgb, pv in (pulse_elements or []):
        if pv <= 0.01 or pv >= 0.999:
            continue
        flash = 0.55 + 0.45 * abs(math.sin(pv * math.pi * 2.5))
        alpha_p = int(245 * min(1.0, pv * 5.0) * min(1.0, (1.0 - pv) * 5.0 + 0.2))
        if pkind == 'seg':
            a_pt, b_pt = payload
            if a_pt in M and b_pt in M:
                p1, p2 = M[a_pt], M[b_pt]
                d.line([p1, p2], fill=(*rgb, alpha_p), width=max(9, round((10 + 4 * flash) * u)))
                dot_t = min(1.0, pv * 1.15)
                gx = p1[0] + (p2[0] - p1[0]) * dot_t
                gy = p1[1] + (p2[1] - p1[1]) * dot_t
                _draw_glow_dot(d, gx, gy, rgb, radius=max(9, round((11 + 3 * flash) * u)))
        elif pkind == 'arc':
            v_pt, a_pt, b_pt, r_pt = payload
            if v_pt in M and a_pt in M and b_pt in M:
                v, pa, pb = M[v_pt], M[a_pt], M[b_pt]
                ang1 = math.degrees(math.atan2(pa[1] - v[1], pa[0] - v[0]))
                ang2 = math.degrees(math.atan2(pb[1] - v[1], pb[0] - v[0]))
                diff = (ang2 - ang1 + 180) % 360 - 180
                rad = max(28, round(float(r_pt) * 4.5 * u))
                s_ang, e_ang = (ang1, ang1 + diff) if diff >= 0 else (ang1 + diff, ang1)
                d.arc((v[0] - rad, v[1] - rad, v[0] + rad, v[1] + rad), start=s_ang, end=e_ang, fill=(*rgb, alpha_p), width=max(7, round((7 + 4 * flash) * u)))
                mid = math.radians((s_ang + e_ang) * 0.5)
                _draw_glow_dot(d, v[0] + math.cos(mid) * rad, v[1] + math.sin(mid) * rad, rgb, radius=max(8, round((9 + 3 * flash) * u)))
        elif pkind == 'right':
            v_pt, a_pt, b_pt = payload
            if v_pt in M and a_pt in M and b_pt in M:
                tri = _right_angle_pts(*M[v_pt], *M[a_pt], *M[b_pt], size=max(26, round(34 * u)))
                if tri:
                    d.line(list(tri), fill=(*rgb, alpha_p), width=max(6, round((6 + 3 * flash) * u)), joint='curve')
                    _draw_glow_dot(d, tri[1][0], tri[1][1], rgb, radius=max(8, round((9 + 3 * flash) * u)))
        elif pkind == 'pt':
            if payload in M:
                px, py = M[payload]
                _draw_glow_dot(d, px, py, rgb, radius=max(10, round((11 + 4 * flash) * u)))

    # Labels (Times New Roman Italic, zero vertex dots, smart clearance)
    placed_boxes: list[tuple[float, float, float, float]] = []
    f_ita = _load_pil_font(max(36, round(46 * u)), 'it')
    f_num = _load_pil_font(max(34, round(44 * u)), 'num')
    for name, lcfg in spec.get('labels', {}).items():
        layer = lcfg.get('layer')
        if layer and layer not in active_layers:
            continue
        p = progress_map.get(layer, 1.0) if layer else 1.0
        if p <= 0.05:
            continue
        pt_ref = lcfg.get('at_point', name)
        if pt_ref not in M:
            continue
        px, py = M[pt_ref]
        text_str = lcfg.get('text', name)
        pref = lcfg.get('preferred_deg')
        dist_px = max(34, round(float(lcfg.get('dist_pt', 9.0)) * 4.2 * u))
        if 'offset_pt' in lcfg:
            cx, cy = px + lcfg['offset_pt'][0] * 4.2 * u, py + lcfg['offset_pt'][1] * 4.2 * u
        else:
            cx, cy = smart_label_point(px, py, all_segs, placed_boxes, dist=dist_px, box_w=42 * u, box_h=42 * u, preferred_deg=pref)
        col = (*blue_rgb, int(255 * p)) if layer else (17, 24, 39, int(255 * p))
        font_use = f_num if text_str.isdigit() else f_ita
        d.text((cx, cy), text_str, font=font_use, fill=col, anchor='mm')
        placed_boxes.append((cx - 22 * u, cy - 22 * u, cx + 22 * u, cy + 22 * u))

    return im.resize((box_w, box_h), Image.Resampling.LANCZOS)


def materialize_manifest_geometries(manifest_path: str | Path) -> list[Path]:
    """Render any figure in bank.json that declares 'geometry' + 'mode' into its target 'file' PNG."""
    manifest_path = Path(manifest_path).resolve()
    data = json.loads(manifest_path.read_text(encoding='utf-8'))
    base_dir = manifest_path.parent
    rendered: list[Path] = []
    for item in data.get('items', []):
        fig_entries = list(item.get('figures', []))
        for sec in item.get('solution_sections', []):
            fig_entries.extend(sec.get('figures', []))
        for fig in fig_entries:
            geom_rel = fig.get('geometry')
            if not geom_rel:
                continue
            geom_path = (base_dir / geom_rel).resolve()
            if not geom_path.is_file():
                raise FileNotFoundError(f'几何描述文件不存在：{geom_path}')
            out_png = (base_dir / fig['file']).resolve()
            spec = json.loads(geom_path.read_text(encoding='utf-8'))
            render_static(spec, out_png, mode=fig.get('mode', 'question'), dpi=int(fig.get('dpi', 600)))
            rendered.append(out_png)
    return rendered
