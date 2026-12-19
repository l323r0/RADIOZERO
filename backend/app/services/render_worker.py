"""
Worker asynchrone FFmpeg T-15s & Watchdog de sécurité T-5s (Lot 6).
Source : docs/LOTS.md (Lot 6) & docs/ALGORITHMES.md.
"""
import asyncio
import logging
import os
import time
from typing import Optional

from app.services.transitions import TransitionPlan

logger = logging.getLogger("radio.render_worker")

WATCHDOG_TIMEOUT_SEC = 5.0


async def render_transition_async(
    plan: TransitionPlan,
    output_path: str,
    timeout_sec: float = WATCHDOG_TIMEOUT_SEC,
) -> Optional[str]:
    """
    Pré-rend un fichier de transition FX via FFmpeg de manière asynchrone (T-15s).
    Watchdog : si FFmpeg dépasse `timeout_sec` ou échoue, bascule sans coupure
    sur None (CROSSFADE_SIMPLE côté Liquidsoap).
    """
    if plan.mode == "CROSSFADE_SIMPLE" or not plan.fx_path or not os.path.isfile(plan.fx_path):
        return None

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", plan.fx_path,
        "-t", f"{max(0.5, plan.duration_sec):.3f}",
        "-ar", "44100", "-ac", "2",
        "-c:a", "libmp3lame", "-b:a", "320k",
        output_path,
    ]

    t0 = time.perf_counter()
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            logger.warning(f"[Watchdog T-5s] FFmpeg timeout (> {timeout_sec}s) -> fallback CROSSFADE_SIMPLE.")
            return None

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if proc.returncode != 0 or not os.path.isfile(output_path):
            logger.warning(f"[Render Worker] Échec FFmpeg (rc={proc.returncode}) -> fallback CROSSFADE_SIMPLE.")
            return None

        logger.info(f"[Render Worker] Pré-rendu OK en {elapsed_ms:.1f} ms : {output_path}")
        return output_path
    except FileNotFoundError:
        logger.warning("[Render Worker] FFmpeg introuvable -> fallback CROSSFADE_SIMPLE.")
        return None
    except Exception as exc:
        logger.warning(f"[Render Worker] Erreur inattendue ({exc}) -> fallback CROSSFADE_SIMPLE.")
        return None
