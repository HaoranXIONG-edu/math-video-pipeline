"""Check that junior lessons cannot omit or reorder Polya's reasoning stages."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image

import pipeline as p
from typography import glyphs


class PolyaTests(unittest.TestCase):
    def setUp(self):
        self.source = p.read(p.ROOT / 'examples/polya/lesson.json')

    def load(self, lesson):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lesson.json'
            path.write_text(json.dumps(lesson, ensure_ascii=False), encoding='utf-8')
            return p.load_lesson(path)[0]

    def test_default_and_explicit_profile(self):
        for explicit in (True, False):
            lesson = copy.deepcopy(self.source)
            if not explicit:
                lesson.pop('pedagogy')
            segments = p.segments(self.load(lesson))
            self.assertEqual(segments[0]['phase'], 'reading')
            self.assertEqual(segments[0]['say'], lesson['reading'][0]['say'])
            self.assertEqual(segments[0]['stage'], 'understand')
            self.assertFalse(any(s['phase'] == 'intro' for s in segments))
            stages = [s.get('stage') for s in segments if s.get('stage')]
            grouped = [stage for i, stage in enumerate(stages) if i == 0 or stage != stages[i - 1]]
            self.assertEqual(grouped, list(p.POLYA_STAGES))
            self.assertTrue(any(s.get('diagram') for s in segments if s['phase'] == 'reading'))
            for segment in segments:
                self.assertEqual(p.frame(lesson, segment).size, (1280, 720))

    def test_missing_stages_and_unknown_stage(self):
        for missing in ('plan', 'execute', 'review'):
            lesson = copy.deepcopy(self.source)
            lesson['scenes'] = [s for s in lesson['scenes'] if s['stage'] != missing]
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, '不可遗漏或倒序'):
                self.load(lesson)
        for invalid in (None, 'planning', ''):
            lesson = copy.deepcopy(self.source)
            lesson['scenes'][0]['stage'] = invalid
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, '须标明 stage'):
                self.load(lesson)

    def test_execution_before_plan_and_return_to_earlier_stage(self):
        for mode in ('swap', 'return'):
            lesson = copy.deepcopy(self.source)
            if mode == 'swap':
                lesson['scenes'][1], lesson['scenes'][2] = lesson['scenes'][2], lesson['scenes'][1]
            else:
                lesson['scenes'].append(copy.deepcopy(lesson['scenes'][1]))
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, '不可遗漏或倒序'):
                self.load(lesson)

    def test_no_profile_bypass_and_explicit_polya_for_other_lessons(self):
        lesson = copy.deepcopy(self.source)
        lesson['pedagogy'] = 'general'
        with self.assertRaisesRegex(ValueError, '须使用波利亚'):
            self.load(lesson)
        lesson['pedagogy'] = 'polya4'
        lesson['teaching_profile'] = 'general'
        self.assertTrue(p.uses_polya(self.load(lesson)))

    def test_legacy_lesson_compatibility(self):
        lesson = self.load(p.read(p.ROOT / 'examples/lesson.json'))
        self.assertFalse(p.uses_polya(lesson))
        self.assertTrue(all(not s.get('stage') for s in p.segments(lesson)))
        self.assertEqual(p.segments(lesson)[0]['phase'], 'intro')

    def test_junior_lesson_does_not_require_method_intro(self):
        lesson = copy.deepcopy(self.source)
        lesson.pop('intro', None)
        lesson.pop('opening_screen', None)
        loaded = self.load(lesson)
        self.assertEqual(p.segments(loaded)[0]['say'], lesson['reading'][0]['say'])

    def single_diagram_lesson(self):
        lesson = copy.deepcopy(self.source)
        lesson.update(layout='single_diagram', greeting='同学们，一起来读题。',
                      greeting_screen='先整理已知与所求。',
                      initial_diagram=lesson['reading'][0]['diagram'], conditions=[
                          {'id': 'angle', 'text': '∠C = 90°', 'quote': '∠C = 90°'},
                          {'id': 'lengths', 'text': 'AC = BC = 1', 'quote': 'AC = BC = 1'},
                          {'id': 'goal', 'text': '求斜边上的高', 'goal': True}])
        lesson['reading'][0].update(focus_conditions=['angle'], insight='先标出直角。')
        return lesson

    def test_greeting_then_conditions_on_one_shared_diagram(self):
        lesson = self.load(self.single_diagram_lesson())
        seq = p.segments(lesson)
        self.assertEqual(seq[0]['phase'], 'greeting')
        self.assertEqual(seq[0]['stage'], 'understand')
        self.assertEqual(seq[0]['diagram'], lesson['initial_diagram'])
        self.assertEqual(seq[1]['say'], lesson['reading'][0]['say'])
        self.assertEqual(seq[1]['focus_conditions'], ['angle'])
        self.assertEqual(seq[1]['insight'], '先标出直角。')
        for segment in seq[:1 + len(lesson['reading'])]:
            with patch.object(p, 'draw_text', wraps=p.draw_text) as drawing, \
                    patch.object(p, 'diagram', wraps=p.diagram) as diagram:
                self.assertEqual(p.frame(lesson, segment).size, (1280, 720))
                diagram.assert_called_once()
                displayed = [call.args[3] for call in drawing.call_args_list]
                for condition in lesson['conditions']:
                    self.assertIn(condition['text'], displayed)

    def test_single_diagram_rejects_unmatched_or_duplicate_conditions(self):
        lesson = self.single_diagram_lesson()
        lesson['reading'][0]['focus_conditions'] = ['missing']
        with self.assertRaisesRegex(ValueError, '高亮条件 ID'):
            self.load(lesson)
        lesson = self.single_diagram_lesson()
        lesson['conditions'][1]['id'] = 'angle'
        with self.assertRaisesRegex(ValueError, '条件 ID'):
            self.load(lesson)

    def progressive_lesson(self):
        lesson = self.single_diagram_lesson()
        lesson.update(diagram_side='right', condition_reveal='progressive')
        lesson['reading'][0]['reveal_conditions'] = ['angle', 'lengths']
        lesson['reading'][1]['reveal_conditions'] = ['goal']
        return lesson

    def test_progressive_extraction_and_separate_goal_left_of_figure(self):
        lesson = self.load(self.progressive_lesson())
        seq = p.segments(lesson)
        self.assertEqual([s['visible_conditions'] for s in seq[:3]], [[], ['angle', 'lengths'],
                         ['angle', 'lengths', 'goal']])
        for i, segment in enumerate(seq[:3]):
            with patch.object(p, 'draw_text', wraps=p.draw_text) as drawing, \
                    patch.object(p, 'diagram', wraps=p.diagram) as figure, \
                    patch.object(p, 'question_card', wraps=p.question_card) as question:
                p.frame(lesson, segment)
                figure.assert_called_once()
                self.assertEqual(figure.call_args.kwargs['viewport'], (560, 230, 650, 300))
                calls = drawing.call_args_list
                displayed = [call.args[3] for call in calls]
                self.assertIn('已知条件', displayed)
                self.assertIn('解题目标', displayed)
                for condition in lesson['conditions']:
                    if condition['id'] in segment['visible_conditions']:
                        call = next(c for c in calls if c.args[3] == condition['text'])
                        self.assertLess(call.args[1], 540)
                        if condition.get('goal'):
                            self.assertGreater(call.args[2], 441)
                        else:
                            self.assertLess(call.args[2], 430)
                    else:
                        self.assertNotIn(condition['text'], displayed)
                self.assertEqual(question.call_args.args[2], segment['marks'])
        self.assertEqual(seq[3]['visible_conditions'], seq[2]['visible_conditions'])

    def test_progressive_extraction_cannot_reveal_unknown_ids_or_skip_goal(self):
        lesson = self.progressive_lesson()
        lesson['reading'][1]['reveal_conditions'] = ['missing']
        with self.assertRaisesRegex(ValueError, '提取条件 ID'):
            self.load(lesson)
        lesson = self.progressive_lesson()
        lesson['reading'][1]['reveal_conditions'] = []
        with self.assertRaisesRegex(ValueError, '提取全部条件与目标'):
            self.load(lesson)
        lesson = self.progressive_lesson()
        lesson['reading'][0]['reveal_conditions'] = ['lengths']
        with self.assertRaisesRegex(ValueError, '尚未提取'):
            self.load(lesson)

    def test_answer_blank_preserves_width_and_punctuation(self):
        result = glyphs('AD长为____。x_1', 20)
        self.assertEqual(''.join(g[0] for g in result), 'AD长为____。x1')
        blanks = [g for g in result if g[0] == '_']
        self.assertEqual(len(blanks), 4)
        self.assertTrue(all(g[3] == 0 and g[1].size == 20 for g in blanks))
        self.assertGreater(result[-1][3], 0)

    def test_pause_controls_and_fade_stay_after_speech(self):
        lesson = copy.deepcopy(self.source)
        closing = lesson['scenes'][-1]['steps'][-1]
        closing.update(pause_before=.4, pause_after=3.2)
        lesson['ending_fade_seconds'] = .65
        loaded = self.load(lesson)
        self.assertEqual(p.segment_timing(p.segments(loaded)[-1]), (.4, 3.2))
        self.assertEqual(p.segment_timing({'phase': 'teach'}), (0, 1.0))
        self.assertEqual(p.segment_timing({'phase': 'greeting'}), (.45, .35))
        lesson['ending_fade_seconds'] = 1.5
        closing['pause_after'] = 1.0
        with self.assertRaisesRegex(ValueError, '结束语之后'):
            self.load(lesson)

    def test_invalid_pauses_fail_before_voice_generation(self):
        for invalid in (-1, float('nan'), float('inf'), '3', True, 9):
            for field in ('pause_before', 'pause_after'):
                lesson = copy.deepcopy(self.source)
                lesson['scenes'][-1]['steps'][-1][field] = invalid
                with self.subTest(field=field, invalid=invalid), self.assertRaisesRegex(ValueError, '分镜停顿'):
                    self.load(lesson)

    def test_source_image_and_asset_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lesson.json'
            image = Path(tmp) / 'question.png'
            Image.new('RGB', (552, 100), 'white').save(image)
            lesson = copy.deepcopy(self.source)
            lesson['question'] = {'image': image.name}
            for beat in lesson['reading']:
                beat['marks'] = [{'box': [.1, .1, .4, .4]}]
            path.write_text(json.dumps(lesson, ensure_ascii=False), encoding='utf-8')
            loaded, before = p.load_lesson(path)
            self.assertEqual(p.frame(loaded, p.segments(loaded)[1]).size, (1280, 720))
            Image.new('RGB', (552, 100), 'black').save(image)
            _, after = p.load_lesson(path)
            self.assertNotEqual(before, after)
            lesson['question']['text'] = '不能同时设置文字和图片'
            path.write_text(json.dumps(lesson, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '其中一种'):
                p.load_lesson(path)


if __name__ == '__main__':
    unittest.main(verbosity=2)
