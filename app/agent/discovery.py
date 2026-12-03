"""Recognize a request to explore the range without erasing customer memory."""

import re

from app.catalog.media_library import norm


def broad_vehicle_interest(text: str) -> bool:
    text = norm(text)
    if re.search(r"\b(?:b10|c10)\b", text):
        return False
    return bool(
        re.search(
            r"\b(?:quero|queria|gostaria de) (?:saber|conhecer|ver|entender)"
            r".*\b(?:veiculos|carros|modelos)\b|\bquais (?:carros|veiculos|modelos)\b",
            text,
        )
    )
