"""v4 Hybrid 4-scene paper-style dynamic-writing & ForcedAligner video renderer."""
from pathlib import Path
import argparse
import math
import os
import re
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pipeline as pl
import typography as tp
import formula_layout as fl

# 1. Local typography polish: upright 'Rt' before '△' and crisp 'Times New Roman' degree sign '°'
_ORIG_GLYPHS = tp.glyphs


def _v4_glyphs(text, size):
    out = _ORIG_GLYPHS(text, size)
    fixed = []
    n = len(out)
    for i, item in enumerate(out):
        c, f, over, dy, a, b = item
        if c == '△':
            fixed.append((c, tp.font(f.size, 'sym'), over, dy, a, b))
        elif c == '°':
            fixed.append((c, tp.font(size, 'num'), over, dy, a, b))
        elif c == 'R' and i + 2 < n and out[i + 1][0] == 't' and out[i + 2][0] == '△':
            fixed.append((c, tp.font(size, 'num'), over, dy, a, b))
        elif c == 't' and i >= 1 and i + 1 < n and out[i - 1][0] == 'R' and out[i + 1][0] == '△':
            fixed.append((c, tp.font(size, 'num'), over, dy, a, b))
        else:
            fixed.append(item)
    return fixed


tp.glyphs = _v4_glyphs
fl.MATH = re.compile(r'[A-Za-z0-9πλΔ△∠√⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁽⁾ᵏ₀₁₂₃₄₅₆₇₈₉|_{}+−\-×÷·=<>≤≥±:.() /]+')


# 2. Local formula_layout fraction compensation: 0.80 -> 0.94 so fractions match 52px prose height
def _v4_expression(s, size, color, strip=False):
    s = s.strip()
    if strip and fl.outer(s):
        s = s[1:-1].strip()
    depth = 0
    cuts = []
    for i, c in enumerate(s):
        if c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
        elif depth == 0 and c in '=<>≤≥:+−-' and (i > 0 or c in '=<>≤≥:'):
            cuts.append(i)
    if cuts:
        parts = []
        start = 0
        for i in cuts:
            parts.extend([_v4_expression(s[start:i], size, color), fl.literal(' ' + s[i] + ' ', size, color)])
            start = i + 1
        parts.append(_v4_expression(s[start:], size, color))
        return fl.join(parts)
    depth = 0
    fraction_seen = False
    products = []
    for i, c in enumerate(s):
        depth += (c == '(') - (c == ')')
        if depth == 0 and c == '/':
            fraction_seen = True
        if depth == 0 and c in '×÷' and fraction_seen:
            products.append(i)
    if products:
        parts = []
        start = 0
        for i in products:
            parts.extend([_v4_expression(s[start:i], size, color), fl.literal(' ' + s[i] + ' ', size, color)])
            start = i + 1
        parts.append(_v4_expression(s[start:], size, color))
        return fl.join(parts)
    depth = 0
    slash = -1
    for i, c in enumerate(s):
        depth += (c == '(') - (c == ')')
        if depth == 0 and c == '/':
            slash = i
    if slash >= 0:
        child = max(12, round(size * 0.94))
        num, _ = _v4_expression(s[:slash], child, color, True)
        den, _ = _v4_expression(s[slash + 1:], child, color, True)
        pad = max(3, round(size * 0.12))
        gap = max(3, round(size * 0.08))
        rule = max(2, round(size * 0.045))
        w = max(num.width, den.width) + 2 * pad
        out = Image.new('RGBA', (w, num.height + den.height + 2 * gap + rule))
        out.alpha_composite(num, ((w - num.width) // 2, 0))
        line = num.height + gap
        ImageDraw.Draw(out).rectangle((0, line, w - 1, line + rule - 1), fill=color)
        out.alpha_composite(den, ((w - den.width) // 2, line + rule + gap))
        return out, round(line + rule / 2 + size * 0.27)
    parts = []
    start = 0
    i = 0
    while i < len(s):
        if s[i] == '(':
            k = i + 1
            depth = 1
            while k < len(s) and depth:
                depth += (s[k] == '(') - (s[k] == ')')
                k += 1
            if '/' in s[i:k] or '√' in s[i:k]:
                if i > start:
                    parts.append(fl.literal(s[start:i], size, color))
                parts.extend([fl.literal('(', size, color), _v4_expression(s[i + 1:k - 1], size, color), fl.literal(')', size, color)])
                i = k
                start = k
                continue
            i = k
            continue
        if s[i] == '√':
            if i > start:
                parts.append(fl.literal(s[start:i], size, color))
            j = i + 1
            if j < len(s) and s[j] == '(':
                k = j + 1
                depth = 1
                while k < len(s) and depth:
                    depth += (s[k] == '(') - (s[k] == ')')
                    k += 1
                content = s[j + 1:k - 1]
            else:
                m = re.match(r'[0-9]+|[A-Za-zπλ](?:[⁰¹²³⁴⁵⁶⁷⁸⁹]+)?', s[j:])
                k = j + len(m[0]) if m else j + 1
                content = s[j:k]
            rad, base = _v4_expression(content, size, color)
            gap = max(3, round(size * 0.10))
            rw = round(size * 0.63)
            top = gap
            out = Image.new('RGBA', (rw + rad.width + gap, rad.height + gap * 2))
            out.alpha_composite(rad, (rw, top + gap))
            d = ImageDraw.Draw(out)
            thickness = max(2, round(size * 0.045))
            yy = out.height - 2
            d.line([(0, round(yy * 0.58)), (round(rw * 0.22), round(yy * 0.49)), (round(rw * 0.48), yy), (rw - 2, top), (out.width - 1, top)], fill=color, width=thickness, joint='curve')
            parts.append((out, base + top + gap))
            i = k
            start = k
        else:
            i += 1
    if start < len(s):
        parts.append(fl.literal(s[start:], size, color))
    return fl.join(parts) if parts else fl.literal(s, size, color)


fl.expression = _v4_expression

W, H, FPS, RATE = 2560, 1440, 25, 24000

PAPER_BG = (255, 255, 255)
HEADER_BG = (250, 252, 250)
CARD_BG = (250, 251, 250)
BORDER = (214, 220, 216)
INK = '#1F2937'
MUTED = '#6B7280'
GREEN = '#15803D'
GREEN_RGB = (21, 128, 61)
GREEN_SOFT = (236, 253, 245)
GOLD = '#B45309'
GOLD_RGB = (180, 83, 9)
AMBER_SOFT = (254, 243, 199)
BLUE = '#1D4ED8'
BLUE_RGB = (29, 78, 216)
BLUE_SOFT = (239, 246, 255)
PURPLE_RGB = (109, 40, 217)
CUE_INK = '#1E3A8A'


def ease_out(t):
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def ease_in_out(t):
    t = max(0.0, min(1.0, t))
    return 3 * t * t - 2 * t * t * t


def ramp(t, t0, t1):
    if t <= t0:
        return 0.0
    if t >= t1:
        return 1.0
    return ease_out((t - t0) / max(1e-4, t1 - t0))


def load_ui_font(size, bold=False):
    font_dir = os.environ.get('DAILY_VIDEO_FONTS', '/System/Library/Fonts/Supplemental').rstrip('/')
    if bold:
        for cand in (
            '/System/Library/Fonts/STHeiti Medium.ttc',
            '/System/Library/Fonts/PingFang.ttc',
            f'{font_dir}/Songti.ttc',
        ):
            if Path(cand).is_file():
                idx = 1 if cand.endswith('Songti.ttc') else 0
                return ImageFont.truetype(cand, size, index=idx)
    return tp.font(size, 'cn')


def render_rich_strip(value, size, color, maxw, lineheight):
    pad_top = 28
    pad_bot = 26
    canvas = Image.new('RGBA', (maxw + 48, 700), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    _, boxes = tp.text(draw, 0, pad_top, value, size=size, color=color, maxw=maxw, lineheight=lineheight)
    bbox = canvas.getbbox()
    if not bbox:
        return Image.new('RGBA', (10, lineheight), (0, 0, 0, 0)), 10, lineheight, boxes
    top = max(0, min(pad_top, bbox[1]) - 4)
    bot = min(canvas.height, bbox[3] + pad_bot)
    right = min(canvas.width, bbox[2] + 14)
    cropped = canvas.crop((0, top, right, bot))
    shifted_boxes = [(x0, y0 - top, x1, y1 - top) for (x0, y0, x1, y1) in boxes]
    return cropped, right, bot - top, shifted_boxes


def compute_quote_spans(full_text, boxes, quote, color_rgb, size=46):
    idx = full_text.find(quote)
    if idx < 0:
        raise ValueError(f'Quote not found in question text: {quote}')
    gs = tp.items(full_text, size, INK)
    if len(gs) != len(boxes):
        raise RuntimeError(f'Glyph count mismatch: {len(gs)} vs {len(boxes)}')
    q_start, q_end = idx, idx + len(quote)
    matched = [box for g, box in zip(gs, boxes) if g[4] < q_end and g[5] > q_start and g[0] != '\n']
    if not matched:
        return []
    lines = []
    for b in matched:
        if not lines or abs(b[1] - lines[-1][0][1]) > 18:
            lines.append([b])
        else:
            lines[-1].append(b)
    segs = []
    for grp in lines:
        x0 = min(b[0] for b in grp)
        x1 = max(b[2] for b in grp)
        y_bot = max(b[3] for b in grp)
        segs.append((x0, x1, y_bot + 5, color_rgb))
    return segs


def split_tts_chunks(say):
    """Split long narration on sentence boundaries so 0.6B TTS never truncates tail syllables."""
    raw_parts = [p.strip() for p in re.split(r'(?<=[。！？；])', say) if p.strip()]
    chunks = []
    for part in raw_parts:
        if chunks and len(chunks[-1]) + len(part) <= 32:
            chunks[-1] += part
        elif len(part) > 38:
            sub_parts = [s.strip() for s in re.split(r'(?<=[，、：])', part) if s.strip()]
            buf = ''
            for sp in sub_parts:
                if len(buf) + len(sp) <= 34:
                    buf += sp
                else:
                    if buf:
                        chunks.append(buf)
                    buf = sp
            if buf:
                chunks.append(buf)
        else:
            chunks.append(part)
    return chunks if chunks else [say]


def _tail_db(audio, sr):
    tail = audio[max(0, len(audio) - int(sr * 0.10)):]
    return 20.0 * math.log10(float(np.sqrt(np.mean(tail ** 2))) + 1e-12)


def synthesize_beats(storyboard, cfg, out):
    import numpy as _np
    import soundfile as sf
    import mlx.core as mx
    from mlx_audio.tts.utils import load_model

    signature = pl.voice_signature(cfg)
    cache = ROOT / 'private' / 'audio-cache'
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    build = out / 'build'
    build.mkdir(parents=True, exist_ok=True)
    model = None
    manifest = []

    for beat in storyboard['beats']:
        say = beat['say']
        chunks_txt = split_tts_chunks(say)
        chunk_arrays = []
        sr_out = RATE
        all_cached = True

        for ci, c_txt in enumerate(chunks_txt):
            key = pl.digest(dict(signature, text=c_txt, v=4))
            dest = cache / (key + '.wav')
            meta = dest.with_suffix('.json')
            cached = dest.is_file() and meta.is_file() and pl.read(meta).get('sha256') == pl.filehash(dest)
            if not cached:
                all_cached = False
                if model is None:
                    model = load_model(cfg['model'])
                best_audio = None
                best_tail = 999.0
                for temp_try in (cfg['temperature'], max(0.35, cfg['temperature'] - 0.1), min(0.65, cfg['temperature'] + 0.1)):
                    arr, sr = [], None
                    for res in model.generate(
                        text=c_txt,
                        ref_audio=cfg['reference_audio'],
                        ref_text=signature['reference_text'],
                        lang_code='chinese',
                        temperature=temp_try,
                        max_tokens=cfg['max_tokens'],
                        verbose=False,
                    ):
                        arr.append(_np.asarray(res.audio).reshape(-1))
                        sr = res.sample_rate
                    pl.require(arr and sr, f"语音模型未返回音频: {beat['key']}[{ci}]")
                    cand = _np.concatenate(arr).astype(_np.float32)
                    tdb = _tail_db(cand, sr)
                    if tdb < best_tail:
                        best_tail = tdb
                        best_audio = cand
                    sr_out = sr
                    if tdb <= -30.0:
                        break
                # Append 60ms clean silence tail + 15ms soft fade to prevent abrupt end
                fade_n = min(len(best_audio), int(sr_out * 0.015))
                if fade_n > 0:
                    best_audio[-fade_n:] *= _np.linspace(1.0, 0.0, fade_n, dtype=_np.float32)
                best_audio = _np.concatenate([best_audio, _np.zeros(int(sr_out * 0.06), dtype=_np.float32)])
                tmp = dest.with_suffix('.tmp.wav')
                sf.write(tmp, best_audio, sr_out, subtype='PCM_16')
                tmp.replace(dest)
                pl.write(meta, {'sha256': pl.filehash(dest), 'key': key, 'tail_db': round(best_tail, 1)})
                mx.clear_cache()

            data, sr_read = sf.read(dest, dtype='float32')
            sr_out = sr_read
            chunk_arrays.append(data)
            if ci < len(chunks_txt) - 1:
                chunk_arrays.append(_np.zeros(int(sr_out * 0.14), dtype=_np.float32))

        full_audio = _np.concatenate(chunk_arrays)
        beat_wav = build / f"tts_{beat['key']}.wav"
        sf.write(beat_wav, full_audio, sr_out, subtype='PCM_16')
        dur = len(full_audio) / sr_out
        manifest.append({
            'key': beat['key'],
            'say': say,
            'chunks': chunks_txt,
            'path': str(beat_wav),
            'sha256': pl.filehash(beat_wav),
            'seconds': dur,
        })
        print(f"{beat['key']} ({len(chunks_txt)}段) 本人声线 {dur:.2f} 秒{'（缓存）' if all_cached else ''}", flush=True)

    pl.write(out / 'audio.json', {
        'title': storyboard['title'],
        'voice_signature': pl.digest(signature),
        'segments': manifest,
    })
    return manifest


def align_beats(manifest, out):
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model

    aligner = load_model('mlx-community/Qwen3-ForcedAligner-0.6B-4bit')
    alignments = {}
    for entry in manifest:
        res = aligner.generate(entry['path'], text=entry['say'], language='Chinese')
        items = getattr(res, 'items', res)
        toks = [
            {
                'text': str(getattr(it, 'text', '')),
                'start': float(getattr(it, 'start_time', 0.0)),
                'end': float(getattr(it, 'end_time', 0.0)),
            }
            for it in items
        ]
        alignments[entry['key']] = toks
        mx.clear_cache()
    pl.write(out / 'alignment.json', alignments)
    print(f"已完成 {len(alignments)} 段旁白的字级时间对齐 -> {out / 'alignment.json'}", flush=True)
    return alignments


def resolve_phrase_window(tokens, start_phrase, end_phrase, speech_seconds, fb_start, fb_end):
    if not tokens or not start_phrase or speech_seconds <= 0.05:
        return fb_start, fb_end

    def norm(s):
        return re.sub(r'[^\w\u4e00-\u9fff]', '', s).lower()

    joined, char_to_tok = [], []
    for ti, tok in enumerate(tokens):
        for ch in norm(tok['text']):
            joined.append(ch)
            char_to_tok.append(ti)
    full = ''.join(joined)
    sp = norm(start_phrase)
    pos = full.find(sp)
    if pos < 0:
        return fb_start, fb_end
    t0 = tokens[char_to_tok[pos]]['start'] / speech_seconds
    if end_phrase:
        ep = norm(end_phrase)
        pos2 = full.find(ep, pos)
        if pos2 >= 0:
            t1 = tokens[char_to_tok[min(len(char_to_tok) - 1, pos2 + len(ep) - 1)]]['end'] / speech_seconds
        else:
            t1 = tokens[char_to_tok[min(len(char_to_tok) - 1, pos + len(sp) - 1)]]['end'] / speech_seconds
    else:
        t1 = tokens[char_to_tok[min(len(char_to_tok) - 1, pos + len(sp) - 1)]]['end'] / speech_seconds
    t0 = max(0.02, min(0.94, t0))
    t1 = max(t0 + 0.05, min(0.98, t1))
    return t0, t1


def build_narration(beats, manifest, cfg, out):
    ff = cfg['ffmpeg']
    build = out / 'build'
    build.mkdir(parents=True, exist_ok=True)
    timeline, chunks, total_frames = [], [], 0
    for beat, audio in zip(beats, manifest):
        lead = float(beat.get('pause_before', 0.0))
        pause = float(beat.get('pause_after', 0.35))
        count = math.ceil((audio['seconds'] + lead + pause) * FPS)
        dest = build / f"{beat['key']}.wav"
        filters = f"aresample={RATE},adelay={round(lead * 1000)},apad,atrim=end_sample={count * RATE // FPS},asetpts=PTS-STARTPTS"
        subprocess.run(
            [ff, '-y', '-v', 'error', '-i', audio['path'], '-af', filters,
             '-ar', str(RATE), '-ac', '1', '-c:a', 'pcm_s16le', str(dest)],
            check=True,
        )
        with wave.open(str(dest)) as w:
            chunks.append(w.readframes(w.getnframes()))
        timeline.append({
            'key': beat['key'],
            'stage': beat['stage'],
            'scene': beat.get('scene', 'plan'),
            'start': total_frames / FPS,
            'seconds': count / FPS,
            'frames': count,
            'start_frame': total_frames,
            'speech_start_frame': total_frames + round(lead * FPS),
            'speech_end_frame': total_frames + round((lead + audio['seconds']) * FPS),
            'speech_seconds': audio['seconds'],
            'lead_seconds': lead,
            'pause_after_seconds': pause,
        })
        total_frames += count

    raw_narration = build / 'narration_raw.wav'
    with wave.open(str(raw_narration), 'wb') as w:
        w.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        for chunk in chunks:
            w.writeframes(chunk)

    narration = build / 'narration.wav'
    subprocess.run(
        [ff, '-y', '-v', 'error', '-i', str(raw_narration),
         '-af', 'highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=11',
         '-ar', str(RATE), '-ac', '1', '-c:a', 'pcm_s16le', str(narration)],
        check=True,
    )
    pl.write(out / 'timeline.json', timeline)
    return narration, timeline, total_frames


def draw_glow_dot(draw, x, y, color_rgb, radius=8):
    r1 = round(radius * 2.2)
    r2 = round(radius * 1.45)
    draw.ellipse((x - r1, y - r1, x + r1, y + r1), fill=(*color_rgb, 42))
    draw.ellipse((x - r2, y - r2, x + r2, y + r2), fill=(*color_rgb, 95))
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(*color_rgb, 240))


def draw_dashed_line(draw, p1, p2, color, width, dash=28, gap=16):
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


def draw_right_angle(draw, vertex, p_a, p_b, size, color, width):
    vx, vy = vertex
    ax, ay = p_a[0] - vx, p_a[1] - vy
    bx, by = p_b[0] - vx, p_b[1] - vy
    na, nb = math.hypot(ax, ay), math.hypot(bx, by)
    ux, uy = ax / na * size, ay / na * size
    wx, wy = bx / nb * size, by / nb * size
    draw.line([(vx + ux, vy + uy), (vx + ux + wx, vy + uy + wy), (vx + wx, vy + wy)], fill=color, width=width, joint='curve')


def draw_chevron(draw, p1, p2, size, color, width):
    mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    d = math.hypot(dx, dy)
    ux, uy = dx / d, dy / d
    nx, ny = -uy, ux
    for shift in (-size * 0.45, size * 0.45):
        tip = (mx + ux * (shift + size * 0.4), my + uy * (shift + size * 0.4))
        left = (mx + ux * (shift - size * 0.4) + nx * size * 0.55, my + uy * (shift - size * 0.4) + ny * size * 0.55)
        right = (mx + ux * (shift - size * 0.4) - nx * size * 0.55, my + uy * (shift - size * 0.4) - ny * size * 0.55)
        draw.line([left, tip, right], fill=color, width=width)


def draw_tick(draw, p1, p2, size, color, width):
    mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    d = math.hypot(dx, dy)
    nx, ny = -dy / d * size, dx / d * size
    draw.line([(mx - nx, my - ny), (mx + nx, my + ny)], fill=color, width=width)


def draw_arrow_head(draw, tip, tail, size, color, width):
    dx, dy = tip[0] - tail[0], tip[1] - tail[1]
    d = math.hypot(dx, dy)
    if d < 1e-3:
        return
    ux, uy = dx / d, dy / d
    nx, ny = -uy, ux
    p1 = (tip[0] - ux * size + nx * size * 0.55, tip[1] - uy * size + ny * size * 0.55)
    p2 = (tip[0] - ux * size - nx * size * 0.55, tip[1] - uy * size - ny * size * 0.55)
    draw.line([p1, tip, p2], fill=color, width=width, joint='curve')


class HybridPaperV4Compositor:
    def __init__(self, storyboard, timeline, alignments):
        self.sb = storyboard
        self.timeline = timeline
        self.alignments = alignments
        self.geom = storyboard['geometry']
        self.pts = self.geom['points']

        self.q_box = (72, 102, 2488, 248)
        self.hero_diag_box = (240, 274, 2320, 1392)
        self.ws_box = (72, 274, 1310, 1392)
        self.diag_box = (1340, 274, 2488, 1392)

        self.ui_bold = load_ui_font(30, bold=True)
        self.ui_med = load_ui_font(24, bold=True)
        self.ui_small = load_ui_font(22, bold=False)

        self._resolve_timings()
        self._prepare_question()
        self._prepare_scenes()
        self._prepare_base_canvas()

    def _resolve_timings(self):
        self.ul_windows = {}
        self.wl_windows = {}
        self.aux_window = (0.20, 0.85)
        self.bd_cd_window = (0.05, 0.55)
        tl_map = {t['key']: t for t in self.timeline}
        for beat in self.sb['beats']:
            bk = beat['key']
            toks = self.alignments.get(bk, [])
            sp_sec = tl_map[bk]['speech_seconds']
            for ui, ul in enumerate(beat.get('underlines', [])):
                fb0 = ui / max(1, len(beat['underlines']))
                fb1 = (ui + 1) / max(1, len(beat['underlines']))
                self.ul_windows[(bk, ul['quote'])] = resolve_phrase_window(
                    toks, ul.get('start_phrase'), ul.get('end_phrase'), sp_sec, fb0, fb1
                )
            for wl in beat.get('write_lines', []):
                self.wl_windows[wl['id']] = resolve_phrase_window(
                    toks, wl.get('start_phrase'), wl.get('end_phrase'), sp_sec,
                    wl.get('reveal_start', 0.05), wl.get('reveal_end', 0.90)
                )
            if bk == 'p2b':
                self.aux_window = resolve_phrase_window(toks, '过D作AD的垂线', '交AC于E', sp_sec, 0.25, 0.72)
            if bk == 'u3':
                self.bd_cd_window = resolve_phrase_window(toks, 'BD等于四', 'CB等于六', sp_sec, 0.22, 0.68)

    def _prepare_question(self):
        q_text = self.sb['question']['text']
        self.q_strip, _, _, q_boxes = render_rich_strip(q_text, size=46, color=INK, maxw=2310, lineheight=66)
        self.q_pos = (112, 118)
        self.q_spans = {}
        for beat in self.sb['beats']:
            for ul in beat.get('underlines', []):
                q = ul['quote']
                col = GREEN_RGB if ul.get('color', 'green') == 'green' else GOLD_RGB
                self.q_spans[(beat['key'], q)] = compute_quote_spans(q_text, q_boxes, q, col, size=46)

    def _prepare_scenes(self):
        self.scene_lines = {'plan': {}, 'execute_1': {}, 'execute_2': {}, 'review': {}}
        y_cursors = {
            'plan': self.ws_box[1] + 84,
            'execute_1': self.ws_box[1] + 92,
            'execute_2': self.ws_box[1] + 150,
            'review': self.ws_box[1] + 92,
        }
        for beat in self.sb['beats']:
            sc = beat.get('scene', 'understand')
            if sc == 'understand':
                continue
            for wl in beat.get('write_lines', []):
                lid = wl['id']
                kind = wl.get('kind', 'step')
                if kind == 'bottleneck':
                    size, col, lh = 44, GOLD, 64
                elif kind == 'cue':
                    size, col, lh = 44, CUE_INK, 64
                elif kind == 'result':
                    size, col, lh = 54, GREEN, 78
                elif kind == 'tk_title':
                    size, col, lh = 46, GREEN, 66
                elif kind == 'tk_body':
                    size, col, lh = 42, INK, 64
                else:
                    size, col, lh = 52, INK, 76

                maxw = 1138 if kind not in ('bottleneck', 'cue', 'tk_body') else 1114
                strip, sw, sh, _ = render_rich_strip(wl['text'], size=size, color=col, maxw=maxw, lineheight=lh)
                pos_x = self.ws_box[0] + 44
                if kind in ('bottleneck', 'cue'):
                    pos_x += 20
                elif kind == 'tk_body':
                    pos_x += 12

                cur_y = y_cursors[sc]
                self.scene_lines[sc][lid] = {
                    'strip': strip,
                    'w': sw,
                    'h': sh,
                    'x': pos_x,
                    'y': cur_y,
                    'kind': kind,
                    'double_underline': wl.get('double_underline', False),
                    'cb_callout': wl.get('cb_callout', False),
                }
                gap = 12 if kind == 'tk_title' else 18
                if kind == 'tk_body':
                    gap = 36
                y_cursors[sc] += sh + gap - 14
                if lid in ('p1_b2', 'p2_c3'):
                    y_cursors[sc] += 22
                assert y_cursors[sc] <= self.ws_box[3] - 20, f'Overflow in scene {sc} at {lid}: {y_cursors[sc]}'

        self.exec2_reminder, _, _, _ = render_rich_strip(
            '已得：DE=AD，AB=3AD',
            size=36, color=CUE_INK, maxw=1100, lineheight=50,
        )
        self.rev_summary_y = y_cursors['review'] + 16

    def _prepare_base_canvas(self):
        base = Image.new('RGBA', (W, H), (*PAPER_BG, 255))
        d = ImageDraw.Draw(base)
        d.rectangle((0, 0, W, 84), fill=(*HEADER_BG, 255))
        d.line([(0, 84), (W, 84)], fill=(*BORDER, 255), width=2)
        d.rounded_rectangle((72, 18, 220, 66), radius=10, fill=(*GREEN_RGB, 255))
        d.text((146, 42), '每日一题', font=self.ui_med, fill=(255, 255, 255, 255), anchor='mm')
        d.text((242, 42), self.sb['title'], font=self.ui_bold, fill=INK, anchor='lm')

        qx0, qy0, qx1, qy1 = self.q_box
        d.rounded_rectangle((qx0, qy0, qx1, qy1), radius=14, fill=(*CARD_BG, 255), outline=(*BORDER, 255), width=2)
        d.rounded_rectangle((qx0, qy0, qx0 + 8, qy1), radius=4, fill=(*GREEN_RGB, 255))
        base.alpha_composite(self.q_strip, self.q_pos)
        self.base_canvas = base

    def _map_pt(self, pt, dw, dh):
        xs = [p[0] for p in self.pts.values()]
        ys = [p[1] for p in self.pts.values()]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        pad_x = int(dw * 0.085)
        scale = (dw - 2 * pad_x) / (max_x - min_x)
        cx_math = (min_x + max_x) / 2
        cy_math = (min_y + max_y) / 2
        px = dw / 2 + (pt[0] - cx_math) * scale
        py = dh / 2 - (pt[1] - cy_math) * scale - dh * 0.03
        return (px, py), scale

    def _composite_reveal(self, canvas, strip, x, y, progress, show_nib=True, nib_color=BLUE_RGB):
        if progress <= 0.005:
            return
        if progress >= 0.995:
            canvas.alpha_composite(strip, (x, y))
            return
        w, h = strip.size
        cut = w * progress
        xs = np.arange(w, dtype=np.float32)
        alpha_x = np.clip((cut - xs) / 30.0, 0.0, 1.0)
        mask_arr = np.broadcast_to((alpha_x * 255.0).astype(np.uint8), (h, w))
        arr = np.array(strip)
        arr[:, :, 3] = ((arr[:, :, 3].astype(np.uint16) * mask_arr.astype(np.uint16)) // 255).astype(np.uint8)
        canvas.alpha_composite(Image.fromarray(arr, 'RGBA'), (x, y))
        if show_nib:
            draw_glow_dot(ImageDraw.Draw(canvas), x + cut, y + h * 0.45, nib_color, radius=7)

    def _render_left_panel(self, beat_idx, beat_t, active_scene):
        wx0, wy0, wx1, wy1 = self.ws_box
        pw, ph = wx1 - wx0, wy1 - wy0
        panel = Image.new('RGBA', (pw, ph), (255, 255, 255, 255))
        d = ImageDraw.Draw(panel)

        d.rounded_rectangle((0, 0, pw - 1, ph - 1), radius=14, fill=(255, 255, 255, 255), outline=(*BORDER, 255), width=2)
        headers = {
            'plan': '思路分析',
            'execute_1': '规范推导（一）：导比例',
            'execute_2': '规范推导（二）：勾股求解',
            'review': '通法复盘 · 可迁移思考路径',
        }
        d.text((38, 32), headers[active_scene], font=self.ui_med, fill=GREEN if active_scene == 'review' else MUTED, anchor='lm')
        d.line([(28, 60), (pw - 28, 60)], fill=(241, 245, 249, 255), width=2)

        if active_scene == 'execute_2':
            d.rounded_rectangle((38, 76, pw - 38, 128), radius=10, fill=(*BLUE_SOFT, 255))
            panel.alpha_composite(self.exec2_reminder, (56, 70))

        for i in range(beat_idx + 1):
            b = self.sb['beats'][i]
            if b.get('scene') != active_scene:
                continue
            for wl in b.get('write_lines', []):
                info = self.scene_lines[active_scene][wl['id']]
                if i < beat_idx:
                    p = 1.0
                else:
                    rs, re_ = self.wl_windows[wl['id']]
                    p = ramp(beat_t, rs, re_)
                if p <= 0.01:
                    continue
                lx = info['x'] - wx0
                ly = info['y'] - wy0
                if info['kind'] == 'bottleneck':
                    d.rounded_rectangle((lx - 20, ly + 6, lx - 12, ly + info['h'] - 24), radius=4, fill=(*GOLD_RGB, int(225 * min(1.0, p * 3))))
                elif info['kind'] == 'cue':
                    d.rounded_rectangle((lx - 20, ly + 6, lx - 12, ly + info['h'] - 24), radius=4, fill=(*BLUE_RGB, int(225 * min(1.0, p * 3))))
                nib_col = GOLD_RGB if info['kind'] == 'bottleneck' else BLUE_RGB
                self._composite_reveal(panel, info['strip'], lx, ly, p, show_nib=(i == beat_idx), nib_color=nib_col)

                # Selective A+-tier strategic callout arrow on CB=4+2=6 denominator trap
                if info.get('cb_callout') and p > 0.45:
                    cp = ramp(p, 0.45, 0.85) if i == beat_idx else 1.0
                    ax0 = lx + 350
                    ay0 = ly + info['h'] + 8
                    ax1 = ax0 + 70
                    ay1 = ay0 + 48
                    d.line([(ax0, ay0 - 6), (ax0, ay1), (ax1, ay1)], fill=(*BLUE_RGB, int(225 * cp)), width=4, joint='curve')
                    draw_arrow_head(d, (ax0, ay0 - 10), (ax0, ay1), size=14, color=(*BLUE_RGB, int(225 * cp)), width=4)
                    d.rounded_rectangle((ax1 + 8, ay1 - 24, ax1 + 318, ay1 + 24), radius=10, fill=(*BLUE_SOFT, int(240 * cp)), outline=(*BLUE_RGB, int(170 * cp)), width=2)
                    d.text((ax1 + 163, ay1), '注意分母是整条 CB=6', font=self.ui_small, fill=(*BLUE_RGB, int(255 * cp)), anchor='mm')

                if info['double_underline'] and p > 0.80:
                    up = ease_out((p - 0.80) / 0.20) if i == beat_idx else 1.0
                    ux0 = lx + 210
                    ux1 = lx + info['w'] - 16
                    uy = ly + info['h'] - 16
                    d.line([(ux0, uy), (ux0 + (ux1 - ux0) * up, uy)], fill=(*GOLD_RGB, 255), width=5)
                    d.line([(ux0, uy + 10), (ux0 + (ux1 - ux0) * up, uy + 10)], fill=(*GOLD_RGB, 255), width=5)

        if active_scene == 'review':
            cur_key = self.sb['beats'][beat_idx]['key']
            if cur_key == 'r2' and beat_t >= 0.56:
                sp = ramp(beat_t, 0.56, 0.76)
                sy = self.rev_summary_y - wy0
                d.rounded_rectangle((42, sy, pw - 42, sy + 68), radius=12, fill=(*GREEN_SOFT, int(255 * sp)), outline=(*GREEN_RGB, int(180 * sp)), width=2)
                d.text((pw // 2, sy + 34), '条件组合：特殊角 + 线段比例 + 求边长', font=self.ui_med, fill=(*GREEN_RGB, int(255 * sp)), anchor='mm')

        return panel

    def _render_diagram(self, box_w, box_h, beat_key, beat_t):
        dw, dh = box_w * 2, box_h * 2
        im = Image.new('RGBA', (dw, dh), (255, 255, 255, 255))
        d = ImageDraw.Draw(im)

        d.rounded_rectangle((0, 0, dw - 2, dh - 2), radius=28, fill=(255, 255, 255, 255), outline=(*BORDER, 255), width=4)
        d.text((68, 60), '几何图形', font=load_ui_font(48, bold=True), fill=MUTED, anchor='lm')
        d.line([(56, 116), (dw - 56, 116)], fill=(241, 245, 249, 255), width=4)

        M = {}
        scale = 1.0
        for name, coord in self.pts.items():
            M[name], scale = self._map_pt(coord, dw, dh)
        u = scale / 320.0

        order = [b['key'] for b in self.sb['beats']]
        idx = order.index(beat_key)

        p_right_BAD = 1.0 if idx > order.index('u2') else (ramp(beat_t, 0.05, 0.42) if beat_key == 'u2' else 0.0)
        p_angle_DAC = 1.0 if idx > order.index('u2') else (ramp(beat_t, 0.48, 0.90) if beat_key == 'u2' else 0.0)
        bd_s, bd_e = self.bd_cd_window
        p_dims_42 = 1.0 if idx > order.index('u3') else (ramp(beat_t, 0.05, bd_e) if beat_key == 'u3' else 0.0)
        p_target_AD = ramp(beat_t, 0.68, 0.94) if beat_key == 'u3' else (1.0 if beat_key == 'p1' else 0.0)

        aux_s, aux_e = self.aux_window
        p_aux_DE = 1.0 if idx > order.index('p2b') else (ease_in_out((beat_t - aux_s) / max(0.05, aux_e - aux_s)) if beat_key == 'p2b' and beat_t > aux_s else 0.0)
        p_right_ADE = 1.0 if idx > order.index('p2b') else (ramp(beat_t, aux_e - 0.12, aux_e + 0.08) if beat_key == 'p2b' else 0.0)
        p_E = 1.0 if idx > order.index('p2b') else (ramp(beat_t, aux_e - 0.06, aux_e + 0.10) if beat_key == 'p2b' else 0.0)

        p_tint_ADE = ramp(beat_t, 0.05, 0.38) if beat_key == 'p3' else (1.0 if beat_key == 'e1' else 0.0)
        p_equal_ticks = ramp(beat_t, 0.15, 0.42) if beat_key == 'p3' else (1.0 if beat_key in ('e1', 'e2', 'e3') else 0.0)
        p_parallel = ramp(beat_t, 0.48, 0.85) if beat_key == 'p3' else (1.0 if idx > order.index('p3') else 0.0)
        p_cb_brace = 1.0 if beat_key in ('u3', 'e2') and (beat_key != 'u3' or beat_t > bd_s + 0.15) else (ramp(beat_t, 0.10, 0.40) if beat_key == 'r2' else 0.0)
        p_tint_ABD = ramp(beat_t, 0.08, 0.45) if beat_key == 'e4' else (1.0 if beat_key == 'e5' else (ramp(beat_t, 0.15, 0.45) if beat_key == 'r2' else 0.0))
        p_x_3x = ramp(beat_t, 0.55, 0.90) if beat_key == 'e4' else (1.0 if beat_key in ('e5', 'r2') else 0.0)

        if p_tint_ADE > 0.02:
            d.polygon([M['A'], M['D'], M['E']], fill=(29, 78, 216, int(28 * p_tint_ADE)))
        if p_tint_ABD > 0.02:
            d.polygon([M['A'], M['B'], M['D']], fill=(21, 128, 61, int(26 * p_tint_ABD)))

        if p_target_AD > 0.02:
            d.line([M['A'], M['D']], fill=(180, 83, 9, int(80 * p_target_AD)), width=round(26 * u))

        if beat_key == 'p2a' and beat_t > 0.55:
            ga = ramp(beat_t, 0.55, 0.95)
            d.line([M['A'], M['B']], fill=(21, 128, 61, int(85 * ga)), width=round(22 * u))
            d.line([M['A'], M['D']], fill=(21, 128, 61, int(85 * ga)), width=round(22 * u))
        elif beat_key == 'p2b' and beat_t < aux_e:
            ga = 1.0 - ramp(beat_t, aux_s, aux_e)
            d.line([M['A'], M['B']], fill=(21, 128, 61, int(85 * ga)), width=round(22 * u))
            d.line([M['A'], M['D']], fill=(21, 128, 61, int(85 * ga)), width=round(22 * u))

        for a, b in self.geom['base_segments']:
            d.line([M[a], M[b]], fill=(17, 24, 39, 255), width=max(6, round(7 * u)))

        # Temporary Euler-inspired segment trace with glow dot during u3 (BD green, CD purple)
        if beat_key == 'u3' and bd_s <= beat_t <= 0.72:
            mid_t = (bd_s + bd_e) * 0.5
            if beat_t <= mid_t:
                tp_bd = ramp(beat_t, bd_s, mid_t)
                end_bd = (M['B'][0] + (M['D'][0] - M['B'][0]) * tp_bd, M['B'][1] + (M['D'][1] - M['B'][1]) * tp_bd)
                d.line([M['B'], end_bd], fill=(*GREEN_RGB, 235), width=round(11 * u))
                draw_glow_dot(d, end_bd[0], end_bd[1], GREEN_RGB, radius=round(11 * u))
            else:
                d.line([M['B'], M['D']], fill=(*GREEN_RGB, 200), width=round(10 * u))
                tp_cd = ramp(beat_t, mid_t, bd_e)
                end_cd = (M['D'][0] + (M['C'][0] - M['D'][0]) * tp_cd, M['D'][1] + (M['C'][1] - M['D'][1]) * tp_cd)
                d.line([M['D'], end_cd], fill=(*PURPLE_RGB, 235), width=round(11 * u))
                if tp_cd < 0.98:
                    draw_glow_dot(d, end_cd[0], end_cd[1], PURPLE_RGB, radius=round(11 * u))

        if beat_key in ('e2', 'r1'):
            d.line([M['A'], M['B']], fill=(29, 78, 216, 255), width=max(8, round(10 * u)))
        if beat_key == 'e2' and beat_t > 0.35:
            d.line([M['D'], M['C']], fill=(*BLUE_RGB, 210), width=max(8, round(10 * u)))

        if p_right_BAD > 0.02:
            draw_right_angle(d, M['A'], M['B'], M['D'], size=44 * u, color=(*GREEN_RGB, int(255 * p_right_BAD)), width=max(5, round(6 * u)))

        if p_angle_DAC > 0.02:
            ax, ay = M['A']
            ang_ad = math.degrees(math.atan2(M['D'][1] - ay, M['D'][0] - ax))
            ang_ac = math.degrees(math.atan2(M['C'][1] - ay, M['C'][0] - ax))
            r = 86 * u
            col_45 = (*GREEN_RGB, int(255 * p_angle_DAC))
            d.arc((ax - r, ay - r, ax + r, ay + r), start=min(ang_ac, ang_ad), end=max(ang_ac, ang_ad), fill=col_45, width=max(5, round(6 * u)))
            mid_ang = math.radians((ang_ac + ang_ad) / 2)
            lx = ax + math.cos(mid_ang) * (r + 62 * u)
            ly = ay + math.sin(mid_ang) * (r + 50 * u)
            d.text((lx, ly), '45°', font=tp.font(round(52 * u), 'num'), fill=col_45, anchor='mm')

            if beat_key == 'p1':
                sp_a = ramp(beat_t, 0.04, 0.30)
                sr = 58 * u
                d.ellipse((lx - sr, ly - sr * 0.72, lx + sr, ly + sr * 0.72), outline=(*GOLD_RGB, int(220 * sp_a)), width=5)
                tag_x, tag_y = lx + 170 * u, ly - 52 * u
                d.rounded_rectangle((tag_x - 120 * u, tag_y - 32 * u, tag_x + 120 * u, tag_y + 32 * u), radius=14, fill=(*AMBER_SOFT, int(245 * sp_a)), outline=(*GOLD_RGB, int(220 * sp_a)), width=3)
                d.text((tag_x, tag_y), '不在Rt△内', font=load_ui_font(round(34 * u), bold=True), fill=(*GOLD_RGB, int(255 * sp_a)), anchor='mm')

        if p_dims_42 > 0.02:
            al = int(255 * p_dims_42)
            col_dim = (*GOLD_RGB, al) if (beat_key == 'p1' and beat_t > 0.45) else (55, 65, 81, al)
            y_dim = M['B'][1] + 84 * u
            d.line([(M['B'][0], y_dim - 14 * u), (M['B'][0], y_dim + 14 * u)], fill=col_dim, width=4)
            d.line([(M['D'][0] - 8 * u, y_dim - 14 * u), (M['D'][0] - 8 * u, y_dim + 14 * u)], fill=col_dim, width=4)
            d.line([(M['B'][0], y_dim), (M['D'][0] - 8 * u, y_dim)], fill=col_dim, width=4)
            bd_mx = (M['B'][0] + M['D'][0]) / 2
            d.rounded_rectangle((bd_mx - 28 * u, y_dim - 24 * u, bd_mx + 28 * u, y_dim + 24 * u), radius=8, fill=(255, 255, 255, 240))
            d.text((bd_mx, y_dim), '4', font=tp.font(round(50 * u), 'num'), fill=col_dim, anchor='mm')

            d.line([(M['D'][0] + 8 * u, y_dim - 14 * u), (M['D'][0] + 8 * u, y_dim + 14 * u)], fill=col_dim, width=4)
            d.line([(M['C'][0], y_dim - 14 * u), (M['C'][0], y_dim + 14 * u)], fill=col_dim, width=4)
            d.line([(M['D'][0] + 8 * u, y_dim), (M['C'][0], y_dim)], fill=col_dim, width=4)
            cd_mx = (M['C'][0] + M['D'][0]) / 2
            d.rounded_rectangle((cd_mx - 28 * u, y_dim - 24 * u, cd_mx + 28 * u, y_dim + 24 * u), radius=8, fill=(255, 255, 255, 240))
            d.text((cd_mx, y_dim), '2', font=tp.font(round(50 * u), 'num'), fill=col_dim, anchor='mm')

            if beat_key == 'p1' and beat_t > 0.45:
                ap = ramp(beat_t, 0.45, 0.85)
                p_from = (M['D'][0] - 180 * u, y_dim - 24 * u)
                p_to = ((M['A'][0] + M['D'][0]) / 2 - 44 * u, (M['A'][1] + M['D'][1]) / 2 + 24 * u)
                cur_to = (p_from[0] + (p_to[0] - p_from[0]) * ap, p_from[1] + (p_to[1] - p_from[1]) * ap)
                draw_dashed_line(d, p_from, cur_to, color=(*GOLD_RGB, int(230 * ap)), width=5, dash=20, gap=12)
                if ap > 0.7:
                    draw_arrow_head(d, cur_to, p_from, size=24 * u, color=(*GOLD_RGB, 240), width=5)

        if p_target_AD > 0.02:
            ad_mx = (M['A'][0] + M['D'][0]) / 2 - 58 * u
            ad_my = (M['A'][1] + M['D'][1]) / 2
            d.text((ad_mx, ad_my), '?', font=tp.font(round(54 * u), 'num'), fill=(*GOLD_RGB, int(255 * p_target_AD)), anchor='mm')

        if p_cb_brace > 0.02:
            al = int(240 * p_cb_brace)
            by = M['B'][1] + 158 * u
            bx0, bx1 = M['B'][0], M['C'][0]
            col_cb = (*BLUE_RGB, al) if beat_key == 'e2' else (75, 85, 99, al)
            d.line([(bx0, by - 16 * u), (bx0, by), (bx1, by), (bx1, by - 16 * u)], fill=col_cb, width=5)
            d.text(((bx0 + bx1) / 2 - 44 * u, by + 42 * u), 'CB', font=tp.font(round(46 * u), 'it'), fill=col_cb, anchor='mm')
            d.text(((bx0 + bx1) / 2 + 30 * u, by + 42 * u), '= 6', font=tp.font(round(46 * u), 'num'), fill=col_cb, anchor='mm')

        if p_aux_DE > 0.01:
            dx_p, dy_p = M['D']
            ex_p, ey_p = M['E']
            cur_end = (dx_p + (ex_p - dx_p) * p_aux_DE, dy_p + (ey_p - dy_p) * p_aux_DE)
            draw_dashed_line(d, M['D'], cur_end, color=(*BLUE_RGB, 255), width=max(7, round(8 * u)), dash=28, gap=14)
            if 0.01 < p_aux_DE < 0.99:
                draw_glow_dot(d, cur_end[0], cur_end[1], BLUE_RGB, radius=round(11 * u))

        if p_right_ADE > 0.02:
            draw_right_angle(d, M['D'], M['A'], M['E'], size=40 * u, color=(*BLUE_RGB, int(255 * p_right_ADE)), width=max(5, round(6 * u)))

        if p_equal_ticks > 0.02:
            al = int(255 * p_equal_ticks)
            draw_tick(d, M['A'], M['D'], size=22 * u, color=(*GREEN_RGB, al), width=6)
            draw_tick(d, M['D'], M['E'], size=22 * u, color=(*GREEN_RGB, al), width=6)
            if beat_key == 'p3':
                bx_e, by_e = M['E'][0] + 120 * u, M['E'][1] - 140 * u
                d.rounded_rectangle((bx_e - 104 * u, by_e - 32 * u, bx_e + 104 * u, by_e + 32 * u), radius=12, fill=(*BLUE_SOFT, int(240 * p_equal_ticks)), outline=(*BLUE_RGB, int(200 * p_equal_ticks)), width=3)
                d.text((bx_e, by_e), 'AD=DE', font=tp.font(round(42 * u), 'it'), fill=(*BLUE_RGB, al), anchor='mm')

        if p_parallel > 0.02:
            al = int(255 * p_parallel)
            draw_chevron(d, M['B'], M['A'], size=28 * u, color=(*BLUE_RGB, al), width=6)
            draw_chevron(d, M['D'], M['E'], size=28 * u, color=(*BLUE_RGB, al), width=6)

        if beat_key == 'e3':
            ab_bx = (M['A'][0] + M['B'][0]) / 2 - 44 * u
            ab_by = (M['A'][1] + M['B'][1]) / 2 - 76 * u
            d.rounded_rectangle((ab_bx - 124 * u, ab_by - 32 * u, ab_bx + 124 * u, ab_by + 32 * u), radius=12, fill=(*GREEN_SOFT, 240), outline=(*GREEN_RGB, 180), width=3)
            d.text((ab_bx, ab_by), 'AB=3AD', font=tp.font(round(42 * u), 'it'), fill=(*GREEN_RGB, 255), anchor='mm')

        if p_x_3x > 0.02:
            al = int(255 * p_x_3x)
            ad_mx = (M['A'][0] + M['D'][0]) / 2 - 54 * u
            ad_my = (M['A'][1] + M['D'][1]) / 2 + 12 * u
            d.text((ad_mx, ad_my), 'x', font=tp.font(round(54 * u), 'it'), fill=(*GREEN_RGB, al), anchor='mm')
            ab_mx = (M['A'][0] + M['B'][0]) / 2 - 42 * u
            ab_my = (M['A'][1] + M['B'][1]) / 2 - 52 * u
            d.text((ab_mx - 16 * u, ab_my), '3', font=tp.font(round(54 * u), 'num'), fill=(*GREEN_RGB, al), anchor='mm')
            d.text((ab_mx + 16 * u, ab_my), 'x', font=tp.font(round(54 * u), 'it'), fill=(*GREEN_RGB, al), anchor='mm')

        f_lbl = tp.font(round(56 * u), 'it')
        for name, cfg_l in self.geom['base_labels'].items():
            ox, oy = cfg_l['offset']
            d.text((M[name][0] + ox * 2 * u, M[name][1] + oy * 2 * u), name, font=f_lbl, fill=(17, 24, 39, 255), anchor='lt')
        if p_E > 0.02:
            d.text((M['E'][0] + 24 * u, M['E'][1] - 74 * u), 'E', font=f_lbl, fill=(*BLUE_RGB, int(255 * p_E)), anchor='lt')

        if beat_key == 'r1':
            cap_a = ramp(beat_t, 0.12, 0.40)
            d.rounded_rectangle((110, dh - 170, dw - 110, dh - 64), radius=20, fill=(*BLUE_SOFT, int(245 * cap_a)), outline=(*BLUE_RGB, int(180 * cap_a)), width=4)
            d.text((dw / 2, dh - 117), '模型①：特殊角 + 已有直角 → 作垂线兼得平行', font=load_ui_font(44, bold=True), fill=(*BLUE_RGB, int(255 * cap_a)), anchor='mm')
        elif beat_key == 'r2':
            cap_a = ramp(beat_t, 0.12, 0.40)
            d.rounded_rectangle((110, dh - 170, dw - 110, dh - 64), radius=20, fill=(*GREEN_SOFT, int(245 * cap_a)), outline=(*GREEN_RGB, int(180 * cap_a)), width=4)
            d.text((dw / 2, dh - 117), '模型②：比例导进同一Rt△ → 设x用勾股求解', font=load_ui_font(44, bold=True), fill=(*GREEN_RGB, int(255 * cap_a)), anchor='mm')

        return im.resize((box_w, box_h), Image.Resampling.LANCZOS)

    def render_frame(self, frame_idx):
        cur_idx = len(self.timeline) - 1
        for i, tl in enumerate(self.timeline):
            if frame_idx < tl['start_frame'] + tl['frames']:
                cur_idx = i
                break

        tl = self.timeline[cur_idx]
        beat = self.sb['beats'][cur_idx]
        sp_start = tl['speech_start_frame']
        sp_end = max(sp_start + 1, tl['speech_end_frame'])
        beat_t = max(0.0, min(1.0, (frame_idx - sp_start) / (sp_end - sp_start)))

        canvas = self.base_canvas.copy()
        d = ImageDraw.Draw(canvas)

        phases = [('understand', '审题'), ('plan', '思路'), ('execute', '推导'), ('review', '复盘')]
        for idx_p, (st_id, lbl) in enumerate(phases):
            px0 = 1944 + idx_p * 136
            active = (beat['stage'] == st_id)
            fill = (*GREEN_SOFT, 255) if active else (243, 244, 246, 255)
            outl = (*GREEN_RGB, 200) if active else (*BORDER, 255)
            tcol = GREEN if active else MUTED
            d.rounded_rectangle((px0, 20, px0 + 118, 64), radius=22, fill=fill, outline=outl, width=2)
            d.text((px0 + 59, 42), lbl, font=self.ui_small, fill=tcol, anchor='mm')

        for i in range(cur_idx + 1):
            b = self.sb['beats'][i]
            for ul in b.get('underlines', []):
                if i < cur_idx:
                    lp = 1.0
                else:
                    s0, s1 = self.ul_windows[(b['key'], ul['quote'])]
                    lp = ramp(beat_t, s0, s1)
                if lp <= 0.01:
                    continue
                for (x0, x1, y_u, col) in self.q_spans[(b['key'], ul['quote'])]:
                    rx0 = self.q_pos[0] + x0
                    rx1 = self.q_pos[0] + x0 + (x1 - x0) * lp
                    ry = self.q_pos[1] + y_u
                    d.line([(rx0, ry), (rx1, ry)], fill=(*col, 255), width=5)
                    if i == cur_idx and 0.02 < lp < 0.98:
                        draw_glow_dot(d, rx1, ry, col, radius=6)

        cur_scene = beat.get('scene', 'understand')
        frames_in_beat = frame_idx - tl['start_frame']
        if cur_scene == 'understand':
            hx0, hy0, hx1, hy1 = self.hero_diag_box
            diag_img = self._render_diagram(hx1 - hx0, hy1 - hy0, beat['key'], beat_t)
            canvas.alpha_composite(diag_img, (hx0, hy0))
        else:
            cur_panel = self._render_left_panel(cur_idx, beat_t, cur_scene)
            dx0, dy0, dx1, dy1 = self.diag_box
            diag_img = self._render_diagram(dx1 - dx0, dy1 - dy0, beat['key'], beat_t)

            if cur_idx > 0 and frames_in_beat < 10:
                prev_scene = self.sb['beats'][cur_idx - 1].get('scene', 'understand')
                t_blend = ease_in_out(frames_in_beat / 10.0)
                if prev_scene == 'understand':
                    hx0, hy0, hx1, hy1 = self.hero_diag_box
                    prev_hero = self._render_diagram(hx1 - hx0, hy1 - hy0, self.sb['beats'][cur_idx - 1]['key'], 1.0)
                    prev_layer = self.base_canvas.copy()
                    prev_layer.alpha_composite(prev_hero, (hx0, hy0))
                    next_layer = canvas.copy()
                    next_layer.alpha_composite(cur_panel, (self.ws_box[0], self.ws_box[1]))
                    next_layer.alpha_composite(diag_img, (dx0, dy0))
                    canvas = Image.blend(prev_layer, next_layer, t_blend)
                elif prev_scene != cur_scene:
                    prev_panel = self._render_left_panel(cur_idx - 1, 1.0, prev_scene)
                    cur_panel = Image.blend(prev_panel, cur_panel, t_blend)
                    canvas.alpha_composite(cur_panel, (self.ws_box[0], self.ws_box[1]))
                    canvas.alpha_composite(diag_img, (dx0, dy0))
                else:
                    canvas.alpha_composite(cur_panel, (self.ws_box[0], self.ws_box[1]))
                    canvas.alpha_composite(diag_img, (dx0, dy0))
            else:
                canvas.alpha_composite(cur_panel, (self.ws_box[0], self.ws_box[1]))
                canvas.alpha_composite(diag_img, (dx0, dy0))

        fade_sec = float(self.sb.get('ending_fade_seconds', 0.0))
        total_frames = sum(x['frames'] for x in self.timeline)
        fade_frames = round(fade_sec * FPS)
        if fade_frames > 0 and frame_idx >= total_frames - fade_frames:
            alpha_fade = max(0.0, (total_frames - frame_idx) / fade_frames)
            rgb = Image.new('RGB', (W, H), PAPER_BG)
            return Image.blend(rgb, canvas.convert('RGB'), alpha_fade)

        return canvas.convert('RGB')


def run_multipart(sb_path, sb, cfg):
    """Render a multi-part storyboard driven by declarative .geom.json vector figures."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(1, str(ROOT.parent))
    from tools.geometry_engine import render_video_frame

    out = sb_path.parent / 'output'
    out.mkdir(parents=True, exist_ok=True)
    sb_dir = sb_path.parent

    flat_beats = []
    for part in sb['parts']:
        for b in part['beats']:
            flat_beats.append({
                **b,
                'part_id': part['id'],
                'stem': part['stem'],
                'chapter_id': part['chapter_id'],
                'part_geometry': b.get('geometry') or part['geometry'],
            })

    manifest = synthesize_beats({'title': sb['title'], 'beats': flat_beats}, cfg, out)
    alignments = align_beats(manifest, out)
    narration, timeline, total_frames = build_narration(flat_beats, manifest, cfg, out)

    chapters = []
    for part in sb['parts']:
        ch_tls = [t for t, b in zip(timeline, flat_beats) if b['chapter_id'] == part['chapter_id']]
        chapters.append({
            'id': part['chapter_id'],
            'title': part['chapter_title'],
            'short': part['chapter_short'],
            'start': round(ch_tls[0]['start'], 2),
            'end': round(ch_tls[-1]['start'] + ch_tls[-1]['seconds'], 2),
        })
    chapters[0]['start'] = 0
    for i in range(len(chapters) - 1):
        chapters[i + 1]['start'] = chapters[i]['end']
    chapters[-1]['end'] = round(total_frames / FPS, 2)
    pl.write(out / 'chapters.json', chapters)

    ui_bold = load_ui_font(30, bold=True)
    ui_med = load_ui_font(24, bold=True)
    ui_small = load_ui_font(22, bold=False)

    q_box = (72, 102, 2488, 268)
    ws_box = (72, 290, 1460, 1392)
    diag_box = (1490, 290, 2488, 1392)
    diag_w = diag_box[2] - diag_box[0]
    diag_h = diag_box[3] - diag_box[1] - 72

    geom_cache = {}
    def load_geom(rel):
        if rel not in geom_cache:
            geom_cache[rel] = pl.read((sb_dir / rel).resolve())
        return geom_cache[rel]

    color_map = {'green': GREEN_RGB, 'purple': PURPLE_RGB, 'blue': BLUE_RGB, 'gold': GOLD_RGB}
    tl_map = {t['key']: t for t in timeline}

    # Resolve all phrase timings & pre-render rich strips
    part_assets = {}
    beat_geom_windows = {}
    for part in sb['parts']:
        stem_strip, _, _, stem_boxes = render_rich_strip(part['stem'], size=40, color=INK, maxw=2310, lineheight=60)
        lines_meta = {}
        cur_y = ws_box[1] + 84
        for b in part['beats']:
            if b.get('new_page'):
                cur_y = ws_box[1] + 84
            toks = alignments.get(b['key'], [])
            sp_sec = tl_map[b['key']]['speech_seconds']
            for ln in b.get('lines', []):
                kind = ln['kind']
                if kind == 'cue':
                    size, col, lh, x_off, gap_adj = 38, CUE_INK, 54, 16, -2
                elif kind == 'note':
                    size, col, lh, x_off, gap_adj = 34, BLUE_RGB, 48, 34, -4
                elif kind == 'result':
                    size, col, lh, x_off, gap_adj = 44, GREEN, 62, 0, 2
                elif kind == 'review_title':
                    size, col, lh, x_off, gap_adj = 40, GREEN, 56, 16, 0
                elif kind == 'review_body':
                    size, col, lh, x_off, gap_adj = 38, INK, 54, 24, 2
                else:
                    size, col, lh, x_off, gap_adj = 42, INK, 60, 0, -2
                strip, sw, sh, _ = render_rich_strip(ln['text'], size=size, color=col, maxw=1290 - x_off, lineheight=lh)
                rs, re_ = resolve_phrase_window(toks, ln.get('start_phrase'), ln.get('end_phrase'), sp_sec, 0.05, 0.92)
                lines_meta[ln['id']] = {
                    'strip': strip, 'w': sw, 'h': sh,
                    'x': ws_box[0] + 44 + x_off,
                    'y': cur_y, 'kind': kind,
                    'rs': rs, 're': re_,
                    'double_underline': ln.get('double_underline', False),
                }
                cur_y += sh + gap_adj
            # Stem highlights
            sh_wins = []
            for sh_item in b.get('stem_highlights', []):
                ss0, se0 = resolve_phrase_window(toks, sh_item.get('start_phrase'), sh_item.get('end_phrase'), sp_sec, 0.08, 0.90)
                spans = compute_quote_spans(part['stem'], stem_boxes, sh_item['quote'], color_map.get(sh_item.get('color', 'green'), GREEN_RGB), size=40)
                sh_wins.append((spans, color_map.get(sh_item.get('color', 'green'), GREEN_RGB), ss0, se0))
            # Geometry layer animations
            g_wins = []
            for ga in b.get('geom_layers', []):
                gs, ge = resolve_phrase_window(toks, ga.get('start_phrase'), ga.get('end_phrase'), sp_sec, 0.10, 0.85)
                g_wins.append((ga['layer'], gs, ge))
            t_wins = []
            for tr in b.get('trace_segments', []):
                ts0, te0 = resolve_phrase_window(toks, tr.get('start_phrase'), tr.get('end_phrase'), sp_sec, 0.10, 0.85)
                t_wins.append((tr['a'], tr['b'], color_map.get(tr.get('color', 'green'), GREEN_RGB), ts0, te0))
            p_wins = []
            for hp in b.get('highlight_polys', []):
                ps0, pe0 = resolve_phrase_window(toks, hp.get('start_phrase'), hp.get('end_phrase'), sp_sec, 0.08, 0.95)
                p_wins.append((hp['points'], color_map.get(hp.get('color', 'blue'), BLUE_RGB), ps0, pe0))
            sl_wins = []
            for sl in b.get('segment_labels', []):
                ls0, le0 = resolve_phrase_window(toks, sl.get('start_phrase'), sl.get('end_phrase'), sp_sec, 0.10, 0.88)
                sl_wins.append((sl['a'], sl['b'], sl['text'], color_map.get(sl.get('color', 'blue'), BLUE_RGB), float(sl.get('side', 1.0)), ls0, le0))
            pu_wins = []
            for pu in b.get('pulse_elements', []):
                ps0, pe0 = resolve_phrase_window(toks, pu.get('start_phrase'), pu.get('end_phrase'), sp_sec, 0.08, 0.92)
                kind_p = pu['kind']
                if kind_p == 'seg':
                    payload = (pu['a'], pu['b'])
                elif kind_p == 'arc':
                    payload = (pu['v'], pu['a'], pu['b'], float(pu.get('radius_pt', 9.0)))
                elif kind_p == 'right':
                    payload = (pu['v'], pu['a'], pu['b'])
                else:
                    payload = pu['point']
                pu_wins.append((kind_p, payload, color_map.get(pu.get('color', 'blue'), BLUE_RGB), ps0, pe0))
            beat_geom_windows[b['key']] = (g_wins, t_wins, p_wins, sh_wins, sl_wins, pu_wins)
        part_assets[part['id']] = {'stem_strip': stem_strip, 'lines': lines_meta}

    base = Image.new('RGBA', (W, H), (*PAPER_BG, 255))
    bd = ImageDraw.Draw(base)
    bd.rectangle((0, 0, W, 84), fill=(*HEADER_BG, 255))
    bd.line([(0, 84), (W, 84)], fill=(*BORDER, 255), width=2)
    bd.rounded_rectangle((72, 18, 220, 66), radius=10, fill=(*GREEN_RGB, 255))
    bd.text((146, 42), '每日一题', font=ui_med, fill=(255, 255, 255, 255), anchor='mm')
    bd.text((242, 42), sb['title'], font=ui_bold, fill=INK, anchor='lm')
    bd.rounded_rectangle(q_box, radius=14, fill=(*CARD_BG, 255), outline=(*BORDER, 255), width=2)
    bd.rounded_rectangle((q_box[0], q_box[1], q_box[0] + 8, q_box[3]), radius=4, fill=(*GREEN_RGB, 255))
    # Unified single white paper surface (no separate left/right card borders)
    bd.rounded_rectangle((ws_box[0], ws_box[1], diag_box[2], diag_box[3]), radius=14, fill=(255, 255, 255, 255), outline=(*BORDER, 255), width=2)
    bd.line([(1474, ws_box[1] + 64), (1474, diag_box[3] - 32)], fill=(235, 240, 246, 255), width=2)

    fade_frames = round(float(sb.get('ending_fade_seconds', 0.65)) * FPS)
    diag_frame_cache = {}

    def render_mp_frame(fidx):
        cur_idx = len(timeline) - 1
        for i, tl in enumerate(timeline):
            if fidx < tl['start_frame'] + tl['frames']:
                cur_idx = i
                break
        tl = timeline[cur_idx]
        beat = flat_beats[cur_idx]
        part_id = beat['part_id']
        pa = part_assets[part_id]
        sp_s = tl['speech_start_frame']
        sp_e = max(sp_s + 1, tl['speech_end_frame'])
        beat_t = max(0.0, min(1.0, (fidx - sp_s) / (sp_e - sp_s)))

        canvas = base.copy()
        d = ImageDraw.Draw(canvas)

        for ci, ch in enumerate(chapters):
            px0 = 1860 + ci * 158
            active = (beat['chapter_id'] == ch['id'])
            fill = (*GREEN_SOFT, 255) if active else (243, 244, 246, 255)
            outl = (*GREEN_RGB, 200) if active else (*BORDER, 255)
            d.rounded_rectangle((px0, 20, px0 + 142, 64), radius=22, fill=fill, outline=outl, width=2)
            d.text((px0 + 71, 42), ch['short'], font=ui_small, fill=GREEN if active else MUTED, anchor='mm')

        canvas.alpha_composite(pa['stem_strip'], (112, 122))
        for bi in range(cur_idx + 1):
            b = flat_beats[bi]
            if b['part_id'] != part_id:
                continue
            _, _, _, sh_wins, _, _ = beat_geom_windows[b['key']]
            for spans, rgb, ss0, se0 in sh_wins:
                sp_v = 1.0 if bi < cur_idx else ramp(beat_t, ss0, se0)
                if sp_v <= 0.02:
                    continue
                for sx0, sx1, sy, _col in spans:
                    d.line([(112 + sx0, 122 + sy), (112 + sx0 + (sx1 - sx0) * sp_v, 122 + sy)], fill=(*rgb, 230), width=4)

        ws_title = beat.get('ws_title') or f"{chapters[beat['chapter_id']]['title']} · 推演过程"
        d.text((ws_box[0] + 36, ws_box[1] + 32), ws_title, font=ui_med, fill=MUTED, anchor='lm')
        d.line([(ws_box[0] + 28, ws_box[1] + 60), (diag_box[2] - 28, ws_box[1] + 60)], fill=(241, 245, 249, 255), width=2)

        # Find latest new_page beat index in current part up to cur_idx
        page_start_bi = 0
        for bi in range(cur_idx + 1):
            if flat_beats[bi]['part_id'] == part_id and flat_beats[bi].get('new_page'):
                page_start_bi = bi

        for bi in range(cur_idx + 1):
            b = flat_beats[bi]
            if b['part_id'] != part_id or bi < page_start_bi:
                continue
            for ln in b.get('lines', []):
                meta = pa['lines'][ln['id']]
                p = 1.0 if bi < cur_idx else ramp(beat_t, meta['rs'], meta['re'])
                if p <= 0.01:
                    continue
                if meta['kind'] == 'cue':
                    d.rounded_rectangle((meta['x'] - 18, meta['y'] + 4, meta['x'] - 11, meta['y'] + meta['h'] - 20), radius=3, fill=(*BLUE_RGB, int(220 * min(1.0, p * 3))))
                elif meta['kind'] == 'review_title':
                    d.rounded_rectangle((meta['x'] - 18, meta['y'] + 6, meta['x'] - 11, meta['y'] + meta['h'] - 18), radius=3, fill=(*GREEN_RGB, int(230 * min(1.0, p * 3))))
                # Reuse soft wipe reveal
                if p >= 0.995:
                    canvas.alpha_composite(meta['strip'], (meta['x'], meta['y']))
                else:
                    w_s, h_s = meta['strip'].size
                    cut = w_s * p
                    xs = np.arange(w_s, dtype=np.float32)
                    alpha_x = np.clip((cut - xs) / 28.0, 0.0, 1.0)
                    mask_arr = np.broadcast_to((alpha_x * 255.0).astype(np.uint8), (h_s, w_s))
                    arr = np.array(meta['strip'])
                    arr[:, :, 3] = ((arr[:, :, 3].astype(np.uint16) * mask_arr.astype(np.uint16)) // 255).astype(np.uint8)
                    canvas.alpha_composite(Image.fromarray(arr, 'RGBA'), (meta['x'], meta['y']))
                if meta['double_underline'] and p > 0.80:
                    up = ease_out((p - 0.80) / 0.20) if bi == cur_idx else 1.0
                    ux0 = meta['x'] + 40
                    ux1 = meta['x'] + meta['w'] - 16
                    uy = meta['y'] + meta['h'] - 16
                    d.line([(ux0, uy), (ux0 + (ux1 - ux0) * up, uy)], fill=(*GOLD_RGB, 255), width=5)
                    d.line([(ux0, uy + 10), (ux0 + (ux1 - ux0) * up, uy + 10)], fill=(*GOLD_RGB, 255), width=5)

        # Accumulate active geometry layers & segment labels for same geometry file in current part
        geom_rel = beat['part_geometry']
        active_layers = set()
        progress_map = {}
        seg_labels = []
        for bi in range(cur_idx + 1):
            b = flat_beats[bi]
            if b['part_id'] != part_id or b['part_geometry'] != geom_rel:
                continue
            g_wins, _, _, _, sl_wins, _ = beat_geom_windows[b['key']]
            for lname, gs, ge in g_wins:
                if bi < cur_idx:
                    active_layers.add(lname)
                    progress_map[lname] = 1.0
                else:
                    lp = ease_in_out((beat_t - gs) / max(0.05, ge - gs)) if beat_t > gs else 0.0
                    if lp > 0.01:
                        active_layers.add(lname)
                        progress_map[lname] = lp
            if bi >= page_start_bi:
                for a_pt, b_pt, ltxt, rgb, side_s, ls0, le0 in sl_wins:
                    lp_s = 1.0 if bi < cur_idx else ramp(beat_t, ls0, le0)
                    if lp_s > 0.01:
                        seg_labels.append((a_pt, b_pt, ltxt, rgb, lp_s, side_s))

        _, t_wins, p_wins, _, _, pu_wins = beat_geom_windows[beat['key']]
        traces = []
        for a, b_pt, rgb, ts0, te0 in t_wins:
            tp_v = ramp(beat_t, ts0, te0)
            if tp_v > 0.01:
                traces.append((a, b_pt, rgb, tp_v))
        polys = []
        for pts_list, rgb, ps0, pe0 in p_wins:
            pp_v = ramp(beat_t, ps0, pe0)
            if pp_v > 0.01:
                polys.append((pts_list, rgb, pp_v))
        pulses = []
        for pkind, payload, rgb, ps0, pe0 in pu_wins:
            if ps0 <= beat_t <= pe0:
                pv = max(0.0, min(1.0, (beat_t - ps0) / max(0.05, pe0 - ps0)))
                pulses.append((pkind, payload, rgb, pv))

        ckey = (
            geom_rel,
            tuple(sorted((k, round(progress_map[k], 2)) for k in active_layers)),
            tuple((a, b_pt, round(p_v, 2)) for a, b_pt, _, p_v in traces),
            tuple((tuple(pl_), round(p_v, 2)) for pl_, _, p_v in polys),
            tuple((a, b_pt, lt, round(lp_s, 2)) for a, b_pt, lt, _, lp_s, _ in seg_labels),
            tuple((pk, str(pld), round(pv, 2)) for pk, pld, _, pv in pulses),
        )
        if ckey not in diag_frame_cache:
            if len(diag_frame_cache) > 256:
                diag_frame_cache.clear()
            diag_frame_cache[ckey] = render_video_frame(
                load_geom(geom_rel), diag_w, diag_h, active_layers, progress_map, traces, polys, seg_labels, pulses
            )
        canvas.alpha_composite(diag_frame_cache[ckey], (diag_box[0], diag_box[1] + 64))

        if fade_frames > 0 and fidx >= total_frames - fade_frames:
            alpha_fade = max(0.0, (total_frames - fidx) / fade_frames)
            rgb = Image.new('RGB', (W, H), PAPER_BG)
            return Image.blend(rgb, canvas.convert('RGB'), alpha_fade)
        return canvas.convert('RGB')

    check_dir = out / 'check_frames'
    check_dir.mkdir(parents=True, exist_ok=True)
    for name, fidx in [
        ('01_p1a', min(total_frames - 1, tl_map[flat_beats[1]['key']]['speech_end_frame'])),
        ('02_p1b_aux', min(total_frames - 1, tl_map[flat_beats[3]['key']]['speech_start_frame'] + 20)),
        ('03_p2_aux', min(total_frames - 1, tl_map[flat_beats[6]['key']]['speech_end_frame'])),
        ('04_p3_case1', min(total_frames - 1, tl_map[flat_beats[8]['key']]['speech_end_frame'])),
        ('05_p3_case2', min(total_frames - 1, tl_map[flat_beats[-1]['key']]['speech_end_frame'])),
    ]:
        render_mp_frame(fidx).save(check_dir / f'{name}.png')

    output_mp4 = out / 'lesson.mp4'
    temp_mp4 = out / 'build' / 'render.tmp.mp4'
    cmd = [
        cfg['ffmpeg'], '-y', '-v', 'error',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', 'pipe:0',
        '-i', str(narration),
        '-map', '0:v:0', '-map', '1:a:0',
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
        '-g', str(2 * FPS), '-keyint_min', str(FPS), '-sc_threshold', '0', '-bf', '0',
        '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k',
        '-movflags', '+faststart', str(temp_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for fidx in range(total_frames):
        proc.stdin.write(render_mp_frame(fidx).tobytes())
        if (fidx + 1) % 500 == 0:
            print(f'渲染进度 {fidx + 1}/{total_frames} 帧...', flush=True)
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError('ffmpeg failed')
    subprocess.run([cfg['ffmpeg'], '-v', 'error', '-xerror', '-i', str(temp_mp4), '-f', 'null', '-'], check=True)
    temp_mp4.replace(output_mp4)
    print(f'成片完成：{output_mp4}（{total_frames / FPS:.2f} 秒，{total_frames} 帧）', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('storyboard', help='Path to storyboard.json')
    parser.add_argument('--config', default=None)
    args = parser.parse_args()

    sb_path = Path(args.storyboard).resolve()
    sb = pl.read(sb_path)
    cfg = pl.config(args.config)
    if 'parts' in sb:
        run_multipart(sb_path, sb, cfg)
        return
    out = sb_path.parent / 'output'
    out.mkdir(parents=True, exist_ok=True)

    manifest = synthesize_beats(sb, cfg, out)
    alignments = align_beats(manifest, out)
    narration, timeline, total_frames = build_narration(sb['beats'], manifest, cfg, out)
    comp = HybridPaperV4Compositor(sb, timeline, alignments)

    check_dir = out / 'check_frames'
    check_dir.mkdir(parents=True, exist_ok=True)
    tl_map = {t['key']: t for t in timeline}

    def frac_frame(k, f):
        t = tl_map[k]
        return round(t['speech_start_frame'] + f * (t['speech_end_frame'] - t['speech_start_frame']))

    check_points = [
        ('01_u1_hero_base', tl_map['u1']['speech_end_frame'] + 2),
        ('02_u3_hero_trace', frac_frame('u3', 0.50)),
        ('03_p1_bottleneck', frac_frame('p1', 0.85)),
        ('04_p2b_aux_mid', frac_frame('p2b', 0.48)),
        ('05_p3_parallel', tl_map['p3']['speech_end_frame'] + 2),
        ('06_e2_large_fraction', tl_map['e2']['speech_end_frame'] + 2),
        ('07_e5_large_pythagoras', tl_map['e5']['speech_end_frame'] + 2),
        ('08_r1_model1', frac_frame('r1', 0.85)),
        ('09_r2_model2', tl_map['r2']['speech_end_frame'] + 10),
    ]
    for name, fidx in check_points:
        comp.render_frame(min(fidx, total_frames - 1)).save(check_dir / f'{name}.png')
    print(f'已导出 {len(check_points)} 张检查帧到 {check_dir}', flush=True)

    output_mp4 = out / 'lesson.mp4'
    temp_mp4 = out / 'build' / 'render.tmp.mp4'
    cmd = [
        cfg['ffmpeg'], '-y', '-v', 'error',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', 'pipe:0',
        '-i', str(narration),
        '-map', '0:v:0', '-map', '1:a:0',
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
        '-g', str(2 * FPS), '-keyint_min', str(FPS), '-sc_threshold', '0', '-bf', '0',
        '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k',
        '-movflags', '+faststart', str(temp_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for fidx in range(total_frames):
        frame = comp.render_frame(fidx)
        proc.stdin.write(frame.tobytes())
        if (fidx + 1) % 500 == 0:
            print(f'渲染进度 {fidx + 1}/{total_frames} 帧...', flush=True)
    proc.stdin.close()
    ret = proc.wait()
    if ret != 0:
        raise RuntimeError(f'ffmpeg failed with code {ret}')

    subprocess.run([cfg['ffmpeg'], '-v', 'error', '-xerror', '-i', str(temp_mp4), '-f', 'null', '-'], check=True)
    temp_mp4.replace(output_mp4)
    print(f'成片完成：{output_mp4}（{total_frames / FPS:.2f} 秒，{total_frames} 帧）', flush=True)


if __name__ == '__main__':
    main()
