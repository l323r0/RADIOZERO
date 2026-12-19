"""
Script de génération des fichiers audio et visuels de test pour le Lot 0.
Génère :
1. Les fichiers MP3 conformes (MPEG-1 Layer 3, 128 kbps, 44.1 kHz).
2. Les fichiers WAV PCM stéréo audibles (sons synthétisés avec harmoniques).
3. Le visuel de fond JPEG requis par FFmpeg pour le stream YouTube.
"""
import math
import os
import struct
import wave

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEDIA_DIR = os.path.join(BASE_DIR, "media")


def create_valid_jpeg(filepath: str):
    """Crée une image JPEG valide (149 octets standard JFIF)."""
    jpeg_bytes = bytes.fromhex(
        "ffd8ffe000104a46494600010101004800480000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f14"
        "1d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100"
        "ffc4001f0000010501010101010100000000000000000102030405060708090a0bffda0008010100003f007f00ffd9"
    )
    with open(filepath, "wb") as f:
        f.write(jpeg_bytes)
    print(f"[OK] Visuel JPEG créé : {filepath}")


def create_mp3_file(filepath: str, duration_sec: float):
    """
    Crée un fichier MP3 valide composé de trames MPEG-1 Audio Layer III conformes.
    Chaque trame fait 417 octets à 128 kbps / 44100 Hz (environ 26.12 ms par trame).
    """
    frame_header_payload = bytes.fromhex(
        "fffb9064000ff000690000000800000d20000001"
        "00001a40000020000348000004"
    )
    frame = frame_header_payload + b"\x00" * (417 - len(frame_header_payload))
    num_frames = int(duration_sec / 0.02612) + 1

    with open(filepath, "wb") as f:
        for _ in range(num_frames):
            f.write(frame)
    print(f"[OK] Audio MP3 créé : {filepath} ({duration_sec}s, {len(frame) * num_frames} octets)")


def create_audible_wav_file(filepath: str, duration_sec: float, base_freq: float = 440.0):
    """
    Crée un fichier WAV PCM stéréo 16-bit 44.1 kHz avec synthèse harmonique.
    Permet une écoute réelle et agréable du flux audio lors des tests.
    """
    sample_rate = 44100
    total_samples = int(sample_rate * duration_sec)

    with wave.open(filepath, "wb") as wav:
        wav.setnchannels(2)  # Stéréo
        wav.setsampwidth(2)  # 16-bit
        wav.setframerate(sample_rate)

        frames = bytearray()
        for i in range(total_samples):
            t = float(i) / sample_rate
            # Enveloppe ADSR simple pour adoucir le son
            envelope = min(1.0, t * 5.0) * min(1.0, (duration_sec - t) * 5.0)

            # Synthèse tonale : fondamentale + quinte + octave
            sample_left = (
                0.5 * math.sin(2.0 * math.pi * base_freq * t)
                + 0.3 * math.sin(2.0 * math.pi * (base_freq * 1.5) * t)
            ) * envelope
            sample_right = (
                0.5 * math.sin(2.0 * math.pi * base_freq * t)
                + 0.3 * math.sin(2.0 * math.pi * (base_freq * 2.0) * t)
            ) * envelope

            int_left = int(sample_left * 16000)
            int_right = int(sample_right * 16000)

            frames.extend(struct.pack("<hh", int_left, int_right))

        wav.writeframes(frames)
    print(f"[OK] Audio WAV audible créé : {filepath} ({duration_sec}s, {base_freq}Hz)")


def main():
    print("=" * 65)
    print("PROJET RADIO - GÉNÉRATEUR DE MÉDIAS DE TEST (LOT 0)")
    print("=" * 65)

    music_dir = os.path.join(MEDIA_DIR, "music")
    jingles_dir = os.path.join(MEDIA_DIR, "jingles")
    fx_dir = os.path.join(MEDIA_DIR, "fx")
    visuals_dir = os.path.join(MEDIA_DIR, "visuals")

    for d in [music_dir, jingles_dir, fx_dir, visuals_dir]:
        os.makedirs(d, exist_ok=True)

    # 1. Visuel pour le stream YouTube
    create_valid_jpeg(os.path.join(visuals_dir, "stream_bg.jpg"))

    # 2. Jingles & Secours
    create_mp3_file(os.path.join(jingles_dir, "emergency.mp3"), duration_sec=5.0)
    create_audible_wav_file(os.path.join(jingles_dir, "emergency.wav"), duration_sec=5.0, base_freq=880.0)

    # 3. Transitions Live FX
    create_mp3_file(os.path.join(fx_dir, "in_live.mp3"), duration_sec=2.0)
    create_mp3_file(os.path.join(fx_dir, "out_live.mp3"), duration_sec=2.0)
    create_audible_wav_file(os.path.join(fx_dir, "in_live.wav"), duration_sec=2.0, base_freq=659.25)
    create_audible_wav_file(os.path.join(fx_dir, "out_live.wav"), duration_sec=2.0, base_freq=329.63)

    # 4. Catalogue musical de test (différents BPMs et Styles)
    tracks_config = [
        ("track_01_electro_124bpm", 15.0, 130.81),   # Do3
        ("track_02_electro_128bpm", 15.0, 146.83),   # Ré3
        ("track_03_synthwave_120bpm", 15.0, 164.81), # Mi3
        ("track_04_ambient_90bpm", 20.0, 110.00),    # La2
        ("track_05_synthwave_122bpm", 15.0, 196.00), # Sol3
    ]

    for name, duration, freq in tracks_config:
        mp3_path = os.path.join(music_dir, f"{name}.mp3")
        wav_path = os.path.join(music_dir, f"{name}.wav")
        create_mp3_file(mp3_path, duration_sec=duration)
        create_audible_wav_file(wav_path, duration_sec=duration, base_freq=freq)

    print("\n[SUCCÈS] Tous les fichiers média du Lot 0 ont été générés avec succès.")


if __name__ == "__main__":
    main()

