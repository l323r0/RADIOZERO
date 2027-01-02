#!/usr/bin/env python3
"""
Rattrapage des descripteurs de bordure manquants (centroid_in/out, onset_rate_in/out,
rms_edge_in/out, intro_cue_sec, intro_calme) via FFmpeg + numpy sur les pistes actives.
"""
import os
import subprocess
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT_DIR, "ingestion"))
from audio_processing import extract_edge_descriptors_ffmpeg  # noqa: E402

MUSIC_ROOT = os.environ.get(
    "MUSIC_ROOT",
    "/media/irigate-cits-rpi/+33652561140/RADIOZERO/music",
)


def fmt(val) -> str:
    if val is None:
        return "NULL"
    if val is True:
        return "TRUE"
    if val is False:
        return "FALSE"
    return str(float(val))


def main() -> None:
    rows_raw = subprocess.check_output(
        [
            "docker", "compose", "exec", "-T", "postgres",
            "psql", "-U", "radio_user", "-d", "radio_db", "-At", "-F", "|", "-c",
            "SELECT id, path, bpm, duration FROM tracks "
            "WHERE is_available AND (centroid_in IS NULL OR onset_rate_in IS NULL OR intro_cue_sec IS NULL) "
            "ORDER BY id;",
        ],
        cwd=ROOT_DIR,
        text=True,
    ).strip().splitlines()

    if not rows_raw:
        print("[Catchup] Aucun descripteur de bordure manquant.")
        return

    print(f"[Catchup] {len(rows_raw)} titre(s) à analyser...")
    sql_updates = []
    missing_files = 0
    for line in rows_raw:
        if not line.strip():
            continue
        tid_s, db_path, bpm_s, dur_s = line.split("|")
        rel = db_path.replace("/media/music/", "", 1)
        host_path = os.path.join(MUSIC_ROOT, rel)
        if not os.path.exists(host_path):
            missing_files += 1
            print(f"[Catchup] Fichier absent #{tid_s}: {host_path}")
            continue
        bpm = float(bpm_s) if bpm_s else None
        dur = float(dur_s) if dur_s else None
        desc = extract_edge_descriptors_ffmpeg(host_path, bpm_hint=bpm, duration_hint=dur)
        sql_updates.append(
            f"UPDATE tracks SET "
            f"rms_edge_in = COALESCE(rms_edge_in, {fmt(desc['rms_edge_in'])}), "
            f"rms_edge_out = COALESCE(rms_edge_out, {fmt(desc['rms_edge_out'])}), "
            f"onset_rate_in = COALESCE(onset_rate_in, {fmt(desc['onset_rate_in'])}), "
            f"onset_rate_out = COALESCE(onset_rate_out, {fmt(desc['onset_rate_out'])}), "
            f"centroid_in = COALESCE(centroid_in, {fmt(desc['centroid_in'])}), "
            f"centroid_out = COALESCE(centroid_out, {fmt(desc['centroid_out'])}), "
            f"intro_cue_sec = COALESCE(intro_cue_sec, {fmt(desc['intro_cue_sec'])}), "
            f"intro_calme = COALESCE(intro_calme, {fmt(desc['intro_calme'])}) "
            f"WHERE id = {int(tid_s)};"
        )

    if sql_updates:
        subprocess.run(
            [
                "docker", "compose", "exec", "-T", "postgres",
                "psql", "-U", "radio_user", "-d", "radio_db", "-v", "ON_ERROR_STOP=1",
            ],
            cwd=ROOT_DIR,
            input="\n".join(sql_updates),
            text=True,
            check=True,
        )
    print(f"[Catchup] Terminé : {len(sql_updates)} mis à jour, {missing_files} fichier(s) manquant(s).")


if __name__ == "__main__":
    main()
