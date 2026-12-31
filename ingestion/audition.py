"""
Module d'audition rapide pour le pipeline d'ingestion.

Fonctions :
  play_preview(file_path, duration, preview_duration, start_ratio)
      Lecture non-bloquante d'un extrait via ffplay.
      - start_ratio=0.33 (défaut) : refrain/densité max — pour les musiques
      - start_ratio=0.0           : depuis le début — pour les FX courts
  stop_preview(proc)
      Arrête proprement le processus de préécoute.
"""
import shutil
import subprocess
from typing import Optional


def play_preview(
    file_path: str,
    duration: float,
    preview_duration: float = 20.0,
    start_ratio: float = 0.33,
) -> Optional[subprocess.Popen]:
    """
    Lance une lecture non-bloquante d'un extrait audio via ffplay.

    Args:
        file_path:        Chemin du fichier audio à lire.
        duration:         Durée totale du fichier en secondes.
        preview_duration: Durée de l'extrait à lire (défaut : 20s).
        start_ratio:      Position relative de départ dans [0.0, 1.0].
                          0.33 → refrain (musiques), 0.0 → début (FX/jingles courts).
    """
    if not shutil.which("ffplay"):
        return None

    start_time = max(0.0, round(duration * start_ratio, 2))

    cmd = [
        "ffplay",
        "-nodisp",
        "-autoexit",
        "-loglevel", "quiet",
        "-ss", str(start_time),
        "-t", str(preview_duration),
        file_path,
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return proc
    except Exception:
        return None


def stop_preview(proc: Optional[subprocess.Popen]):
    """Arrête proprement le processus de préécoute s'il est encore en cours."""
    if proc and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=0.5)
        except Exception:
            pass

