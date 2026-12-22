#!/usr/bin/env python3
"""Analyse les transitions simulées sans lire ni diffuser les fichiers audio."""

import argparse
from collections import Counter
import hashlib
import html
import json
import math
from pathlib import Path
import statistics
import sys
from types import SimpleNamespace

from app.services.match_matrix import (
    KEY_STRENGTH_MIN, MatchMatrix, _parse_camelot, compat_camelot,
)
from compare_algorithm_stats import longest_repeated_sequence


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def transition_features(previous, current):
    bpm_a, bpm_b = previous.bpm, current.bpm
    if (
        isinstance(bpm_a, (int, float)) and isinstance(bpm_b, (int, float))
        and math.isfinite(bpm_a) and math.isfinite(bpm_b) and bpm_a > 0 and bpm_b > 0
    ):
        bpm_absolute = abs(bpm_a - bpm_b)
        bpm_relative = min(abs(bpm_a * ratio - bpm_b) / bpm_b for ratio in (1.0, 2.0, 0.5))
    else:
        bpm_absolute = bpm_relative = None

    strengths = (previous.key_strength, current.key_strength)
    reliable = all(
        isinstance(value, (int, float)) and math.isfinite(value) and value > KEY_STRENGTH_MIN
        for value in strengths
    ) and _parse_camelot(previous.camelot) is not None and _parse_camelot(current.camelot) is not None
    return {
        "ecart_bpm": bpm_absolute,
        "ecart_bpm_relatif": bpm_relative,
        "compatibilite_tonale": compat_camelot(previous, current) if reliable else None,
    }


def summarize(transitions):
    matches = [item["match"] for item in transitions]
    bpms = [item["ecart_bpm"] for item in transitions if item["ecart_bpm"] is not None]
    relative = [
        item["ecart_bpm_relatif"] for item in transitions
        if item["ecart_bpm_relatif"] is not None
    ]
    keys = [item["compatibilite_tonale"] for item in transitions if item["compatibilite_tonale"] is not None]
    return {
        "transitions": len(transitions),
        "match_median": statistics.median(matches) if matches else None,
        "match_min": min(matches) if matches else None,
        "match_p10": percentile(matches, 0.1),
        "bpm_disponibles": len(bpms),
        "ecart_bpm_median": statistics.median(bpms) if bpms else None,
        "ecart_bpm_p90": percentile(bpms, 0.9),
        "ecart_bpm_relatif_median_pct": 100 * statistics.median(relative) if relative else None,
        "ecart_bpm_relatif_p90_pct": 100 * percentile(relative, 0.9) if relative else None,
        "tonalites_fiables": len(keys),
        "tonalites_scores": dict(sorted(Counter(f"{score:.2f}" for score in keys).items())),
    }


def analyze(snapshot, reports):
    snapshot_id = hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()
    tracks = [SimpleNamespace(**track) for track in snapshot["catalogue"]]
    by_id = {track.id: track for track in tracks}
    if len(by_id) != len(tracks):
        raise ValueError("Identifiants de titres dupliqués dans l'instantané.")
    current_data = snapshot["titre_courant"]
    initial = SimpleNamespace(**current_data) if current_data is not None else None
    matrix_tracks = list(tracks)
    if initial is not None and initial.id not in by_id:
        matrix_tracks.append(initial)
    matrix = MatchMatrix()
    matrix.build(matrix_tracks)

    runs = []
    all_transitions = []
    seeds = set()
    for report in reports:
        meta = report["meta"]
        if meta["instantane_id"] != snapshot_id:
            raise ValueError("Rapport et instantané ne correspondent pas.")
        if meta["seed"] in seeds:
            raise ValueError("Graine répétée dans les rapports.")
        seeds.add(meta["seed"])
        records = report["programmation"]
        if len(records) != meta["nombre_titres"] or meta["catalogue_titres"] != len(tracks):
            raise ValueError("Taille de simulation ou de catalogue incohérente.")
        previous = initial
        transitions = []
        for record in records:
            current = by_id[record["id"]]
            if previous is None:
                if record["match_precedent"] is not None:
                    raise ValueError("Match présent sans titre précédent.")
            else:
                match = matrix.get(previous.id, current.id)
                if record["match_precedent"] is None or not math.isclose(
                    match, record["match_precedent"], rel_tol=0.0, abs_tol=1e-6
                ):
                    raise ValueError("Match différent : vérifier la version du moteur et l'instantané.")
                transitions.append({
                    "seed": meta["seed"],
                    "position": record["position"],
                    "precedent_id": previous.id,
                    "precedent_titre": previous.titre,
                    "precedent_artiste": previous.artiste,
                    "titre_id": current.id,
                    "titre": current.titre,
                    "artiste": current.artiste,
                    "match": match,
                    **transition_features(previous, current),
                })
            previous = current
        runs.append({
            "seed": meta["seed"],
            "resume": summarize(transitions),
            "plus_longue_sequence_repetee": longest_repeated_sequence(records),
            "transitions": transitions,
        })
        all_transitions.extend(transitions)
    if not runs:
        raise ValueError("Aucune simulation trouvée.")
    runs.sort(key=lambda run: run["seed"])

    distinct = {}
    for transition in all_transitions:
        pair = (transition["precedent_id"], transition["titre_id"])
        distinct.setdefault(pair, transition)
    ordered = sorted(distinct.values(), key=lambda item: (item["match"], item["precedent_id"], item["titre_id"]))
    return {
        "meta": {
            "instantane_id": snapshot_id,
            "simulations": len(runs),
            "catalogue_titres": len(tracks),
            "seuil_fiabilite_tonale": KEY_STRENGTH_MIN,
        },
        "resume": summarize(all_transitions),
        "simulations": runs,
        "exemples_match_faible": ordered[:5],
        "exemples_match_eleve": list(reversed(ordered[-5:])),
    }


def render_html(result):
    def esc(value):
        return html.escape(str(value), quote=True)

    def number(value, digits=2):
        return "—" if value is None else f"{value:.{digits}f}"

    def table(headers, rows):
        head = "".join(f"<th>{esc(header)}</th>" for header in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{esc(value)}</td>" for value in row) + "</tr>"
            for row in rows
        )
        return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"

    def row(seed, data, sequence):
        return (
            seed, data["transitions"], number(data["match_median"], 3), number(data["match_p10"], 3),
            number(data["match_min"], 3), data["bpm_disponibles"], number(data["ecart_bpm_median"]),
            number(data["ecart_bpm_p90"]), number(data["ecart_bpm_relatif_median_pct"]),
            number(data["ecart_bpm_relatif_p90_pct"]), data["tonalites_fiables"],
            ", ".join(f"{key}: {value}" for key, value in data["tonalites_scores"].items()) or "—",
            f'{sequence["longueur"]} ({", ".join(map(str, sequence["positions"])) or "—"})',
        )

    def examples(items):
        return [
            (
                item["seed"], item["position"],
                f'{item["precedent_titre"]} — {item["precedent_artiste"]}',
                f'{item["titre"]} — {item["artiste"]}',
                number(item["match"], 3), number(item["ecart_bpm"]),
                number(item["compatibilite_tonale"]),
            )
            for item in items
        ]

    headers = (
        "Graine", "Transitions", "Match médian", "Match P10", "Match min",
        "BPM utilisables", "Δ BPM médian", "Δ BPM P90", "Δ relatif médian %",
        "Δ relatif P90 %", "Tonalités fiables", "Scores tonals : nombre",
        "Séquence répétée max (positions)",
    )
    run_rows = [
        row(run["seed"], run["resume"], run["plus_longue_sequence_repetee"])
        for run in result["simulations"]
    ]
    example_headers = ("Graine", "Position", "Précédent", "Suivant", "Match", "Δ BPM", "Score tonal")
    total = result["resume"]
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Test de cohérence des transitions</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:1400px;margin:2rem auto;padding:0 1rem;color:#172033;background:#f5f7fb}}section{{background:white;border:1px solid #dce2ed;border-radius:8px;padding:1rem;margin:1rem 0}}.scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}th,td{{padding:.4rem .6rem;border-bottom:1px solid #e4e9f1;text-align:left;white-space:nowrap}}th{{background:#f2f5fa}}.note{{color:#526179}}</style>
</head><body>
<h1>Test de cohérence des transitions</h1>
<p>{result["meta"]["simulations"]} simulations, {total["transitions"]} transitions, {result["meta"]["catalogue_titres"]} titres dans le catalogue. Sans votes ni créneaux.</p>
<p class="note">Mesures sur les métadonnées figées, sans lecture audio. Le match est l'indicateur du moteur, pas une mesure de qualité perçue. L'écart BPM relatif retient le meilleur rapport 1×, 2× ou 0,5×, avec le BPM suivant comme dénominateur, comme le moteur. P10 et P90 sont les 10e et 90e percentiles.</p>
<p class="note">Une tonalité est retenue si les deux codes Camelot sont valides et les deux fiabilités strictement supérieures à {result["meta"]["seuil_fiabilite_tonale"]}. Scores du moteur : 1,00 identique ; 0,90 même numéro et autre mode ; 0,85 adjacent même mode ; 0,60 à deux positions même mode ; 0,25 autres cas. Le score n'est pas une garantie auditive.</p>
<section><h2>Par simulation</h2><p class="note">Les deux positions de la séquence répétée désignent des occurrences sans chevauchement.</p>{table(headers, run_rows)}</section>
<section><h2>Synthèse des transitions</h2>
{table(("Transitions", "Match médian", "Match P10", "Match min", "BPM utilisables", "Δ BPM médian", "Δ BPM P90", "Δ relatif médian %", "Δ relatif P90 %", "Tonalités fiables", "Scores tonals : nombre"), [row("Ensemble", total, {"longueur": 0, "positions": []})[1:-1]])}</section>
<section><h2>Exemples pour préparer une écoute comparative</h2><p class="note">Cinq paires distinctes aux scores les plus bas puis les plus hauts, choisies selon le match calculé. Aucun audio n'a été écouté. Une écoute à l'aveugle nécessitera de mélanger les paires et de masquer leurs scores et groupes.</p>
<h3>Match faible</h3>{table(example_headers, examples(result["exemples_match_faible"]))}
<h3>Match élevé</h3>{table(example_headers, examples(result["exemples_match_eleve"]))}</section>
</body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Dossier contenant l'instantané et les simulations")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    output_json = args.directory / "coherence-transitions.json"
    output_html = args.directory / "coherence-transitions.html"
    if not args.overwrite and (output_json.exists() or output_html.exists()):
        parser.error("Les fichiers de résultat existent déjà ; utiliser --overwrite.")
    snapshot = json.loads(
        (args.directory / "stats_on_current_algorithm_snapshot.json").read_text(encoding="utf-8")
    )
    paths = sorted(args.directory.glob("graine-*/stats_on_current_algorithm.json"))
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    result = analyze(snapshot, reports)
    output_json.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    output_html.write_text(render_html(result), encoding="utf-8")
    print(f'{result["resume"]["transitions"]} transitions analysées : {output_html} ; {output_json}')


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        sys.exit(1)
