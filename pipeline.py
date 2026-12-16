"""Single-question adaptation of the AMC10 production workflow (PROVENANCE.json)."""
from pathlib import Path
import argparse
import difflib
import getpass
import hashlib
import http.cookiejar
import json
import math
import os
import re
import subprocess
import sys
import unicodedata
import urllib.parse
import urllib.request
import wave

from PIL import Image, ImageDraw
from typography import text, font, INK, GREEN, GOLD

ROOT = Path(__file__).resolve().parent
BG, MUTED, RULE = '#F7F5F0', '#758079', '#D8D4C9'
FPS, RATE = 25, 24000
POLYA_STAGES = ('understand', 'plan', 'execute', 'review')
STAGE_LABELS = dict(zip(POLYA_STAGES, ('理解题意', '拟订计划', '实施计划', '回顾反思')))
DEFAULTS = {
    'model': 'mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16',
    'asr_model': 'mlx-community/Qwen3-ASR-0.6B-bf16',
    'reference_audio': str(Path.home() / 'Desktop/AMC10评测系统/templates/q14_approved/声线参考.wav'),
    'reference_text': str(Path.home() / 'Desktop/AMC10评测系统/templates/q14_approved/声线参考_逐字稿.txt'),
    'ffmpeg': str(Path.home() / 'Desktop/AMC10评测系统/manim_scenes/bin/ffmpeg'),
    'temperature': 0.7, 'max_tokens': 2048,
}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def filehash(path):
    sha = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(chunk)
    return sha.hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def config(path=None):
    result = dict(DEFAULTS)
    if path:
        extra = read(path)
        require(not set(extra) - set(DEFAULTS), '配置包含未知字段')
        result.update(extra)
        for key in ('reference_audio', 'reference_text', 'ffmpeg'):
            if key in extra:
                result[key] = str((Path(path).resolve().parent / extra[key]).resolve())
    result['ffmpeg'] = os.environ.get('DAILY_VIDEO_FFMPEG', result['ffmpeg'])
    require(Path(result['ffmpeg']).is_file(), '找不到 FFmpeg，请配置 DAILY_VIDEO_FFMPEG')
    return result


def engine_hash():
    return digest({p.name: filehash(p) for p in (ROOT / 'pipeline.py', ROOT / 'typography.py', ROOT / 'formula_layout.py', ROOT / 'high_resolution.py')})


def uses_polya(lesson):
    return lesson.get('pedagogy') == 'polya4' or lesson.get('teaching_profile') == 'junior_curriculum'


def validate_pedagogy(lesson):
    require(lesson.get('teaching_profile', 'general') in ('general', 'junior_curriculum'), '未知的教学类型')
    require(lesson.get('pedagogy', 'polya4' if uses_polya(lesson) else 'general') in ('general', 'polya4'), '未知的讲解逻辑')
    if not uses_polya(lesson):
        return
    require(lesson.get('pedagogy', 'polya4') == 'polya4', '初中课内题须使用波利亚四步法')
    # Reading supplies the first stage; several consecutive scenes may serve one stage.
    stages = ['understand']
    for scene in lesson['scenes']:
        stage = scene.get('stage')
        require(stage in POLYA_STAGES, '波利亚讲稿的每个场景须标明 stage：understand/plan/execute/review')
        if stage != stages[-1]:
            stages.append(stage)
    require(tuple(stages) == POLYA_STAGES, '波利亚讲解须依次包含：理解题目 → 拟订方案 → 执行方案 → 回顾，不可遗漏或倒序')


def load_lesson(path):
    path = Path(path).resolve()
    lesson = read(path)
    require(lesson.get('version') == 1, '讲稿 version 必须为 1')
    require(bool(lesson.get('title')) and bool(lesson.get('answer')), '讲稿必须有标题和核对后的答案')
    require(uses_polya(lesson) or bool(lesson.get('intro')), '请编写本题开场旁白')
    question = lesson.get('question', {})
    require(sum(bool(question.get(k)) for k in ('text', 'pdf', 'image')) == 1, '题面须选择准确原文、题目 PDF 或题目图片其中一种')
    assets = {}
    if question.get('pdf') or question.get('image'):
        source = (path.parent / (question.get('pdf') or question['image'])).resolve()
        require(source.is_file(), '题目源文件不存在')
        assets[str(source)] = filehash(source)
        question['_path'] = str(source)
        require(isinstance(question.get('page', 0), int) and question.get('page', 0) >= 0, 'PDF 页码从 0 开始')
        box(question.get('clip', [0, 0, 1, 1]))
    require(lesson.get('reading'), '必须按朗读语句编写审题段落')
    for beat in lesson['reading']:
        require(bool(beat.get('say')), '审题段落缺少旁白')
        for mark in beat.get('marks', []):
            if question.get('pdf') or question.get('image'):
                box(mark['box'])
            else:
                require(bool(mark.get('text')) and mark['text'] in question['text'], '审题标记未匹配原题')
    require(lesson.get('scenes'), '至少需要一个讲解场景')
    for scene in lesson['scenes']:
        require(scene.get('title') and scene.get('steps'), '每个场景须有标题与步骤')
        for step in scene['steps']:
            require(step.get('say') and step.get('text'), '每步须有屏幕内容与独立旁白')
            require(isinstance(step.get('math', False), bool), 'math 应为布尔值')
    if lesson.get('layout') == 'single_diagram':
        require(uses_polya(lesson), '单图版面须设置四步法讲解')
        require(lesson.get('diagram_side', 'left') in ('left', 'right'), '题图位置须为 left 或 right')
        require(lesson.get('condition_reveal', 'all') in ('all', 'progressive'), '条件呈现须为 all 或 progressive')
        conditions = lesson.get('conditions', [])
        require(1 <= len(conditions) <= 6, '单图版面需要 1 至 6 条条件与所求')
        ids = [c.get('id') for c in conditions]
        require(all(isinstance(i, str) and i for i in ids) and len(set(ids)) == len(ids), '条件 ID 须唯一且非空')
        require(all(c.get('text') for c in conditions), '条件显示文字不能为空')
        for part in lesson['reading'] + [s for scene in lesson['scenes'] for s in scene['steps']]:
            require(set(part.get('focus_conditions', [])).issubset(ids), '高亮条件 ID 未匹配条件列表')
            require(set(part.get('reveal_conditions', [])).issubset(ids), '提取条件 ID 未匹配条件列表')
        if lesson.get('condition_reveal') == 'progressive':
            visible = set()
            for beat in lesson['reading']:
                visible.update(beat.get('reveal_conditions', []))
                require(set(beat.get('focus_conditions', [])).issubset(visible), '不可高亮尚未提取的条件')
            require(visible == set(ids), '审题结束时须提取全部条件与目标')
    validate_pedagogy(lesson)
    seq = segments(lesson)
    for segment in seq:
        segment_timing(segment)
    fade = lesson.get('ending_fade_seconds', 0)
    require(isinstance(fade, (int, float)) and not isinstance(fade, bool) and math.isfinite(fade)
            and 0 <= fade <= 2, '片尾淡出应为 0 至 2 秒')
    require(fade <= segment_timing(seq[-1])[1], '片尾淡出必须位于结束语之后的停留时间内')
    # Hash the source script and external assets; internal resolved paths are excluded.
    return lesson, digest({'script': read(path), 'assets': assets})


def box(value):
    require(isinstance(value, list) and len(value) == 4, '区域应为 [左, 上, 右, 下]')
    require(all(isinstance(v, (int, float)) and math.isfinite(v) and 0 <= v <= 1 for v in value), '区域坐标应在 0 到 1 之间')
    require(value[0] < value[2] and value[1] < value[3], '区域必须有正宽度和高度')
    return value


def segments(lesson):
    # A brief greeting may introduce reading; method planning follows the conditions.
    result = [] if uses_polya(lesson) else [
        {'phase': 'intro', 'say': lesson['intro'], 'title': lesson['title'], 'marks': []}]
    if uses_polya(lesson) and lesson.get('greeting'):
        result.append({'phase': 'greeting', 'say': lesson['greeting'], 'title': '理解题意',
                       'stage': 'understand', 'marks': [], 'diagram': lesson.get('initial_diagram', []),
                       'insight': lesson.get('greeting_screen', '先读题，再整理已知与所求。'),
                       'visible_conditions': []})
    marks = []
    visible = []
    for beat in lesson['reading']:
        marks = marks + beat.get('marks', [])
        visible += [key for key in beat.get('reveal_conditions', []) if key not in visible]
        result.append(dict(beat, phase='reading', say=beat['say'],
                       title='理解题意：已知什么，要求什么？' if uses_polya(lesson) else '审题：找到关键条件与所求',
                       marks=list(marks), diagram=beat.get('diagram', []),
                       visible_conditions=list(visible),
                       stage='understand' if uses_polya(lesson) else None))
    for scene in lesson['scenes']:
        for i, step in enumerate(scene['steps']):
            result.append(dict(step, phase='teach', title=scene['title'], marks=list(marks),
                               visible_conditions=list(visible),
                               stage=scene.get('stage') if uses_polya(lesson) else None,
                               previous=scene['steps'][i - 1] if i else None))
    for i, segment in enumerate(result):
        segment['key'] = '%03d' % i
    return result


def draw_text(im, x, y, value, size, color=INK, maxw=1112, lineheight=None):
    # Measure on a taller canvas so every glyph/formula box can be checked before paint.
    scratch = Image.new('RGB', (1280, 1800), BG)
    kwargs = dict(size=size, color=color, maxw=maxw, lineheight=lineheight or max(34, size * 1.8))
    lines, boxes = text(ImageDraw.Draw(scratch), x, y, value, **kwargs)
    require(all(a >= x - 1 and c <= x + maxw + 1 and b >= 0 and d < 690 for a, b, c, d in boxes),
            '文字或公式溢出，请拆分此步骤或调整分镜：' + value)
    text(ImageDraw.Draw(im), x, y, value, **kwargs)
    return max([b[3] for b in boxes] or [y]), boxes


def question_card(im, question, marks):
    d = ImageDraw.Draw(im)
    if question.get('pdf') or question.get('image'):
        a, b, c, e = question.get('clip', [0, 0, 1, 1])
        if question.get('image'):
            with Image.open(question['_path']) as source:
                pic = source.convert('RGB')
                pic = pic.crop((round(a * pic.width), round(b * pic.height),
                                round(c * pic.width), round(e * pic.height)))
        else:
            import fitz
            with fitz.open(question['_path']) as doc:
                page = doc[question.get('page', 0)]
                rect = page.rect
                clip = fitz.Rect(rect.x0 + a * rect.width, rect.y0 + b * rect.height,
                                 rect.x0 + c * rect.width, rect.y0 + e * rect.height)
                pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=False)
                pic = Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
        require(pic.width > 0 and pic.height > 0, '题目裁剪区域为空')
        scale = 1112 / pic.width
        height = round(pic.height * scale)
        require(height <= 258, '题目区域过高，缩小题面裁剪区域或校对后使用原文排版，避免题面缩小难读')
        pic = pic.resize((1112, height), Image.Resampling.LANCZOS)
        bottom = height + 44
        d.rounded_rectangle((64, 20, 1216, bottom), radius=12, fill='#EEE9DE')
        im.paste(pic, (84, 32))
        for mark in marks:
            a, b, c, e = mark['box']
            d.line((84 + a * 1112, 32 + e * height, 84 + c * 1112, 32 + e * height),
                   fill=GOLD if mark.get('goal') else GREEN, width=3)
    else:
        scratch = Image.new('RGB', (1280, 1800), BG)
        _, boxes = text(ImageDraw.Draw(scratch), 106, 42, question['text'], 20, maxw=1078, lineheight=40)
        bottom = max([b[3] for b in boxes] or [70]) + 24
        require(bottom <= 302, '题面过长，请先设计适合固定展示的题面布局')
        d.rounded_rectangle((64, 20, 1216, bottom), radius=12, fill='#EEE9DE')
        d.rectangle((82, 34, 88, bottom - 14), fill=GOLD)
        text(d, 106, 42, question['text'], 20, maxw=1078, lineheight=40,
             highlights=[m['text'] for m in marks if not m.get('goal')],
             active=len(marks), targets=[m['text'] for m in marks if m.get('goal')])
    return bottom


def diagram(im, shapes, top, viewport=None):
    d = ImageDraw.Draw(im)
    left, upper, width, height = viewport or (105, top, 300, 260)
    def point(p):
        require(len(p) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) and 0 <= v <= 1 for v in p), '图形坐标应在 0 到 1 之间')
        return left + width * p[0], upper + height * p[1]
    for shape in shapes:
        kind, color = shape['type'], shape.get('color', GREEN)
        if kind == 'label':
            x, y = point(shape['at'])
            end, _ = draw_text(im, x, y, shape['text'], shape.get('size', 20), color,
                               maxw=left + width - x, lineheight=36)
            require(end <= upper + height + 24, '图形标注超出图形区域')
        elif kind in ('line', 'arrow'):
            a, b = point(shape['a']), point(shape['b'])
            dash = shape.get('dash')
            if dash:
                require(len(dash) == 2 and all(isinstance(v, (int, float)) and v > 0 for v in dash), '虚线长度须为正数')
                length = math.dist(a, b)
                offset = 0
                while offset < length:
                    end = min(offset + dash[0], length)
                    d.line(tuple((a[0]+(b[0]-a[0])*t/length, a[1]+(b[1]-a[1])*t/length) for t in (offset,end)), fill=color, width=shape.get('width', 3))
                    offset += sum(dash)
            else:
                d.line((a, b), fill=color, width=shape.get('width', 3))
            if kind == 'arrow':
                angle = math.atan2(b[1] - a[1], b[0] - a[0])
                d.polygon([b, (b[0] - 10 * math.cos(angle - .45), b[1] - 10 * math.sin(angle - .45)),
                           (b[0] - 10 * math.cos(angle + .45), b[1] - 10 * math.sin(angle + .45))], fill=color)
        elif kind == 'polygon':
            pts = [point(p) for p in shape['points']]
            require(len(pts) >= 3, '多边形至少需要三个顶点')
            if shape.get('fill'):
                d.polygon(pts, fill=shape['fill'])
            d.line(pts + [pts[0]], fill=color, width=3)
        elif kind in ('circle', 'rect'):
            bounds = (*point(shape['a']), *point(shape['b']))
            require(bounds[0] < bounds[2] and bounds[1] < bounds[3], '图形边界顺序错误')
            (d.ellipse if kind == 'circle' else d.rectangle)(bounds, outline=color, fill=shape.get('fill'), width=3)
        else:
            raise ValueError('不支持的图形类型：' + kind)


def single_diagram_frame(lesson, segment):
    if lesson.get('diagram_side') == 'right':
        return right_diagram_frame(lesson, segment)
    im = Image.new('RGB', (1280, 720), BG)
    d = ImageDraw.Draw(im)
    focused = set(segment.get('focus_conditions', []))
    marks = [{'text': c['quote'], 'goal': c.get('goal', False)} for c in lesson['conditions']
             if c['id'] in focused and c.get('quote')]
    bottom = question_card(im, lesson['question'], marks)
    title_y = max(138, bottom + 20)
    end, _ = draw_text(im, 84, title_y, segment['title'], 26, GREEN)
    require(end < 198, '单图版面的题干或章节标题过高')
    d.line((84, title_y + 48, 1196, title_y + 48), fill=RULE, width=2)
    d.line((766, 212, 766, 648), fill=RULE, width=1)
    draw_text(im, 95, 214, '在原题图上逐步标注', 18, MUTED, maxw=630)
    diagram(im, segment.get('diagram', []), 230, viewport=(78, 230, 650, 300))
    if segment.get('figure_note'):
        draw_text(im, 105, 555, segment['figure_note'], 28, GREEN, maxw=625, lineheight=44)

    if segment['stage'] in ('understand', 'plan'):
        draw_text(im, 802, 214, '已知与所求', 20, MUTED, maxw=390)
        conditions = lesson['conditions']
        step_y = 50 if len(conditions) <= 5 else 43
        for i, condition in enumerate(conditions):
            yy = 250 + i * step_y
            active = condition['id'] in focused
            color = GOLD if condition.get('goal') else GREEN
            if active:
                d.rounded_rectangle((791, yy - 8, 1207, yy + 35), radius=7,
                                    fill='#EEE4CB' if condition.get('goal') else '#E1EBDD')
                d.rectangle((791, yy - 8, 795, yy + 35), fill=color)
            draw_text(im, 806, yy, '%d.' % (i + 1), 20, color if active else MUTED, maxw=30)
            tail, _ = draw_text(im, 840, yy, condition['text'], 24, color if active else INK,
                                maxw=355, lineheight=32)
            require(tail <= yy + 32, '条件过长，请精简并列条件的显示文字')
        note = segment.get('insight', '')
        if note:
            d.line((802, 520, 1195, 520), fill=RULE, width=1)
            heading = '由此想到' if segment['stage'] == 'plan' else '一起读题' if segment['phase'] == 'greeting' else '整理条件'
            draw_text(im, 802, 537, heading, 20, MUTED, maxw=390)
            tail, _ = draw_text(im, 802, 576, note, 24, GREEN, maxw=390, lineheight=36)
            require(tail < 654, '联想标注过长，请拆分分镜')
    else:
        heading = segment.get('reflection_title', '方法与经验') if segment['stage'] == 'review' else '沿着计划推导'
        draw_text(im, 802, 222, heading, 20, MUTED, maxw=390)
        tail, _ = draw_text(im, 802, 267, segment['text'], 28 if segment.get('math') else 24,
                            GREEN, maxw=392, lineheight=49)
        require(tail < 627, '推导内容过长，请拆分分镜')
        previous = segment.get('previous')
        if previous and segment['stage'] == 'execute':
            yy = max(451, tail + 34)
            draw_text(im, 802, yy, '刚才得到', 20, MUTED, maxw=392)
            tail, _ = draw_text(im, 802, yy + 38, previous['text'], 20, MUTED,
                                maxw=392, lineheight=36)
            require(tail < 650, '上一条推导过长，请调整分镜')
    footer = '每日一题 · 第 %d 步  %s' % (POLYA_STAGES.index(segment['stage']) + 1, STAGE_LABELS[segment['stage']])
    draw_text(im, 84, 672, footer, 16, MUTED)
    return im


def right_diagram_frame(lesson, segment):
    im = Image.new('RGB', (1280, 720), BG)
    d = ImageDraw.Draw(im)
    focused = set(segment.get('focus_conditions', []))
    progressive = lesson.get('condition_reveal') == 'progressive'
    visible = set(segment.get('visible_conditions', [])) if progressive else {c['id'] for c in lesson['conditions']}
    marks = list(segment.get('marks', []))
    for condition in lesson['conditions']:
        if condition['id'] in focused and condition.get('quote'):
            mark = {'text': condition['quote'], 'goal': condition.get('goal', False)}
            if not any(m.get('text') == mark['text'] and bool(m.get('goal')) == mark['goal'] for m in marks):
                marks.append(mark)
    bottom = question_card(im, lesson['question'], marks)
    title_y = max(138, bottom + 20)
    end, _ = draw_text(im, 84, title_y, segment['title'], 26, GREEN)
    require(end < 198, '单图版面的题干或章节标题过高')
    d.line((84, title_y + 48, 1196, title_y + 48), fill=RULE, width=2)
    d.line((540, 212, 540, 648), fill=RULE, width=1)
    draw_text(im, 579, 214, '题图', 18, MUTED, maxw=620)
    diagram(im, segment.get('diagram', []), 230, viewport=(560, 230, 650, 300))
    if segment.get('figure_note'):
        draw_text(im, 580, 555, segment['figure_note'], 27, GREEN, maxw=620, lineheight=43)

    if segment['stage'] in ('understand', 'plan'):
        draw_text(im, 84, 214, '已知条件', 20, MUTED, maxw=420)
        known = [c for c in lesson['conditions'] if not c.get('goal') and c['id'] in visible]
        goals = [c for c in lesson['conditions'] if c.get('goal') and c['id'] in visible]
        require(len(known) <= 4, '左侧条件区最多四条，请合并相关条件')
        rows = [(c, 250 + i * 46, '%d.' % (i + 1)) for i, c in enumerate(known)]
        d.line((84, 430, 510, 430), fill=RULE, width=1)
        draw_text(im, 84, 441, '解题目标', 20, GOLD, maxw=420)
        rows += [(c, 477, '') for c in goals]
        require(len(goals) <= 1, '解题目标区请合并为一条')
        for condition, yy, number in rows:
            active = condition['id'] in focused
            color = GOLD if condition.get('goal') else GREEN
            if active:
                d.rounded_rectangle((74, yy - 8, 519, yy + 34), radius=7,
                                    fill='#EEE4CB' if condition.get('goal') else '#E1EBDD')
                d.rectangle((74, yy - 8, 78, yy + 34), fill=color)
            if number:
                draw_text(im, 86, yy, number, 20, color if active else MUTED, maxw=30)
            tail, _ = draw_text(im, 118 if number else 86, yy, condition['text'], 24,
                                color if active else INK, maxw=390 if number else 422, lineheight=32)
            require(tail <= yy + 32, '条件过长，请精简显示文字')
        if segment.get('insight'):
            d.line((84, 529, 510, 529), fill=RULE, width=1)
            draw_text(im, 84, 541, '由此想到' if segment['stage'] == 'plan' else '一起读题',
                      20, MUTED, maxw=420)
            tail, _ = draw_text(im, 84, 580, segment['insight'], 23, GREEN, maxw=426, lineheight=34)
            require(tail < 654, '联想文字过长，请拆分分镜')
    else:
        heading = segment.get('reflection_title', '方法与经验') if segment['stage'] == 'review' else '沿着计划推导'
        draw_text(im, 84, 222, heading, 20, MUTED, maxw=426)
        tail, _ = draw_text(im, 84, 267, segment['text'], 28 if segment.get('math') else 24,
                            GREEN, maxw=426, lineheight=49)
        require(tail < 627, '推导内容过长，请拆分分镜')
        previous = segment.get('previous')
        if previous and segment['stage'] == 'execute' and not segment.get('hide_previous'):
            yy = max(451, tail + 34)
            draw_text(im, 84, yy, '刚才得到', 20, MUTED, maxw=426)
            tail, _ = draw_text(im, 84, yy + 38, previous['text'], 20, MUTED, maxw=426, lineheight=36)
            require(tail < 650, '上一条推导过长，请调整分镜')
    footer = '每日一题 · 第 %d 步  %s' % (POLYA_STAGES.index(segment['stage']) + 1, STAGE_LABELS[segment['stage']])
    draw_text(im, 84, 672, footer, 16, MUTED)
    return im


def frame(lesson, segment):
    if lesson.get('layout') == 'single_diagram':
        return single_diagram_frame(lesson, segment)
    im = Image.new('RGB', (1280, 720), BG)
    bottom = question_card(im, lesson['question'], segment['marks'])
    title_y = max(188, bottom + 22)
    title_bottom, _ = draw_text(im, 84, title_y, segment['title'], 26, GREEN)
    require(title_bottom < 350, '标题过长，请缩短章节标题')
    line_y = max(title_y + 54, title_bottom + 16)
    ImageDraw.Draw(im).line((84, line_y, 1196, line_y), fill=RULE, width=2)
    top = max(320, line_y + 32)
    shapes = segment.get('diagram', [])
    diagram(im, shapes, top)
    x, width = (487, 705) if shapes else (106, 1070)
    if segment['phase'] == 'teach':
        prompt = {'understand': '理清条件与目标', 'plan': '为什么这样想',
                  'execute': '按计划推导', 'review': '方法与经验'}.get(segment.get('stage'), '现在推到这一步')
        draw_text(im, x, top, prompt, 20, MUTED, maxw=width)
        end, _ = draw_text(im, x, top + 42, segment['text'], 28 if segment.get('math') else 24,
                           GREEN, maxw=width, lineheight=52)
        prev = segment.get('previous')
        if prev:
            yy = max(top + 150, end + 40)
            draw_text(im, x, yy, '刚才得到：', 20, MUTED, maxw=width)
            draw_text(im, x, yy + 34, prev['text'], 20, MUTED, maxw=width, lineheight=38)
    elif segment['phase'] == 'intro':
        draw_text(im, 106, top, lesson.get('opening_screen', '先读题，找到解题的切入点。'), 24, maxw=1070)
    else:
        draw_text(im, x, top, segment['say'], 24, maxw=width, lineheight=44)
    stage = segment.get('stage')
    footer = '每日一题 · 课后讲解'
    if stage:
        footer += '    第 %d 步 · %s' % (POLYA_STAGES.index(stage) + 1, STAGE_LABELS[stage])
    draw_text(im, 84, 666, footer, 16, MUTED)
    return im


def preview(lesson, out):
    folder = out / 'frames'
    folder.mkdir(parents=True, exist_ok=True)
    seq = segments(lesson)
    sheet = Image.new('RGB', (1280, math.ceil(len(seq) / 2) * 390), BG)
    for i, segment in enumerate(seq):
        if 'text' in lesson['question']:
            from high_resolution import render_text_frame
            im = render_text_frame(sys.modules[__name__], lesson, segment)
        else:
            im = frame(lesson, segment)
        im.save(folder / (segment['key'] + '.png'))
        x, y = (i % 2) * 640, (i // 2) * 390
        sheet.paste(im.resize((640, 360), Image.Resampling.LANCZOS), (x, y))
        ImageDraw.Draw(sheet).text((x + 12, y + 365), segment['key'] + '  ' + segment['title'], font=font(16), fill=INK)
    sheet.save(out / 'storyboard.jpg', quality=94)
    write(out / 'script.json', lesson)
    print('分镜预览完成：' + str(out / 'storyboard.jpg'), flush=True)


def voice_signature(cfg):
    require(Path(cfg['reference_audio']).is_file() and Path(cfg['reference_text']).is_file(), '缺少本人声线参考录音或逐字稿')
    transcript = Path(cfg['reference_text']).read_text(encoding='utf-8').strip()
    require(bool(transcript), '声线参考逐字稿不能为空')
    from importlib.metadata import version
    from huggingface_hub import try_to_load_from_cache
    cached_config = try_to_load_from_cache(cfg['model'], 'config.json')
    if isinstance(cached_config, str):
        model_revision = Path(cached_config).parent.name
    else:
        local = Path(cfg['model'])
        require(local.is_dir(), '本机未缓存该声线模型，请先下载模型后制作')
        model_revision = digest({str(p.relative_to(local)): filehash(p) for p in sorted(local.rglob('*.json'))})
    signature = {'model': cfg['model'], 'reference_audio_sha256': filehash(cfg['reference_audio']),
                 'reference_text': transcript, 'temperature': cfg['temperature'], 'max_tokens': cfg['max_tokens'],
                 'model_revision': model_revision, 'lang_code': 'chinese', 'mlx_audio_version': version('mlx-audio')}
    return signature


def synthesize(lesson, lesson_hash, cfg, out):
    import numpy as np
    import soundfile as sf
    import mlx.core as mx
    from mlx_audio.tts.utils import load_model
    signature = voice_signature(cfg)
    cache = ROOT / 'private' / 'audio-cache'
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    model, manifest = None, []
    for seg in segments(lesson):
        key = digest(dict(signature, text=seg['say']))
        dest = cache / (key + '.wav')
        meta = dest.with_suffix('.json')
        cached = dest.is_file() and meta.is_file() and read(meta).get('sha256') == filehash(dest)
        if not cached:
            if model is None:
                model = load_model(cfg['model'])
            arr, sr = [], None
            for result in model.generate(text=seg['say'], ref_audio=cfg['reference_audio'],
                                         ref_text=signature['reference_text'], lang_code='chinese',
                                         temperature=cfg['temperature'], max_tokens=cfg['max_tokens'], verbose=False):
                arr.append(np.asarray(result.audio).reshape(-1))
                sr = result.sample_rate
            require(arr and sr, '语音模型未返回音频：' + seg['key'])
            audio = np.concatenate(arr)
            require(np.isfinite(audio).all() and np.max(np.abs(audio)) > .0001, '合成音频无效')
            tmp = dest.with_suffix('.tmp.wav')
            sf.write(tmp, audio, sr, subtype='PCM_16')
            tmp.replace(dest)
            write(meta, {'sha256': filehash(dest), 'key': key})
            mx.clear_cache()
        info = sf.info(dest)
        require(info.duration > .1, '语音过短：' + seg['key'])
        manifest.append({'key': seg['key'], 'say': seg['say'], 'path': str(dest), 'sha256': filehash(dest),
                         'seconds': info.duration, 'voice_key': key})
        print(seg['key'] + ' 本人声线 %.2f 秒%s' % (info.duration, '（缓存）' if cached else ''), flush=True)
    write(out / 'audio.json', {'lesson_hash': lesson_hash, 'voice_signature': digest(signature), 'segments': manifest})


def verified_audio(lesson, lesson_hash, cfg, out):
    manifest = read(out / 'audio.json')
    signature = voice_signature(cfg)
    require(manifest['lesson_hash'] == lesson_hash, '讲稿或原题已修改，请重新运行 voice')
    require(manifest['voice_signature'] == digest(signature), '声线或模型参数已修改，请重新运行 voice')
    seq = segments(lesson)
    require(len(seq) == len(manifest['segments']), '旁白段落数不匹配')
    for seg, audio in zip(seq, manifest['segments']):
        require(audio['key'] == seg['key'] and audio['say'] == seg['say'] and
                audio['voice_key'] == digest(dict(signature, text=seg['say'])), '旁白与分镜不匹配')
        require(filehash(audio['path']) == audio['sha256'], '旁白文件已变化，请重新运行 voice')
    return manifest


def segment_timing(segment):
    lead = segment.get('pause_before', .45 if segment['phase'] in ('intro', 'greeting') else 0)
    pause = segment.get('pause_after', 1.0 if segment['phase'] == 'teach' else .35)
    for value in (lead, pause):
        require(isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and 0 <= value <= 8, '分镜停顿应为 0 至 8 秒')
    return lead, pause


def render(lesson, lesson_hash, cfg, out):
    manifest = verified_audio(lesson, lesson_hash, cfg, out)
    preview(lesson, out)
    seq = segments(lesson)
    ff = cfg['ffmpeg']
    timeline, chunks, total = [], [], 0
    build = out / 'build'
    build.mkdir(parents=True, exist_ok=True)
    for seg, audio in zip(seq, manifest['segments']):
        lead, pause = segment_timing(seg)
        count = math.ceil((audio['seconds'] + lead + pause) * FPS)
        dest = build / (seg['key'] + '.wav')
        filters = 'aresample=%d,adelay=%d,apad,atrim=end_sample=%d,asetpts=PTS-STARTPTS' % (RATE, round(lead * 1000), count * RATE // FPS)
        subprocess.run([ff, '-y', '-v', 'error', '-i', audio['path'], '-af', filters,
                        '-ar', str(RATE), '-ac', '1', '-c:a', 'pcm_s16le', str(dest)], check=True)
        with wave.open(str(dest)) as wav:
            require(wav.getnframes() == count * RATE // FPS, '旁白填充长度错误')
            chunks.append(wav.readframes(wav.getnframes()))
        timeline.append(dict(key=seg['key'], start=total / FPS, seconds=count / FPS, frames=count,
                             speech_seconds=audio['seconds'], lead_seconds=lead,
                             pause_after_seconds=pause, stage=seg.get('stage')))
        total += count
    narration = build / 'narration.wav'
    with wave.open(str(narration), 'wb') as wav:
        wav.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        for chunk in chunks:
            wav.writeframes(chunk)
    # Relative generated filenames avoid concat quoting issues with arbitrary input paths.
    listing = build / 'frames.txt'
    listing.write_text('ffconcat version 1.0\n' + ''.join(
        "file '../frames/%s.png'\nduration %.8f\n" % (a['key'], a['seconds']) for a in timeline) +
        "file '../frames/%s.png'\n" % timeline[-1]['key'], encoding='utf-8')
    output = out / 'lesson.mp4'
    temp = build / 'render.tmp.mp4'
    # Expand still images before time-based effects so a fade updates every frame.
    video_filter = 'fps=%d,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p' % FPS
    fade = lesson.get('ending_fade_seconds', 0)
    if fade:
        video_filter += ',fade=t=out:st=%.8f:d=%.8f' % (total / FPS - fade, fade)
    subprocess.run([ff, '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(listing),
                    '-i', str(narration), '-map', '0:v:0', '-map', '1:a:0', '-r', str(FPS),
                    '-frames:v', str(total), '-t', str(total / FPS), '-c:v', 'libx264', '-preset', 'veryfast',
                    '-crf', '16', '-tune', 'stillimage', '-vf', video_filter,
                    '-g', str(2 * FPS), '-keyint_min', str(FPS), '-sc_threshold', '0', '-bf', '0',
                    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
                    '-color_range', 'tv', '-c:a', 'aac', '-b:a', '128k',
                    '-movflags', '+faststart', str(temp)], check=True)
    subprocess.run([ff, '-v', 'error', '-xerror', '-i', str(temp), '-f', 'null', '-'], check=True)
    temp.replace(output)
    write(out / 'timeline.json', timeline)
    with Image.open(out / 'frames' / (seq[0]['key'] + '.png')) as first_frame:
        width, height = first_frame.size
    write(out / 'render.json', {'lesson_hash': lesson_hash, 'engine_hash': engine_hash(), 'video_sha256': filehash(output),
                               'audio_manifest_hash': digest(manifest), 'seconds': total / FPS, 'frames': total,
                               'width': width, 'height': height, 'fps': FPS, 'decode_check': True,
                               'ending_fade_seconds': fade,
                               'manual_review': '待核对原题、数学、读音和音画同步；ASR 相似度不能替代审核'})
    print('成片完成：' + str(output) + '（%.2f 秒）' % (total / FPS), flush=True)


def asr(lesson, lesson_hash, cfg, out):
    import cn2an
    import mlx.core as mx
    from mlx_audio.stt.utils import load_model
    manifest = verified_audio(lesson, lesson_hash, cfg, out)
    model = load_model(cfg['asr_model'])
    def normalize(value):
        value = unicodedata.normalize('NFKC', value).lower()
        try:
            value = cn2an.transform(value, 'cn2an')
        except ValueError:
            pass
        return re.sub(r'[^a-z0-9\u4e00-\u9fff]', '', value)
    report = []
    for audio in manifest['segments']:
        result = model.generate(audio['path'], max_tokens=1024, language='Chinese', verbose=False)
        score = difflib.SequenceMatcher(None, normalize(audio['say']), normalize(result.text)).ratio()
        report.append(dict(key=audio['key'], expected=audio['say'], transcript=result.text,
                           similarity=round(score, 3), needs_review=score < .85))
        mx.clear_cache()
        print(audio['key'] + ' 转写相似度 %.3f' % score, flush=True)
    write(out / 'asr.json', {'lesson_hash': lesson_hash, 'audio_manifest_hash': digest(manifest),
                            'model': cfg['asr_model'], 'segments': report})


def publish(lesson, lesson_hash, out, args):
    require(args.reviewed, '请完成原题、数学、声线与同步审核后再使用 --reviewed 发布')
    require(re.fullmatch(r'[a-f0-9]{32}', args.lesson_id or '') is not None, '请指定网站原题的 --lesson-id')
    require(not lesson.get('lesson_id') or lesson['lesson_id'] == args.lesson_id, '讲稿题目 ID 与上传目标不一致')
    report = read(out / 'render.json')
    video = out / 'lesson.mp4'
    require(report['lesson_hash'] == lesson_hash and report['engine_hash'] == engine_hash() and
            report['decode_check'] and report['video_sha256'] == filehash(video), '成片已变化或不匹配本题，请重新制作审核')
    base = args.base.rstrip('/')
    url = urllib.parse.urlsplit(base)
    require(url.scheme == 'https' or (url.scheme == 'http' and url.hostname in ('localhost', '127.0.0.1', '[::1]', '::1')), '远程发布需要 HTTPS')
    require(not url.username and not url.password and not url.query and not url.fragment, '网站地址不应包含账号、密码或参数')
    # Never follow authentication redirects to another host.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *unused):
            return None
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), NoRedirect())
    csrf = ''
    def request(path, body=None, headers=None):
        heads = {'X-CSRF-Token': csrf, **(headers or {})}
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            heads['Content-Type'] = 'application/json'
        with opener.open(urllib.request.Request(base + path, data=body, headers=heads), timeout=180) as response:
            return json.load(response)
    username = os.environ.get('DAILY_TEACHER_USER') or input('教师账号：')
    password = os.environ.get('DAILY_TEACHER_PASSWORD') or getpass.getpass('教师密码：')
    session = request('/api/login', {'username': username, 'password': password})
    csrf = session['csrf']
    try:
        require(session['user']['role'] == 'teacher', '需要教师账号')
        lessons = request('/api/lessons')
        target = next((l for l in lessons if l['id'] == args.lesson_id), None)
        require(target is not None, '网站中找不到这道题')
        previous = read(out / 'published.json') if (out / 'published.json').exists() else {}
        if target.get('video'):
            require(previous.get('base') == base and previous.get('lesson_id') == args.lesson_id and
                    previous.get('video_id') == target['video'] and previous.get('video_sha256') == filehash(video),
                    '本题已有视频，停止上传以保留原观看记录')
            print('本题已关联相同成片，无需重复上传')
            return
        uploaded = request('/api/upload', video.read_bytes(), {'Content-Type': 'video/mp4',
                           'X-File-Name': urllib.parse.quote(lesson['title'] + '.mp4')})
        request('/api/lessons/' + args.lesson_id + '/video', {'video': uploaded['id']})
        write(out / 'published.json', {'base': base, 'lesson_id': args.lesson_id, 'video_id': uploaded['id'],
                                      'video_sha256': filehash(video)})
        print('已关联到原题：' + target['title'])
    finally:
        request('/api/logout', {})


def main():
    parser = argparse.ArgumentParser(description='每日一题：AMC10 本人声线视频制作')
    parser.add_argument('command', choices=('doctor', 'preview', 'voice', 'render', 'asr', 'publish'))
    parser.add_argument('lesson', nargs='?', help='本题 lesson.json')
    parser.add_argument('--config', help='本机私有路径与模型参数配置')
    parser.add_argument('--out', help='本题独立输出目录；默认讲稿同目录下 output/')
    parser.add_argument('--base', default='http://127.0.0.1:8790')
    parser.add_argument('--lesson-id')
    parser.add_argument('--reviewed', action='store_true')
    args = parser.parse_args()
    cfg = config(args.config)
    if args.command == 'doctor':
        signature = voice_signature(cfg)
        for kind in ('cn', 'it', 'num', 'sym'):
            font(24, kind)
        subprocess.run([cfg['ffmpeg'], '-v', 'error', '-f', 'lavfi', '-i', 'color=s=1280x720:d=0.04',
                        '-c:v', 'libx264', '-f', 'null', '-'], check=True)
        print(json.dumps({'python': sys.version.split()[0], 'ffmpeg': cfg['ffmpeg'], 'fonts': 'OK',
                          'voice_reference': 'OK', 'tts': signature['model'],
                          'notice': '环境检查通过；模型是否能够推理以 voice/asr 实际执行为准'}, ensure_ascii=False, indent=2))
        return
    require(args.lesson, '请提供本题讲稿路径')
    lesson, lesson_hash = load_lesson(args.lesson)
    out = Path(args.out).resolve() if args.out else Path(args.lesson).resolve().parent / 'output'
    out.mkdir(parents=True, exist_ok=True)
    if args.command == 'preview':
        preview(lesson, out)
    elif args.command == 'voice':
        preview(lesson, out)
        synthesize(lesson, lesson_hash, cfg, out)
    elif args.command == 'render':
        render(lesson, lesson_hash, cfg, out)
    elif args.command == 'asr':
        asr(lesson, lesson_hash, cfg, out)
    else:
        publish(lesson, lesson_hash, out, args)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, IndexError, subprocess.CalledProcessError) as error:
        print('制作中止：' + str(error), file=sys.stderr)
        sys.exit(1)
