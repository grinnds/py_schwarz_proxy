import re
from dataclasses import dataclass


@dataclass(frozen=True)
class _Effect:
    parameters: tuple[str, ...]
    texts: tuple[str, ...]


class CommonEffects:
    """Readable text templates from the simulator's common effects reference."""

    _SIGNATURE_RE = re.compile(r"(\w+)(?:\((.*)\))?")

    def __init__(self) -> None:
        self._effects: dict[str, _Effect] = {}

    @classmethod
    def parse(cls, text: str) -> "CommonEffects":
        effects = cls()
        name: str | None = None
        parameters: tuple[str, ...] = ()
        texts: list[str] = []
        depth = 0

        def save() -> None:
            if name is not None:
                effects._effects[name] = _Effect(parameters, tuple(texts))

        for raw_line in text.lstrip("\ufeff").splitlines():
            line = raw_line.strip()
            if line.startswith("Define:"):
                save()
                match = cls._SIGNATURE_RE.fullmatch(line[7:].strip())
                if match is None:
                    raise ValueError("Invalid common effect definition")
                name = match.group(1)
                parameters = cls._split_arguments(match.group(2))
                texts = []
                depth = 0
            elif line == "{":
                depth += 1
            elif line == "}":
                depth = max(0, depth - 1)
            elif name is not None and depth == 0:
                if line.startswith("Text "):
                    texts.append(line[5:].strip())
                elif line.startswith("Text:"):
                    texts.append(line[5:].strip())
        save()
        if not effects._effects:
            raise ValueError("Common effects reference has no definitions")
        return effects

    @staticmethod
    def _split_arguments(arguments: str | None) -> tuple[str, ...]:
        if arguments is None or not arguments.strip():
            return ()
        return tuple(
            re.sub(r"\\+,", ",", value).strip()
            for value in re.split(r"(?<!\\),", arguments)
        )

    @staticmethod
    def _trait_list(value: str) -> str:
        if value.lower() == "any":
            return ""
        traits = [f"<{trait.strip()}>" for trait in value.split("|")]
        return " or ".join(traits)

    def resolve(self, reference: str) -> tuple[str, ...] | None:
        match = self._SIGNATURE_RE.fullmatch(reference.removeprefix("*").strip())
        if match is None:
            return None
        effect = self._effects.get(match.group(1))
        arguments = self._split_arguments(match.group(2))
        if (
            effect is None
            or not effect.texts
            or len(effect.parameters) != len(arguments)
        ):
            return None
        values = dict(zip(effect.parameters, arguments, strict=True))
        if not values:
            return effect.texts

        # Substitute in one pass so argument text is never treated as a parameter.
        pattern = re.compile(
            r"(?<!\w)(\$?)(" + "|".join(map(re.escape, values)) + r")\b"
        )

        def replace_parameter(match: re.Match[str]) -> str:
            value = values[match.group(2)]
            if match.group(1):
                return self._trait_list(value)
            if match.group(2) in ("CARDNAME", "NAME", "NAME1", "NAME2"):
                return value.replace("|", '" or "')
            return value

        return tuple(pattern.sub(replace_parameter, text) for text in effect.texts)
