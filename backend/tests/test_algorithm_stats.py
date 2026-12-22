import copy
from datetime import datetime
import json
from types import SimpleNamespace
import unittest

from app.models.track import Track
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


if __name__ == "__main__":
    unittest.main()
