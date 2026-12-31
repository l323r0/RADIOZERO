# ALGORITHMES — Algos & Orchestrateur (V2)

Spécification unifiée des **4 algorithmes en interaction** et de leur **Orchestrateur temps réel** :

1. **Prochain Son** (_Moteur Arc `X=3`_) → choisit la trajectoire `[B1, B2, B3]` et verrouille `B1`.
2. **Prochaine Transition** → sculpte la jonction `A -> B1` (fenêtre dynamique `2 mesures`).
3. **Prochain Jingle** → sélectionne optionnellement `1` jingle pour `A -> B1` (sans influencer la prog).
4. **Prochain Effet (Facultatif)** → applique optionnellement `1` effet in-track dans `[20%..80%]` de `B1`.
5. **Orchestrateur** → cadence `T-30s → T-15s → T-5s → T-0` + `Skip Maître` + `Mémo Créneau` + `Live`.

---

## 0. Modèle de Données Partagé & Constantes Globales

```python
# --- Structures partagées ---
struct Track:
    id, artiste, style, nationalite : int | str
    titre, propose_par              : str
    tags                            : list[str]
    energie                         : int[1..5]
    duration_sec, add_date          : float | timestamp
    play_count, last_played         : int | timestamp
    # Descripteurs Essentia (fenêtre 4 mesures adaptée au BPM)
    bpm, beats_confidence           : float
    ticks                           : list[float]   # Timestamps exacts des temps
    key_camelot, key_strength       : str | float
    danceability                    : float
    rms_edge_in, rms_edge_out       : float         # 3 premières / 3 dernières sec
    onset_rate_in, onset_rate_out   : float         # Densité attaques percussives (remplace MFCC)
    centroid_in, centroid_out       : float         # Mesuré juste avant passage < -24 dBFS
    outro_cue_sec                   : float         # Point de coupe pré-fade pour Liquidsoap
    intro_calme                     : bool          # Autorise ducking / voice-over sur intro

struct Jingle:
    id, path, duration              : int | str | float
    type_declencheur, valeur_cible  : str           # style, nationalité, année...
    tags                            : list[str]
    key_camelot, spectral_centroid  : str | float
    is_spoken, has_music            : bool

struct FXSample:
    id, path, duration              : int | str | float
    key_camelot, spectral_centroid  : str | float
    is_spoken, has_music            : bool

struct Creneau:
    debut, fin                      : timestamp
    checkin_ok                      : bool
    checkin_at                      : timestamp | None
    memo_vocal_path                 : str | None
    raison                          : str
    tags_focus                      : list[str]

struct VotesState:
    vecteur_tags_energie            : Vector
    dette_minorites                 : Vector        # Votes minoritaires non satisfaits (N-1..N-k)
    tags_verrouilles                : set[str]      # Tags avec veto majoritaire inverse
    tags_actifs                     : set[str]
    total_votes                     : int

# En RAM (FastAPI / Redis) — Zéro calcul audio au tirage
Matrice M : float32[N, N]                           # M[i, j] = Match(Track_i, Track_j) ∈ [0.0, 1.0]

# Fonction abstraite partagée (dispersion / entropie des votes Redis)
fn calc_dissensus(votes: VotesState) -> float[0.0..1.0]
```

---

## 1. Algorithme Prochain Son — Moteur Arc `X=3`

Calcule `[B1, B2, B3]` (unifiant _Mode Dérive_ et _Créneau Dédié_), verrouille `B1`, expose l'esquisse à l'UI.

### Constantes

```python
HORIZON_X           = 3         # Profondeur nominale (A -> B1 -> B2 -> B3)
BEAM_WIDTH          = 8         # Branches conservées par palier
TOP_K               = 40        # Candidats immédiats par nœud (< 10ms sur 3k titres)
SOFTMAX_TOP_N       = 3         # Tirage stochastique parmi le Top N
MIN_BRANCHES_OK     = 5         # Seuil de repli hiérarchique

W_GLOBAL, W_BORDURE = 0.65, 0.35
KEY_STRENGTH_MIN    = 0.65
SEUIL_HARD_CUT      = 0.35      # Match < 0.35 -> flag HARD_CUT_FX + pénalité

ACCOSTAGE           = [(0.65, 0.35), (0.50, 0.50), (0.35, 0.65)]  # A->B1, B1->B2, B2->B3
ACCOSTAGE_CRENEAU   = [(0.50, 0.50), (0.45, 0.55), (0.35, 0.65)]  # Créneau actif (slot_tags + alpha >= 0.5)
COOLDOWN_TITRE      = 4h
MAX_ARTISTE_HIST    = (2, 15)   # Max 2 occurrences sur 15 derniers titres

ALPHA_DERIVE        = 0.0
ALPHA_CRENEAU       = 0.8       # 80% créneau / 20% public
CHECKIN_FENETRE_SEC = 3600      # Fenêtre check-in ouverte de T-60 min à T-0
RAMPE_SORTIE_SEC    = 600       # Glissement linéaire de sortie sur les 10 dernières min

BONUS_ECART_CULT    = +0.20     # >= 3 styles distincts ou >= 2 nationalités
BONUS_NOUVEAUTE     = +0.20     # Au moins un titre avec play_count <= 2
MALUS_FATIGUE_TAG   = -0.15     # Tags sur-représentés (hors tags votés au tour actif)
PENALITE_HARD_CUT   = -0.25
```

### Pré-calcul Matrice `M` & Couture `alpha`

```python
fn compute_match(A: Track, B: Track) -> float:
    s_bpm     = compat_bpm(A.bpm, B.bpm)  # Reconnaît 1x, 2x, 0.5x
    s_camelot = compat_camelot(A, B) if (A.key_strength > KEY_STRENGTH_MIN and B.key_strength > KEY_STRENGTH_MIN) else 0.5
    s_global  = mean(s_bpm, s_camelot, prox(A.style, B.style), prox(A.danceability, B.danceability))
    s_bordure = mean(prox(A.rms_edge_out, B.rms_edge_in), prox(A.centroid_out, B.centroid_in), prox(A.onset_rate_out, B.onset_rate_in))
    return W_GLOBAL * s_global + W_BORDURE * s_bordure

fn calc_alpha(now: timestamp, creneau: Creneau | None) -> float:
    if creneau is None or not creneau.checkin_ok:
        return ALPHA_DERIVE

    # Entrée : rampe proportionnelle de 0.0 -> 0.7 entre checkin_at (dans T-60..T-0) et debut
    if creneau.checkin_at <= now < creneau.debut:
        duree = max(1.0, creneau.debut - creneau.checkin_at)
        return lerp(ALPHA_DERIVE, ALPHA_CRENEAU, (now - creneau.checkin_at) / duree)

    # Sortie : rampe 0.7 -> 0.0 sur les 10 dernières minutes [T_fin - 10min, T_fin]
    if creneau.fin - RAMPE_SORTIE_SEC <= now <= creneau.fin:
        return lerp(ALPHA_CRENEAU, ALPHA_DERIVE, (now - (creneau.fin - RAMPE_SORTIE_SEC)) / RAMPE_SORTIE_SEC)

    return ALPHA_CRENEAU
```

À l'exécution, l'API retient jusqu'aux 5 tags les plus fréquemment votés (sans vote d'énergie). Elle charge aussi les `tags_focus` du créneau validé.
Arc mélange ensuite le score d'intention du public et celui du créneau selon
`(1 - alpha) * public + alpha * créneau`; une intention absente vaut `0.5`.
Sans `tags_focus`, le poids effectif du créneau est nul et le score public n'est
pas atténué. Ainsi, `alpha=0` laisse le public guider le choix et `alpha=0.7`
donne, avec des tags de créneau, 70% de poids au créneau et 30% au public.

### Beam Search & Repli Hiérarchique

```python
fn filtrer_candidats(pool: list[Track], hist: list[Track], factor_cd: float) -> list[Track]:
    if factor_cd == 0.0:
        return [t for t in pool if t.id != hist[-1].id]  # Survie : anti-répétition immédiate seule
    cd_temps = COOLDOWN_TITRE * factor_cd
    max_art, fenetre = MAX_ARTISTE_HIST
    recent = hist[-int(fenetre * factor_cd):]
    return [t for t in pool if (now - t.last_played >= cd_temps) and (count_artist(recent, t.artiste) < max_art)]

fn beam_search(A: Track, pool: list[Track], cible: Vector, votes: VotesState, X: int) -> list[Branch]:
    branches = [Branch(tracks=[A], transitions=[], score=0.0)]
    for step in 0 .. X-1:
        w_m, w_c = ACCOSTAGE[step]
        next_br  = []
        for br in branches:
            cur = br.tracks[-1]
            for B in top_k_candidates(pool, cur, cible, w_m, w_c, k=TOP_K, exclude=br.tracks):
                m    = M[cur.id, B.id]
                flag = "HARD_CUT_FX" if m < SEUIL_HARD_CUT else "SMOOTH"
                sc   = (w_m * m) + (w_c * match_cible(B, cible)) + (PENALITE_HARD_CUT if flag == "HARD_CUT_FX" else 0.0)
                next_br.append(extend(br, B, flag, br.score + sc))
        branches = sort_desc(next_br)[:BEAM_WIDTH]
    return [evaluer_bonus_sequence(br, votes) for br in branches]

fn evaluer_bonus_sequence(br: Branch, votes: VotesState) -> Branch:
    seq, mult = br.tracks[1:], 1.0
    if len(unique_styles(seq)) >= 3 or len(unique_pays(seq)) >= 2:
        mult += BONUS_ECART_CULT
    if any(t.play_count <= 2 for t in seq): mult += BONUS_NOUVEAUTE
    # Fatigue : un tag partagé par au moins deux titres de la séquence
    # reçoit un seul malus, sauf s'il est actif dans les votes de ce tour.
    if tags_fatigues(seq, exclure=votes.tags_actifs): mult += MALUS_FATIGUE_TAG
    br.score *= mult
    return br

fn algo_prochain_son(A: Track, creneau: Creneau | None, votes: VotesState) -> Branch:
    alpha = calc_alpha(now(), creneau)
    cible = alpha * profil(creneau) + (1.0 - alpha) * fusion_votes_dette(votes)

    # Niveau 1 — Nominal (X=3, cooldown 100%)
    res = beam_search(A, filtrer_candidats(DB_ACTIF, HIST, 1.0), cible, votes, X=3)
    # Niveau 2 — Dégradé (X=2, cooldown -50%)
    if len(res) < MIN_BRANCHES_OK:
        res = beam_search(A, filtrer_candidats(DB_ACTIF, HIST, 0.5), cible, votes, X=2)
    # Niveau 3 — Survie (X=1, cooldown 0%, meilleur Match pur hors A)
    if len(res) < MIN_BRANCHES_OK:
        B_sec = argmax(filtrer_candidats(DB_ACTIF, HIST, 0.0), key=lambda B: M[A.id, B.id])
        return Branch(tracks=[A, B_sec], transitions=["SMOOTH" if M[A.id, B_sec.id] >= SEUIL_HARD_CUT else "HARD_CUT_FX"])

    return softmax_sample(sort_desc(res)[:SOFTMAX_TOP_N])
```

Le contrôle JIT valide uniquement `B1`, qui est le prochain titre à diffuser.
Si son fichier manque, il est désactivé puis Arc recalcule une trajectoire sans
ce candidat. `B2` ou `B3` ne sont jamais promus directement en `B1`, car leur
compatibilité a été évaluée par rapport au titre précédent de la trajectoire.
`/next` réserve le chemin sélectionné dans Redis pendant cinq minutes; les appels
répétés réutilisent cette réservation. `/started` met à jour l'ID actif et retire
la réservation correspondante de façon atomique; le TTL libère les choix jamais
démarrés. Les notifications retardées sont comparées à l'horodatage actif pour
qu'un retry ancien ne puisse pas rétablir une piste précédente.
Liquidsoap confirme ensuite le démarrage réel avec `/started`. Chaque événement
porte son horodatage de démarrage; les reprises de la même notification sont
dédupliquées pour ne pas incrémenter deux fois l'historique.

---

## 2. Algorithme Prochaine Transition (`A -> B1`)

Algorithme **probabiliste non exclusif** sans régimes figés : décide entre `SMOOTH` et `HARD_CUT_FX`, tire une recette adaptée aux descripteurs de bordure, sur une fenêtre dynamique de **2 mesures (`ticks`)** calée sur `A.outro_cue_sec`. Fallback garanti : `CROSSFADE_SIMPLE`.

```python
MESURES_MIX     = 2          # Fenêtre dynamique (2 mesures avant A.outro_cue_sec + début B1)
FX_LOURDS_POOL  = ["TAPE_STOP", "BITCRUSH", "RELAIS_RADIO", "REVERSE_PRE_VERB"]
FX_DOUX_POOL    = ["CROSSFADE_TICKS", "BASS_SWAP", "PONT_SPECTRAL", "ECHO_OUT_200HZ", "REVERSE_PRE_VERB"]

struct TransitionPlan:
    mode            : str             # "SMOOTH" | "HARD_CUT_FX"
    recette         : str             # Nom du FX / transition retenu
    fenetre_sec     : float           # Durée dynamique (2 mesures selon A.bpm / ticks)
    needs_prerender : bool            # True si traitement FFmpeg requis à T-15s
    fx_sample       : FXSample | None # Échantillon issu de DB_FX (optionnel)

fn calc_fenetre_mesures(A: Track, nb_mesures: int) -> float:
    # Aligne sur les ticks réels si beats_confidence fiable, sinon calcul via BPM (borné à outro_cue_sec)
    duree_est = (60.0 / A.bpm) * 4 * nb_mesures
    return min(duree_est, A.outro_cue_sec * 0.5)

fn algo_prochaine_transition(A: Track, B1: Track, dissensus: float, master_skip: bool) -> TransitionPlan:
    match_ab    = M[A.id, B1.id]
    fenetre_sec = calc_fenetre_mesures(A, MESURES_MIX)

    # 1. Hard-Cut FX (si Match < 0.35 ou Skip Maître) -> exécuté en sortie de A, avant tout jingle
    if master_skip or match_ab < SEUIL_HARD_CUT:
        scores_fx = {
            "TAPE_STOP"        : 1.0 if A.danceability > 0.6 else 0.4,
            "BITCRUSH"         : 0.5 + 0.5 * dissensus,
            "RELAIS_RADIO"     : 0.8 if master_skip else 0.5,
            "REVERSE_PRE_VERB" : 0.6 if B1.intro_calme else 0.4   # Une option parmi d'autres (non défaut)
        }
        recette   = roulette_sample(scores_fx)
        fx_sample = pick_fx_sample(DB_FX, A.centroid_out) if (master_skip or recette == "RELAIS_RADIO") else None
        return TransitionPlan(mode="HARD_CUT_FX", recette=recette, fenetre_sec=fenetre_sec, needs_prerender=not master_skip, fx_sample=fx_sample)

    # 2. Transition douce (SMOOTH) — Probabiliste non exclusif selon descripteurs
    bpm_ok  = compat_bpm(A.bpm, B1.bpm) > 0.8
    cam_ok  = compat_camelot(A, B1) > 0.7
    scores_smooth = {
        "BASS_SWAP"        : 1.2 if (bpm_ok and cam_ok and B1.danceability > 0.6) else 0.1,
        "CROSSFADE_TICKS"  : 1.0 if bpm_ok else 0.4,
        "PONT_SPECTRAL"    : 0.9 if (not bpm_ok and prox(A.centroid_out, B1.centroid_in) > 0.6) else 0.2,
        "ECHO_OUT_200HZ"   : 0.7 if (A.onset_rate_out > B1.onset_rate_in) else 0.3,
        "REVERSE_PRE_VERB" : 0.45 if dissensus > 0.5 else 0.25,
        "CROSSFADE_SIMPLE" : 0.3   # Toujours présent en plancher non exclusif
    }
    recette   = roulette_sample(scores_smooth) or "CROSSFADE_SIMPLE"
    prerender = recette not in ["CROSSFADE_SIMPLE", "CROSSFADE_TICKS"]
    return TransitionPlan(mode="SMOOTH", recette=recette, fenetre_sec=fenetre_sec, needs_prerender=prerender, fx_sample=None)
```

---

## 3. Algorithme Prochain Jingle (`A -> B1`)

Complètement **indépendant** : n'altère jamais les tags ou le tirage `[B1, B2, B3]`.  
S'active par probabilité (cible moyenne `~1/3`), score les jingles selon les tags/attributs de `A` (et le contexte vers `B1`), puis en choisit **un seul** placé entre `A` (après FX/Hard-Cut) et `B1`, ou en ducking si `B1.intro_calme`.

```python
PROBA_JINGLE_BASE = 0.33     # Moyenne cible : ~1 tour sur 3
COOLDOWN_JINGLE   = 30min    # Délai min (ou N titres) avant réutilisation du même jingle

struct JinglePlan:
    jingle    : Jingle | None
    placement : str          # "NONE" | "BETWEEN_A_B1" | "DUCKING_B1"

fn algo_prochain_jingle(A: Track, B1: Track, dissensus: float, transition: TransitionPlan) -> JinglePlan:
    # 1. Décision d'activation probabiliste (faible si même style + consensus, forte si rupture/dissensus)
    changement_style = 1.0 if A.style != B1.style else 0.0
    changement_pays  = 1.0 if A.nationalite != B1.nationalite else 0.0
    proba = clamp(
        PROBA_JINGLE_BASE + 0.25 * changement_style + 0.15 * changement_pays + 0.25 * dissensus
        - (0.20 if (A.style == B1.style and dissensus < 0.25) else 0.0),
        0.05, 0.85
    )
    if random() > proba:
        return JinglePlan(jingle=None, placement="NONE")

    # 2. Scoring des jingles disponibles (augmentation de note via tags du morceau en cours A / cible B1)
    candidats = [j for j in DB_JINGLES if not in_cooldown_jingle(j)]
    if not candidats:
        return JinglePlan(jingle=None, placement="NONE")

    scores = {}
    for j in candidats:
        s = 0.2   # Base non nulle (probabiliste non exclusif)
        # Bonus tags concordants avec A (morceau en cours) et cible B1
        s += 0.4 * overlap(j.tags, A.tags)
        s += 0.5 * match_declencheur(j, B1)   # ex. type_declencheur="nationalite", valeur="japon"
        # Cohérence sonore & régime transition
        if transition.mode == "HARD_CUT_FX" and j.is_spoken: s += 0.4
        s += 0.2 * prox(j.spectral_centroid, A.centroid_out)
        scores[j] = s

    # 3. Tirage pondéré d'un seul et unique jingle
    j_choisi = softmax_sample_dict(scores, top_n=3)
    if j_choisi is None:
        return JinglePlan(jingle=None, placement="NONE")

    # 4. Placement hybride selon B1.intro_calme
    placement = "DUCKING_B1" if (B1.intro_calme and j_choisi.is_spoken) else "BETWEEN_A_B1"
    return JinglePlan(jingle=j_choisi, placement=placement)
```

---

## 4. Algorithme Prochain Effet — Facultatif (`B1`)

Fonctionnalité **facultative et dépriorisée au maximum** (aucune usure analogique).  
Probabilité fixe de **30%** par titre `B1`, appliquée uniquement dans l'intervalle **`[20% .. 80%]`** de `B1.duration_sec` selon les Zones Rouge / Ambre / Verte.

```python
PROBA_EFFET       = 0.30
EFFET_INTERVALLE  = (0.20, 0.80)   # Fenêtre temporelle sur B1 [20%..80%]
SEUIL_BEATS_CONF  = 0.70           # Fiabilité rythmique requise pour Zone Verte

ZONES_TAGS = {
    "ROUGE" : {"acoustic", "rock", "jazz"},
    "AMBRE" : {"rap", "freestyle", "afro", "reggae", "funk", "g-funk", "disco", "fusion", "pop"},
    "VERTE" : {"techno", "house", "dnb", "breakbeat", "hyperpop", "typebeat"}
}

EFFETS_PAR_ZONE = {
    "AMBRE" : ["FILTRE_DOUX", "ECHO_200HZ", "PHASER_200HZ"],     # Jamais de découpe/beat-repeat
    "VERTE" : ["BEAT_REPEAT_4X", "REVERSE_1_2_TEMPS", "HALF_SPEED", "BITCRUSH"]
}

struct EffectPlan:
    zone       : str               # "ROUGE" | "AMBRE" | "VERTE"
    effet      : str | None
    start_sec  : float | None      # Calé dans [20%..80%] de B1 (sur ticks si Zone Verte)
    duree_sec  : float | None

fn determiner_zone(B1: Track) -> str:
    tags = set_lower(B1.tags + [B1.style])
    if tags & ZONES_TAGS["ROUGE"]: return "ROUGE"   # Priorité absolue : intouchable
    if tags & ZONES_TAGS["VERTE"]: return "VERTE"
    if tags & ZONES_TAGS["AMBRE"]: return "AMBRE"
    return "ROUGE"                                   # Défaut conservateur

fn algo_prochain_effet(B1: Track, cpu_overload: bool) -> EffectPlan:
    zone = determiner_zone(B1)
    # Dépriorisé : annulé si surcharge serveur, Zone Rouge, ou tirage > 30%
    if cpu_overload or zone == "ROUGE" or random() > PROBA_EFFET:
        return EffectPlan(zone=zone, effet=None, start_sec=None, duree_sec=None)

    if zone == "VERTE" and B1.beats_confidence < SEUIL_BEATS_CONF:
        return EffectPlan(zone=zone, effet=None, start_sec=None, duree_sec=None)

    effet     = random_choice(EFFETS_PAR_ZONE[zone])
    t_min     = B1.duration_sec * EFFET_INTERVALLE[0]
    t_max     = B1.duration_sec * EFFET_INTERVALLE[1]
    start_sec = snap_to_tick(random_uniform(t_min, t_max), B1.ticks) if zone == "VERTE" else random_uniform(t_min, t_max)

    return EffectPlan(zone=zone, effet=effet, start_sec=start_sec, duree_sec=calc_duree_effet(B1.bpm, zone))
```

---

## 5. Orchestrateur Temps Réel & Interactions

Chaîne audio stricte : **`Fin A (outro_cue_sec) → [Transition / HARD_CUT_FX] → [Jingle (si BETWEEN_A_B1)] → B1 ([Ducking Jingle] + [Effet 20-80%])`**.

**État bêta implémenté** : aucun FX n'est sélectionné lors d'un enchaînement normal et les déclenchements manuels de FX/jingles sont désactivés (`HTTP 410` / `501`). À chaque demande de skip, le backend tente de choisir un FX `transition_up` / `transition_down` disponible et transmet la commande à Liquidsoap ; si aucun FX n'est disponible, le skip reste possible. Le secours `emergency.mp3` est isolé derrière `emergency_gate` (panne API ou absence > 4 s, jamais sur skip). Entre deux morceaux musicaux, Liquidsoap exploite les métadonnées `annotate:` (`bpm`, `camelot`, `intro_calme`, `tags`, `liq_cue_out`) pour appliquer une transition DJ adaptative (`0.8–2.5 s`, Bass Swap `320 Hz`, fondus asymétriques, règles `intro_calme`, `anti_galop` + écho, `mix_dj`, et genre `acoustique` / `club`). Le pré-rendu FFmpeg décrit ci-dessous reste une cible ultérieure.

```python
# --- Timeline Nominale ---
# T_calc = max(A.outro_cue_sec - 30s, A.outro_cue_sec / 2) : Calcul complet + verrouillage B1 (ancré sur outro_cue_sec)
# T - 15s : Worker FFmpeg pré-rend [A(fenetre_sec avant outro_cue_sec) + FX/HardCut + Jingle(si BETWEEN) + B1(début)]
# T - 5s  : Watchdog sécurité -> si fichier pré-rendu absent, bascule CROSSFADE_SIMPLE + drop Effet facultatif
# T - 0s  : Liquidsoap exécute la séquence

fn orchestrate_tick(A: Track, creneau: Creneau | None, master_skip: bool = False):
    votes     = redis.lire_votes_et_dette()
    dissensus = calc_dissensus(votes)

    # 1. Prochain Son (trajectoire [B1, B2, B3])
    branche = algo_prochain_son(A, creneau, votes)
    B1      = branche.tracks[1]
    redis.maj_dette_minorites(votes, B1)

    # 2. Prochaine Transition (exécutée en sortie de A, avant tout jingle)
    transition = algo_prochaine_transition(A, B1, dissensus, master_skip=master_skip)

    # 3. Prochain Jingle (indépendant, 1 max, après FX/Transition et avant B1 ou ducking sur B1)
    jingle_plan = algo_prochain_jingle(A, B1, dissensus, transition)

    # 4. Prochain Effet facultatif (dépriorisé, 30% proba, 20-80% de B1)
    effet_plan  = algo_prochain_effet(B1, cpu_overload=system.is_overloaded())

    # 5. Planification asynchrone FFmpeg & Diffusion
    if master_skip:
        # Exécution immédiate à T-0 sans attente pré-calcul T-15s
        liquidsoap.play_immediate(cut_fx=transition.recette, fx_sample=transition.fx_sample, jingle=jingle_plan, next_track=B1, effet=effet_plan)
    else:
        if transition.needs_prerender or jingle_plan.placement == "BETWEEN_A_B1":
            schedule_at_T_minus_15s(ffmpeg_worker.render_transition, A, B1, transition, jingle_plan)
            schedule_at_T_minus_5s(watchdog_fallback, B1)  # Filet -> CROSSFADE_SIMPLE + effet=None si retard
        liquidsoap.queue_next(A.outro_cue_sec, B1, transition, jingle_plan, effet_plan)

    websocket.broadcast_ui(branche, creneau, transition, jingle_plan, effet_plan, votes.total_votes)

# --- Hooks Externes ---
fn on_master_skip():
    orchestrate_tick(current_track(), current_creneau(), master_skip=True)

fn on_creneau_start(creneau: Creneau):
    if creneau.memo_vocal_path and creneau.checkin_ok:
        liquidsoap.inject_intro_memo(creneau.memo_vocal_path)  # Joué avant le 1er B1 du créneau

fn on_live_switch(state: "IN" | "OUT", live_stream_url: str | None):
    if state == "IN":
        liquidsoap.trigger_fx_live_in(pick_fx_sample(DB_FX, tag="live_in"))
        scheduler.pause_auto_loop()
        liquidsoap.switch_source(live_stream_url)
    else:
        liquidsoap.trigger_fx_live_out(pick_fx_sample(DB_FX, tag="live_out"))
        scheduler.resume_auto_loop(force_tick=True)
```

---

## 6. Contrat de Sortie Unifié (Liquidsoap + FFmpeg + WebSocket UI)

```json
{
  "timeline": {
    "a_outro_cue_sec": 184.2,
    "trigger_calc_at": "outro_cue_sec - 30s",
    "prerender_at": "T-15s",
    "watchdog_at": "T-5s"
  },
  "audio_chain": {
    "1_transition": {
      "mode": "HARD_CUT_FX | SMOOTH",
      "recette": "TAPE_STOP | CROSSFADE_TICKS | ...",
      "fx_sample_path": "/fx/relais_01.mp3 | null",
      "fenetre_sec": 4.2,
      "prerender_path": "/tmp/trans_A_B1.flac | null"
    },
    "2_jingle": {
      "jingle_id": 14,
      "path": "/jingles/japon_sam.mp3",
      "placement": "BETWEEN_A_B1 | DUCKING_B1 | NONE"
    },
    "3_next_track": {
      "track_id": "B1.id",
      "path": "B1.path"
    },
    "4_effet_facultatif": {
      "zone": "VERTE",
      "effet": "BEAT_REPEAT_4X | null",
      "start_sec": 92.5,
      "duree_sec": 1.8
    }
  },
  "websocket_ui": {
    "trajectoire": [
      {
        "rang": 1,
        "statut": "FIXE",
        "track": "B1",
        "propose_par": "Alice",
        "raison": "BPM proche + onset_rate doux"
      },
      {
        "rang": 2,
        "statut": "ESQUISSE",
        "track": "B2",
        "propose_par": "Sam",
        "raison": "Pont vers vote Énergie 4"
      },
      {
        "rang": 3,
        "statut": "ESQUISSE",
        "track": "B3",
        "propose_par": "Léo",
        "raison": "Cap public + Écart culturel"
      }
    ],
    "creneau_actif": {
      "actif": true,
      "raison": "Crémaillère chez Sam",
      "focus_tags": ["Funk", "Disco"]
    },
    "projection_tags": ["tag1", "tag2", "tag3"],
    "votes_consideres": 42
  }
}
```
