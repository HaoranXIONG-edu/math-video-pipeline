"""Check rendered timing, stale input guards, PDF crops and isolated publication."""
from pathlib import Path
import argparse
import contextlib
import copy
import http.cookiejar
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request

from PIL import Image
import numpy as np
import pipeline as p


def expect_error(fn, phrase):
    try:
        fn()
    except ValueError as error:
        assert phrase in str(error), str(error)
    else:
        raise AssertionError('Expected error: ' + phrase)


def run(pdf, artifacts):
    root = p.ROOT.parent
    lesson, sha = p.load_lesson(p.ROOT / 'examples/lesson.json')
    cfg = p.config()
    out = p.ROOT / 'examples/output'
    report = p.read(out / 'render.json')
    assert report['lesson_hash'] == sha and report['engine_hash'] == p.engine_hash()
    assert report['video_sha256'] == p.filehash(out / 'lesson.mp4')
    audio = p.verified_audio(lesson, sha, cfg, out)
    timeline = p.read(out / 'timeline.json')
    assert len(timeline) == len(audio['segments']) == len(p.segments(lesson))
    assert abs(sum(s['seconds'] for s in timeline) - report['seconds']) < .00001
    expect_error(lambda: p.verified_audio(lesson, 'changed', cfg, out), '讲稿或原题已修改')
    changed = dict(cfg, temperature=cfg['temperature'] + .01)
    expect_error(lambda: p.verified_audio(lesson, sha, changed, out), '声线或模型参数已修改')
    long = copy.deepcopy(lesson)
    long['scenes'][0]['steps'][0]['text'] = '验证溢出检查。' * 100
    expect_error(lambda: p.frame(long, p.segments(long)[3]), '溢出')
    # Decode frames from the final MP4, not merely from the pre-encoding PNGs.
    artifacts.mkdir(parents=True, exist_ok=True)
    for entry in timeline:
        target = artifacts / (entry['key'] + '.png')
        subprocess.run([cfg['ffmpeg'], '-y', '-v', 'error', '-ss', str(entry['start'] + .12),
                        '-i', str(out / 'lesson.mp4'), '-frames:v', '1', str(target)], check=True)
        with Image.open(target) as actual, Image.open(out / 'frames' / (entry['key'] + '.png')) as expected:
            assert actual.size == (1280, 720)
            a, b = np.asarray(actual.convert('RGB')).astype(float), np.asarray(expected.convert('RGB')).astype(float)
            # H.264 chroma subsampling introduces small color bias; compare actual ink too.
            delta = a - b
            bias = np.median(delta, axis=(0, 1))
            error = np.abs(delta - bias)
            ink = (a < 180).any(axis=2) | (b < 180).any(axis=2)
            assert np.max(np.abs(bias)) <= 4 and error.mean() < .8 and error[ink].mean() < 12, (entry['key'], bias, error[ink].mean())
    print('PASS: every encoded scene matches timeline; stale script/voice and overflow guards', flush=True)

    # Existing reference PDF is read only; no PDF is created or changed here.
    pdf_lesson = copy.deepcopy(lesson)
    pdf_lesson['question'] = {'pdf': str(pdf), 'page': 0, 'clip': [.07, .14, .93, .218], '_path': str(pdf)}
    pdf_lesson['reading'] = [{'say': 'PDF 题面裁剪验证', 'marks': [{'box': [.075, .4, .36, .66]}]}]
    p.frame(pdf_lesson, p.segments(pdf_lesson)[1]).save(artifacts / 'pdf-header.png')
    print('PASS: PDF question crop and source-relative underline rendering', flush=True)

    with tempfile.TemporaryDirectory(prefix='daily-video-publish-') as tmp:
        data = Path(tmp) / 'data'
        env = dict(os.environ, DAILY_DATA_DIR=str(data))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        base = 'http://127.0.0.1:' + str(port)
        with (Path(tmp) / 'server.log').open('w') as log:
            server = subprocess.Popen([sys.executable, str(root / 'server.py'), '--demo', '--port', str(port)], env=env, stdout=log, stderr=log)
            try:
                for _ in range(100):
                    try:
                        urllib.request.urlopen(base + '/api/health', timeout=1).close()
                        break
                    except OSError:
                        time.sleep(.1)
                else:
                    raise RuntimeError('Isolated server did not start')
                client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                csrf = ''
                def request(path, body=None, headers=None):
                    heads = {'X-CSRF-Token': csrf, **(headers or {})}
                    if isinstance(body, dict):
                        body = json.dumps(body).encode()
                        heads['Content-Type'] = 'application/json'
                    with client.open(urllib.request.Request(base + path, data=body, headers=heads)) as response:
                        return json.load(response)
                session = request('/api/login', {'username': 'demo_teacher', 'password': 'DailyDemo2026!'})
                csrf = session['csrf']
                uploaded = request('/api/upload', pdf.read_bytes(), {'Content-Type': 'application/pdf'})
                day = request('/api/session')['today']
                item = request('/api/lessons', {'title': lesson['title'], 'day': day, 'group_name': '拓展体验班',
                                                'question': uploaded['id'], 'solution': uploaded['id']})
                lid = item['id']
                request('/api/logout', {})
                session = request('/api/login', {'username': 'demo_student', 'password': 'DailyDemo2026!'})
                csrf = session['csrf']
                request('/api/lessons/' + lid + '/progress', {'event': 'feedback', 'feedback': 'review', 'note': 'before video'})
                with sqlite3.connect(data / 'daily.sqlite3') as con:
                    before = con.execute('SELECT * FROM progress').fetchall()
                publish_out = Path(tmp) / 'output'
                publish_out.mkdir()
                for filename in ('render.json', 'lesson.mp4'):
                    shutil.copyfile(out / filename, publish_out / filename)
                args = argparse.Namespace(reviewed=True, lesson_id=lid, base=base)
                expect_error(lambda: p.publish(lesson, sha, publish_out, argparse.Namespace(**dict(vars(args), reviewed=False))), '审核')
                previous_user = os.environ.get('DAILY_TEACHER_USER')
                previous_password = os.environ.get('DAILY_TEACHER_PASSWORD')
                try:
                    os.environ['DAILY_TEACHER_USER'] = 'demo_teacher'
                    os.environ['DAILY_TEACHER_PASSWORD'] = 'DailyDemo2026!'
                    p.publish(lesson, sha, publish_out, args)
                    p.publish(lesson, sha, publish_out, args)
                finally:
                    for key, previous in [('DAILY_TEACHER_USER', previous_user), ('DAILY_TEACHER_PASSWORD', previous_password)]:
                        if previous is None:
                            os.environ.pop(key, None)
                        else:
                            os.environ[key] = previous
                with sqlite3.connect(data / 'daily.sqlite3') as con:
                    assert before == con.execute('SELECT * FROM progress').fetchall()
                    row = con.execute('SELECT question,solution,video FROM lessons WHERE id=?', (lid,)).fetchone()
                    assert row[0] == row[1] == uploaded['id'] and row[2]
                    assert con.execute("SELECT count(*) FROM media WHERE kind='mp4'").fetchone()[0] == 1
                (publish_out / 'published.json').unlink()
                # A fresh uploader cannot overwrite an existing, differently tracked video.
                try:
                    os.environ['DAILY_TEACHER_USER'] = 'demo_teacher'
                    os.environ['DAILY_TEACHER_PASSWORD'] = 'DailyDemo2026!'
                    expect_error(lambda: p.publish(lesson, sha, publish_out, args), '本题已有视频')
                finally:
                    os.environ.pop('DAILY_TEACHER_USER', None)
                    os.environ.pop('DAILY_TEACHER_PASSWORD', None)
                print('PASS: teacher upload/attachment; repeat deduplication; existing video guard; PDF and feedback preserved', flush=True)
            finally:
                server.terminate()
                server.wait(timeout=10)
    source = p.read(p.ROOT / 'PROVENANCE.json')
    assert all(p.filehash(Path(source['source']) / name) == expected for name, expected in source['sources'].items())
    p.write(artifacts / 'verification.json', {'video_sha256': report['video_sha256'], 'seconds': report['seconds'],
                                            'encoded_scene_count': len(timeline), 'encoded_frames_match': True,
                                            'source_unchanged': True, 'isolated_publish': True,
                                            'pdf_crop_rendered': True, 'feedback_preserved': True,
                                            'real_website_content_added': False})
    print('PASS: original AMC10 production source hashes unchanged', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('reference_pdf', type=Path)
    parser.add_argument('--artifacts', type=Path, default=p.ROOT.parent.parent / 'work/daily-video-check')
    args = parser.parse_args()
    run(args.reference_pdf.resolve(), args.artifacts.resolve())
