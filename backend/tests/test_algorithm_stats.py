import copy
from datetime import datetime
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.models.track import Track
from analyze_public_direction import phase_intentions, phase_summary
from analyze_transition_coherence import analyze, summarize, transition_features
from compare_algorithm_stats import compare_reports, longest_repeated_sequence, summarize_run
import stats_on_current_algorithm
from stats_on_current_algorithm import (
    build_report, make_snapshot, read_snapshot, sequence_repeats, simulate,
)


def make_track(track_id, *, duration=180):
    values = {column.name: None for column in Track.__table__.columns}
    values.update(
        id=track_id,
        titre=f"Titre {track_id}",
        artiste=f"Artiste {track_id}",
        style="house",
        tags="house, disco" if track_id % 2 else "jazz",
        bpm=120.0,
        energie=3,
        play_count=4,
        path=f"/media/{track_id}.mp3",
        duration=duration,
        activ=True,
        is_available=True,
    )
    return SimpleNamespace(**values)


class AlgorithmStatsTests(unittest.TestCase):
    def test_seed_and_time_are_reproducible_and_history_is_simulated(self):
        tracks = [make_track(i) for i in range(1, 13)]
        start = datetime(2026, 1, 1)

        def run():
            return simulate(copy.deepcopy(tracks), None, [], 20, 42, start, lambda _: True)

        records, missing = run()
        self.assertEqual((records, missing), run())
        self.assertEqual(len(records), 20)
        self.assertEqual(records[0]["started_at"], "2026-01-01T00:00:00Z")
        self.assertEqual(records[1]["started_at"], "2026-01-01T00:03:00Z")
        self.assertTrue(all(a["id"] != b["id"] for a, b in zip(records, records[1:])))
        self.assertTrue(all(track.play_count == 4 for track in tracks))

    def test_missing_files_are_retried_without_changing_original_catalogue(self):
        original = [make_track(i) for i in range(1, 9)]
        tracks = copy.deepcopy(original)
        records, missing = simulate(
            tracks, None, [], 1, 42, datetime(2026, 1, 1),
            lambda path: path == "/media/8.mp3",
        )
        self.assertEqual(records[0]["id"], 8)
        self.assertTrue(missing)
        self.assertTrue(all(track.is_available for track in original))

    def test_invalid_duration_is_reported(self):
        tracks = [make_track(i, duration=0) for i in range(1, 5)]
        with self.assertRaisesRegex(ValueError, "Durée invalide"):
            simulate(tracks, None, [], 1, 42, datetime(2026, 1, 1), lambda _: True)

    def test_candidate_tags_use_current_cooldown_and_artist_filters(self):
        tracks = [make_track(i) for i in range(1, 13)]
        start = datetime(2026, 1, 1)
        tracks[1].last_played_date = start
        records, _ = simulate(
            tracks, tracks[0], ["Artiste 3", "Artiste 3"], 1, 42, start, lambda _: True
        )
        self.assertEqual(records[0]["fallback"], 0)
        self.assertEqual(records[0]["candidats_eligibles"], 9)
        self.assertEqual(
            records[0]["tags_candidats_eligibles"], {"disco": 4, "house": 4, "jazz": 5}
        )

    def test_snapshot_replays_same_state_and_file_availability(self):
        tracks = [make_track(i) for i in range(1, 9)]
        tracks[0].last_played_date = datetime(2025, 12, 31, 23)
        snapshot = make_snapshot(
            tracks, tracks[0], ["Artiste 1"], datetime(2026, 1, 1),
            lambda path: path == "/media/8.mp3",
        )
        snapshot = json.loads(json.dumps(snapshot))
        original = copy.deepcopy(snapshot)

        def replay():
            saved_tracks, current, history, start, availability = read_snapshot(snapshot)
            return simulate(
                saved_tracks, current, history, 1, 42, start, availability.__getitem__
            )

        records, missing = replay()
        self.assertEqual((records, missing), replay())
        self.assertEqual(records[0]["id"], 8)
        self.assertTrue(missing)
        self.assertEqual(snapshot, original)
        self.assertEqual(tracks[0].last_played_date, datetime(2025, 12, 31, 23))

    def test_snapshot_rejects_missing_file_availability(self):
        tracks = [make_track(1)]
        snapshot = make_snapshot(tracks, None, [], datetime(2026, 1, 1), lambda _: True)
        snapshot["fichiers_disponibles"].clear()
        with self.assertRaisesRegex(ValueError, "Disponibilité manquante"):
            read_snapshot(snapshot)

    def test_report_counts_tags_repetitions_and_overlapping_sequences(self):
        tracks = [make_track(1), make_track(2)]
        records = [
            {"position": i + 1, "id": track.id, "artiste": track.artiste,
             "tags": [tag.strip() for tag in track.tags.split(",")],
             "fallback": 0, "hard_cut": False}
            for i, track in enumerate([tracks[0], tracks[1], tracks[0], tracks[1], tracks[0]])
        ]
        report = build_report(tracks, records, [], 42, datetime(2026, 1, 1), 2)
        tag_counts = {tag["tag"]: tag for tag in report["tags"]}
        self.assertEqual(tag_counts["house"]["selection_nombre"], 3)
        self.assertEqual(tag_counts["house"]["catalogue_pct"], 50)
        self.assertEqual(report["repetitions_titres"]["repetitions"], 3)
        self.assertEqual(report["repetitions_titres"]["ecart_min_titres"], 2)
        self.assertIn(
            {"ids": [1, 2, 1], "positions": [1, 3]},
            sequence_repeats(records)["3"],
        )

    def test_comparison_averages_eligible_shares_per_decision(self):
        tracks = [make_track(1), make_track(2)]
        records = [
            {"position": 1, "id": 1, "artiste": "A", "tags": ["house", "disco"],
             "fallback": 0, "hard_cut": False, "match_precedent": 0.8,
             "candidats_eligibles": 2, "tags_candidats_eligibles": {"house": 1}},
            {"position": 2, "id": 2, "artiste": "B", "tags": ["jazz"],
             "fallback": 0, "hard_cut": False, "match_precedent": 0.6,
             "candidats_eligibles": 4, "tags_candidats_eligibles": {"house": 3, "jazz": 1}},
        ]
        report = build_report(tracks, records, [], 42, datetime(2026, 1, 1), 2, "snapshot")
        summary = summarize_run(report, "rapport.html")
        self.assertEqual(summary["tags"]["house"]["selection_pct"], 50)
        self.assertEqual(summary["tags"]["house"]["eligibles_pct"], 62.5)
        self.assertEqual(summary["tags"]["house"]["serie_max"], 1)
        self.assertEqual(summary["match_median"], 0.7)
        result = compare_reports([(report, "rapport.html")])
        house = next(tag for tag in result["tags"] if tag["tag"] == "house")
        self.assertEqual(house["ecart_selection_eligibles_points"], -12.5)

    def test_comparison_rejects_different_snapshots(self):
        tracks = [make_track(1)]
        records = [
            {"position": 1, "id": 1, "artiste": "A", "tags": ["house"],
             "fallback": 0, "hard_cut": False, "match_precedent": 0.8,
             "candidats_eligibles": 1, "tags_candidats_eligibles": {"house": 1}},
        ]
        first = build_report(tracks, records, [], 1, datetime(2026, 1, 1), 2, "a")
        second = build_report(tracks, records, [], 2, datetime(2026, 1, 1), 2, "b")
        with self.assertRaisesRegex(ValueError, "instantanés différents"):
            compare_reports([(first, "a.html"), (second, "b.html")])

    def test_longest_repeated_sequence_disallows_overlap(self):
        overlapping = [{"id": track_id} for track_id in [1, 1, 1, 1, 1]]
        separate = [{"id": track_id} for track_id in [1, 2, 3, 1, 2, 3]]
        self.assertEqual(longest_repeated_sequence(overlapping)["longueur"], 2)
        self.assertEqual(
            longest_repeated_sequence(separate), {"longueur": 3, "positions": [1, 4]}
        )

    def test_transition_features_handle_half_time_and_reliable_keys(self):
        first = make_track(1)
        first.bpm, first.camelot, first.key_strength = 60.0, "8A", 0.9
        second = make_track(2)
        second.bpm, second.camelot, second.key_strength = 120.0, "9A", 0.9
        result = transition_features(first, second)
        self.assertEqual(result["ecart_bpm"], 60.0)
        self.assertEqual(result["ecart_bpm_relatif"], 0.0)
        self.assertEqual(result["compatibilite_tonale"], 0.85)

    def test_transition_features_exclude_missing_bpm_and_unreliable_keys(self):
        first = make_track(1)
        first.bpm, first.camelot, first.key_strength = 0.0, "8A", 0.65
        second = make_track(2)
        second.camelot, second.key_strength = "8A", 0.9
        result = transition_features(first, second)
        self.assertIsNone(result["ecart_bpm"])
        self.assertIsNone(result["ecart_bpm_relatif"])
        self.assertIsNone(result["compatibilite_tonale"])
        summary = summarize([{"match": 0.7, **result}])
        self.assertEqual(summary["bpm_disponibles"], 0)
        self.assertEqual(summary["tonalites_fiables"], 0)
        self.assertIsNone(summary["ecart_bpm_median"])

    def test_transition_analysis_rejects_mismatched_snapshot(self):
        snapshot = make_snapshot(
            [make_track(1)], None, [], datetime(2026, 1, 1), lambda _: True
        )
        report = {"meta": {"instantane_id": "different", "seed": 1}}
        with self.assertRaisesRegex(ValueError, "instantané ne correspondent pas"):
            analyze(snapshot, [report])

    def test_synthetic_intentions_reach_the_real_arc_engine(self):
        tracks = [make_track(i) for i in range(1, 13)]
        intentions = [(3.0, {"pop"}), (3.0, {"techno"}), (None, set())]
        seen = []
        engine = stats_on_current_algorithm.algo_prochain_son

        def capture(**kwargs):
            seen.append((kwargs["target_energy"], kwargs["target_tags"]))
            return engine(**kwargs)

        with patch("stats_on_current_algorithm.algo_prochain_son", side_effect=capture):
            simulate(tracks, None, [], 3, 42, datetime(2026, 1, 1), lambda _: True, intentions)
        self.assertEqual(seen, intentions)
        phases = phase_intentions()
        self.assertEqual((phases[0], phases[99]), ((3.0, {"pop"}), (3.0, {"pop"})))
        self.assertEqual((phases[100], phases[199]), ((3.0, {"techno"}), (3.0, {"techno"})))
        self.assertEqual((phases[200], phases[299]), ((None, set()), (None, set())))

    def test_explicit_no_vote_intentions_preserve_existing_simulation(self):
        tracks = [make_track(i) for i in range(1, 13)]
        args = (None, [], 5, 42, datetime(2026, 1, 1), lambda _: True)
        default = simulate(copy.deepcopy(tracks), *args)
        explicit = simulate(copy.deepcopy(tracks), *args, intentions=[(None, set())] * 5)
        self.assertEqual(default, explicit)
        with self.assertRaisesRegex(ValueError, "nombre d'intentions"):
            simulate(copy.deepcopy(tracks), *args, intentions=[])

    def test_public_phase_distinguishes_unavailable_and_not_reached(self):
        records = [
            {"started_at": "2026-01-01T00:00:00Z", "tags": [],
             "candidats_eligibles": 2, "tags_candidats_eligibles": {},
             "match_precedent": 0.7, "hard_cut": False, "fallback": 0},
            {"started_at": "2026-01-01T00:03:00Z", "tags": [],
             "candidats_eligibles": 2, "tags_candidats_eligibles": {"techno": 1},
             "match_precedent": 0.8, "hard_cut": False, "fallback": 0},
            {"started_at": "2026-01-01T00:06:00Z", "tags": ["techno"],
             "candidats_eligibles": 4, "tags_candidats_eligibles": {"techno": 1},
             "match_precedent": 0.9, "hard_cut": False, "fallback": 0},
        ]
        result = phase_summary(records, "techno")
        self.assertEqual(result["premier_titre_eligible"], 2)
        self.assertEqual(result["premiere_selection"], 3)
        self.assertEqual(result["premiere_selection_minutes"], 6)
        self.assertEqual(result["choix_avec_tag_eligible"], 2)
        self.assertEqual(result["eligibles_tag_pct_moyen"], 25)
        self.assertIsNone(phase_summary(records[:2], "techno")["premiere_selection"])


if __name__ == "__main__":
    unittest.main()
