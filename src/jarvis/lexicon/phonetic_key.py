import unicodedata

DIGRAPHS = (
    ("sch", "sk"),
    ("ph", "f"),
    ("ck", "k"),
    ("gh", ""),
    ("kn", "n"),
    ("wr", "r"),
    ("dg", "j"),
    ("sh", "x"),
    ("ch", "x"),
    ("th", "0"),
    ("qu", "k"),
    ("x", "ks"),
)
SOFT = "eiy"
VOWELS = "aeiouy"
CONSONANTS = {"q": "k", "z": "s", "v": "f", "d": "t", "b": "p"}


class PhoneticKey:
    """The spelling key and the Metaphone-style sound key of a word or span.

    The spelling key is the span's letters, accents removed, lower-cased and joined, so "Gil Boa"
    and "Gilboa" share one key. The sound key rewrites digraphs of the spelling key, keeps a
    leading vowel as `a`, drops every other vowel, folds voiced consonants onto their voiceless
    pair, keeps `w` and `h` only before a vowel at the start or after a vowel, and merges repeated
    symbols.
    """

    @staticmethod
    def spelling(text: str) -> str:
        """Returns the letters of `text` without accents, lower-cased and joined."""
        decomposed = unicodedata.normalize("NFKD", text)
        return "".join(character for character in decomposed if character.isalpha()).lower()

    @staticmethod
    def windows(text: str, size: int) -> set[str]:
        """Returns the spelling keys of every run of 1 to `size` consecutive words of `text`."""
        keys = [PhoneticKey.spelling(word) for word in text.split()]
        return {
            "".join(keys[start : start + n])
            for start in range(len(keys))
            for n in range(1, size + 1)
            if start + n <= len(keys)
        }

    @staticmethod
    def sound(text: str) -> str:
        """Returns the sound key of `text`, for example `klpnf` for "Klibanoff"."""
        word = PhoneticKey.spelling(text)
        for digraph, replacement in DIGRAPHS:
            word = word.replace(digraph, replacement)
        symbols: list[str] = []
        for i, character in enumerate(word):
            following = word[i + 1 : i + 2]
            if character in VOWELS:
                if i == 0:
                    symbols.append("a")
                continue
            if character == "c":
                character = "s" if following and following in SOFT else "k"
            elif character == "g":
                character = "j" if following and following in SOFT else "k"
            elif character in "wh":
                previous = word[i - 1] if i else ""
                if not (following and following in "aeiou" and previous in "aeiou"):
                    continue
            else:
                character = CONSONANTS.get(character, character)
            if not symbols or symbols[-1] != character:
                symbols.append(character)
        return "".join(symbols)
