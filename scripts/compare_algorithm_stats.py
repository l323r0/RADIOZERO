#!/usr/bin/env python3
"""Compare les rapports d'un lot de simulations issues d'un même instantané."""

import argparse
from collections import Counter
import html
import json
from pathlib import Path
import statistics
import sys


def longest_repeated_sequence(records):
    ids = [record["id"] for record in records]
    next_row = [0] * (len(ids) + 1)
    best_length = 0
    best_positions = []
    for i in range(len(ids) - 1, -1, -1):
        row = [0] * (len(ids) + 1)
        for j in range(i + 1, len(ids)):
            if ids[i] == ids[j]:
                row[j] = next_row[j + 1] + 1
                length = min(row[j], j - i)
                if length > best_length:
                    best_length = length
                    best_positions = [i + 1, j + 1]
        next_row = row
    return {"longueur": best_length, "positions": best_positions}


def summarize_run(report, report_link):
    records = report["programmation"]
    if not records or len(records) != report["meta"]["nombre_titres"]:
        raise ValueError("Nombre de titres invalide.")
    tags = {item["tag"]: item for item in report["tags"]}
    counts = Counter(tag for record in records for tag in record["tags"])
    shares = Counter()
    streaks = Counter()
    max_streaks = Counter()
    for record in records:
        eligible = record["candidats_eligibles"]
        eligible_tags = record["tags_candidats_eligibles"]
        if not isinstance(eligible, int) or eligible < 1:
            raise ValueError("Nombre de candidats éligibles invalide.")
        if any(not isinstance(n, int) or n < 0 or n > eligible for n in eligible_tags.values()):
            raise ValueError("Comptage des tags éligibles invalide.")
        if not set(eligible_tags).issubset(tags) or not set(record["tags"]).issubset(tags):
            raise ValueError("Tag absent du catalogue.")
        for tag in tags:
            shares[tag] += eligible_tags.get(tag, 0) / eligible
            streaks[tag] = streaks[tag] + 1 if tag in record["tags"] else 0
            max_streaks[tag] = max(max_streaks[tag], streaks[tag])

    matches = [
        record["match_precedent"] for record in records
        if record["match_precedent"] is not None
    ]
    fallback_counts = Counter(str(record["fallback"]) for record in records)
    if dict(fallback_counts) != report["fallbacks"]:
        raise ValueError("Comptage des replis incohérent.")
    tags_result = {
        tag: {
            "catalogue_pct": item["catalogue_pct"],
            "selection_pct": 100 * counts[tag] / len(records),
            "eligibles_pct": 100 * shares[tag] / len(records),
            "serie_max": max_streaks[tag],
        }
        for tag, item in tags.items()
    }
    longest_tag = max(tags_result, key=lambda tag: (tags_result[tag]["serie_max"], tag)) if tags_result else None
    return {
        "seed": report["meta"]["seed"],
        "rapport": report_link,
        "titres": len(records),
        "titres_uniques": report["repetitions_titres"]["uniques"],
        "catalogue_utilise_pct": 100 * report["repetitions_titres"]["uniques"] / report["meta"]["catalogue_titres"],
        "repetitions_titres": report["repetitions_titres"]["repetitions"],
        "artistes_uniques": report["repetitions_artistes"]["uniques"],
        "repetitions_artistes": report["repetitions_artistes"]["repetitions"],
        "artistes_inconnus": sum(
            not str(record["artiste"] or "").strip()
            or str(record["artiste"]).strip().lower() == "inconnu"
            for record in records
        ),
        "match_median": statistics.median(matches) if matches else None,
        "match_min": min(matches) if matches else None,
        "replis": dict(sorted(fallback_counts.items())),
        "hard_cuts": report["hard_cuts"],
        "longue_serie_tag": longest_tag,
        "longue_serie_titres": max_streaks[longest_tag] if longest_tag else 0,
        "sequences_repetees": {
            length: len(sequences)
            for length, sequences in report["sequences_repetees"].items()
        },
        "plus_longue_sequence_repetee": longest_repeated_sequence(records),
        "tags": tags_result,
    }


def compare_reports(reports):
    if not reports:
        raise ValueError("Aucun rapport trouvé.")
    first = reports[0][0]
    snapshot_id = first["meta"]["instantane_id"]
    if not snapshot_id:
        raise ValueError("Les rapports doivent contenir un identifiant d'instantané.")
    reference = {
        item["tag"]: (item["catalogue_nombre"], item["catalogue_pct"])
        for item in first["tags"]
    }
    runs = []
    for report, link in reports:
        if report["meta"]["instantane_id"] != snapshot_id:
            raise ValueError("Les rapports proviennent d'instantanés différents.")
        if report["meta"]["nombre_titres"] != first["meta"]["nombre_titres"]:
            raise ValueError("Les simulations n'ont pas la même longueur.")
        catalog = {
            item["tag"]: (item["catalogue_nombre"], item["catalogue_pct"])
            for item in report["tags"]
        }
        if catalog != reference or report["meta"]["catalogue_titres"] != first["meta"]["catalogue_titres"]:
            raise ValueError("Les catalogues des rapports diffèrent.")
        runs.append(summarize_run(report, link))
    runs.sort(key=lambda run: run["seed"])
    if len({run["seed"] for run in runs}) != len(runs):
        raise ValueError("Plusieurs rapports utilisent la même graine.")

    tag_summary = []
    for tag in sorted(reference):
        values = [run["tags"][tag] for run in runs]
        selected = [value["selection_pct"] for value in values]
        eligible = [value["eligibles_pct"] for value in values]
        streaks = [value["serie_max"] for value in values]
        tag_summary.append({
            "tag": tag,
            "catalogue_pct": reference[tag][1],
            "eligibles_pct_moyen": statistics.mean(eligible),
            "selection_pct_moyen": statistics.mean(selected),
            "selection_pct_min": min(selected),
            "selection_pct_max": max(selected),
            "ecart_selection_eligibles_points": statistics.mean(selected) - statistics.mean(eligible),
            "serie_max_mediane": statistics.median(streaks),
            "serie_max_absolue": max(streaks),
        })
    tag_summary.sort(key=lambda item: (-abs(item["ecart_selection_eligibles_points"]), item["tag"]))
    return {
        "meta": {
            "simulations": len(runs),
            "titres_par_simulation": first["meta"]["nombre_titres"],
            "catalogue_titres": first["meta"]["catalogue_titres"],
            "debut_utc": first["meta"]["debut_utc"],
            "instantane_id": snapshot_id,
        },
        "tags": tag_summary,
        "simulations": runs,
    }


def render_html(comparison):
    def esc(value):
        return html.escape(str(value), quote=True)

    def pct(value):
        return f"{value:.2f} %"

    def table(headers, rows):
        head = "".join(f"<th>{esc(header)}</th>" for header in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{esc(value)}</td>" for value in row) + "</tr>"
            for row in rows
        )
        return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"

    meta = comparison["meta"]
    run_rows = []
    detail_rows = []
    for run in comparison["simulations"]:
        run_rows.append((
            run["seed"], f'{run["titres_uniques"]} ({pct(run["catalogue_utilise_pct"])})',
            run["repetitions_titres"], run["artistes_uniques"], run["repetitions_artistes"],
            run["artistes_inconnus"], f'{run["match_median"]:.3f}' if run["match_median"] is not None else "—",
            f'{run["match_min"]:.3f}' if run["match_min"] is not None else "—",
            ", ".join(f'{key}: {value}' for key, value in run["replis"].items()),
            run["hard_cuts"], f'{run["longue_serie_tag"]} : {run["longue_serie_titres"]}',
            ", ".join(f'{key}: {value}' for key, value in run["sequences_repetees"].items()),
            f'{run["plus_longue_sequence_repetee"]["longueur"]} ({", ".join(map(str, run["plus_longue_sequence_repetee"]["positions"])) or "—"})',
        ))
        for tag, values in sorted(run["tags"].items()):
            detail_rows.append((
                run["seed"], tag, pct(values["catalogue_pct"]), pct(values["eligibles_pct"]),
                pct(values["selection_pct"]),
                f'{values["selection_pct"] - values["eligibles_pct"]:+.2f}',
                values["serie_max"],
            ))
    tag_rows = [
        (
            item["tag"], pct(item["catalogue_pct"]), pct(item["eligibles_pct_moyen"]),
            pct(item["selection_pct_moyen"]),
            f'{item["ecart_selection_eligibles_points"]:+.2f}',
            f'{pct(item["selection_pct_min"])} – {pct(item["selection_pct_max"])}',
            item["serie_max_mediane"], item["serie_max_absolue"],
        )
        for item in comparison["tags"]
    ]
    report_links = " · ".join(
        f'<a href="{esc(run["rapport"])}">Graine {esc(run["seed"])}</a>'
        for run in comparison["simulations"]
    )
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Comparaison des simulations</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:1400px;margin:2rem auto;padding:0 1rem;color:#172033;background:#f5f7fb}}section{{background:white;border:1px solid #dce2ed;border-radius:8px;padding:1rem;margin:1rem 0}}.scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}th,td{{padding:.4rem .6rem;border-bottom:1px solid #e4e9f1;text-align:left;white-space:nowrap}}th{{background:#f2f5fa}}.note{{color:#526179}}</style>
</head><body>
<h1>Comparaison des simulations</h1>
<p>{meta["simulations"]} simulations de {meta["titres_par_simulation"]} titres ; catalogue : {meta["catalogue_titres"]} titres ; début UTC : {esc(meta["debut_utc"])}.</p>
<p class="note">Sans votes ni créneaux. Chaque décision pèse autant dans la moyenne des tags éligibles : nombre de candidats portant le tag divisé par le nombre de candidats éligibles. Les filtres appliqués correspondent au niveau de repli utilisé, avant vérification JIT des fichiers. Les tags peuvent se cumuler. Ces écarts ne prouvent pas à eux seuls une causalité.</p>
<section><h2>Simulations</h2><p class="note">Couverture : titres différents / catalogue. Artistes inconnus exclus des répétitions d'artistes. Replis : niveau et nombre. Séquences : longueur et nombre de séquences distinctes répétées, chevauchements inclus. La plus longue séquence indique sa longueur et les positions de deux occurrences sans chevauchement.</p>
{table(("Graine", "Titres uniques (couverture)", "Répétitions titres", "Artistes connus uniques", "Répétitions artistes", "Artistes inconnus", "Match médian", "Match min", "Replis", "Hard cuts", "Série max : tag", "Séquences répétées", "Plus longue séquence (positions)"), run_rows)}
<p>{report_links}</p></section>
<section><h2>Tags : synthèse des simulations</h2><p class="note">Les pourcentages catalogue et sélection portent sur les titres ; éligibles est une moyenne par décision. L'écart est en points de pourcentage. La plage décrit le minimum et le maximum observés parmi les graines.</p>
{table(("Tag", "Catalogue", "Éligibles moyen", "Sélection moyenne", "Écart sélection − éligibles", "Sélection min – max", "Série max médiane", "Série max absolue"), tag_rows)}</section>
<section><h2>Tags : détail par simulation</h2>
{table(("Graine", "Tag", "Catalogue", "Éligibles", "Sélection", "Écart en points", "Série max"), detail_rows)}</section>
</body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Dossier contenant les sous-dossiers de simulations")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    output_json = args.directory / "comparaison.json"
    output_html = args.directory / "comparaison.html"
    if not args.overwrite and (output_json.exists() or output_html.exists()):
        parser.error("Les fichiers de comparaison existent déjà ; utiliser --overwrite.")
    paths = sorted(args.directory.glob("graine-*/stats_on_current_algorithm.json"))
    reports = [
        (json.loads(path.read_text(encoding="utf-8")), path.parent.name + "/stats_on_current_algorithm.html")
        for path in paths
    ]
    if any(not (path.parent / "stats_on_current_algorithm.html").is_file() for path in paths):
        raise ValueError("Un rapport HTML individuel est manquant.")
    result = compare_reports(reports)
    output_json.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    output_html.write_text(render_html(result), encoding="utf-8")
    print(f'{len(reports)} simulations comparées : {output_html} ; {output_json}')


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        sys.exit(1)
