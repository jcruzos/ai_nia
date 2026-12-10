"""Utilidades de detección de palabra de activación (Wake Word) y filtrado de ruido."""

from __future__ import annotations

import re
import unicodedata

_PUNCT_STRIP_RE = re.compile(r"^[\s¡!¿?.,;:\"'()\-]+|[\s¡!¿?.,;:\"'()\-]+$")
_NON_WORD_RE = re.compile(r"[^\w\s]", re.UNICODE)


def normalize_text(text: str) -> str:
    """Convierte a minúsculas, elimina tildes y signos de puntuación."""
    decomposed = unicodedata.normalize("NFD", text or "")
    without_accents = "".join(
        ch for ch in decomposed if unicodedata.category(ch) != "Mn"
    )
    cleaned = _NON_WORD_RE.sub(" ", without_accents.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def is_meaningful_transcript(text: str) -> bool:
    """Descarta transcripciones vacías o artefactos comunes de silencio de Whisper."""
    norm = normalize_text(text)
    if not norm or len(norm) < 2:
        return False
    # Alucinaciones típicas de Whisper sobre silencio total en español
    silence_artifacts = {
        "subtitulos realizados por la comunidad de amara org",
        "gracias por ver el video",
        "suscribete al canal",
        "music",
        "musica",
    }
    return norm not in silence_artifacts


def extract_after_wake_word(
    transcript: str, wake_word: str = "nia"
) -> tuple[bool, str]:
    """Verifica si la frase contiene la palabra de activación y devuelve el resto del prompt."""
    raw = (transcript or "").strip()
    if not raw:
        return False, ""

    target = normalize_text(wake_word) or "nia"
    variants = {target}
    if target == "nia":
        variants.update({"nia", "niya"})

    # Busca la palabra de activación al inicio o precedida por saludo breve (ej. "hola nia, ...")
    words = raw.split()
    for idx, token in enumerate(words[:4]):
        if normalize_text(token) in variants:
            remainder = " ".join(words[idx + 1 :]).strip()
            remainder = _PUNCT_STRIP_RE.sub("", remainder).strip()
            return True, remainder

    return False, ""
