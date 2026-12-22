#!/usr/bin/env python3
"""Teste un changement d'intention publique sans votes réels ni diffusion."""

import argparse
from datetime import datetime
import hashlib
import html
import json
from pathlib import Path
import statistics
import sys

from stats_on_current_algorithm import read_snapshot, simulate

PHASES = (
    ("Votes pop", "pop", 3.0),
    ("Votes techno", "techno", 3.0),
    ("Sans votes, repère techno", "techno", None),
)
PHASE_LENGTH = 100


def phase_summary(records, observed_tag):
    if not records:
        raise ValueError("Phase vide.")
    if any(record["candidats_eligibles"] < 1 for record in records):
        raise ValueError("Nombre de candidats éligibles invalide.")
    eligibility = [
        record["tags_candidats_eligibles"].get(observed_tag, 0)
        for record in records
    ]
    hits = [index + 1 for index, record in enumerate(records) if observed_tag in record["tags"]]
    available = [index + 1 for index, count in enumerate(eligibility) if count > 0]
    matches = [
        record["match_precedent"] for record in records
        if record["match_precedent"] is not None
    ]
    first_hit_minutes = None
    if hits:
        start = datetime.fromisoformat(records[0]["started_at"].replace("Z", "+00:00"))
        hit_time = datetime.fromisoformat(records[hits[0] - 1]["started_at"].replace("Z", "+00:00"))
        first_hit_minutes = (hit_time - start).total_seconds() / 60
    return {
        "titres": len(records),
        "tag_observe": observed_tag,
        "selections_tag": len(hits),
        "premier_titre_eligible": available[0] if available else None,
        "premiere_selection": hits[0] if hits else None,
        "premiere_selection_minutes": first_hit_minutes,
        "choix_avec_tag_eligible": len(available),
        "eligibles_tag_pct_moyen": 100 * statistics.mean(
            tag_count / record["candidats_eligibles"]
            for record, tag_count in zip(records, eligibility)
        ),
        "match_median": statistics.median(matches) if matches else None,
        "match_min": min(matches) if matches else None,
        "hard_cuts": sum(record["hard_cut"] for record in records),
        "replis_non_zero": sum(record["fallback"] != 0 for record in records),
    }


def phase_intentions():
    result = []
    for _, tag, energy in PHASES:
        intention = (energy, {tag}) if energy is not None else (None, set())
        result.extend([intention] * PHASE_LENGTH)
    return result


def analyze(snapshot, reports):
    snapshot_id = hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()
    if not reports:
        raise ValueError("Aucune simulation de référence trouvée.")
    seeds = set()
    runs = []
    for report in sorted(reports, key=lambda item: item["meta"]["seed"]):
        meta = report["meta"]
        seed = meta["seed"]
        if seed in seeds:
            raise ValueError("Graine répétée dans les rapports de référence.")
        seeds.add(seed)
        if meta["instantane_id"] != snapshot_id:
            raise ValueError("Rapport et instantané ne correspondent pas.")
        reference = report["programmation"]
        if len(reference) != len(PHASES) * PHASE_LENGTH or meta["nombre_titres"] != len(reference):
            raise ValueError("La référence doit contenir 300 titres par simulation.")
        if meta["contexte"] != "Sans votes ni créneaux ; durées des titres sans FX ni jingles.":
            raise ValueError("La référence doit être une simulation sans votes ni créneaux.")

        if not runs:
            tracks, current, history, start, availability = read_snapshot(snapshot)
            replay, missing = simulate(
                tracks, current, history, len(reference), seed, start, availability.__getitem__
            )
            if replay != reference or missing != meta["fichiers_absents_ecartes"]:
                raise ValueError("Le rejeu sans votes diffère de la référence ; vérifier le moteur.")

        tracks, current, history, start, availability = read_snapshot(snapshot)
        scenario, missing = simulate(
            tracks, current, history, len(reference), seed, start,
            availability.__getitem__, intentions=phase_intentions()
        )
        phases = []
        for index, (name, tag, energy) in enumerate(PHASES):
            start_index = index * PHASE_LENGTH
            end_index = start_index + PHASE_LENGTH
            phases.append({
                "nom": name,
                "objectif_actif": tag if energy is not None else None,
                "energie_votee": energy,
                "scenario": phase_summary(scenario[start_index:end_index], tag),
                "sans_votes": phase_summary(reference[start_index:end_index], tag),
            })
        runs.append({
            "seed": seed,
            "phases": phases,
            "fichiers_absents_ecartes": missing,
            "programmation_scenario": scenario,
        })

    return {
        "meta": {
            "instantane_id": snapshot_id,
            "simulations": len(runs),
            "titres_par_simulation": len(PHASES) * PHASE_LENGTH,
            "catalogue_titres": len(snapshot["catalogue"]),
            "hypothese": (
                "Intentions consolidées fictives à chaque choix : 100 pop et énergie 3, "
                "100 techno et énergie 3, puis 100 sans votes. Aucun créneau."
            ),
        },
        "simulations": runs,
    }


def aggregate(result):
    rows = []
    for index, (name, tag, energy) in enumerate(PHASES):
        for label, key in (("Scénario", "scenario"), ("Sans votes", "sans_votes")):
            summaries = [run["phases"][index][key] for run in result["simulations"]]
            hits = [item["premiere_selection"] for item in summaries if item["premiere_selection"] is not None]
            matches = [item["match_median"] for item in summaries if item["match_median"] is not None]
            rows.append({
                "phase": name,
                "tag_observe": tag,
                "groupe": label,
                "simulations": len(summaries),
                "selections_tag_moyenne": statistics.mean(item["selections_tag"] for item in summaries),
                "selections_tag_min": min(item["selections_tag"] for item in summaries),
                "selections_tag_max": max(item["selections_tag"] for item in summaries),
                "choix_tag_eligible_moyen": statistics.mean(item["choix_avec_tag_eligible"] for item in summaries),
                "eligibles_tag_pct_moyen": statistics.mean(item["eligibles_tag_pct_moyen"] for item in summaries),
                "objectif_atteint_simulations": len(hits),
                "premiere_selection_mediane_atteints": statistics.median(hits) if hits else None,
                "match_median_des_medianes": statistics.median(matches) if matches else None,
                "hard_cuts_total": sum(item["hard_cuts"] for item in summaries),
                "replis_non_zero_total": sum(item["replis_non_zero"] for item in summaries),
            })
    return rows


def render_html(result):
    def esc(value):
        return html.escape(str(value), quote=True)

    def num(value, digits=1):
        return "—" if value is None else f"{value:.{digits}f}"

    def table(headers, rows):
        head = "".join(f"<th>{esc(header)}</th>" for header in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{esc(value)}</td>" for value in row) + "</tr>"
            for row in rows
        )
        return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"

    summary_rows = []
    for row in result["synthese"]:
        summary_rows.append((
            row["phase"], row["groupe"], num(row["selections_tag_moyenne"]),
            f'{row["selections_tag_min"]} – {row["selections_tag_max"]}',
            num(row["choix_tag_eligible_moyen"]), num(row["eligibles_tag_pct_moyen"]),
            f'{row["objectif_atteint_simulations"]}/{row["simulations"]}',
            num(row["premiere_selection_mediane_atteints"]),
            num(row["match_median_des_medianes"], 3),
            row["hard_cuts_total"], row["replis_non_zero_total"],
        ))
    detail_rows = []
    for run in result["simulations"]:
        for phase in run["phases"]:
            for label, key in (("Scénario", "scenario"), ("Sans votes", "sans_votes")):
                item = phase[key]
                detail_rows.append((
                    run["seed"], phase["nom"], label, item["selections_tag"],
                    item["premier_titre_eligible"] if item["premier_titre_eligible"] is not None else "—",
                    item["premiere_selection"] if item["premiere_selection"] is not None else "non atteint",
                    num(item["premiere_selection_minutes"]), item["choix_avec_tag_eligible"],
                    num(item["eligibles_tag_pct_moyen"]), num(item["match_median"], 3),
                    item["hard_cuts"], item["replis_non_zero"],
                ))
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Test du cap public</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:1400px;margin:2rem auto;padding:0 1rem;color:#172033;background:#f5f7fb}}section{{background:white;border:1px solid #dce2ed;border-radius:8px;padding:1rem;margin:1rem 0}}.scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}th,td{{padding:.4rem .6rem;border-bottom:1px solid #e4e9f1;text-align:left;white-space:nowrap}}th{{background:#f2f5fa}}.note{{color:#526179}}</style>
</head><body>
<h1>Test du cap public</h1>
<p>{result["meta"]["simulations"]} simulations de 300 titres, catalogue figé de {result["meta"]["catalogue_titres"]} titres. {esc(result["meta"]["hypothese"])}</p>
<p class="note">Les intentions sont injectées directement dans le moteur, sans API de votes ni votes réels. L'énergie votée 3 accompagne chaque tag : leurs effets ne sont pas séparés. En phase 3, techno est seulement un repère observé, pas un objectif actif. Pas de créneau ni de diffusion audio.</p>
<p class="note">Chaque phase compte 100 choix. Le premier choix est numéroté 1 ; « non atteint » signifie aucune sélection dans la phase. Les médianes de délai portent uniquement sur les simulations où le tag a été sélectionné. Les éligibles sont calculés avant vérification JIT. Les trajectoires peuvent diverger : après la première phase, les deux groupes n'ont pas forcément les mêmes candidats ni le même historique. Les écarts ne prouvent pas à eux seuls leur cause.</p>
<section><h2>Synthèse</h2>
{table(("Phase", "Groupe", "Titres avec tag : moyenne / 100", "Min – max", "Choix avec tag éligible : moyenne / 100", "Candidats éligibles avec tag : moyenne %", "Tag observé sélectionné", "Premier choix médian si atteint", "Match : médiane des médianes", "Hard cuts", "Replis non nuls"), summary_rows)}</section>
<section><h2>Détail par simulation</h2>
{table(("Graine", "Phase", "Groupe", "Titres avec tag / 100", "Premier choix éligible", "Premier choix sélectionné", "Minutes jusqu'au premier", "Choix avec tag éligible", "Candidats éligibles avec tag %", "Match médian", "Hard cuts", "Replis non nuls"), detail_rows)}</section>
</body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Dossier de référence contenant les graines")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    json_path = args.directory / "direction-public.json"
    html_path = args.directory / "direction-public.html"
    if not args.overwrite and (json_path.exists() or html_path.exists()):
        parser.error("Les fichiers de résultat existent déjà ; utiliser --overwrite.")
    snapshot = json.loads(
        (args.directory / "stats_on_current_algorithm_snapshot.json").read_text(encoding="utf-8")
    )
    paths = sorted(args.directory.glob("graine-*/stats_on_current_algorithm.json"))
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    result = analyze(snapshot, reports)
    result["synthese"] = aggregate(result)
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    html_path.write_text(render_html(result), encoding="utf-8")
    print(f'{result["meta"]["simulations"]} simulations comparées : {html_path} ; {json_path}')


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        sys.exit(1)
