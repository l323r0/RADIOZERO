"""
Service de Scoring Algorithmique V1 (Lot 0 - Moteur Alpha en boucle fermée).
Implémente la sélection stochastique / déterministe basée sur :
- Continuité BPM (écart <= 10 : +5 pts)
- Cohérence Style (même style : +3 pts)
- Anti-répétition / Rareté (joué dans les 2h : -20 pts)
"""
import os
from datetime import datetime, timedelta
import logging
from typing import Optional, Set, Tuple
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.models.track import PlayHistory, Track

logger = logging.getLogger("radio.scoring")


def resolve_file_path(db_path: str) -> str:
    """
    Résout le chemin d'un fichier audio en fonction de l'environnement (Docker ou Hôte local).
    Gère le préfixe '/media/' en le rattachant à settings.MEDIA_ROOT ou au dossier local ./media.
    """
    if not db_path:
        return ""

    # Si le chemin existe tel quel (ex: sous Docker Linux /media/...)
    if os.path.exists(db_path):
        return db_path

    # Cas où db_path commence par /media/ et qu'on tourne sur une machine hôte (hors conteneur)
    norm = db_path.replace("\\", "/")
    if norm.startswith("/media/"):
        rel_sub = norm[len("/media/"):]
        candidate_1 = os.path.join(settings.MEDIA_ROOT, rel_sub)
        if os.path.exists(candidate_1):
            return candidate_1

        # Dossier media à la racine du projet
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
        candidate_2 = os.path.join(project_root, "media", rel_sub)
        if os.path.exists(candidate_2):
            return candidate_2

    return db_path


def check_track_file_exists(db_path: str) -> bool:
    """Vérifie la présence effective du fichier audio sur le disque."""
    resolved = resolve_file_path(db_path)
    return bool(resolved and os.path.isfile(resolved))


async def get_last_played_track(session: AsyncSession) -> Optional[Track]:
    """Récupère le dernier morceau diffusé à l'antenne."""
    query = (
        select(Track)
        .join(PlayHistory, PlayHistory.track_id == Track.id)
        .order_by(desc(PlayHistory.played_at))
        .limit(1)
    )
    result = await session.execute(query)
    last_track = result.scalars().first()

    if not last_track:
        # Fallback : recherche sur last_played_date directement sur Track
        fallback_query = (
            select(Track)
            .where(Track.last_played_date.is_not(None))
            .order_by(desc(Track.last_played_date))
            .limit(1)
        )
        fallback_res = await session.execute(fallback_query)
        last_track = fallback_res.scalars().first()

    return last_track


async def get_recent_artists(session: AsyncSession, limit: int = 3) -> Set[str]:
    """Récupère les artistes des derniers morceaux diffusés (normalisés en minuscules)."""
    query = (
        select(Track.artiste)
        .join(PlayHistory, PlayHistory.track_id == Track.id)
        .order_by(desc(PlayHistory.played_at), desc(PlayHistory.id))
        .limit(limit)
    )
    res = await session.execute(query)
    return {
        str(artiste).strip().lower()
        for artiste in res.scalars().all()
        if artiste and str(artiste).strip().lower() != "inconnu"
    }


def compute_v1_score(
    candidate: Track,
    reference: Optional[Track],
    now_naive: datetime,
    recent_artists: Optional[Set[str]] = None,
) -> Tuple[float, dict]:
    """
    Calcule le score V1 d'un morceau candidat selon les règles du Lot 0 + anti-répétition artiste.
    Retourne (score_total, détail_des_points).
    """
    score = 0.0
    breakdown = {
        "bpm_score": 0.0,
        "style_score": 0.0,
        "rarity_score": 0.0,
        "artist_score": 0.0,
    }

    if reference:
        # 1. Critère Continuité BPM (+/- 10 BPM : +5 pts)
        bpm_diff = abs(candidate.bpm - reference.bpm)
        if bpm_diff <= 10.0:
            score += 5.0
            breakdown["bpm_score"] = 5.0

        # 2. Critère Cohérence Style (même style : +3 pts)
        if (
            candidate.style
            and reference.style
            and candidate.style.strip().lower() == reference.style.strip().lower()
        ):
            score += 3.0
            breakdown["style_score"] = 3.0

    # 3. Critère Rareté / Anti-répétition (-20 pts si joué dans les 2 dernières heures)
    if candidate.last_played_date:
        last_played = candidate.last_played_date
        if last_played.tzinfo is not None:
            last_played = last_played.replace(tzinfo=None)

        delta = now_naive - last_played
        if delta < timedelta(hours=2):
            score -= 20.0
            breakdown["rarity_score"] = -20.0

    # 4. Anti-répétition artiste (-10 pts si l'artiste vient de passer dans les N derniers titres)
    if recent_artists and candidate.artiste:
        if candidate.artiste.strip().lower() in recent_artists:
            score -= 10.0
            breakdown["artist_score"] = -10.0

    return score, breakdown


async def select_next_track_v1(session: AsyncSession) -> Optional[Track]:
    """
    Sélectionne la prochaine piste à diffuser selon l'algorithme V1.
    Met à jour la base de données (last_played_date et play_history).
    """
    # asyncpg exige des datetimes naïfs pour TIMESTAMP WITHOUT TIME ZONE
    now_naive = datetime.utcnow()

    # 1. Récupération de la piste active de référence et des artistes récents
    last_track = await get_last_played_track(session)
    recent_artists = await get_recent_artists(session, limit=3)

    # 2. Pré-filtrage SQL : uniquement les pistes actives ET disponibles sur disque
    stmt = select(Track).where(Track.activ.is_(True), Track.is_available.is_(True))
    result = await session.execute(stmt)
    all_active_tracks = list(result.scalars().all())

    if not all_active_tracks:
        logger.warning("[Scoring V1] Aucune piste active et disponible trouvée dans la base de données.")
        return None

    # Exclusion de la piste en cours de diffusion pour éviter une répétition immédiate
    candidates = [t for t in all_active_tracks if not (last_track and t.id == last_track.id)]
    if not candidates:
        candidates = all_active_tracks

    # 3. Calcul de la matrice de scores
    scored_candidates = []
    for candidate in candidates:
        score, breakdown = compute_v1_score(candidate, last_track, now_naive, recent_artists=recent_artists)
        scored_candidates.append((score, candidate, breakdown))

    # 4. Tri :
    # - Score décroissant
    # - En cas d'égalité : piste jouée il y a le plus longtemps (ou jamais jouée en premier)
    # - En cas d'égalité parfaite : ID croissant
    def sort_key(item):
        score, track, _ = item
        last_played = track.last_played_date
        if last_played and last_played.tzinfo is not None:
            last_played = last_played.replace(tzinfo=None)
        last_played_ts = last_played.timestamp() if last_played else 0.0
        return (-score, last_played_ts, track.id)

    scored_candidates.sort(key=sort_key)

    # 5. Garde-fou "Just-In-Time" : itérer jusqu'à trouver un fichier réellement présent sur disque
    winner: Optional[Track] = None
    best_score: float = 0.0
    best_breakdown: dict = {}

    for score, candidate, breakdown in scored_candidates:
        if check_track_file_exists(candidate.path):
            winner = candidate
            best_score = score
            best_breakdown = breakdown
            break
        else:
            # Le fichier est introuvable sur le disque : on le désactive automatiquement
            logger.warning(
                f"[Scoring V1 - Alerte Disque] Piste ID={candidate.id} ('{candidate.titre}') introuvable à l'emplacement '{candidate.path}'. "
                "Marquage is_available=False et disqualification."
            )
            candidate.is_available = False
            candidate.disabled_reason = "file_missing"
            candidate.last_checked_at = now_naive
            session.add(candidate)

    if not winner:
        await session.commit()
        logger.error("[Scoring V1] Tous les fichiers des candidats actifs sont introuvables sur le disque !")
        return None

    ref_title = f"{last_track.titre} ({last_track.bpm} BPM / {last_track.style})" if last_track else "Initialisation"
    logger.info(
        f"[Scoring V1] Référence: '{ref_title}' -> Élu: '{winner.titre}' (ID: {winner.id}, {winner.bpm} BPM, {winner.style}) "
        f"| Score: {best_score} pts [BPM: +{best_breakdown.get('bpm_score', 0.0)}, "
        f"Style: +{best_breakdown.get('style_score', 0.0)}, "
        f"Rareté: {best_breakdown.get('rarity_score', 0.0)}, "
        f"Artiste: {best_breakdown.get('artist_score', 0.0)}]"
    )

    # 6. Persistance du choix avec datetime naïf (UTC)
    winner.last_played_date = now_naive
    winner.last_checked_at = now_naive
    if winner.disabled_reason == "file_missing":
        winner.disabled_reason = None
    history_entry = PlayHistory(
        track_id=winner.id,
        played_at=now_naive,
        target_energy=float(winner.energie),
        total_votes=0,
    )
    session.add(history_entry)
    await session.commit()
    await session.refresh(winner)

    return winner
