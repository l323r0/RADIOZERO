import array
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "backend/tests/fixtures/adaptive_crossfade.liq"
INTEGRATION = ROOT / "backend/tests/fixtures/radio_integration_probe.py"
LIQUIDSOAP_DIR = ROOT / "docker/liquidsoap"
RATE = 44100


def _tone(path: Path, frequency: float, amplitude: float, seconds: int) -> None:
    samples = array.array("h")
    for i in range(RATE * seconds):
        sample = int(32767 * amplitude * math.sin(2 * math.pi * frequency * i / RATE))
        samples.extend((sample, sample))
    if sys.byteorder != "little":
        samples.byteswap()
    with wave.open(str(path), "wb") as output:
        output.setnchannels(2)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(samples.tobytes())


def _two_tones(path: Path, frequencies: tuple[float, float], amplitude: float) -> None:
    samples = array.array("h")
    for i in range(RATE * 8):
        sample = int(
            32767 * amplitude * sum(math.sin(2 * math.pi * f * i / RATE) for f in frequencies)
        )
        samples.extend((sample, sample))
    if sys.byteorder != "little":
        samples.byteswap()
    with wave.open(str(path), "wb") as output:
        output.setnchannels(2)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(samples.tobytes())


def _render(directory: Path):
    if shutil.which("docker") is None:
        raise unittest.SkipTest("Docker est nécessaire pour tester Liquidsoap hors antenne.")
    image = subprocess.run(
        ["docker", "image", "inspect", "radio-liquidsoap"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if image.returncode != 0:
        raise unittest.SkipTest("L'image locale radio-liquidsoap n'est pas disponible.")

    for name, frequency, amplitude, seconds in (
        ("a", 440, 0.8, 8),
        ("b", 880, 0.8, 8),
        ("c", 1200, 0.8, 8),
        ("low_a", 440, 0.02, 8),
        ("low_b", 880, 0.02, 8),
        ("medium_a", 440, 0.14, 8),
        ("medium_b", 880, 0.14, 8),
        ("silent_b", 880, 0.0, 8),
        ("peak_a", 440, 0.95, 8),
        ("peak_b", 440, 0.95, 8),
        ("tiny_track", 660, 0.8, 1),
        ("effect", 660, 0.8, 4),
    ):
        _tone(directory / f"{name}.wav", frequency, amplitude, seconds)

    for prefix, amplitude in (("filter_short", 0.4), ("filter_normal", 0.02), ("filter_club", 0.06)):
        _two_tones(directory / f"{prefix}_a.wav", (80, 4000), amplitude)
        _two_tones(directory / f"{prefix}_b.wav", (100, 6000), amplitude)

    for name, tracks in {
        "short": ("a", "b"),
        "medium": ("medium_a", "medium_b"),
        "normal": ("low_a", "low_b"),
        "silent": ("a", "silent_b"),
        "peak": ("peak_a", "peak_b"),
        "tiny": ("a", "tiny_track", "b"),
        "fx": ("a", "b"),
        "filter_short": ("filter_short_a", "filter_short_b"),
        "filter_normal": ("filter_normal_a", "filter_normal_b"),
        "asym_a_loud": ("a", "low_b"),
        "asym_b_loud": ("low_a", "b"),
    }.items():
        (directory / f"{name}.m3u").write_text(
            "".join(f"/work/{track}.wav\n" for track in tracks), encoding="utf-8"
        )

    (directory / "dj_calm.m3u").write_text(
        'annotate:radio_bpm="120",radio_camelot="8A",radio_intro_calme="false":/work/filter_short_a.wav\n'
        'annotate:radio_bpm="120",radio_camelot="8A",radio_intro_calme="true":/work/filter_short_b.wav\n',
        encoding="utf-8",
    )
    (directory / "dj_bpm_gap.m3u").write_text(
        'annotate:radio_bpm="90",radio_camelot="8A",radio_intro_calme="false":/work/a.wav\n'
        'annotate:radio_bpm="135",radio_camelot="8A",radio_intro_calme="false":/work/b.wav\n',
        encoding="utf-8",
    )
    (directory / "dj_mix.m3u").write_text(
        'annotate:radio_bpm="124",radio_camelot="8A",radio_intro_calme="false":/work/medium_a.wav\n'
        'annotate:radio_bpm="126",radio_camelot="9A",radio_intro_calme="false":/work/medium_b.wav\n',
        encoding="utf-8",
    )
    (directory / "tags_acoustic.m3u").write_text(
        'annotate:radio_tags="acoustic":/work/filter_short_a.wav\n'
        'annotate:radio_tags="jazz":/work/filter_short_b.wav\n',
        encoding="utf-8",
    )
    (directory / "tags_club.m3u").write_text(
        'annotate:radio_tags="house":/work/filter_club_a.wav\n'
        'annotate:radio_tags="techno":/work/filter_club_b.wav\n',
        encoding="utf-8",
    )
    (directory / "cue_out.m3u").write_text(
        'annotate:liq_cue_out="5.5":/work/a.wav\n'
        '/work/b.wav\n',
        encoding="utf-8",
    )
    (directory / "electro_long.m3u").write_text(
        'annotate:radio_bpm="128",radio_camelot="8A",radio_tags="house",liq_cross_duration="6.0":/work/a.wav\n'
        'annotate:radio_bpm="129",radio_camelot="8A",radio_tags="techno",liq_cross_duration="6.0":/work/b.wav\n',
        encoding="utf-8",
    )
    (directory / "timbre_soft.m3u").write_text(
        'annotate:radio_tags="jazz",radio_centroid_out="3500":/work/filter_short_a.wav\n'
        'annotate:radio_tags="jazz",radio_centroid_in="1200":/work/filter_short_b.wav\n',
        encoding="utf-8",
    )
    (directory / "timbre_lows.m3u").write_text(
        'annotate:radio_tags="jazz",radio_centroid_out="1200":/work/filter_short_a.wav\n'
        'annotate:radio_tags="jazz",radio_centroid_in="2400":/work/filter_short_b.wav\n',
        encoding="utf-8",
    )
    (directory / "dense_onset.m3u").write_text(
        'annotate:radio_tags="jazz",radio_onset_out="4.5":/work/medium_a.wav\n'
        'annotate:radio_tags="jazz",radio_onset_in="4.2":/work/medium_b.wav\n',
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            "docker", "run", "--rm", "--network", "none",
            "--mount", f"type=bind,src={LIQUIDSOAP_DIR},dst=/etc/liquidsoap,readonly",
            "--mount", f"type=bind,src={FIXTURE},dst=/test.liq,readonly",
            "--mount", f"type=bind,src={directory},dst=/work",
            "radio-liquidsoap", "liquidsoap", "/test.liq",
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode:
        raise AssertionError(f"Liquidsoap a échoué :\n{result.stdout}\n{result.stderr}")
    return directory, result.stdout + result.stderr


def _read_audio(path: Path):
    with wave.open(str(path), "rb") as source:
        assert source.getframerate() == RATE
        assert source.getnchannels() == 2
        assert source.getsampwidth() == 2
        samples = array.array("h", source.readframes(source.getnframes()))
    if sys.byteorder != "little":
        samples.byteswap()
    return samples[::2]


def _level(samples, start: float, frequency: float, duration: float = 0.1) -> float:
    first = int(start * RATE)
    window = samples[first:first + int(duration * RATE)]
    assert len(window) == int(duration * RATE)
    real = sum(value * math.cos(2 * math.pi * frequency * (first + i) / RATE)
               for i, value in enumerate(window))
    imag = sum(value * math.sin(2 * math.pi * frequency * (first + i) / RATE)
               for i, value in enumerate(window))
    return 2 * math.hypot(real, imag) / (len(window) * 32768)


def _starts(log: str, scenario: str):
    return re.findall(rf"TEST START {scenario} /work/([^ ]+) ([0-9.]+)", log)


def _run_radio_integration(directory: Path, skip: str):
    fx_directory = directory / "fx"
    fx_directory.mkdir(exist_ok=True)
    shutil.copyfile(directory / "effect.wav", fx_directory / "test fx.wav")
    result = subprocess.run(
        [
            "docker", "run", "--rm", "--network", "none",
            "-e", f"TEST_SKIP={skip}",
            "-e", "FREQUENCY_TRANSITIONS=true",
            "--mount", f"type=bind,src={LIQUIDSOAP_DIR},dst=/etc/liquidsoap,readonly",
            "--mount", f"type=bind,src={INTEGRATION},dst=/test.py,readonly",
            "--mount", f"type=bind,src={directory},dst=/media",
            "--entrypoint", "python3", "radio-liquidsoap", "/test.py",
        ],
        capture_output=True,
        text=True,
        timeout=100,
        check=False,
    )
    if result.returncode:
        raise AssertionError(f"Essai radio échoué :\n{result.stdout}\n{result.stderr}")
    state = json.loads((directory / "integration.json").read_text())
    return state, (directory / "liquidsoap.log").read_text()


def _decode_stream(directory: Path):
    decoded = directory / "stream.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(directory / "stream.opus"),
         "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_s16le", str(decoded)],
        check=True,
        capture_output=True,
    )
    return _read_audio(decoded)


class AdaptiveCrossfadeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_directory = tempfile.TemporaryDirectory(prefix="radio-crossfade-")
        cls.addClassCleanup(cls.temp_directory.cleanup)
        cls.directory, cls.log = _render(Path(cls.temp_directory.name))

    def test_profiles_have_the_expected_audio_overlap(self):
        short = _read_audio(self.directory / "short.wav")
        medium = _read_audio(self.directory / "medium.wav")
        normal = _read_audio(self.directory / "normal.wav")
        silent = _read_audio(self.directory / "silent.wav")

        self.assertAlmostEqual(len(short) / RATE, 15.0, delta=0.15)
        self.assertAlmostEqual(len(normal) / RATE, 13.5, delta=0.15)
        self.assertAlmostEqual(len(silent) / RATE, 13.5, delta=0.15)
        self.assertGreater(len(medium), len(normal))
        self.assertLess(len(medium), len(short))
        self.assertLess(_level(short, 6.25, 880), 0.005)
        self.assertGreater(_level(short, 7.5, 440), 0.05)
        self.assertGreater(_level(short, 7.5, 880), 0.05)
        self.assertGreater(_level(normal, 6.25, 440), 0.005)
        self.assertGreater(_level(normal, 6.25, 880), 0.005)
        for name, seconds in (("short", 7.0), ("normal", 5.5)):
            starts = _starts(self.log, name)
            self.assertEqual(
                [path for path, _ in starts],
                ["a.wav", "b.wav"] if name == "short" else ["low_a.wav", "low_b.wav"],
            )
            self.assertAlmostEqual(
                float(starts[1][1]) - float(starts[0][1]), seconds, delta=0.2
            )
        medium_starts = _starts(self.log, "medium")
        self.assertEqual([path for path, _ in medium_starts], ["medium_a.wav", "medium_b.wav"])
        medium_gap = float(medium_starts[1][1]) - float(medium_starts[0][1])
        self.assertGreater(medium_gap, 5.7)
        self.assertLess(medium_gap, 6.8)

    def test_frequency_sweeps_in_both_directions_and_restore_full_band(self):
        for duration, early, midpoint, late, after in (
            ("short", 7.3, 7.6, 7.7, 9.0),
            ("normal", 6.25, 6.9, 7.25, 9.0),
        ):
            volume = _read_audio(self.directory / f"filter_{duration}_volume.wav")
            for mode in ("low_high", "high_low"):
                with self.subTest(duration=duration, mode=mode):
                    filtered = _read_audio(self.directory / f"filter_{duration}_{mode}.wav")
                    self.assertEqual(len(filtered), len(volume))
                    self.assertEqual(
                        [path for path, _ in _starts(self.log, f"filter_{duration}_{mode}")],
                        [f"filter_{duration}_a.wav", f"filter_{duration}_b.wav"],
                    )
                    a_low = _level(filtered, midpoint, 80) / _level(volume, midpoint, 80)
                    a_high = _level(filtered, midpoint, 4000) / _level(volume, midpoint, 4000)
                    b_low = _level(filtered, midpoint, 100) / _level(volume, midpoint, 100)
                    b_high = _level(filtered, midpoint, 6000) / _level(volume, midpoint, 6000)
                    if mode == "low_high":
                        self.assertLess(a_high, a_low * 0.8)
                        self.assertLess(b_low, b_high * 0.8)
                    else:
                        self.assertLess(a_low, a_high * 0.8)
                        self.assertLess(b_high, b_low * 0.8)
                    a_affected, a_reference, b_affected, b_reference = (
                        (4000, 80, 100, 6000) if mode == "low_high"
                        else (80, 4000, 6000, 100)
                    )

                    def relative_band(moment, affected, reference):
                        return (
                            _level(filtered, moment, affected) / _level(volume, moment, affected)
                        ) / (
                            _level(filtered, moment, reference) / _level(volume, moment, reference)
                        )

                    self.assertLess(
                        relative_band(late, a_affected, a_reference),
                        relative_band(early, a_affected, a_reference) * 0.9,
                    )
                    self.assertGreater(
                        relative_band(late, b_affected, b_reference),
                        relative_band(early, b_affected, b_reference) * 1.1,
                    )
                    for frequency in (100, 6000):
                        self.assertAlmostEqual(
                            _level(filtered, after, frequency),
                            _level(volume, after, frequency),
                            delta=0.005,
                        )

    def test_auto_mode_selects_type_from_edge_levels(self):
        short_auto = _read_audio(self.directory / "filter_short_auto.wav")
        short_low_high = _read_audio(self.directory / "filter_short_low_high.wav")
        self.assertEqual(len(short_auto), len(short_low_high))
        self.assertEqual(
            max(abs(a - b) for a, b in zip(short_auto, short_low_high)),
            0,
        )

        normal_auto = _read_audio(self.directory / "filter_normal_auto.wav")
        normal_volume = _read_audio(self.directory / "filter_normal_volume.wav")
        self.assertEqual(len(normal_auto), len(normal_volume))
        self.assertEqual(
            max(abs(a - b) for a, b in zip(normal_auto, normal_volume)),
            0,
        )

    def test_dj_rules_adapt_duration_and_type_from_metadata(self):
        calm = _read_audio(self.directory / "dj_calm.wav")
        calm_volume = _read_audio(self.directory / "filter_short_volume.wav")
        # intro_calme=true forces 2.5s overlap (13.5s total) instead of 1s (15.0s total)
        self.assertAlmostEqual(len(calm) / RATE, 13.5, delta=0.15)
        self.assertLess(len(calm), len(calm_volume))

        bpm_gap = _read_audio(self.directory / "dj_bpm_gap.wav")
        # BPM diff > 20 forces short 0.8s overlap (15.2s total)
        self.assertAlmostEqual(len(bpm_gap) / RATE, 15.2, delta=0.15)
        self.assertLess(_level(bpm_gap, 6.9, 880), 0.005)

        dj_mix = _read_audio(self.directory / "dj_mix.wav")
        # BPM diff <= 6 + compatible Camelot (8A -> 9A) forces 2.5s mix_dj (13.5s total)
        self.assertAlmostEqual(len(dj_mix) / RATE, 13.5, delta=0.15)
        self.assertIn("regle=mix_dj", self.log)
        self.assertIn("regle=intro_calme", self.log)
        self.assertIn("regle=anti_galop", self.log)

    def test_asymmetric_fades_adapt_to_loud_and_soft_borders(self):
        # A loud (-5 dB) -> B soft (-34 dB): B enters early (t=5.5s, 2.5s fade in), A holds then exits in 1.2s
        a_loud = _read_audio(self.directory / "asym_a_loud.wav")
        self.assertAlmostEqual(len(a_loud) / RATE, 13.5, delta=0.15)
        self.assertGreater(_level(a_loud, 6.0, 440), 0.7)
        self.assertGreater(_level(a_loud, 6.0, 880), 0.002)

        # A soft (-34 dB) -> B loud (-5 dB): A fades out 2.5s, B delays 1.6s then plays full 8s (total ~15.1s)
        b_loud = _read_audio(self.directory / "asym_b_loud.wav")
        self.assertAlmostEqual(len(b_loud) / RATE, 15.1, delta=0.15)
        self.assertLess(_level(b_loud, 6.2, 880), 0.005)
        self.assertGreater(_level(b_loud, 7.6, 880), 0.3)
        self.assertIn("out=1.2s in=2.5s", self.log)
        self.assertIn("out=2.5s in=0.9s", self.log)
        asym_b_starts = _starts(self.log, "asym_b_loud")
        self.assertAlmostEqual(
            float(asym_b_starts[1][1]) - float(asym_b_starts[0][1]), 7.1, delta=0.2
        )

    def test_genre_tags_select_volume_or_bass_swap(self):
        # Loud acoustic/jazz tracks keep pure volume (equal to filter_short_volume)
        acoustic = _read_audio(self.directory / "tags_acoustic.wav")
        short_vol = _read_audio(self.directory / "filter_short_volume.wav")
        self.assertEqual(len(acoustic), len(short_vol))
        self.assertEqual(max(abs(a - b) for a, b in zip(acoustic, short_vol)), 0)
        self.assertIn("regle=acoustique", self.log)

        # Club tracks around -24 dB trigger bass swap (low_high) instead of pure volume
        club = _read_audio(self.directory / "tags_club.wav")
        self.assertIn("regle=club", self.log)
        self.assertLess(_level(club, 6.9, 100), _level(club, 6.9, 6000) * 0.8)

    def test_electro_long_uses_bar_aligned_duration_and_timbre_softening(self):
        electro = _read_audio(self.directory / "electro_long.wav")
        self.assertAlmostEqual(len(electro) / RATE, 10.375, delta=0.2)
        self.assertIn("out=5.625s in=5.625s, type=low_high, regle=mix_electro_long", self.log)
        self.assertIn("timbre=soften_a", self.log)
        self.assertIn("timbre=soften_a_lows", self.log)
        self.assertIn("timbre=delay_freeze", self.log)
        dense = _read_audio(self.directory / "dense_onset.wav")
        self.assertAlmostEqual(len(dense) / RATE, 14.8, delta=0.2)

    def test_liq_cue_out_starts_crossfade_before_long_tail(self):
        # a.wav (8s) cut at 5.5s + b.wav (8s) with 1s fade -> ~12.5s total instead of 15.0s
        cue_out = _read_audio(self.directory / "cue_out.wav")
        self.assertAlmostEqual(len(cue_out) / RATE, 12.5, delta=0.15)
        self.assertGreater(_level(cue_out, 5.2, 880), 0.05)

    def test_frequency_sweeps_do_not_clip_correlated_loud_inputs(self):
        for mode in ("low_high", "high_low"):
            samples = _read_audio(self.directory / f"filter_peak_{mode}.wav")
            with self.subTest(mode=mode):
                self.assertLess(max(map(abs, samples)) / 32768, 0.98)
                segment = samples[int(6.7 * RATE):int(8.2 * RATE)]
                self.assertLess(
                    max(abs(b - a) for a, b in zip(segment, segment[1:])) / 32768,
                    0.1,
                )

    def test_fx_is_played_in_sequence_and_music_is_not_notified_twice(self):
        samples = _read_audio(self.directory / "fx.wav")
        self.assertAlmostEqual(len(samples) / RATE, 20.0, delta=0.15)
        self.assertGreater(_level(samples, 7.5, 440), 0.1)
        self.assertLess(_level(samples, 7.5, 660), 0.005)
        self.assertGreater(_level(samples, 8.5, 660), 0.1)
        self.assertLess(_level(samples, 8.5, 880), 0.005)
        self.assertGreater(_level(samples, 11.5, 660), 0.1)
        self.assertGreater(_level(samples, 12.5, 880), 0.1)
        self.assertEqual([path for path, _ in _starts(self.log, "fx")], ["a.wav", "b.wav"])

    def test_late_fx_waits_until_after_the_following_track(self):
        samples = _read_audio(self.directory / "late.wav")
        self.assertAlmostEqual(len(samples) / RATE, 19.0, delta=0.15)
        self.assertGreater(_level(samples, 7.5, 880), 0.05)
        self.assertLess(_level(samples, 7.5, 660), 0.005)
        self.assertGreater(_level(samples, 15.5, 660), 0.1)

    def test_prefetch_waits_for_the_audible_start_confirmation(self):
        self.assertNotIn("TEST DUPLICATE RESERVATION", self.log)
        for name in ("dynamic", "dynamic_low_high", "dynamic_high_low"):
            with self.subTest(mode=name):
                self.assertEqual(
                    [path for path, _ in _starts(self.log, name)],
                    ["a.wav", "b.wav", "c.wav"],
                )

    def test_short_tracks_are_not_cut_or_lost(self):
        for name in ("tiny", "tiny_low_high", "tiny_high_low"):
            with self.subTest(mode=name):
                samples = _read_audio(self.directory / f"{name}.wav")
                self.assertAlmostEqual(len(samples) / RATE, 17.0, delta=0.15)
                self.assertGreater(_level(samples, 8.5, 660), 0.1)
                self.assertEqual(
                    [path for path, _ in _starts(self.log, name)],
                    ["a.wav", "tiny_track.wav", "b.wav"],
                )

    def test_fade_does_not_clip_correlated_loud_inputs(self):
        samples = _read_audio(self.directory / "peak.wav")
        self.assertLess(max(map(abs, samples)) / 32768, 0.98)

    def test_radio_script_with_isolated_backend_and_icecast(self):
        state, log = _run_radio_integration(self.directory, skip="none")
        self.assertNotIn("error", state, log)
        self.assertEqual(state["duplicates"], [], log)
        self.assertIn("No such command", state["manual_push"])
        self.assertIn("No such command", state["transition_push"])
        self.assertEqual(
            [entry["path"] for entry in state["started"]],
            ["/media/a.wav", "/media/b.wav", "/media/c.wav"],
            log,
        )
        self.assertGreater(state["stream_bytes"], 10000, log)
        for earlier, later in zip(state["started"], state["started"][1:]):
            self.assertAlmostEqual(later["started_at"] - earlier["started_at"], 7.0, delta=0.6)

        if shutil.which("ffmpeg"):
            samples = _decode_stream(self.directory)
            self.assertLess(_level(samples, 6.25, 880), 0.03)
            self.assertGreater(_level(samples, 7.5, 880), 0.05)
            self.assertGreater(_level(samples, 14.5, 1200), 0.05)
            self.assertLess(_level(samples, 7.5, 660), 0.03)

    def test_skip_attempt_plays_one_fx_then_resumes_music(self):
        state, log = _run_radio_integration(self.directory, skip="with_fx")
        self.assertNotIn("error", state, log)
        self.assertTrue(state["skip_response"].startswith("Done."), log)
        self.assertEqual(
            [entry["path"] for entry in state["started"][:2]],
            ["/media/a.wav", "/media/b.wav"],
            log,
        )
        self.assertGreater(state["stream_bytes"], 10000, log)
        if shutil.which("ffmpeg"):
            samples = _decode_stream(self.directory)
            self.assertLess(_level(samples, 2.0, 660), 0.03)
            self.assertGreater(_level(samples, 7.5, 660), 0.05)
            self.assertGreater(_level(samples, 11.0, 880), 0.05)
            self.assertLess(_level(samples, 12.5, 660), 0.03)

    def test_skip_without_fx_still_resumes_music(self):
        state, log = _run_radio_integration(self.directory, skip="without_fx")
        self.assertNotIn("error", state, log)
        self.assertTrue(state["skip_response"].startswith("Done."), log)
        self.assertEqual(
            [entry["path"] for entry in state["started"][:2]],
            ["/media/a.wav", "/media/b.wav"],
            log,
        )
        if shutil.which("ffmpeg"):
            samples = _decode_stream(self.directory)
            self.assertLess(_level(samples, 7.5, 660), 0.03)
            self.assertGreater(_level(samples, 7.5, 880), 0.05)

    def test_double_rapid_skip_with_fx_never_repeats_same_track(self):
        state, log = _run_radio_integration(self.directory, skip="double_skip")
        self.assertNotIn("error", state, log)
        self.assertTrue(state["skip_response"].startswith("Done."), log)
        self.assertTrue(state["second_skip_response"].startswith("Done."), log)
        started_paths = [entry["path"] for entry in state["started"]]
        self.assertGreaterEqual(len(started_paths), 2, log)
        for earlier, later in zip(started_paths, started_paths[1:]):
            self.assertNotEqual(earlier, later, log)
        for earlier, later in zip(state["next_responses"], state["next_responses"][1:]):
            self.assertNotEqual(earlier, later, log)


if __name__ == "__main__":
    unittest.main()
