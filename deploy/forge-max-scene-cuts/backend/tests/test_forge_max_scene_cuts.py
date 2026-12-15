"""Forge Max 3.0: an exported scene must contain only that scene.

Regression for scenes glued together (short shots merged into the next one,
long videos grouped above 600 scenes) and for dissolve frames leaking into
both neighbouring scenes."""
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from services.forge_max import extractor_service as extractor
from services.forge_max import scene_detector


def _history(values):
    import numpy as np
    return [(SimpleNamespace(get_frames=lambda n=n: n), np.full((12, 12, 3), value, dtype=np.uint8))
            for n, value in enumerate(values)]


class SceneListTests(unittest.TestCase):
    def test_long_videos_are_never_grouped(self):
        boundaries = [index * 6.0 for index in range(1, 1200)]
        segments = extractor._merge_boundaries(boundaries, 1200 * 6.0)
        self.assertEqual(len(segments), 1200)
        self.assertTrue(all(abs((end - start) - 6.0) < 1e-6 for start, end in segments))

    def test_too_many_scenes_fail_instead_of_merging(self):
        boundaries = [index * 0.5 for index in range(1, extractor.MAX_SCENES + 5)]
        with self.assertRaises(RuntimeError):
            extractor._merge_boundaries(boundaries, (extractor.MAX_SCENES + 5) * 0.5)

    def test_short_shot_is_kept_as_its_own_scene(self):
        segments = extractor._merge_boundaries([2.0, 2.4667], 5.0)
        self.assertEqual(len(segments), 3)
        self.assertAlmostEqual(segments[1][0], 2.0)
        self.assertAlmostEqual(segments[1][1], 2.4667)

    def test_dissolve_frames_are_removed_from_both_scenes(self):
        segments = [(0.0, 5.0), (5.0, 9.0)]
        trimmed = extractor._trim_transitions(segments, [{'candidate': 5.0, 'start': 4.8, 'end': 5.3}])
        self.assertEqual(trimmed, [(0.0, 4.8), (5.3, 9.0)])
        # Never leave a scene with less than a quarter second of clean picture.
        tiny = extractor._trim_transitions([(0.0, 0.3), (0.3, 4.0)], [{'candidate': .3, 'start': .1, 'end': .5}])
        self.assertEqual(tiny, [(0.0, 0.3), (0.3, 4.0)])

    def test_scenes_from_detection_combines_every_step(self):
        detection = {'boundaries': [2.0, 2.4, 6.0], 'transitions': [{'candidate': 6.0, 'start': 5.8, 'end': 6.2}],
                     'boundary_refinements': []}
        self.assertEqual(extractor.scenes_from_detection(detection, 9.0),
                         [(0.0, 2.0), (2.0, 2.4), (2.4, 5.8), (6.2, 9.0)])


class TransitionSpanTests(unittest.TestCase):
    def test_hard_cut_is_not_a_transition(self):
        self.assertIsNone(scene_detector.transition_span(_history([10] * 10 + [200] * 10), 10, 30))

    def test_dissolve_span_is_measured(self):
        ramp = [10] * 8 + [10 + 19 * step for step in range(1, 11)] + [200] * 8
        self.assertEqual(scene_detector.transition_span(_history(ramp), 13, 30), (8, 17))

    def test_constant_motion_is_not_a_transition(self):
        self.assertIsNone(scene_detector.transition_span(_history([index * 7 % 250 for index in range(30)]), 15, 30))

    def test_two_cuts_inside_one_dissolve_are_one_transition(self):
        ramp = [10] * 5 + [10 + 6 * step for step in range(1, 25)] + [154] * 5
        self.assertTrue(scene_detector.same_gradual_change(_history(ramp), 10, 22))

    def test_short_shot_between_two_hard_cuts_is_not_merged(self):
        shot = [10] * 5 + [120] * 12 + [230] * 5
        self.assertFalse(scene_detector.same_gradual_change(_history(shot), 5, 17))

    def test_dark_hard_cut_is_refined(self):
        self.assertEqual(scene_detector.refine_hard_cut_frame(_history([4, 4, 4, 16, 16, 16]), 5), 3)


def _tools_available():
    try:
        import cv2  # noqa: F401
        import scenedetect  # noqa: F401
    except ImportError:
        return False
    return bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))


@unittest.skipUnless(_tools_available(), 'FFmpeg/PySceneDetect unavailable')
class EndToEndTests(unittest.TestCase):
    """Real detector + real export on a synthetic source with known cuts. Every
    scene has its own colour bar, so each exported frame is attributed to a scene."""
    COLOURS = ['ff0000', '00ff00', '0000ff', 'ffff00', 'ff00ff', '00ffff', 'ff8000', '8000ff']

    def _source(self, root):
        w, h, r = 640, 360, 30
        scenes = [
            (f'testsrc2=s={w}x{h}:r={r}', 60, ''),
            (f'mandelbrot=s={w}x{h}:r={r}', 45, ''),
            (f'smptehdbars=s={w}x{h}:r={r}', 14, ',noise=alls=40:allf=t:all_seed=11'),  # 0.47 s shot
            (f'testsrc2=s={w}x{h}:r={r}', 40, ',eq=brightness=-0.42:contrast=0.5'),   # dark
            (f'cellauto=s={w}x{h}:r={r}:rule=110:seed=7', 40, ',eq=brightness=-0.45:contrast=0.45'),  # dark
            (f'gradients=s={w}x{h}:r={r}:speed=0.03:seed=5', 60, ''),              # dissolves
            (f'rgbtestsrc=s={w}x{h}:r={r}', 50, ',hue=H=t*0.5,noise=alls=12:allf=t:all_seed=13'),
            (f'testsrc2=s={w}x{h}:r={r}', 45, ',hue=h=180,vflip'),
        ]
        dissolve_into, dissolve = 6, 15
        args, parts, chain, current = [], [], [], 's0'
        for index, (src, frames, extra) in enumerate(scenes):
            args += ['-f', 'lavfi', '-i', src]
            parts.append(f'[{index}:v]trim=end_frame={frames},setpts=PTS-STARTPTS,fps={r},settb=1/{r},format=yuv420p{extra},'
                         f'drawbox=x=0:y={h-24}:w={w}:h=24:color=0x{self.COLOURS[index]}:t=fill,setsar=1[s{index}]')
        for index in range(1, len(scenes)):
            if index == dissolve_into:
                offset = (sum(f for _, f, _ in scenes[:index]) - dissolve) / r
                chain.append(f'[{current}][s{index}]xfade=transition=fade:duration={dissolve/r}:offset={offset}[c{index}]')
            else:
                chain.append(f'[{current}][s{index}]concat=n=2:v=1:a=0,settb=1/{r}[c{index}]')
            current = f'c{index}'
        source = root / 'original.mp4'
        subprocess.run(['ffmpeg', '-y', '-v', 'error', *args, '-filter_complex', ';'.join(parts + chain),
                        '-map', f'[{current}]', '-c:v', 'libx264', '-threads', '1', '-preset', 'veryfast', '-crf', '20', '-r', str(r),
                        '-pix_fmt', 'yuv420p', str(source)], check=True, timeout=120)
        return source, len(scenes)

    def _labels(self, path):
        import numpy as np
        raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path), '-vf', 'crop=iw:12:0:ih-18,scale=8:1',
                                       '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'], timeout=120)
        colours = [np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)]) for c in self.COLOURS]
        labels = []
        for pixel in np.frombuffer(raw, np.uint8).reshape(-1, 8, 3).mean(axis=1):
            distances = [float(np.abs(pixel - colour).sum()) for colour in colours]
            best = int(np.argmin(distances))
            labels.append(best if distances[best] < 90 else 'mix')
        return labels

    def test_long_dissolve_is_one_transition_not_repeated_cuts(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'dissolve.mp4'
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30',
                            '-f', 'lavfi', '-i', 'life=s=640x360:r=30:mold=10:ratio=0.2:seed=3', '-filter_complex',
                            '[0:v]trim=end_frame=90,setpts=PTS-STARTPTS,fps=30,settb=1/30,format=yuv420p[a];'
                            '[1:v]trim=end_frame=120,setpts=PTS-STARTPTS,fps=30,settb=1/30,format=yuv420p[b];'
                            '[a][b]xfade=transition=fade:duration=1.4:offset=2[o]', '-map', '[o]', '-c:v', 'libx264',
                            '-threads', '1', '-preset', 'veryfast', '-crf', '20', '-r', '30', '-pix_fmt', 'yuv420p', str(source)],
                           check=True, timeout=120)
            duration = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                                      '-of', 'csv=p=0', str(source)], timeout=60))
            result = subprocess.run([sys.executable, str(Path(scene_detector.__file__)), str(source), '--threshold', '0.3',
                                     '--duration', str(duration)], capture_output=True, text=True, timeout=600)
            self.assertEqual(result.returncode, 0, result.stderr[-1500:])
            detection = json.loads(next(line[13:] for line in result.stdout.splitlines() if line.startswith('SCENE_RESULT=')))
            self.assertEqual(len(extractor.scenes_from_detection(detection, duration)), 2)

    def test_every_exported_scene_contains_only_its_own_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, expected = self._source(root)
            proxy = root / 'proxy.mp4'
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(source), '-vf', "scale='min(960,iw)':-2:flags=lanczos",
                            '-c:v', 'libx264', '-threads', '1', '-preset', 'veryfast', '-crf', '30', '-pix_fmt', 'yuv420p', str(proxy)],
                           check=True, timeout=120)
            duration = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                                      '-of', 'csv=p=0', str(source)], timeout=60))
            result = subprocess.run([sys.executable, str(Path(scene_detector.__file__)), str(proxy), '--threshold', '0.3',
                                     '--duration', str(duration)], capture_output=True, text=True, timeout=600)
            self.assertEqual(result.returncode, 0, result.stderr[-1500:])
            detection = json.loads(next(line[13:] for line in result.stdout.splitlines() if line.startswith('SCENE_RESULT=')))
            segments = extractor.scenes_from_detection(detection, duration)
            self.assertEqual(len(segments), expected)
            clips = []
            for index, (start, end) in enumerate(segments):
                path = root / 'clips' / f'{index}.mp4'
                clips.append({'id': f'extract_{index:016x}', 'path': str(path), 'filename': path.name,
                              'start_seconds': start, 'end_seconds': end, 'status': 'extracting'})
            extractor._write_manifest(root, {'id': 'extractor_' + 'c' * 16, 'source_path': str(source), 'clips': clips})
            for index, clip in enumerate(clips):
                extractor._extract_clip(root, clip['id'], task_key=f'clip:scenecuts:{index}', cancel_event=threading.Event())
                saved = extractor._read_manifest_from_dir(root)['clips'][index]
                self.assertEqual(saved['status'], 'ready', saved.get('error'))
                labels = self._labels(clip['path'])
                clean = [label for label in labels if label != 'mix']
                self.assertEqual(set(clean), {index}, f'cena {index + 1} levou quadros de outra cena: {labels}')
                # The source is deterministic; at most one faint edge frame of a dissolve is tolerated.
                self.assertLessEqual(labels.count('mix'), 1, f'cena {index + 1} levou quadros da transicao')


if __name__ == '__main__':
    unittest.main()
