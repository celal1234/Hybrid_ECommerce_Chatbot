import re

CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
ALPHA_RE = re.compile(r"[A-Za-z\u0400-\u04FFçğıöşüÇĞİÖŞÜ]")


def detect_language(text: str, fallback: str = "tr") -> str:
    """
    Mesaj bazlı sıfır gecikmeli TR/RU dil tespiti.
    Arayüz diline güvenmek yerine metindeki Kiril/Latin karakter dağılımına bakar.
    """
    if not text or not text.strip():
        return fallback
    letters = ALPHA_RE.findall(text)
    if not letters:
        return fallback
    cyrillic_count = len(CYRILLIC_RE.findall(text))
    if (cyrillic_count / len(letters)) >= 0.15:
        return "ru"
    return "tr"
