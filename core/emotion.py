"""Detector ligero de emociones para sincronizar expresiones del avatar 3D VRM."""

from __future__ import annotations

import re
import unicodedata

_EXPLICIT_TAG_RE = re.compile(
    r"\[(?:emotion\s*:\s*)?(happy|sad|surprised|thinking|relaxed|neutral)\]",
    re.IGNORECASE,
)

_HAPPY_HINTS = (
    "genial",
    "excelente",
    "perfecto",
    "listo",
    "claro",
    "gracias",
    "con gusto",
    "alegra",
    "feliz",
    "fantastico",
    "exito",
    "funciona",
    "resuelto",
    "bienvenido",
)
_SAD_HINTS = (
    "lo siento",
    "perdon",
    "disculpa",
    "lamentablemente",
    "fallo",
    "no pude",
    "no se pudo",
    "problema",
    "imposible",
)
_SURPRISED_HINTS = (
    "wow",
    "increible",
    "sorprendente",
    "atencion",
    "cuidado",
    "ojo",
    "espera",
)
_THINKING_HINTS = (
    "analizando",
    "revisando",
    "veamos",
    "depende",
    "considera",
    "calculando",
    "buscando",
)


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text or "")
    no_accents = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return no_accents.lower()


def strip_emotion_tags(text: str) -> str:
    """Elimina etiquetas explícitas de emoción `[happy]` del texto visible/hablado."""
    return re.sub(r"\s+", " ", _EXPLICIT_TAG_RE.sub("", text or "")).strip()


def detect_emotion(text: str) -> str:
    """Infiere la expresión facial del avatar a partir del texto en español."""
    raw = (text or "").strip()
    if not raw:
        return "neutral"

    tag_match = _EXPLICIT_TAG_RE.search(raw)
    if tag_match:
        return tag_match.group(1).lower()

    norm = _normalize(raw)
    if any(hint in norm for hint in _SAD_HINTS):
        return "sad"
    if any(hint in norm for hint in _SURPRISED_HINTS) or "!" in raw and "¡" in raw and "?" in raw:
        return "surprised"
    if any(hint in norm for hint in _HAPPY_HINTS) or "¡" in raw or "!" in raw:
        return "happy"
    if any(hint in norm for hint in _THINKING_HINTS) or raw.endswith("?"):
        return "thinking"
    return "neutral"
