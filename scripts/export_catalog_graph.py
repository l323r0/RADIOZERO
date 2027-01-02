#!/usr/bin/env python3
"""
Exporte un graphe interactif (HTML autonome) des interactions entre les titres :
- Couche structurelle : MatchMatrix (liens forts Top-K / seuil)
- Couche vécue : transitions réelles issues de play_history
- Métriques : communautés (Label Propagation), ponts (Brandes betweenness), hubs et isolés.

Usage depuis l'hôte :
  docker compose exec -T backend python3 - --stdout < scripts/export_catalog_graph.py > catalog_graph.html
"""
import argparse
import asyncio
from collections import Counter, defaultdict, deque
import json
import random
import sys
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.track import PlayHistory, Track
from app.services.match_matrix import MatchMatrix


CLUSTER_PALETTE = [
    "#e02418",  # rouge radio-zero
    "#f4e4c1",  # crème
    "#4ecdc4",  # turquoise
    "#ffbe0b",  # or
    "#8338ec",  # violet
    "#fb5607",  # orange
    "#3a86ff",  # bleu
    "#06d6a0",  # vert menthe
    "#ff006e",  # magenta
    "#a8dadc",  # bleu clair
    "#ffd166",  # jaune doux
    "#c77dff",  # lavande
]


def _brandes_betweenness(nodes: List[int], adj: Dict[int, Set[int]]) -> Dict[int, float]:
    """Centralité d'intermédiarité exacte (Brandes) sur graphe non orienté."""
    cb: Dict[int, float] = {v: 0.0 for v in nodes}
    for s in nodes:
        stack: List[int] = []
        pred: Dict[int, List[int]] = {w: [] for w in nodes}
        sigma: Dict[int, int] = {w: 0 for w in nodes}
        sigma[s] = 1
        dist: Dict[int, int] = {w: -1 for w in nodes}
        dist[s] = 0
        q: deque[int] = deque([s])
        while q:
            v = q.popleft()
            stack.append(v)
            for w in adj[v]:
                if dist[w] < 0:
                    q.append(w)
                    dist[w] = dist[v] + 1
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    pred[w].append(v)
        delta: Dict[int, float] = {w: 0.0 for w in nodes}
        while stack:
            w = stack.pop()
            for v in pred[w]:
                if sigma[w] > 0:
                    delta[v] += (sigma[v] / sigma[w]) * (1.0 + delta[w])
            if w != s:
                cb[w] += delta[w]
    n = len(nodes)
    norm = 1.0 / ((n - 1) * (n - 2)) if n > 2 else 1.0
    return {v: round(val * norm, 6) for v, val in cb.items()}


def _label_propagation(
    nodes: List[int],
    weighted_adj: Dict[int, List[Tuple[int, float]]],
    seed: int = 42,
) -> Dict[int, int]:
    """Détection de communautés simple et déterministe par propagation de labels."""
    rng = random.Random(seed)
    labels = {v: v for v in nodes}
    order = list(nodes)
    for _ in range(25):
        rng.shuffle(order)
        changed = False
        for v in order:
            nbrs = weighted_adj.get(v)
            if not nbrs:
                continue
            scores: Dict[int, float] = defaultdict(float)
            for u, w in nbrs:
                scores[labels[u]] += w
            best_label = max(scores.items(), key=lambda kv: (kv[1], -kv[0]))[0]
            if best_label != labels[v]:
                labels[v] = best_label
                changed = True
        if not changed:
            break
    # Re-numérotation par taille décroissante
    counts = Counter(labels.values())
    remap = {lbl: idx for idx, (lbl, _) in enumerate(counts.most_common())}
    return {v: remap[lbl] for v, lbl in labels.items()}


def _merge_into_archipels(
    communities: Dict[int, int],
    tracks: List[Track],
    weighted_adj: Dict[int, List[Tuple[int, float]]],
    max_archipels: int = 10,
    min_size: int = 18,
) -> Dict[int, int]:
    """Regroupe les micro-clusters en ~8-10 grands archipels distincts et lisibles."""
    groups: Dict[int, Set[int]] = defaultdict(set)
    for tid, cid in communities.items():
        groups[cid].add(tid)

    track_tags: Dict[int, List[str]] = {
        int(t.id): [tg.strip().lower() for tg in (t.tags or "").split(",") if tg.strip()]
        for t in tracks
    }

    def dominant_tag(c_nodes: Set[int]) -> str:
        c = Counter()
        for tid in c_nodes:
            for tg in track_tags.get(tid, []):
                c[tg] += 1
        return c.most_common(1)[0][0] if c else ""

    def best_target(src_cid: int) -> Optional[int]:
        scores: Dict[int, float] = defaultdict(float)
        for u in groups[src_cid]:
            for v, w in weighted_adj.get(u, []):
                vc = communities[v]
                if vc != src_cid and vc in groups:
                    scores[vc] += w
        if not scores:
            return None
        return max(scores.items(), key=lambda kv: kv[1])[0]

    # 1) Fusionner les petits clusters (< min_size) vers leur voisin le plus fort
    changed = True
    while changed and len(groups) > max_archipels:
        changed = False
        small = sorted(
            [cid for cid, nodes in groups.items() if len(nodes) < min_size],
            key=lambda c: len(groups[c]),
        )
        for cid in small:
            if cid not in groups or len(groups) <= max_archipels:
                continue
            tgt = best_target(cid)
            if tgt is not None:
                for u in groups[cid]:
                    communities[u] = tgt
                    groups[tgt].add(u)
                del groups[cid]
                changed = True

    # 2) Fusionner les clusters partageant le même tag dominant jusqu'à <= max_archipels
    while len(groups) > max_archipels:
        by_dom: Dict[str, List[int]] = defaultdict(list)
        for cid, nodes in groups.items():
            by_dom[dominant_tag(nodes)].append(cid)
        merged_any = False
        for _tag, cids in sorted(by_dom.items(), key=lambda kv: len(kv[1]), reverse=True):
            if len(cids) < 2:
                continue
            cids.sort(key=lambda c: len(groups[c]), reverse=True)
            keep, drop = cids[0], cids[-1]
            for u in groups[drop]:
                communities[u] = keep
                groups[keep].add(u)
            del groups[drop]
            merged_any = True
            break
        if not merged_any:
            # Fusionner le plus petit cluster vers son meilleur voisin
            smallest = min(groups.keys(), key=lambda c: len(groups[c]))
            tgt = best_target(smallest)
            if tgt is None:
                break
            for u in groups[smallest]:
                communities[u] = tgt
                groups[tgt].add(u)
            del groups[smallest]

    counts = Counter(communities.values())
    remap = {lbl: idx for idx, (lbl, _) in enumerate(counts.most_common())}
    return {v: remap[lbl] for v, lbl in communities.items()}


def _build_html(payload: dict) -> str:
    data_json = json.dumps(payload, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Radio-Zero — Cartographie du Catalogue ({payload['stats']['total_tracks']} titres)</title>
  <link rel="stylesheet" href="/fonts/fonts.css" />
  <script src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
  <style>
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0; padding: 0; height: 100%; width: 100%;
      background: #000000; color: #f4e4c1;
      font-family: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      overflow: hidden;
    }}
    .layout {{
      display: grid;
      grid-template-columns: 1fr 370px;
      height: 100vh;
      width: 100vw;
    }}
    #graph-wrap {{
      position: relative;
      height: 100vh;
      min-height: 0;
      border-right: 1px solid rgba(244, 228, 193, 0.25);
    }}
    #network {{
      width: 100%;
      height: 100%;
    }}
    .toolbar {{
      position: absolute;
      top: 12px; left: 12px; right: 12px;
      display: flex; flex-direction: column; gap: 6px;
      background: rgba(0, 0, 0, 0.9);
      border: 1px solid rgba(244, 228, 193, 0.35);
      padding: 8px 10px;
      z-index: 10;
      font-size: 12px;
    }}
    .toolbar-row {{
      display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
    }}
    .toolbar-settings {{
      display: none;
      flex-wrap: wrap; gap: 10px; align-items: center;
      padding-top: 6px;
      border-top: 1px solid rgba(244, 228, 193, 0.18);
    }}
    .toolbar-settings.open {{
      display: flex;
    }}
    .toolbar label {{ display: flex; align-items: center; gap: 6px; }}
    .toolbar select, .toolbar input[type="text"], .toolbar button, .toolbar .back-link {{
      background: #0b0b0b; color: #f4e4c1;
      border: 1px solid rgba(244, 228, 193, 0.45);
      padding: 4px 8px; font-family: inherit; font-size: 12px;
      text-decoration: none;
    }}
    .toolbar .back-link {{
      border-color: #f4e4c1;
      font-weight: 700;
      letter-spacing: 0.06em;
    }}
    .toolbar .back-link:hover {{
      background: #f4e4c1;
      color: #000000;
    }}
    .side-tabs {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      border: 1px solid rgba(244, 228, 193, 0.35);
      margin: 10px 0 8px;
    }}
    .side-tab {{
      background: #050505;
      color: #f4e4c1;
      border: none;
      border-right: 1px solid rgba(244, 228, 193, 0.35);
      padding: 6px 4px;
      font-family: inherit;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      cursor: pointer;
    }}
    .side-tab:last-child {{ border-right: none; }}
    .side-tab.active {{
      background: #f4e4c1;
      color: #000000;
      font-weight: 700;
    }}
    .archipel-bar {{
      height: 3px;
      background: rgba(244, 228, 193, 0.15);
      margin-top: 4px;
    }}
    .archipel-bar > span {{
      display: block;
      height: 100%;
    }}
    @media (max-width: 768px) {{
      html, body {{
        overflow-y: auto;
        height: auto;
      }}
      .layout {{
        grid-template-columns: 1fr;
        height: auto;
      }}
      #graph-wrap {{
        height: 62vh;
        min-height: 360px;
        border-right: none;
        border-bottom: 1px solid rgba(244, 228, 193, 0.25);
      }}
      .sidebar {{
        height: auto;
        overflow-y: visible;
      }}
    }}
    .toolbar button {{ cursor: pointer; }}
    .toolbar button.active {{ background: #e02418; border-color: #e02418; color: #fff; }}
    .sidebar {{
      height: 100vh;
      overflow-y: auto;
      padding: 14px;
      font-size: 12px;
      line-height: 1.45;
      background: #050505;
    }}
    h1 {{
      margin: 0 0 8px; font-size: 15px; letter-spacing: 0.08em;
      color: #f4e4c1; text-transform: uppercase;
      border-bottom: 1px solid #e02418; padding-bottom: 6px;
    }}
    h2 {{
      margin: 14px 0 6px; font-size: 12px; letter-spacing: 0.06em;
      text-transform: uppercase; color: #e02418;
    }}
    .stat-grid {{
      display: grid; grid-template-columns: 1fr 1fr; gap: 6px;
      margin-bottom: 10px;
    }}
    .stat-box {{
      border: 1px solid rgba(244, 228, 193, 0.25);
      padding: 6px 8px;
    }}
    .stat-box strong {{ display: block; font-size: 15px; color: #fff; }}
    .list {{ list-style: none; margin: 0; padding: 0; }}
    .list li {{
      padding: 4px 6px;
      border-bottom: 1px solid rgba(244, 228, 193, 0.12);
      cursor: pointer;
    }}
    .list li:hover {{ background: rgba(244, 228, 193, 0.1); }}
    .muted {{ color: rgba(244, 228, 193, 0.65); font-size: 11px; }}
    .badge {{
      display: inline-block; padding: 1px 5px; font-size: 10px;
      border: 1px solid rgba(244, 228, 193, 0.35); margin-right: 4px;
    }}
    .detail-box {{
      border: 1px solid #f4e4c1;
      padding: 8px 10px;
      margin-bottom: 10px;
      background: #0c0c0c;
    }}
    .cluster-dot {{
      display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px;
    }}
  </style>
</head>
<body>
<div class="layout">
  <div id="graph-wrap">
    <div class="toolbar">
      <div class="toolbar-row">
        <a href="/" class="back-link">&larr; ANTENNE</a>
        <button id="btn-mode-macro" class="active">Archipels</button>
        <button id="btn-mode-match">Liens musicaux</button>
        <button id="btn-mode-history">Histoire jouée</button>
        <select id="tag-filter" aria-label="Filtrer par tag"><option value="">Tous les tags</option></select>
        <input id="search-input" type="text" placeholder="Rechercher..." />
        <button id="btn-reset">Reset</button>
        <button id="btn-toggle-settings">&#9881; Réglages</button>
      </div>
      <div id="toolbar-settings" class="toolbar-settings">
        <label>
          Seuil: <span id="thresh-val">0.72</span>
          <input id="thresh-slider" type="range" min="0.65" max="0.86" step="0.01" value="0.72" />
        </label>
        <label>
          Taille:
          <select id="size-metric">
            <option value="mixed">Mixte (Pont+Hub)</option>
            <option value="betweenness">Pont (Betweenness)</option>
            <option value="degree">Hub (Degré)</option>
            <option value="plays">Diffusions</option>
          </select>
        </label>
        <label title="Atténue le reste du graphe au clic sur un morceau">
          <input id="chk-focus" type="checkbox" checked /> Focus
        </label>
        <label title="Masque les transitions uniques pour épurer l'historique">
          <input id="chk-hist-min2" type="checkbox" checked /> Transitions &ge; 2
        </label>
        <button id="btn-physics">Physique ON/OFF</button>
      </div>
    </div>
    <div id="network"></div>
  </div>
  <aside class="sidebar">
    <h1>Cartographie Radio-Zero</h1>
    <div class="stat-grid">
      <div class="stat-box"><strong>{payload['stats']['total_tracks']}</strong>Titres actifs</div>
      <div class="stat-box"><strong>{payload['stats']['strong_edges']}</strong>Liens forts (&ge;0.72)</div>
      <div class="stat-box"><strong>{payload['stats']['clusters']}</strong>Archipels</div>
      <div class="stat-box"><strong>{payload['stats']['history_transitions']}</strong>Transitions vécues</div>
    </div>

    <div id="selected-panel" class="detail-box" style="display:none;"></div>

    <div class="side-tabs">
      <button class="side-tab active" data-tab="archipels">Archipels</button>
      <button class="side-tab" data-tab="bridges">Passerelles</button>
      <button class="side-tab" data-tab="isolated">Hors-piste</button>
    </div>

    <div id="pane-archipels" class="side-pane">
      <ul id="cluster-list" class="list"></ul>
    </div>
    <div id="pane-bridges" class="side-pane" style="display:none;">
      <h2>Top 10 Ponts (relient les univers)</h2>
      <ul id="bridge-list" class="list"></ul>
      <h2>Top 10 Hubs (les plus compatibles)</h2>
      <ul id="hub-list" class="list"></ul>
    </div>
    <div id="pane-isolated" class="side-pane" style="display:none;">
      <h2>Top 10 Titres hors-piste</h2>
      <ul id="isolated-list" class="list"></ul>
    </div>
  </aside>
</div>

<script>
const DATA = {data_json};
const nodeMap = new Map(DATA.nodes.map(n => [n.id, n]));
const keyNodeSet = new Set(DATA.key_node_ids || []);

const tagSelect = document.getElementById("tag-filter");
DATA.all_tags.forEach(t => {{
  const opt = document.createElement("option");
  opt.value = t; opt.textContent = t;
  tagSelect.appendChild(opt);
}});

let currentMode = "macro";
let currentThreshold = 0.72;
let currentTag = "";
let currentClusterId = null;
let currentSizeMetric = "mixed";
let selectedNodeId = null;
let physicsEnabled = true;

function computeNodeSize(n) {{
  if (currentSizeMetric === "betweenness") {{
    return Math.max(7, Math.min(38, 7 + n.betweenness * 420));
  }}
  if (currentSizeMetric === "degree") {{
    return Math.max(7, Math.min(38, 7 + n.degree * 0.65));
  }}
  if (currentSizeMetric === "plays") {{
    return Math.max(7, Math.min(38, 7 + Math.sqrt(n.play_count || 0) * 4.5));
  }}
  return Math.max(8, Math.min(34, 8 + n.betweenness * 260 + n.degree * 0.45));
}}

function buildTrackVisNodes() {{
  return DATA.nodes.map(n => ({{
    id: n.id,
    shape: "dot",
    label: keyNodeSet.has(n.id) ? n.short_label : "",
    title: `${{n.titre}} — ${{n.artiste}}\\nTags: ${{n.tags}}\\nBPM: ${{n.bpm || '?'}} | Camelot: ${{n.camelot || '?'}}\\nPont: ${{n.betweenness.toFixed(4)}} | Voisins(>=0.72): ${{n.degree}} | Diffusions: ${{n.play_count}}`,
    color: {{
      background: n.color,
      border: "#f4e4c1",
      highlight: {{ background: "#ffffff", border: "#e02418" }},
    }},
    size: computeNodeSize(n),
    font: {{ color: "#f4e4c1", size: 10 }},
  }}));
}}

const visNodes = new vis.DataSet(buildTrackVisNodes());
const visEdges = new vis.DataSet([]);

function nodeMatchesFilter(id) {{
  const n = nodeMap.get(id);
  if (!n) return false;
  if (currentTag && !n.tag_list.includes(currentTag)) return false;
  if (currentClusterId !== null && n.cluster !== currentClusterId) return false;
  return true;
}}

function rebuildGraph() {{
  if (currentMode === "macro") {{
    const macroNodes = DATA.clusters.map(c => ({{
      id: `cluster-${{c.id}}`,
      shape: "dot",
      label: `${{c.top_tags.slice(0, 2).join(" / ") || "groupe"}}\\n(${{c.count}})`,
      title: `Archipel #${{c.id + 1}} · ${{c.count}} titres (${{c.pct}}%)\\nTop tags: ${{c.top_tags.join(", ")}}`,
      color: {{
        background: c.color,
        border: "#f4e4c1",
        highlight: {{ background: "#ffffff", border: "#e02418" }},
      }},
      size: Math.max(18, Math.min(54, 14 + Math.sqrt(c.count) * 3.8)),
      font: {{ color: "#f4e4c1", size: 12, bold: true }},
    }}));
    const macroEdges = (DATA.cluster_edges || []).map(e => ({{
      id: `ce-${{e.from}}-${{e.to}}`,
      from: `cluster-${{e.from}}`,
      to: `cluster-${{e.to}}`,
      label: String(e.count),
      width: Math.max(1, Math.min(9, 0.8 + Math.log2(1 + e.count) * 1.4)),
      color: {{ color: "rgba(244, 228, 193, 0.35)", highlight: "#e02418" }},
      font: {{ color: "rgba(244, 228, 193, 0.7)", size: 9, strokeWidth: 0 }},
    }}));
    visNodes.clear();
    visNodes.add(macroNodes);
    visEdges.clear();
    visEdges.add(macroEdges);
    stabilizeAndFit(120);
    return;
  }}

  // S'assurer que les nœuds morceaux sont chargés si on vient du mode macro
  let reloadedTracks = false;
  if (visNodes.get(DATA.nodes[0]?.id) === null) {{
    visNodes.clear();
    visNodes.add(buildTrackVisNodes());
    reloadedTracks = true;
  }}

  const list = [];
  if (currentMode === "match") {{
    const seen = new Set();
    for (const e of DATA.match_edges) {{
      if (e.score < currentThreshold) continue;
      if ((currentTag || currentClusterId !== null) && !nodeMatchesFilter(e.from) && !nodeMatchesFilter(e.to)) continue;
      const key = e.from < e.to ? `${{e.from}}-${{e.to}}` : `${{e.to}}-${{e.from}}`;
      if (seen.has(key)) continue;
      seen.add(key);
      list.push({{
        id: key,
        from: e.from,
        to: e.to,
        width: 0.6 + (e.score - 0.65) * 10,
        color: {{ color: "rgba(244, 228, 193, 0.22)", highlight: "#e02418" }},
      }});
    }}
  }} else {{
    const minCount = document.getElementById("chk-hist-min2").checked ? 2 : 1;
    for (const e of DATA.history_edges) {{
      if (e.count < minCount) continue;
      if ((currentTag || currentClusterId !== null) && !nodeMatchesFilter(e.from) && !nodeMatchesFilter(e.to)) continue;
      list.push({{
        id: `h-${{e.from}}-${{e.to}}`,
        from: e.from,
        to: e.to,
        arrows: "to",
        width: Math.min(6, 1 + e.count * 1.2),
        color: {{ color: "rgba(224, 36, 24, 0.55)", highlight: "#ffffff" }},
      }});
    }}
  }}
  visEdges.clear();
  visEdges.add(list);
  applyNodeFilter();
  if (reloadedTracks) {{
    stabilizeAndFit(160);
  }}
}}

function applyNodeFilter() {{
  if (currentMode === "macro") return;
  const q = document.getElementById("search-input").value.trim().toLowerCase();
  const focusActive = document.getElementById("chk-focus").checked && selectedNodeId !== null;
  const scale = network ? network.getScale() : 1.0;

  let focusNeighbors = null;
  if (focusActive) {{
    focusNeighbors = new Set([selectedNodeId]);
    const edgeUpdates = [];
    for (const e of visEdges.get()) {{
      const connected = e.from === selectedNodeId || e.to === selectedNodeId;
      if (connected) {{
        focusNeighbors.add(e.from);
        focusNeighbors.add(e.to);
      }}
      edgeUpdates.push({{
        id: e.id,
        color: {{
          color: connected
            ? (currentMode === "history" ? "rgba(224, 36, 24, 0.9)" : "rgba(244, 228, 193, 0.72)")
            : "rgba(244, 228, 193, 0.03)",
          highlight: "#e02418",
        }},
      }});
    }}
    visEdges.update(edgeUpdates);
  }} else {{
    const baseColor = currentMode === "history" ? "rgba(224, 36, 24, 0.55)" : "rgba(244, 228, 193, 0.22)";
    visEdges.update(visEdges.get().map(e => ({{
      id: e.id,
      color: {{ color: baseColor, highlight: currentMode === "history" ? "#ffffff" : "#e02418" }},
    }})));
  }}

  const hasFilter = Boolean(currentTag || currentClusterId !== null || q);
  const connectedInHistory = new Set();
  if (currentMode === "history") {{
    for (const e of visEdges.get()) {{
      connectedInHistory.add(e.from);
      connectedInHistory.add(e.to);
    }}
  }}

  const updates = DATA.nodes.map(n => {{
    const matchFilter = nodeMatchesFilter(n.id);
    const matchSearch = !q || n.titre.toLowerCase().includes(q) || n.artiste.toLowerCase().includes(q);
    let visible = matchFilter && matchSearch;
    if (focusActive) {{
      visible = visible && focusNeighbors.has(n.id);
    }}
    const hiddenOrphan = currentMode === "history" && !q && !connectedInHistory.has(n.id);
    const showLabel = hiddenOrphan
      ? false
      : (focusActive ? visible : (hasFilter ? visible : (scale >= 1.15 || keyNodeSet.has(n.id))));

    return {{
      id: n.id,
      hidden: hiddenOrphan,
      size: computeNodeSize(n),
      label: showLabel ? n.short_label : "",
      opacity: visible ? 1.0 : (focusActive ? 0.06 : 0.1),
      font: {{ color: visible ? "#f4e4c1" : "rgba(244,228,193,0.12)", size: 10 }},
    }};
  }});
  visNodes.update(updates);
}}

const container = document.getElementById("network");
const network = new vis.Network(
  container,
  {{ nodes: visNodes, edges: visEdges }},
  {{
    physics: {{
      solver: "barnesHut",
      barnesHut: {{ gravitationalConstant: -4200, springLength: 115, springConstant: 0.025, damping: 0.25 }},
      stabilization: {{ iterations: 180 }},
    }},
    interaction: {{ hover: true, tooltipDelay: 120 }},
  }}
);

function stabilizeAndFit(iterations = 140) {{
  physicsEnabled = true;
  network.setOptions({{ physics: true }});
  network.once("stabilizationIterationsDone", () => {{
    physicsEnabled = false;
    network.setOptions({{ physics: false }});
    network.fit({{ animation: {{ duration: 250 }} }});
  }});
  network.stabilize(iterations);
}}

network.once("stabilizationIterationsDone", () => {{
  physicsEnabled = false;
  network.setOptions({{ physics: false }});
}});

network.on("zoom", () => {{
  if (currentMode !== "macro") applyNodeFilter();
}});

rebuildGraph();

function focusNode(id) {{
  if (currentMode === "macro") {{
    setMode("match");
  }}
  const n = nodeMap.get(id);
  if (!n) return;
  selectedNodeId = id;
  applyNodeFilter();
  network.selectNodes([id]);
  network.focus(id, {{ scale: 1.35, animation: {{ duration: 350 }} }});
  const panel = document.getElementById("selected-panel");
  const nbrs = DATA.match_edges
    .filter(e => e.from === id || e.to === id)
    .map(e => ({{ other: e.from === id ? e.to : e.from, score: e.score }}))
    .sort((a, b) => b.score - a.score)
    .slice(0, 10);

  const uniqueNbrs = [];
  const seen = new Set();
  for (const item of nbrs) {{
    if (seen.has(item.other)) continue;
    seen.add(item.other);
    uniqueNbrs.push(item);
  }}

  panel.style.display = "block";
  panel.innerHTML = `
    <div><span class="cluster-dot" style="background:${{n.color}}"></span><strong>${{n.titre}}</strong></div>
    <div class="muted">${{n.artiste}} · BPM ${{n.bpm || '?'}} · Camelot ${{n.camelot || '?'}}</div>
    <div style="margin:4px 0;"><span class="badge">${{n.tags}}</span></div>
    <div class="muted">Pont: ${{n.betweenness.toFixed(4)}} · Voisins(&ge;0.72): ${{n.degree}} · Diffusions: ${{n.play_count}}</div>
    <div style="margin-top:6px;"><strong>Top voisins MatchMatrix :</strong></div>
    <ul class="list" id="nbr-list"></ul>
  `;
  const ul = document.getElementById("nbr-list");
  uniqueNbrs.forEach(item => {{
    const o = nodeMap.get(item.other);
    if (!o) return;
    const li = document.createElement("li");
    li.innerHTML = `<strong>${{item.score.toFixed(3)}}</strong> · ${{o.titre}} <span class="muted">(${{o.tags}})</span>`;
    li.onclick = () => focusNode(o.id);
    ul.appendChild(li);
  }});
}}

network.on("click", params => {{
  if (!params.nodes.length) {{
    if (selectedNodeId !== null && currentMode !== "macro") {{
      selectedNodeId = null;
      applyNodeFilter();
    }}
    return;
  }}
  const clicked = params.nodes[0];
  if (currentMode === "macro" && typeof clicked === "string" && clicked.startsWith("cluster-")) {{
    const cid = parseInt(clicked.replace("cluster-", ""), 10);
    currentClusterId = cid;
    currentTag = "";
    tagSelect.value = "";
    selectedNodeId = null;
    setMode("match");
    network.fit({{ animation: {{ duration: 300 }} }});
    return;
  }}
  focusNode(clicked);
}});

function populateSidebarList(elId, items, formatter) {{
  const ul = document.getElementById(elId);
  items.forEach(item => {{
    const li = document.createElement("li");
    li.innerHTML = formatter(item);
    li.onclick = () => focusNode(item.id);
    ul.appendChild(li);
  }});
}}

const clusterUl = document.getElementById("cluster-list");
DATA.clusters.forEach(c => {{
  const li = document.createElement("li");
  li.innerHTML = `
    <div><span class="cluster-dot" style="background:${{c.color}}"></span><strong>${{c.count}} titres</strong> <span class="muted">(${{c.pct}}%) · ${{c.top_tags.join(", ")}}</span></div>
    <div class="archipel-bar"><span style="width:${{Math.max(4, c.pct)}}%;background:${{c.color}}"></span></div>
  `;
  li.onclick = () => {{
    currentClusterId = c.id;
    currentTag = "";
    tagSelect.value = "";
    selectedNodeId = null;
    if (currentMode === "macro") {{
      setMode("match");
    }} else {{
      rebuildGraph();
    }}
  }};
  clusterUl.appendChild(li);
}});

document.querySelectorAll(".side-tab").forEach(btn => {{
  btn.onclick = () => {{
    document.querySelectorAll(".side-tab").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    const target = btn.dataset.tab;
    document.getElementById("pane-archipels").style.display = target === "archipels" ? "block" : "none";
    document.getElementById("pane-bridges").style.display = target === "bridges" ? "block" : "none";
    document.getElementById("pane-isolated").style.display = target === "isolated" ? "block" : "none";
  }};
}});

document.getElementById("btn-toggle-settings").onclick = () => {{
  const el = document.getElementById("toolbar-settings");
  const open = el.classList.toggle("open");
  document.getElementById("btn-toggle-settings").classList.toggle("active", open);
}};
document.getElementById("chk-hist-min2").onchange = () => {{
  if (currentMode === "history") rebuildGraph();
}};

populateSidebarList("bridge-list", DATA.top_bridges, n =>
  `<span class="cluster-dot" style="background:${{n.color}}"></span><strong>${{n.titre}}</strong> <span class="muted">(${{n.tags}}) · ${{n.betweenness.toFixed(4)}}</span>`
);
populateSidebarList("hub-list", DATA.top_hubs, n =>
  `<span class="cluster-dot" style="background:${{n.color}}"></span><strong>${{n.titre}}</strong> <span class="muted">(${{n.tags}}) · ${{n.degree}} voisins</span>`
);
populateSidebarList("isolated-list", DATA.isolated, n =>
  `<span class="cluster-dot" style="background:${{n.color}}"></span><strong>${{n.titre}}</strong> <span class="muted">(${{n.tags}}) · max ${{n.max_score.toFixed(3)}}</span>`
);

function setMode(mode) {{
  currentMode = mode;
  document.getElementById("btn-mode-match").classList.toggle("active", mode === "match");
  document.getElementById("btn-mode-history").classList.toggle("active", mode === "history");
  document.getElementById("btn-mode-macro").classList.toggle("active", mode === "macro");
  rebuildGraph();
}}

document.getElementById("btn-mode-match").onclick = () => setMode("match");
document.getElementById("btn-mode-history").onclick = () => setMode("history");
document.getElementById("btn-mode-macro").onclick = () => {{
  selectedNodeId = null;
  setMode("macro");
  network.fit({{ animation: {{ duration: 300 }} }});
}};
document.getElementById("thresh-slider").oninput = e => {{
  currentThreshold = parseFloat(e.target.value);
  document.getElementById("thresh-val").textContent = currentThreshold.toFixed(2);
  rebuildGraph();
}};
document.getElementById("size-metric").onchange = e => {{
  currentSizeMetric = e.target.value;
  applyNodeFilter();
}};
document.getElementById("chk-focus").onchange = () => applyNodeFilter();
tagSelect.onchange = e => {{
  currentTag = e.target.value;
  currentClusterId = null;
  selectedNodeId = null;
  rebuildGraph();
}};
document.getElementById("search-input").oninput = () => {{
  if (currentMode === "macro" && document.getElementById("search-input").value.trim()) {{
    setMode("match");
  }} else {{
    applyNodeFilter();
  }}
}};
document.getElementById("btn-reset").onclick = () => {{
  currentTag = "";
  currentClusterId = null;
  selectedNodeId = null;
  tagSelect.value = "";
  document.getElementById("search-input").value = "";
  document.getElementById("selected-panel").style.display = "none";
  setMode("macro");
  network.fit({{ animation: {{ duration: 300 }} }});
}};
document.getElementById("btn-physics").onclick = () => {{
  physicsEnabled = !physicsEnabled;
  network.setOptions({{ physics: physicsEnabled }});
}};
</script>
</body>
</html>
"""


async def generate_graph(stdout_mode: bool, out_path: str) -> None:
    async with AsyncSessionLocal() as session:
        res_t = await session.execute(select(Track).where(Track.is_available == True))
        tracks = list(res_t.scalars().all())
        res_h = await session.execute(select(PlayHistory).order_by(PlayHistory.played_at.asc()))
        history = list(res_h.scalars().all())

    mm = MatchMatrix()
    mm.build(tracks)

    track_ids = [int(t.id) for t in tracks]
    track_id_set = set(track_ids)

    # Arêtes MatchMatrix : Top-8 par morceau avec score >= 0.65
    match_edges = []
    adj_strong: Dict[int, Set[int]] = {tid: set() for tid in track_ids}
    weighted_adj: Dict[int, List[Tuple[int, float]]] = {tid: [] for tid in track_ids}
    max_scores: Dict[int, float] = {}

    for tid in track_ids:
        neighbors = []
        for other_id in track_ids:
            if other_id == tid:
                continue
            sc = float(mm.get(tid, other_id))
            neighbors.append((other_id, sc))
        neighbors.sort(key=lambda x: x[1], reverse=True)
        max_scores[tid] = neighbors[0][1] if neighbors else 0.0

        for other_id, sc in neighbors[:8]:
            if sc >= 0.65:
                match_edges.append({"from": tid, "to": other_id, "score": round(sc, 4)})
            if sc >= 0.72:
                adj_strong[tid].add(other_id)
                adj_strong[other_id].add(tid)
                weighted_adj[tid].append((other_id, sc))
                weighted_adj[other_id].append((tid, sc))

    # Centralité & communautés sur les liens forts (>= 0.72), puis fusion en ~10 Archipels
    betweenness = _brandes_betweenness(track_ids, adj_strong)
    raw_communities = _label_propagation(track_ids, weighted_adj)
    communities = _merge_into_archipels(raw_communities, tracks, weighted_adj, max_archipels=10, min_size=18)

    # Transitions vécues play_history
    hist_counts: Counter[Tuple[int, int]] = Counter()
    prev_id = None
    for row in history:
        if row.track_id is None:
            prev_id = None
            continue
        cur_id = int(row.track_id)
        if cur_id not in track_id_set:
            prev_id = None
            continue
        if prev_id is not None and prev_id != cur_id:
            hist_counts[(prev_id, cur_id)] += 1
        prev_id = cur_id

    history_edges = [
        {"from": a, "to": b, "count": cnt}
        for (a, b), cnt in hist_counts.most_common()
    ]

    # Résumé des communautés
    cluster_tracks: Dict[int, List[Track]] = defaultdict(list)
    for t in tracks:
        cluster_tracks[communities[int(t.id)]].append(t)

    clusters_info = []
    for cid, items in sorted(cluster_tracks.items(), key=lambda kv: len(kv[1]), reverse=True):
        if len(items) < 2:
            continue
        tag_c = Counter()
        for t in items:
            for tg in (t.tags or "").split(","):
                tg = tg.strip().lower()
                if tg:
                    tag_c[tg] += 1
        clusters_info.append({
            "id": cid,
            "count": len(items),
            "pct": round(len(items) * 100.0 / max(1, len(tracks)), 1),
            "color": CLUSTER_PALETTE[cid % len(CLUSTER_PALETTE)],
            "top_tags": [k for k, _ in tag_c.most_common(3)],
        })

    all_tags = sorted({
        tg.strip().lower()
        for t in tracks
        for tg in (t.tags or "").split(",")
        if tg.strip()
    })

    nodes_data = []
    for t in tracks:
        tid = int(t.id)
        cid = communities[tid]
        tag_list = [tg.strip().lower() for tg in (t.tags or "").split(",") if tg.strip()]
        nodes_data.append({
            "id": tid,
            "titre": t.titre,
            "artiste": t.artiste,
            "short_label": t.titre[:22] + ("…" if len(t.titre) > 22 else ""),
            "tags": ", ".join(tag_list),
            "tag_list": tag_list,
            "bpm": round(float(t.bpm), 1) if t.bpm else None,
            "camelot": t.camelot,
            "play_count": int(t.play_count or 0),
            "cluster": cid,
            "color": CLUSTER_PALETTE[cid % len(CLUSTER_PALETTE)],
            "degree": len(adj_strong[tid]),
            "betweenness": betweenness[tid],
            "max_score": round(max_scores[tid], 4),
        })

    top_bridges = sorted(nodes_data, key=lambda n: n["betweenness"], reverse=True)[:10]
    top_hubs = sorted(nodes_data, key=lambda n: (n["degree"], n["max_score"]), reverse=True)[:10]
    isolated = sorted(nodes_data, key=lambda n: (n["degree"], n["max_score"]))[:10]
    key_node_ids = sorted({n["id"] for n in top_bridges} | {n["id"] for n in top_hubs})

    # Liens inter-clusters pour la vue Macro
    valid_clusters = {c["id"] for c in clusters_info}
    inter_cluster: Counter[Tuple[int, int]] = Counter()
    for u, nbrs in adj_strong.items():
        cu = communities[u]
        if cu not in valid_clusters:
            continue
        for v in nbrs:
            if u >= v:
                continue
            cv = communities[v]
            if cv not in valid_clusters or cu == cv:
                continue
            pair = (cu, cv) if cu < cv else (cv, cu)
            inter_cluster[pair] += 1

    cluster_edges = [
        {"from": a, "to": b, "count": cnt}
        for (a, b), cnt in inter_cluster.most_common()
    ]

    strong_edge_pairs = sum(len(v) for v in adj_strong.values()) // 2
    payload = {
        "stats": {
            "total_tracks": len(tracks),
            "strong_edges": strong_edge_pairs,
            "clusters": len(clusters_info),
            "history_transitions": sum(hist_counts.values()),
        },
        "all_tags": all_tags,
        "clusters": clusters_info,
        "cluster_edges": cluster_edges,
        "key_node_ids": key_node_ids,
        "nodes": nodes_data,
        "match_edges": match_edges,
        "history_edges": history_edges,
        "top_bridges": top_bridges,
        "top_hubs": top_hubs,
        "isolated": isolated,
    }

    html = _build_html(payload)
    if stdout_mode:
        sys.stdout.write(html)
    else:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)

    # Résumé lisible sur stderr
    print(f"[Graph] {len(tracks)} titres | {strong_edge_pairs} liens forts (>=0.72) | {len(clusters_info)} clusters | {sum(hist_counts.values())} transitions réelles", file=sys.stderr)
    print("[Graph] Top 5 Ponts (betweenness):", [(n["titre"], n["tags"], n["betweenness"]) for n in top_bridges[:5]], file=sys.stderr)
    print("[Graph] Top 5 Hubs (degré >=0.72):", [(n["titre"], n["tags"], n["degree"]) for n in top_hubs[:5]], file=sys.stderr)
    print("[Graph] Top 5 Isolés:", [(n["titre"], n["tags"], n["degree"], n["max_score"]) for n in isolated[:5]], file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stdout", action="store_true")
    parser.add_argument("--out", default="catalog_graph.html")
    args = parser.parse_args()
    asyncio.run(generate_graph(args.stdout, args.out))
