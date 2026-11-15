import os
import re
import shutil
import unicodedata
from pathlib import Path

from jarvis.show.artifact import Artifact

RESERVED = {"artifact.json", "artifact.tmp"}


def name_key(name: str) -> str:
    """Returns the spelling under which two file names count as one name on this disk."""
    return unicodedata.normalize("NFC", name).casefold()


class ArtifactStore:
    """The artifact folders under `root`, each with its files and its manifest `artifact.json`.

    `save` copies the files into the folder `<id>.partial`, gives a source named like the manifest
    or like an earlier source, in any letter case and either Unicode normal form, the prefix `2-`
    (`3-`, ... for further repeats), renames it to the artifact's folder and writes the manifest in
    one atomic replace; `all` reads every manifest, newest first; `search` ranks them by how many
    of the query's words match a word of their title, description or file names: a word of two or
    more characters matches the start of a word and a one-character word equals a word, in any
    letter case and any alphabet; `latest` returns the moment of a task's newest artifact.
    """

    def __init__(self, root: Path):
        self._root = root

    def save(
        self,
        artifact_id: str,
        title: str,
        description: str,
        task_id: str,
        sources: list[Path],
        created_ts: float,
    ) -> Artifact:
        """Copies `sources` into a new artifact folder and writes its manifest.

        Returns:
            The saved artifact, `main` holding the first source's name.
        """
        folder = self._root / artifact_id
        partial = self._root / f"{artifact_id}.partial"
        partial.mkdir(mode=0o700, parents=True)
        names: list[str] = []
        taken: set[str] = set()
        for source in sources:
            name = source.name
            number = 2
            while name_key(name) in taken or name_key(name) in RESERVED:
                name = f"{number}-{source.name}"
                number += 1
            names.append(name)
            taken.add(name_key(name))
            shutil.copyfile(source, partial / name)
        partial.rename(folder)
        artifact = Artifact(
            artifact_id=artifact_id,
            title=title,
            description=description,
            created_ts=created_ts,
            task_id=task_id,
            main=names[0],
            files=names,
        )
        self._write(folder / "artifact.json", artifact)
        return artifact

    def all(self) -> list[Artifact]:
        """Returns every artifact, newest first."""
        artifacts: list[Artifact] = []
        for path in self._root.glob("*/artifact.json"):
            artifacts.append(Artifact.model_validate_json(path.read_text()))
        return sorted(artifacts, key=lambda artifact: artifact.created_ts, reverse=True)

    def get(self, artifact_id: str) -> Artifact | None:
        """Returns the artifact `artifact_id` from `all`, or None when absent."""
        return next(
            (artifact for artifact in self.all() if artifact.artifact_id == artifact_id),
            None,
        )

    def folder(self, artifact_id: str) -> Path:
        """Returns the folder of the artifact `artifact_id`."""
        return self._root / artifact_id

    def latest(self, task_id: str) -> float:
        """Returns the `created_ts` of the newest artifact saved from `task_id`, or 0.0."""
        return max(
            (artifact.created_ts for artifact in self.all() if artifact.task_id == task_id),
            default=0.0,
        )

    def search(self, query: str | None, n: int) -> list[Artifact]:
        """Returns the first `n` artifacts that best hold `query`'s words.

        Returns:
            The artifacts with a word that a query word matches: a word of two or more characters
            matches the start of a word and a one-character word equals a word, by the number
            of query words matched and newest first among equal scores.
        """
        artifacts = self.all()
        if query is None:
            return artifacts[:n]
        words = set(re.findall(r"\w+", query.casefold()))
        scored: list[tuple[int, Artifact]] = []
        for artifact in artifacts:
            text = f"{artifact.title} {artifact.description} {' '.join(artifact.files)}"
            held = set(re.findall(r"\w+", text.casefold()))
            score = sum(
                1
                for word in words
                if word in held or (len(word) > 1 and any(t.startswith(word) for t in held))
            )
            if score > 0:
                scored.append((score, artifact))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [artifact for _, artifact in scored[:n]]

    def _write(self, path: Path, artifact: Artifact):
        temporary = path.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(artifact.model_dump_json())
        os.replace(temporary, path)
