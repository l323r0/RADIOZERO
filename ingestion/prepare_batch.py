#!/usr/bin/env python3
"""
=============================================================================
PROJET RADIO - PRÉ-TRAITEMENT BATCH & VALIDATION RAPIDE (STAGING)
=============================================================================
Découpe une grosse session d'ingestion en 2 phases :
  1. prepare : 100 % autonome (sans clavier), reprenable à tout moment.
               Normalisation FFmpeg EBU R128 -> empreinte audio_hash ->
               analyse Essentia en 1 passe -> enrichissement MusicBrainz ->
               suggestion d'énergie -> sauvegarde atomique dans un manifeste JSON.
               Les doublons exacts et fichiers corrompus sont écartés d'office.
  2. review  : Validation humaine ultra-rapide (zéro attente FFmpeg/API).
               Préécoute 5s, valeurs pré-remplies (Entrée pour valider),
               raccourcis [s] passer / [r] rejeter, insertion complète en base.

Usage :
  python3 ingestion/prepare_batch.py prepare --workers 2
  python3 ingestion/prepare_batch.py review
=============================================================================
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Set

import click

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(CURRENT_DIR)
for path in [CURRENT_DIR, BASE_DIR]:
    if path not in sys.path:
        sys.path.insert(0, path)

try:
    from ingestion.audio_processing import (
        analyze_music_audio,
        compute_audio_hash,
        extract_metadata,
        move_to_duplicates,
        move_to_quarantine,
        sanitize_filename,
        standardize_audio,
    )
    from ingestion.audition import play_preview, stop_preview
    from ingestion.ingest import (
        _cleanup_source_sidecar,
        _discover_files,
        _read_source_sidecar_data,
        _save_and_commit_audio,
        fetch_allowed_tags,
        find_duplicate_track,
        get_db_connection,
    )
    from ingestion.metadata_enrichment import enrich_track_metadata, suggest_energy
except ImportError:
    from audio_processing import (
        analyze_music_audio,
        compute_audio_hash,
        extract_metadata,
        move_to_duplicates,
        move_to_quarantine,
        sanitize_filename,
        standardize_audio,
    )
    from audition import play_preview, stop_preview
    from ingest import (
        _cleanup_source_sidecar,
        _discover_files,
        _read_source_sidecar_data,
        _save_and_commit_audio,
        fetch_allowed_tags,
        find_duplicate_track,
        get_db_connection,
    )
    from metadata_enrichment import enrich_track_metadata, suggest_energy

DEFAULT_SOURCE_DIR = os.path.join(BASE_DIR, "media", "incoming")
DEFAULT_STAGING_DIR = os.path.join(BASE_DIR, "media", "staging")
DEFAULT_DEST_DIR = os.path.join(BASE_DIR, "media", "music")
DEFAULT_QUARANTINE_DIR = os.path.join(BASE_DIR, "media", "quarantine")
DEFAULT_DUPLICATES_DIR = os.path.join(BASE_DIR, "media", "duplicates")
DOCKER_MUSIC_DIR = "/media/music"


def _manifest_path(staging_dir: str) -> str:
    return os.path.join(staging_dir, "manifest.json")


def _load_manifest(staging_dir: str) -> Dict[str, Any]:
    path = _manifest_path(staging_dir)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("items"), dict):
                return data
        except Exception as e:
            click.secho(f"[Avertissement] Manifeste illisible ({e}), nouveau manifeste créé.", fg="yellow")
    return {"version": 1, "items": {}}


def _save_manifest(staging_dir: str, manifest: Dict[str, Any]) -> None:
    os.makedirs(staging_dir, exist_ok=True)
    path = _manifest_path(staging_dir)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def _merge_raw_metadata(raw_file: str, sidecar: dict) -> dict:
    filename = os.path.basename(raw_file)
    meta = extract_metadata(raw_file)
    if sidecar.get("artist") and meta.get("artiste") in (None, "", "Inconnu"):
        meta["artiste"] = str(sidecar["artist"]).strip()
    if sidecar.get("title") and meta.get("titre") in (None, "", "Inconnu", os.path.splitext(filename)[0]):
        meta["titre"] = str(sidecar["title"]).strip()
    if isinstance(sidecar.get("year"), int) and meta.get("annee") is None:
        meta["annee"] = sidecar["year"]
    meta["source_type"] = str(sidecar.get("source_type") or "local").strip()
    src_id = sidecar.get("source_id")
    meta["source_id"] = str(src_id).strip() if src_id else None
    return meta


def _prepare_one_worker(
    raw_file: str,
    staging_audio_dir: str,
    meta: dict,
    allowed_tags: Set[str],
    skip_api: bool,
) -> Dict[str, Any]:
    """Travail CPU/réseau exécuté en thread worker (sans connexion SQL)."""
    norm_ok, norm_file, norm_err = standardize_audio(raw_file, staging_audio_dir)
    if not norm_ok or not norm_file:
        return {"status": "norm_error", "error": str(norm_err)}

    audio_hash = compute_audio_hash(norm_file)
    meta_norm = extract_metadata(norm_file)
    analysis = analyze_music_audio(norm_file, fallback_bpm=meta_norm.get("existing_bpm"))
    calculated_bpm = analysis.get("calculated_bpm") or meta.get("existing_bpm") or 120.0
    key_result = analysis.get("key_result")
    danceabilite = analysis.get("danceabilite")
    descriptors = analysis.get("descriptors") or {}

    mb_nat = None
    mb_year = None
    mb_tags: List[str] = []
    if not skip_api:
        mb = enrich_track_metadata(meta.get("artiste", ""), meta.get("titre", ""), allowed_tags)
        mb_nat = mb.get("nationality")
        mb_year = mb.get("year")
        mb_tags = mb.get("tags") or []

    final_year = meta.get("annee")
    if mb_year and (final_year is None or mb_year < final_year):
        final_year = mb_year

    return {
        "status": "ready",
        "norm_file": norm_file,
        "duration": meta_norm.get("duration") or meta.get("duration") or 0.0,
        "audio_hash": audio_hash,
        "calculated_bpm": calculated_bpm,
        "key_result": key_result,
        "danceabilite": danceabilite,
        "descriptors": descriptors,
        "nationality": mb_nat,
        "annee": final_year,
        "suggested_tags": mb_tags,
        "suggested_energy": suggest_energy(calculated_bpm, danceabilite),
    }


def _build_insert_fn(item: dict, nationality: str, energy: int, annee: Optional[int], chosen_tags: List[str]):
    primary_style = chosen_tags[0].capitalize()
    calculated_bpm = item.get("calculated_bpm") or 120.0
    final_key = item.get("key_result")
    desc = item.get("descriptors") or {}
    ticks_json = json.dumps(desc["ticks"]) if desc.get("ticks") is not None else None

    def insert_track(conn, docker_path: str):
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tracks (
                    titre, artiste, style, tags, bpm, nationalite, energie, annee,
                    propose_par, key_note, camelot, danceabilite,
                    beats_confidence, ticks, key_strength, dynamic_complexity, dissonance,
                    rms_edge_in, rms_edge_out, onset_rate_in, onset_rate_out,
                    centroid_in, centroid_out, intro_cue_sec, outro_cue_sec, intro_calme,
                    audio_hash, source_type, source_id,
                    path, duration, activ, is_available
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s::jsonb, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s
                ) ON CONFLICT (path) DO UPDATE SET
                    titre              = EXCLUDED.titre,
                    artiste            = EXCLUDED.artiste,
                    style              = EXCLUDED.style,
                    tags               = EXCLUDED.tags,
                    bpm                = EXCLUDED.bpm,
                    nationalite        = COALESCE(EXCLUDED.nationalite, tracks.nationalite),
                    energie            = EXCLUDED.energie,
                    annee              = COALESCE(EXCLUDED.annee, tracks.annee),
                    key_note           = EXCLUDED.key_note,
                    camelot            = EXCLUDED.camelot,
                    danceabilite       = COALESCE(EXCLUDED.danceabilite, tracks.danceabilite),
                    beats_confidence   = COALESCE(EXCLUDED.beats_confidence, tracks.beats_confidence),
                    ticks              = COALESCE(EXCLUDED.ticks, tracks.ticks),
                    key_strength       = COALESCE(EXCLUDED.key_strength, tracks.key_strength),
                    dynamic_complexity = COALESCE(EXCLUDED.dynamic_complexity, tracks.dynamic_complexity),
                    dissonance         = COALESCE(EXCLUDED.dissonance, tracks.dissonance),
                    rms_edge_in        = COALESCE(EXCLUDED.rms_edge_in, tracks.rms_edge_in),
                    rms_edge_out       = COALESCE(EXCLUDED.rms_edge_out, tracks.rms_edge_out),
                    onset_rate_in      = COALESCE(EXCLUDED.onset_rate_in, tracks.onset_rate_in),
                    onset_rate_out     = COALESCE(EXCLUDED.onset_rate_out, tracks.onset_rate_out),
                    centroid_in        = COALESCE(EXCLUDED.centroid_in, tracks.centroid_in),
                    centroid_out       = COALESCE(EXCLUDED.centroid_out, tracks.centroid_out),
                    intro_cue_sec      = COALESCE(EXCLUDED.intro_cue_sec, tracks.intro_cue_sec),
                    outro_cue_sec      = COALESCE(EXCLUDED.outro_cue_sec, tracks.outro_cue_sec),
                    intro_calme        = CASE WHEN EXCLUDED.rms_edge_in IS NOT NULL THEN EXCLUDED.intro_calme ELSE tracks.intro_calme END,
                    audio_hash         = COALESCE(EXCLUDED.audio_hash, tracks.audio_hash),
                    source_type        = EXCLUDED.source_type,
                    source_id          = COALESCE(EXCLUDED.source_id, tracks.source_id),
                    is_available       = TRUE,
                    disabled_reason    = NULL;
                """,
                (
                    item["titre"], item["artiste"], primary_style, ",".join(chosen_tags),
                    calculated_bpm, nationality, energy, annee,
                    "LeZero",
                    final_key["key_note"] if final_key else None,
                    final_key["camelot"] if final_key else None,
                    item.get("danceabilite"),
                    desc.get("beats_confidence"),
                    ticks_json,
                    desc.get("key_strength"),
                    desc.get("dynamic_complexity"),
                    desc.get("dissonance"),
                    desc.get("rms_edge_in"),
                    desc.get("rms_edge_out"),
                    desc.get("onset_rate_in"),
                    desc.get("onset_rate_out"),
                    desc.get("centroid_in"),
                    desc.get("centroid_out"),
                    desc.get("intro_cue_sec"),
                    desc.get("outro_cue_sec"),
                    bool(desc.get("intro_calme", False)),
                    item.get("audio_hash"),
                    item.get("source_type", "local"),
                    item.get("source_id"),
                    docker_path, float(item.get("duration") or 0.0), True, True,
                ),
            )

    return insert_track


@click.group()
def cli():
    """Pré-traitement batch sans intervention humaine + validation rapide."""


@cli.command("prepare")
@click.option("--source-dir", "-s", default=DEFAULT_SOURCE_DIR, show_default=True)
@click.option("--staging-dir", default=DEFAULT_STAGING_DIR, show_default=True)
@click.option("--quarantine-dir", "-q", default=DEFAULT_QUARANTINE_DIR, show_default=True)
@click.option("--duplicates-dir", default=DEFAULT_DUPLICATES_DIR, show_default=True)
@click.option("--workers", "-w", type=int, default=2, show_default=True, help="Nombre de workers FFmpeg/Essentia en parallèle.")
@click.option("--limit", "-l", type=int, default=None, help="Limiter le nombre de nouveaux titres à préparer.")
@click.option("--skip-api", is_flag=True, help="Ignorer l'enrichissement MusicBrainz.")
def prepare_cmd(
    source_dir: str,
    staging_dir: str,
    quarantine_dir: str,
    duplicates_dir: str,
    workers: int,
    limit: Optional[int],
    skip_api: bool,
):
    """Phase 1 (autonome) : normalise, analyse Essentia, déduplique et enrichit via MusicBrainz."""
    staging_audio_dir = os.path.join(staging_dir, "audio")
    os.makedirs(staging_audio_dir, exist_ok=True)
    os.makedirs(quarantine_dir, exist_ok=True)
    os.makedirs(duplicates_dir, exist_ok=True)

    manifest = _load_manifest(staging_dir)
    items: Dict[str, dict] = manifest["items"]
    conn = get_db_connection()
    allowed_tags = fetch_allowed_tags(conn)

    files = _discover_files(source_dir)
    pending: List[tuple] = []
    skipped_known = 0
    quarantined = 0
    duped_early = 0

    for raw_file in files:
        key = os.path.basename(raw_file)
        existing_item = items.get(key)
        if existing_item and existing_item.get("status") in ("ready", "imported", "duplicate", "error", "rejected"):
            norm_path = existing_item.get("norm_file")
            if existing_item["status"] != "ready" or (norm_path and os.path.exists(norm_path)):
                skipped_known += 1
                continue

        sidecar = _read_source_sidecar_data(raw_file)
        try:
            meta = _merge_raw_metadata(raw_file, sidecar)
            duration_sec = float(meta.get("duration") or 0.0)
            if duration_sec <= 0:
                raise ValueError("Durée audio nulle ou indéterminable.")
        except Exception as e:
            move_to_quarantine(raw_file, quarantine_dir, str(e))
            _cleanup_source_sidecar(raw_file)
            items[key] = {"status": "error", "raw_file": raw_file, "error": str(e), "updated_at": time.time()}
            _save_manifest(staging_dir, manifest)
            quarantined += 1
            continue

        # Pré-contrôle doublon exact (source_id) sur le thread principal avant FFmpeg/API
        if conn is not None and meta.get("source_id"):
            dup = find_duplicate_track(
                conn=conn,
                audio_hash=None,
                artiste=meta.get("artiste", ""),
                titre=meta.get("titre", ""),
                duration_sec=duration_sec,
                source_type=meta.get("source_type", "local"),
                source_id=meta.get("source_id"),
            )
            if dup and dup[0] == "exact":
                existing = dup[1]
                move_to_duplicates(
                    raw_file,
                    duplicates_dir,
                    f"Doublon exact anticipé (src={meta.get('source_id')}) de '{existing['artiste']} - {existing['titre']}'",
                )
                _cleanup_source_sidecar(raw_file)
                items[key] = {
                    "status": "duplicate",
                    "raw_file": raw_file,
                    "reason": f"Doublon exact de '{existing['artiste']} - {existing['titre']}'",
                    "updated_at": time.time(),
                }
                _save_manifest(staging_dir, manifest)
                duped_early += 1
                continue

        pending.append((key, raw_file, meta))
        if limit and len(pending) >= limit:
            break

    click.secho("=" * 70, fg="cyan", bold=True)
    click.secho(f"⚙ PRÉ-TRAITEMENT BATCH ({len(pending)} à traiter, {skipped_known} déjà en staging, {duped_early} doublons, {quarantined} quarantaine)", fg="cyan", bold=True)
    click.secho("=" * 70, fg="cyan", bold=True)

    ready_count = 0
    dup_hash_count = 0
    err_count = 0
    seen_hashes: Dict[str, str] = {
        str(v["audio_hash"]): k
        for k, v in items.items()
        if v.get("status") == "ready" and v.get("audio_hash")
    }

    if pending:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
            future_map = {
                executor.submit(_prepare_one_worker, raw_file, staging_audio_dir, meta, allowed_tags, skip_api): (key, raw_file, meta)
                for key, raw_file, meta in pending
            }
            for idx, fut in enumerate(as_completed(future_map), start=1):
                key, raw_file, meta = future_map[fut]
                try:
                    res = fut.result()
                except Exception as e:
                    res = {"status": "norm_error", "error": str(e)}

                if res.get("status") != "ready":
                    err_msg = res.get("error", "Erreur inconnue")
                    move_to_quarantine(raw_file, quarantine_dir, err_msg)
                    _cleanup_source_sidecar(raw_file)
                    items[key] = {"status": "error", "raw_file": raw_file, "error": err_msg, "updated_at": time.time()}
                    err_count += 1
                    click.secho(f"  [{idx}/{len(pending)}] ✖ {key} : {err_msg}", fg="red")
                    _save_manifest(staging_dir, manifest)
                    continue

                norm_file = res["norm_file"]
                audio_hash = res.get("audio_hash")

                # Doublon exact intra-lot ou contre la BDD
                dup_reason: Optional[str] = None
                probable_dup: Optional[dict] = None
                if audio_hash and audio_hash in seen_hashes:
                    dup_reason = f"Doublon intra-lot de {seen_hashes[audio_hash]}"
                elif conn is not None:
                    dup = find_duplicate_track(
                        conn=conn,
                        audio_hash=audio_hash,
                        artiste=meta.get("artiste", ""),
                        titre=meta.get("titre", ""),
                        duration_sec=float(res.get("duration") or meta.get("duration") or 0.0),
                        source_type=meta.get("source_type", "local"),
                        source_id=meta.get("source_id"),
                    )
                    if dup:
                        if dup[0] == "exact":
                            dup_reason = f"Doublon exact de '{dup[1]['artiste']} - {dup[1]['titre']}'"
                        else:
                            probable_dup = dup[1]

                if dup_reason:
                    if os.path.exists(norm_file):
                        os.remove(norm_file)
                    move_to_duplicates(raw_file, duplicates_dir, dup_reason)
                    _cleanup_source_sidecar(raw_file)
                    items[key] = {"status": "duplicate", "raw_file": raw_file, "reason": dup_reason, "updated_at": time.time()}
                    dup_hash_count += 1
                    click.secho(f"  [{idx}/{len(pending)}] ⚠ {key} -> {dup_reason}", fg="yellow")
                    _save_manifest(staging_dir, manifest)
                    continue

                if audio_hash:
                    seen_hashes[audio_hash] = key

                items[key] = {
                    "status": "ready",
                    "raw_file": raw_file,
                    "norm_file": norm_file,
                    "titre": meta.get("titre", "Inconnu"),
                    "artiste": meta.get("artiste", "Inconnu"),
                    "source_type": meta.get("source_type", "local"),
                    "source_id": meta.get("source_id"),
                    "duration": res["duration"],
                    "audio_hash": audio_hash,
                    "calculated_bpm": res["calculated_bpm"],
                    "key_result": res["key_result"],
                    "danceabilite": res["danceabilite"],
                    "descriptors": res["descriptors"],
                    "nationality": res["nationality"],
                    "annee": res["annee"],
                    "suggested_tags": res["suggested_tags"],
                    "suggested_energy": res["suggested_energy"],
                    "probable_duplicate": probable_dup,
                    "updated_at": time.time(),
                }
                ready_count += 1
                _save_manifest(staging_dir, manifest)
                click.secho(
                    f"  [{idx}/{len(pending)}] ✔ {meta.get('artiste')} - {meta.get('titre')} "
                    f"(BPM {res['calculated_bpm']}, E≈{res['suggested_energy'] or '?'}, "
                    f"tags={','.join(res['suggested_tags']) or '—'})",
                    fg="green",
                )

    if conn:
        conn.close()

    total_ready = sum(1 for v in items.values() if v.get("status") == "ready")
    click.secho("=" * 70, fg="green", bold=True)
    click.secho(
        f"✔ Pré-traitement terminé : +{ready_count} prêts ({total_ready} au total), "
        f"{dup_hash_count} doublons, {err_count} erreurs.",
        fg="green",
        bold=True,
    )
    click.secho("  Lancer la validation rapide : python3 ingestion/prepare_batch.py review", fg="cyan")


@cli.command("review")
@click.option("--staging-dir", default=DEFAULT_STAGING_DIR, show_default=True)
@click.option("--dest-dir", "-d", default=DEFAULT_DEST_DIR, show_default=True)
@click.option("--duplicates-dir", default=DEFAULT_DUPLICATES_DIR, show_default=True)
@click.option("--no-preview", is_flag=True, help="Désactiver la préécoute audio 5s.")
def review_cmd(staging_dir: str, dest_dir: str, duplicates_dir: str, no_preview: bool):
    """Phase 2 (rapide) : validation humaine des titres préparés dans manifest.json."""
    os.makedirs(dest_dir, exist_ok=True)
    os.makedirs(duplicates_dir, exist_ok=True)

    manifest = _load_manifest(staging_dir)
    items: Dict[str, dict] = manifest["items"]
    ready_keys = [k for k, v in items.items() if v.get("status") == "ready"]

    if not ready_keys:
        click.secho("ℹ Aucun titre en attente de validation dans le manifeste.", fg="yellow")
        return

    conn = get_db_connection()
    allowed_tags = fetch_allowed_tags(conn)
    allowed_tags_list = ", ".join(sorted(allowed_tags))
    last_nationality = "France"
    imported = 0

    click.secho("=" * 70, fg="cyan", bold=True)
    click.secho(f"🎧 VALIDATION RAPIDE ({len(ready_keys)} titre(s) prêt(s)) — [s] passer | [r] doublon/rejeter", fg="cyan", bold=True)
    click.secho("=" * 70, fg="cyan", bold=True)

    for idx, key in enumerate(ready_keys, start=1):
        item = items[key]
        norm_file = item.get("norm_file", "")
        raw_file = item.get("raw_file", "")
        if not norm_file or not os.path.exists(norm_file):
            click.secho(f"[{idx}/{len(ready_keys)}] ✖ Fichier normalisé introuvable pour {key}, ignoré.", fg="red")
            continue

        click.secho("\n" + "━" * 70, fg="cyan")
        click.secho(
            f"[{idx}/{len(ready_keys)}] {item.get('artiste')} — {item.get('titre')} "
            f"| {item.get('calculated_bpm')} BPM | "
            f"{(item.get('key_result') or {}).get('camelot', '?')} | {item.get('duration')}s",
            fg="cyan",
            bold=True,
        )
        if item.get("probable_duplicate"):
            pd = item["probable_duplicate"]
            click.secho(
                f"  ⚠ Doublon probable : '{pd['artiste']} - {pd['titre']}' ({pd['duration']}s, {pd['path']})",
                fg="yellow",
                bold=True,
            )

        preview_proc = None if no_preview else play_preview(norm_file, float(item.get("duration") or 0.0))
        try:
            action = click.prompt("  Action [Entrée=valider / s=passer / r=rejeter]", default="", show_default=False).strip().lower()
            if action in ("s", "skip"):
                continue
            if action in ("r", "reject"):
                os.remove(norm_file)
                if raw_file and os.path.exists(raw_file):
                    move_to_duplicates(raw_file, duplicates_dir, f"Rejeté lors de la review ({key})")
                    _cleanup_source_sidecar(raw_file)
                item["status"] = "rejected"
                item["updated_at"] = time.time()
                _save_manifest(staging_dir, manifest)
                click.secho("  → Écarté.", fg="yellow")
                continue

            # Énergie
            default_energy = str(item["suggested_energy"]) if item.get("suggested_energy") else None
            energy = None
            while energy is None:
                raw_e = click.prompt("  ⚡ Énergie (1-5)", default=default_energy, type=str).strip()
                if raw_e.isdigit() and 1 <= int(raw_e) <= 5:
                    energy = int(raw_e)
                else:
                    click.secho("    Erreur : saisir un entier entre 1 et 5.", fg="red")

            # Nationalité
            default_nat = item.get("nationality") or last_nationality
            nationality = click.prompt("  🌍 Nationalité", default=default_nat, type=str).strip()
            if nationality:
                last_nationality = nationality

            # Année
            default_year = str(item["annee"]) if item.get("annee") else ""
            raw_y = click.prompt("  📅 Année", default=default_year, type=str).strip()
            annee = int(raw_y) if (raw_y.isdigit() and 1900 <= int(raw_y) <= 2030) else None

            # Tags
            default_tags = ",".join(item.get("suggested_tags") or []) or None
            chosen_tags: List[str] = []
            while not chosen_tags:
                raw_t = click.prompt(
                    f"  🏷  Tags ({allowed_tags_list})\n  Tags",
                    default=default_tags,
                    type=str,
                ).strip()
                candidates = [t.strip().lower() for t in raw_t.split(",") if t.strip()]
                invalid = [t for t in candidates if t not in allowed_tags]
                if not candidates:
                    click.secho("    Erreur : au moins 1 tag requis.", fg="red")
                elif invalid:
                    click.secho(f"    ✖ Tags invalides : {', '.join(invalid)}", fg="red")
                else:
                    chosen_tags = candidates
        finally:
            stop_preview(preview_proc)

        safe_artist = sanitize_filename(item.get("artiste", "inconnu"))
        safe_title = sanitize_filename(item.get("titre", "titre"))
        base_name = f"{safe_artist}_{safe_title}"
        insert_fn = _build_insert_fn(item, nationality, energy, annee, chosen_tags)
        ok = _save_and_commit_audio(
            norm_file=norm_file,
            raw_file=raw_file,
            dest_dir=dest_dir,
            base_name=base_name,
            duration_sec=float(item.get("duration") or 0.0),
            docker_dir=DOCKER_MUSIC_DIR,
            insert_fn=insert_fn,
            conn=conn,
        )
        if ok:
            item["status"] = "imported"
            item["updated_at"] = time.time()
            _save_manifest(staging_dir, manifest)
            imported += 1

    if conn:
        conn.close()

    click.secho("=" * 70, fg="green", bold=True)
    click.secho(f"✔ Session terminée : {imported} morceau(x) inséré(s) en production.", fg="green", bold=True)


if __name__ == "__main__":
    cli()