#!/usr/bin/env python3
"""Simule le moteur Arc sans modifier l'état de la radio."""

import argparse
import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import sys
from types import SimpleNamespace

from sqlalchemy import desc, select, text

from app.core.database import engine
from app.models.track import PlayHistory, Track
from app.services.arc_engine import _is_eligible, algo_prochain_son
from app.services.match_matrix import MatchMatrix
from app.services.scoring import check_track_file_exists

SNAPSHOT_TRACK_FIELDS = (
    "id", "titre", "artiste", "style", "tags", "bpm", "nationalite",
    "energie", "camelot", "key_strength", "danceabilite", "rms_edge_out",
    "rms_edge_in", "centroid_out", "centroid_in", "onset_rate_out",
    "onset_rate_in", "outro_cue_sec", "duration", "last_played_date",
    "play_count", "path",
)


def track_copy(track):
    return SimpleNamespace(**{
        field: getattr(track, field) for field in SNAPSHOT_TRACK_FIELDS
    })


async def load_snapshot():
    async with engine.connect() as connection:
        await connection.execute(text(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
        ))
        from sqlalchemy.ext.asyncio import AsyncSession

        async with AsyncSession(bind=connection, expire_on_commit=False) as session:
            tracks = list((await session.execute(
                select(Track).where(Track.activ.is_(True), Track.is_available.is_(True))
            )).scalars())
            history = list((await session.execute(
                select(Track)
                .join(PlayHistory, PlayHistory.track_id == Track.id)
                .order_by(desc(PlayHistory.played_at), desc(PlayHistory.id))
                .limit(15)
            )).scalars())
            current = history[0] if history else (await session.execute(
                select(Track)
                .where(Track.last_played_date.is_not(None))
                .order_by(desc(Track.last_played_date))
                .limit(1)
            )).scalars().first()
            return (
                [track_copy(track) for track in tracks],
                track_copy(current) if current else None,
                [track.artiste for track in history],
            )


def make_snapshot(tracks, current, history, start, file_exists):
    def serialize_track(track):
        data = vars(track_copy(track)).copy()
        if data["last_played_date"] is not None:
            data["last_played_date"] = data["last_played_date"].isoformat()
        return data

    return {
        "version": 1,
        "debut_utc": start.isoformat() + "Z",
        "catalogue": [serialize_track(track) for track in tracks],
        "titre_courant": serialize_track(current) if current else None,
        "artistes_recents": list(history),
        "fichiers_disponibles": {
            track.path: file_exists(track.path) for track in tracks
        },
    }


def read_snapshot(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("version") != 1:
        raise ValueError("Instantané invalide ou version non prise en charge.")
    try:
        start = parse_start(snapshot["debut_utc"])
        track_data = snapshot["catalogue"]
        current_data = snapshot["titre_courant"]
        history = snapshot["artistes_recents"]
        availability = snapshot["fichiers_disponibles"]
        if not isinstance(track_data, list) or not isinstance(history, list):
            raise ValueError("Catalogue ou historique invalide.")
        if not isinstance(availability, dict):
            raise ValueError("Disponibilité des fichiers invalide.")
        if any(artist is not None and not isinstance(artist, str) for artist in history):
            raise ValueError("Historique des artistes invalide.")

        def deserialize_track(data):
            if not isinstance(data, dict) or set(data) != set(SNAPSHOT_TRACK_FIELDS):
                raise ValueError("Métadonnées de titre invalides.")
            values = data.copy()
            last_played = values["last_played_date"]
            if last_played is not None:
                values["last_played_date"] = datetime.fromisoformat(last_played)
                if values["last_played_date"].tzinfo is not None:
                    raise ValueError("La date de dernière lecture doit être en UTC sans fuseau.")
            return SimpleNamespace(**values)

        tracks = [deserialize_track(track) for track in track_data]
        current = deserialize_track(current_data) if current_data is not None else None
        if any(
            not isinstance(track.path, str)
            or not isinstance(availability.get(track.path), bool)
            for track in tracks
        ):
            raise ValueError("Disponibilité manquante pour un fichier du catalogue.")
    except (KeyError, TypeError, argparse.ArgumentTypeError) as exc:
        raise ValueError(f"Instantané invalide : {exc}") from exc
    return tracks, current, history, start, availability


def tags_of(track):
    return sorted({
        tag.strip().lower()
        for tag in (track.tags or "").split(",")
        if tag.strip()
    })


def artist_key(artist):
    key = str(artist or "").strip().lower()
    return key if key != "inconnu" else ""


def simulate(tracks, current, history, count, seed, start, file_exists, intentions=None):
    if not tracks:
        raise ValueError("Aucun titre actif et disponible dans le catalogue.")
    if intentions is not None and len(intentions) != count:
        raise ValueError("Le nombre d'intentions doit correspondre au nombre de titres.")

    random.seed(seed)
    candidates = list(tracks)
    matrix_tracks = list(candidates)
    if current and all(track.id != current.id for track in matrix_tracks):
        matrix_tracks.append(current)
    matrix = MatchMatrix()
    matrix.build(matrix_tracks)
    missing = []
    records = []
    now = start
    recent = list(history[:15])

    for index in range(count):
        target_energy, target_tags = intentions[index] if intentions is not None else (None, set())
        while candidates:
            artists = Counter(filter(None, (artist_key(a) for a in recent[:15])))
            short_artists = Counter(filter(None, (artist_key(a) for a in recent[:7])))
            result = algo_prochain_son(
                current_track=current,
                candidates=candidates,
                now=now,
                recent_artists=artists,
                recent_artists_short=short_artists,
                alpha=0.0,
                target_energy=target_energy,
                target_tags=target_tags,
                slot_tags=set(),
                matrix=matrix,
            )
            if not result.trajectoire:
                raise ValueError(f"Aucun titre sélectionnable à l'étape {index + 1}.")
            winner = result.trajectoire[0]
            if file_exists(winner.path):
                break
            missing.append({"id": winner.id, "titre": winner.titre})
            candidates = [track for track in candidates if track.id != winner.id]
        else:
            raise ValueError(f"Aucun fichier audio disponible à l'étape {index + 1}.")

        duration = winner.duration
        if duration is None or not math.isfinite(duration) or duration <= 0:
            raise ValueError(f"Durée invalide pour le titre {winner.id} : {duration!r}.")

        exclude_ids = {current.id} if current is not None else set()
        eligible = [
            track for track in candidates
            if _is_eligible(
                track, now, artists, result.fallback_level, exclude_ids, short_artists
            )
        ]
        if not eligible or all(track.id != winner.id for track in eligible):
            raise ValueError("Le titre sélectionné n'appartient pas aux candidats éligibles.")
        eligible_tags = Counter(tag for track in eligible for tag in tags_of(track))

        records.append({
            "position": index + 1,
            "started_at": now.isoformat() + "Z",
            "id": winner.id,
            "titre": winner.titre,
            "artiste": winner.artiste,
            "tags": tags_of(winner),
            "duration_sec": duration,
            "match_precedent": (
                matrix.get(current.id, winner.id) if current is not None else None
            ),
            "score_trajectoire": result.score,
            "fallback": result.fallback_level,
            "hard_cut": result.hard_cut_fx,
            "trajectoire_ids": [track.id for track in result.trajectoire],
            "candidats_eligibles": len(eligible),
            "tags_candidats_eligibles": dict(sorted(eligible_tags.items())),
        })
        winner.last_played_date = now
        winner.play_count = (winner.play_count or 0) + 1
        current = winner
        recent = [winner.artiste, *recent][:15]
        now += timedelta(seconds=duration)

    return records, missing


def repeat_stats(records, field):
    positions = defaultdict(list)
    for record in records:
        value = record[field]
        if field == "artiste":
            value = artist_key(value)
        if value:
            positions[value].append(record["position"])
    gaps = [
        b - a for occurrences in positions.values()
        for a, b in zip(occurrences, occurrences[1:])
    ]
    return {
        "uniques": len(positions),
        "repetitions": sum(len(occurrences) - 1 for occurrences in positions.values()),
        "ecart_min_titres": min(gaps) if gaps else None,
        "ecart_median_titres": statistics.median(gaps) if gaps else None,
    }


def sequence_repeats(records):
    ids = [record["id"] for record in records]
    output = {}
    for length in range(2, 6):
        positions = defaultdict(list)
        for index in range(len(ids) - length + 1):
            positions[tuple(ids[index:index + length])].append(index + 1)
        repeated = [
            {"ids": list(sequence), "positions": occurrences}
            for sequence, occurrences in positions.items() if len(occurrences) > 1
        ]
        repeated.sort(key=lambda item: (-len(item["positions"]), item["ids"]))
        output[str(length)] = repeated
    return output


def build_report(tracks, records, missing, seed, start, window, snapshot_id=None):
    catalog_tags = Counter(tag for track in tracks for tag in tags_of(track))
    selected_tags = Counter(tag for record in records for tag in record["tags"])
    all_tags = sorted(set(catalog_tags) | set(selected_tags))
    return {
        "meta": {
            "nombre_titres": len(records),
            "catalogue_titres": len(tracks),
            "seed": seed,
            "debut_utc": start.isoformat() + "Z",
            "fenetre_titres": window,
            "instantane_id": snapshot_id,
            "contexte": "Sans votes ni créneaux ; durées des titres sans FX ni jingles.",
            "avertissement": (
                "Les tags décrivent les titres choisis : ils ne prouvent pas la cause du choix. "
                "La simulation ne prédit pas la diffusion réelle."
            ),
            "fichiers_absents_ecartes": missing,
        },
        "tags": [
            {
                "tag": tag,
                "catalogue_nombre": catalog_tags[tag],
                "catalogue_pct": round(100 * catalog_tags[tag] / len(tracks), 2),
                "selection_nombre": selected_tags[tag],
                "selection_pct": round(100 * selected_tags[tag] / len(records), 2),
            }
            for tag in all_tags
        ],
        "repetitions_titres": repeat_stats(records, "id"),
        "repetitions_artistes": repeat_stats(records, "artiste"),
        "sequences_repetees": sequence_repeats(records),
        "fallbacks": dict(sorted(Counter(str(r["fallback"]) for r in records).items())),
        "hard_cuts": sum(record["hard_cut"] for record in records),
        "programmation": records,
    }


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("La valeur doit être supérieure à zéro.")
    return number


def parse_start(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Date ISO 8601 invalide.") from exc
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("La date doit inclure un fuseau horaire.")
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=positive_int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--window", type=positive_int, default=20)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--start", type=parse_start, help="Date ISO 8601 avec fuseau")
    source.add_argument("--snapshot", type=Path, help="Instantané initial existant")
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    output_dir = args.output_dir
    if not output_dir.is_dir():
        parser.error(f"Répertoire de sortie inexistant : {output_dir}")
    json_path = output_dir / "stats_on_current_algorithm.json"
    html_path = output_dir / "stats_on_current_algorithm.html"
    snapshot_path = output_dir / "stats_on_current_algorithm_snapshot.json"
    outputs = [json_path, html_path]
    if args.snapshot is None:
        outputs.append(snapshot_path)
    if not args.overwrite and any(path.exists() for path in outputs):
        parser.error("Les fichiers de sortie existent déjà ; utiliser --overwrite.")

    if args.snapshot is None:
        start = args.start or datetime.now(timezone.utc).replace(tzinfo=None)
        tracks, current, history = await load_snapshot()
        snapshot = make_snapshot(tracks, current, history, start, check_track_file_exists)
        snapshot_path.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        print(f"Instantané initial : {snapshot_path}")
    else:
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    tracks, current, history, start, availability = read_snapshot(snapshot)
    snapshot_id = hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()
    catalog_tags = [track_copy(track) for track in tracks]
    records, missing = simulate(
        tracks, current, history, args.count, args.seed, start, availability.__getitem__
    )
    report = build_report(
        catalog_tags, records, missing, args.seed, start, args.window, snapshot_id
    )
    data = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    template = Path(__file__).with_name("stats_report_template.html").read_text(encoding="utf-8")
    embedded_data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    page = template.replace("__REPORT_DATA__", embedded_data)
    json_path.write_text(data + "\n", encoding="utf-8")
    html_path.write_text(page, encoding="utf-8")
    print(f"{len(records)} titres simulés. JSON : {json_path} ; rapport : {html_path}")
    if missing:
        print(f"Attention : {len(missing)} fichier(s) manquant(s) écarté(s).", file=sys.stderr)


async def run():
    try:
        await main()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except (OSError, ValueError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        sys.exit(1)
