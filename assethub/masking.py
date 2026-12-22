"""外に出す文の中の鍵を伏せる（002-SPEC-27）。"""

from collections.abc import Sequence
from urllib.parse import quote, quote_plus

MASK = "***"


def mask(x_text: str, x_secrets: Sequence[str]) -> str:
    """鍵そのものと、URL 用に変換した形を *** に置き換える。"""
    p_forms = set()
    for secret in x_secrets:
        if secret:
            p_forms.update(
                (secret, quote(secret), quote(secret, safe=""), quote_plus(secret))
            )
    p_masked = x_text
    # 短いほうを先に置き換えると長いほうの一部が残るので、長い順にする。
    for form in sorted(p_forms, key=len, reverse=True):
        p_masked = p_masked.replace(form, MASK)
    return p_masked
