import asyncio
import os
import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import numpy as np
from loguru import logger

from jarvis.heartbeat.wiki_facts import WikiFacts
from jarvis.memory.embedder import Embedder
from jarvis.wiki import front_matter

CATEGORY_FILE = Path("wiki") / "categories.md"
GIST_PAGES = ("*/wiki/concepts/*.md", "*/wiki/sources/*.md")
BODY_CHARS = 1_200
DEFINITION_CHARS = 600
_DEFINITION = re.compile(
    r"^\*\*(.+?)\*\*\s*[—–-]\s*(.*?)(?=^\*\*.+?\*\*\s*[—–-]|\Z)", re.MULTILINE | re.DOTALL
)


class WikiTopics:
    """The stable topic of a wiki page and of a prediction about one.

    A page's topic is the `category` field of its front matter, or the first entry of its
    `categories` list. A page without one takes the category of its wiki nearest by embedding
    cosine over the name and definition of each entry in `<wiki>/wiki/categories.md`. A wiki
    without that file clusters its concept and source pages at cosine `cosine`, naming each cluster
    by the title of its first page. A prediction whose source is a page takes the page's topic; one
    whose source lies outside every wiki takes the category nearest its own topic, over the union of
    every wiki's categories.
    """

    def __init__(
        self, wiki_dir: Path, wikis: Callable[[], list[str]], embedder: Embedder, cosine: float
    ) -> None:
        self._wiki_dir = wiki_dir
        self._wikis = wikis
        self._embedder = embedder
        self._cosine = cosine
        self._categories: dict[str, list[tuple[str, str]]] = {}
        self._clusters: dict[str, dict[str, str]] = {}
        self._leaders: dict[str, list[tuple[str, np.ndarray]]] = {}
        self._topics: dict[str, str] = {}
        self._texts: dict[str, str] = {}

    async def topic_for(self, path: str) -> str | None:
        """Returns the stable topic of the page at `path`.

        Args:
            path: The page path relative to the wiki root.

        Returns:
            The topic, or None when `path` lies outside every wiki.
        """
        known = self._topics.get(path)
        if known is not None:
            return known
        facts = await asyncio.to_thread(self._facts, path)
        if facts is None:
            return None
        topic = await self._assign(path, facts)
        self._topics[path] = topic
        return topic

    async def resolve(self, topic: str, source_ref: str) -> str:
        """Returns the stable topic of one prediction.

        Args:
            topic: The topic the prediction was written with.
            source_ref: The page the prediction is about, or another source reference.

        Returns:
            The page's topic when `source_ref` is a page; otherwise the category nearest `topic`,
            or `topic` when the wiki carries no taxonomy.
        """
        page_topic = await self.topic_for(source_ref)
        if page_topic is not None:
            return page_topic
        key = " ".join(topic.split())
        if not key:
            return topic
        known = self._texts.get(key)
        if known is not None:
            return known
        rows = self._all_categories()
        if not rows:
            return topic
        assigned = await self._nearest(key, rows)
        self._texts[key] = assigned
        return assigned

    async def _assign(self, path: str, facts: WikiFacts) -> str:
        declared = _declared(facts.front)
        if declared is not None:
            return declared
        section = self._wiki_of(path)
        rows = self._section_categories(section)
        if rows:
            return await self._nearest(_text(facts), rows)
        return await self._cluster(section, path, facts)

    async def _nearest(self, text: str, rows: list[tuple[str, str]]) -> str:
        vectors = await self._embedder.documents([text, *(body for _, body in rows)])
        cosines = vectors[1:] @ vectors[0]
        return rows[int(np.argmax(cosines))][0]

    async def _cluster(self, section: str, path: str, facts: WikiFacts) -> str:
        mapping = self._clusters.get(section)
        if mapping is None:
            mapping = await self._build_clusters(section)
        if path in mapping:
            return mapping[path]
        leaders = self._leaders.get(section, [])
        if not leaders:
            return facts.title
        vector = (await self._embedder.documents([_text(facts)]))[0]
        cosines = np.array([float(np.dot(vector, leader)) for _, leader in leaders])
        best = int(np.argmax(cosines))
        return leaders[best][0] if cosines[best] >= self._cosine else facts.title

    async def _build_clusters(self, section: str) -> dict[str, str]:
        paths = await asyncio.to_thread(self._section_pages, section)
        pages = [(path, await asyncio.to_thread(self._facts, path)) for path in paths]
        pages = [(path, facts) for path, facts in pages if facts is not None]
        vectors = (
            await self._embedder.documents([_text(facts) for _, facts in pages])
            if pages
            else np.empty((0, 0), dtype=np.float32)
        )
        leaders: list[tuple[str, np.ndarray]] = []
        mapping: dict[str, str] = {}
        for (path, facts), vector in zip(pages, vectors, strict=True):
            if leaders:
                cosines = np.array([float(np.dot(vector, leader)) for _, leader in leaders])
                best = int(np.argmax(cosines))
                if cosines[best] >= self._cosine:
                    mapping[path] = leaders[best][0]
                    continue
            leaders.append((facts.title, vector))
            mapping[path] = facts.title
        self._leaders[section] = leaders
        self._clusters[section] = mapping
        return mapping

    def _section_pages(self, section: str) -> list[str]:
        root = self._wiki_dir / section
        pages = []
        for path in sorted(root.rglob("*.md")):
            relative = path.relative_to(self._wiki_dir).as_posix()
            pure = PurePosixPath(relative)
            if any(part.startswith(".") for part in pure.parts[:-1]):
                continue
            if any(pure.match(pattern) for pattern in GIST_PAGES):
                pages.append(relative)
        return pages

    def _wiki_of(self, path: str) -> str | None:
        matches = [wiki for wiki in self._wikis() if wiki == "" or path.startswith(wiki + "/")]
        if not matches:
            return None
        return max(matches, key=len)

    def _facts(self, path: str) -> WikiFacts | None:
        section = self._wiki_of(path)
        if section is None:
            return None
        real = Path(os.path.realpath(self._wiki_dir / path))
        root = Path(os.path.realpath(self._wiki_dir / section))
        if root not in real.parents or not real.is_file():
            return None
        try:
            front, body = front_matter.parse(real.read_text(encoding="utf-8"))
        except Exception as error:
            logger.warning("Wiki page {} failed to read: {}", path, error)
            return None
        return WikiFacts(
            front=front,
            title=str(front.get("title") or front.get("concept") or PurePosixPath(path).stem),
            tags=[str(tag) for tag in front.get("tags") or []],
            body=body,
        )

    def _section_categories(self, section: str) -> list[tuple[str, str]]:
        if section not in self._categories:
            self._categories[section] = self._load_categories(section)
        return self._categories[section]

    def _all_categories(self) -> list[tuple[str, str]]:
        rows: dict[str, str] = {}
        for wiki in self._wikis():
            for name, body in self._section_categories(wiki):
                rows.setdefault(name, body)
        return list(rows.items())

    def _load_categories(self, section: str) -> list[tuple[str, str]]:
        path = self._wiki_dir / section / CATEGORY_FILE
        if not path.is_file():
            return []
        try:
            front, body = front_matter.parse(path.read_text(encoding="utf-8"))
        except Exception:
            logger.exception("Wiki taxonomy {} failed to parse", path)
            return []
        definitions = _definitions(body)
        rows = []
        for item in front.get("categories") or []:
            name = item.get("name") if isinstance(item, dict) else item
            name = str(name).strip() if name is not None else ""
            if name:
                rows.append((name, f"{name}. {definitions.get(name, '')}".strip()))
        return rows


def _declared(front: dict) -> str | None:
    category = front.get("category")
    if isinstance(category, str) and category.strip():
        return category.strip()
    categories = front.get("categories")
    if isinstance(categories, list):
        for item in categories:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return None


def _definitions(body: str) -> dict[str, str]:
    return {
        match.group(1).strip(): " ".join(match.group(2).split())[:DEFINITION_CHARS]
        for match in _DEFINITION.finditer(body)
    }


def _text(facts: WikiFacts) -> str:
    return " ".join([facts.title, *facts.tags, facts.body[:BODY_CHARS]]).strip()
