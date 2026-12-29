from collections.abc import Iterator
from copy import deepcopy
from difflib import get_close_matches
from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import BaseModel, PrivateAttr, ValidationError

from jarvis.config.config_error import ConfigError
from jarvis.config.removed_keys import REMOVED


class SettingsModel(BaseModel):
    """A configuration read from YAML files, which refuses every key it does not know."""

    _notices: list[str] = PrivateAttr(default_factory=list)
    _files: tuple[Path, ...] = PrivateAttr(default=())

    @property
    def notices(self) -> list[str]:
        """One line for each removed key the files still hold; the key is ignored."""
        return self._notices

    @property
    def files(self) -> tuple[Path, ...]:
        """The files the configuration was read from, in order."""
        return self._files

    @classmethod
    def from_files(cls, *paths: Path) -> Self:
        """Returns the configuration of `paths`, each file merged over the ones before it.

        Mappings merge key by key; every other value replaces the earlier one. An empty file, or
        one holding only comments, changes nothing, as does a section whose entries are all
        comments. A key of `REMOVED` is left out and named in `notices`.

        Raises:
            ConfigError: A file is no YAML mapping, holds an unknown key or a value a setting
                refuses; the message names each key and its file.
        """
        layers = [(path, _read(path)) for path in paths]
        data: dict[str, Any] = {}
        for _, layer in layers:
            data = _merge(data, layer)
        notices: list[str] = []
        try:
            try:
                config = cls.model_validate(data, extra="forbid")
            except ValidationError as error:
                data = deepcopy(data)
                for fault in error.errors():
                    key = ".".join(map(str, fault["loc"]))
                    if fault["type"] == "extra_forbidden" and key in REMOVED:
                        notices.append(
                            f"{_holder(layers, fault['loc'])}: {key} is ignored: "
                            f"{REMOVED[key]}. Delete the line."
                        )
                        *parents, leaf = fault["loc"]
                        section = data
                        for parent in parents:
                            section = section[parent]
                        del section[leaf]
                config = cls.model_validate(data, extra="forbid")
        except ValidationError as error:
            raise ConfigError("\n".join(_faults(cls, layers, error))) from None
        config._notices, config._files = notices, paths
        return config


def setting_keys(model: type[BaseModel], prefix: str = "") -> Iterator[str]:
    """Yields the dotted key of every setting of `model`, such as `listen.idle_s`."""
    for name, field in model.model_fields.items():
        if _is_model(field.annotation):
            yield from setting_keys(field.annotation, f"{prefix}{name}.")
        else:
            yield f"{prefix}{name}"


def _is_model(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


def _read(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.MarkedYAMLError as error:
        line = f" line {error.problem_mark.line + 1}" if error.problem_mark else ""
        raise ConfigError(f"{path}{line}: invalid YAML: {error.problem}") from None
    except OSError as error:
        raise ConfigError(f"{path}: cannot be read: {error.strerror}") from None
    if not isinstance(data, dict):
        raise ConfigError(
            f"{path} holds a {type(data).__name__}; a settings file holds a mapping of settings."
        )
    return data


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if value is None and isinstance(merged.get(key), dict):
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _holder(layers: list[tuple[Path, dict[str, Any]]], loc: tuple[int | str, ...]) -> Path | str:
    for path, data in reversed(layers):
        node: Any = data
        for part in loc:
            if not isinstance(node, dict) or part not in node:
                break
            node = node[part]
        else:
            return path
    return layers[0][0] if layers else "settings"


def _faults(
    model: type[BaseModel], layers: list[tuple[Path, dict[str, Any]]], error: ValidationError
) -> list[str]:
    lines: dict[str, str] = {}
    for fault in error.errors():
        unknown = fault["type"] == "extra_forbidden"
        loc = fault["loc"] if unknown else _setting(model, fault["loc"])
        key = ".".join(map(str, loc))
        if unknown:
            near = _nearest(model, key)
            hint = f"did you mean {near}?" if near else "docs/guide/settings.md lists them."
            line = f"unknown setting {key}; {hint} Correct or delete the line."
        else:
            line = fault["msg"].removeprefix("Value error, ")
            if key and key not in line:
                line = f"{key}: {line}"
        lines.setdefault(key or line, f"{_holder(layers, loc)}: {line}")
    return list(lines.values())


def _setting(model: type[BaseModel], loc: tuple[int | str, ...]) -> tuple[int | str, ...]:
    """Cuts an error's location to the setting it is in, with the entry of a mapping."""
    for depth, part in enumerate(loc):
        field = model.model_fields.get(str(part))
        if field is None:
            return loc[:depth]
        if not _is_model(field.annotation):
            entry = 2 if str(field.annotation).startswith("dict") else 1
            return loc[: depth + entry]
        model = field.annotation
    return loc


def _nearest(model: type[BaseModel], key: str) -> str | None:
    """The known key a misspelt or misplaced `key` most likely means."""
    keys = list(setting_keys(model))
    section, _, leaf = key.rpartition(".")
    if not section:
        sections = [name for name, field in model.model_fields.items()]
        return next(iter(get_close_matches(key, sections, 1)), None)
    beside = {k.rpartition(".")[2]: k for k in keys if k.rpartition(".")[0] == section}
    if close := get_close_matches(leaf, beside, 1):
        return beside[close[0]]
    elsewhere = [k for k in keys if k.rpartition(".")[2] == leaf]
    return next(iter(elsewhere or get_close_matches(key, keys, 1, 0.8)), None)
