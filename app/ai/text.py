"""Text clean-up shared by training and by the running site."""

import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lower-case, unify Unicode forms and collapse spaces.

    The same function is used when the model is trained and when it predicts,
    so the model always sees text prepared in the same way.
    """
    text = unicodedata.normalize("NFKC", text or "").lower().replace("ё", "е")
    return _WHITESPACE.sub(" ", text).strip()
