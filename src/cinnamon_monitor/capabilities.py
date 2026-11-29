"""Parser for the MCCS capabilities string of a monitor."""

import re


def _group(text, name):
    """Content of the parenthesised group "name(...)", or None."""
    match = re.search(r"(?<![a-z0-9_])%s\s*\(" % re.escape(name), text, re.IGNORECASE)
    if not match:
        return None
    depth = 1
    for pos in range(match.end(), len(text)):
        if text[pos] == "(":
            depth += 1
        elif text[pos] == ")":
            depth -= 1
            if depth == 0:
                return text[match.end():pos]
    return text[match.end():]  # unterminated strings are common


class Capabilities:
    """vcp maps VCP code to the list of values the monitor announces (or [])."""

    def __init__(self, text):
        self.text = text
        self.model = _group(text, "model")
        self.mccs_version = _group(text, "mccs_ver")
        self.vcp = self._parse_vcp(_group(text, "vcp") or "")

    @staticmethod
    def _parse_vcp(text):
        result = {}
        code = None
        depth = 0
        # Some monitors omit the blanks: "1416" or "14(0508)"
        for token in re.findall(r"[0-9A-Fa-f]{2}|[()]", text):
            if token == "(":
                depth += 1
            elif token == ")":
                depth = max(0, depth - 1)
            elif depth == 0:
                code = int(token, 16)
                result.setdefault(code, [])
            elif depth == 1 and code is not None:
                # Repeated values are kept, for 0x72 the position matters
                result[code].append(int(token, 16))
        return result
