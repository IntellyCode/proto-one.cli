import json
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
from loguru import logger

from jarvis.character.character_seeder import ALL_STAGES
from jarvis.character.trait_export import LIVE_STAGES, TraitExport
from jarvis.config import JarvisConfig
from jarvis.contracts import Appraisal, PersonalityVersion, Trait, TraitRevision
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.ids import new_id
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName

DAY_S = 86_400.0
OUTCOME_SCORE = {"hit": 1.0, "partial": 0.5, "miss": 0.0}
MAX_SESSION_WEIGHT = 1.5

type Evidence = list[tuple[Appraisal, int]]


class Accumulator:
    """The daily evidence count of the character layer, in code.

    Each bearing item of an active appraisal from the last `appraisal.expire_days` days is
    evidence for a direction: the live trait it names, or else the candidate trait of its family
    whose text embeds at cosine `accumulation.cluster_cosine` or more to its direction sentence; a
    direction near no candidate becomes a new candidate whose text is that sentence. A trait's
    pressure is `sum(sign * weight * 2^(-(now - ts) / half_life))`. An appraisal with owner
    signals counts in the owner channel: nothing in family `character`, at most
    `denis_share_max` of the pressure in the taste families, and in full elsewhere. The evidence of
    one session (a conversation, or a source kind on one local day) weighs at most
    `MAX_SESSION_WEIGHT`.

    The run also counts the humour attempts of the window into Beta counts per type
    (`kv['character.humour']`), sets `attempts` and `landed` on `humour_lands` traits and adds a
    candidate for a type that lands; maps each prediction to its stable wiki topic, computes
    absolute learning progress per topic (`kv['character.lp']`), sets `lp_score` on `interest`
    traits and adds a candidate for a topic in the top `interest.max_active`; decays the strength
    of every unpinned live trait without
    support since the last run by its family's half-life, keeping seeds at `stages.seed_floor`
    and moving other traits to `fading` and `retired` below the stage thresholds, each move a
    `fade` or `retire` revision in one new active version; and stores the due list in
    `kv['character.due']`.
    """

    def __init__(
        self,
        store: MemoryStore,
        owner: OwnerName,
        config: JarvisConfig,
        now: Callable[[], float],
        topics: WikiTopics,
    ) -> None:
        self._store = store
        self._config = config.character
        self._owner = owner
        self._zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)
        self._now = now
        self._topics = topics

    async def run(self) -> list[str]:
        """Runs the count and returns the ids of the due traits, highest absolute pressure first."""
        now = self._now()
        config = self._config
        personality = self._store.personality
        since = now - config.appraisal["expire_days"] * DAY_S
        appraisals = [
            appraisal
            for appraisal in await personality.appraisals(since)
            if appraisal.status == "active" and appraisal.bearing
        ]
        traits = {trait.trait_id: trait for trait in await personality.traits(ALL_STAGES)}
        evidence = await self._evidence(appraisals, traits, now)
        spans = {}
        for trait_id, trait in list(traits.items()):
            if trait.stage == "retired":
                continue
            traits[trait_id], spans[trait_id] = self._counted(
                trait, evidence.get(trait_id, []), now
            )
        humour = await self._humour(traits, since, now)
        lp = await self._learning(traits, since, now)
        last = await self._store.kv.get("character.accumulated_ts")
        revisions = [] if last is None else self._decay(traits, float(last), now)
        due = self._due(traits, spans, humour, lp, now)
        version = None
        if revisions:
            versions = await personality.versions()
            active = [v for v in versions if v.status == "active"]
            version_id = f"PV-{len(versions) + 1}"
            revisions = [
                revision.model_copy(update={"personality_version": version_id})
                for revision in revisions
            ]
            version = PersonalityVersion(
                version_id=version_id,
                ts=now,
                trait_hash=TraitExport.trait_hash(list(traits.values())),
                block_text=TraitExport.block(list(traits.values()), config, self._owner.label),
                rev_ids=[revision.rev_id for revision in revisions],
                probe_scores={"gate": "decay"},
                status="active",
                parent_version=active[-1].version_id if active else None,
            )
        kv = {
            "character.due": json.dumps(due),
            "character.humour": json.dumps(humour),
            "character.lp": json.dumps(lp),
            "character.accumulated_ts": str(now),
        }
        async with self._store.pass_scope(None, None, kv=kv) as scope:
            await scope.personality.upsert_traits(list(traits.values()))
            if version is not None:
                await scope.personality.apply_revisions(revisions, version)
        logger.info("Character accumulate: {} due, {} stage moves", len(due), len(revisions))
        return due

    async def _evidence(
        self, appraisals: list[Appraisal], traits: dict[str, Trait], now: float
    ) -> dict[str, Evidence]:
        evidence: defaultdict[str, Evidence] = defaultdict(list)
        new = []
        for appraisal in sorted(appraisals, key=lambda appraisal: appraisal.ts):
            for item in appraisal.bearing:
                trait = traits.get(item["trait_id"]) if item["trait_id"] else None
                if trait is not None and trait.stage in LIVE_STAGES:
                    evidence[trait.trait_id].append((appraisal, item["sign"]))
                elif trait is None:
                    new.append((appraisal, item))
        if not new:
            return evidence
        candidates = [trait for trait in traits.values() if trait.stage == "candidate"]
        texts = [item["direction"] for _, item in new] + [trait.text for trait in candidates]
        vectors = await self._store.embedder.documents(texts)
        cluster_vectors = list(vectors[len(new) :])
        threshold = self._config.accumulation["cluster_cosine"]
        for (appraisal, item), vector in zip(new, vectors[: len(new)], strict=True):
            cosines = [
                float(np.dot(vector, other)) if trait.family == item["family"] else -1.0
                for trait, other in zip(candidates, cluster_vectors, strict=True)
            ]
            best = int(np.argmax(cosines)) if cosines else -1
            if best >= 0 and cosines[best] >= threshold:
                trait = candidates[best]
            else:
                trait = _candidate(item["family"], item["direction"], [], appraisal.ts, now)
                traits[trait.trait_id] = trait
                candidates.append(trait)
                cluster_vectors.append(vector)
            evidence[trait.trait_id].append((appraisal, item["sign"]))
        return evidence

    def _counted(self, trait: Trait, evidence: Evidence, now: float) -> tuple[Trait, float]:
        half_life = self._config.accumulation["half_life_days"] * DAY_S
        share = self._config.appraisal["denis_share_max"].get(trait.family)
        sessions: defaultdict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        counted = []
        for appraisal, sign in evidence:
            owner = bool(appraisal.signal_ids)
            if owner and (trait.family == "character" or share == 0.0):
                continue
            value = sign * appraisal.weight * 2 ** (-(now - appraisal.ts) / half_life)
            sessions[self._session(appraisal)][1 if owner and share is not None else 0] += value
            counted.append((appraisal, sign))
        own = owner_part = 0.0
        for own_value, owner_value in sessions.values():
            total = own_value + owner_value
            scale = min(1.0, MAX_SESSION_WEIGHT / abs(total)) if total else 1.0
            own += own_value * scale
            owner_part += owner_value * scale
        if share is not None and share < 1.0:
            allowed = share / (1.0 - share) * abs(own)
            owner_part = max(-allowed, min(allowed, owner_part))
        supports = [appraisal.ts for appraisal, sign in counted if sign > 0]
        stamps = [appraisal.ts for appraisal, _ in counted]
        counted_trait = trait.model_copy(
            update={
                "pressure": own + owner_part,
                "appraisal_ids": [appraisal.appraisal_id for appraisal, s in counted if s > 0],
                "counter_ids": [appraisal.appraisal_id for appraisal, s in counted if s < 0],
                "n_sessions": len({self._session(appraisal) for appraisal, _ in counted}),
                "last_support_ts": max(supports) if supports else trait.last_support_ts,
                "updated_ts": now,
            }
        )
        return counted_trait, (max(stamps) - min(stamps)) / DAY_S if stamps else 0.0

    async def _humour(self, traits: dict[str, Trait], since: float, now: float) -> dict:
        turns = []
        for channel in ("voice", "text"):
            turns += await self._store.turns.since(since, channel, "assistant")
        conversation = {turn.turn_id: turn.conversation_id for turn in turns}
        counts: defaultdict[str, dict] = defaultdict(lambda: {"landed": 0, "missed": 0, "s": set()})
        for attempt in await self._store.personality.attempts(list(conversation)):
            if attempt.outcome in ("landed", "missed"):
                counts[attempt.type][attempt.outcome] += 1
                counts[attempt.type]["s"].add(conversation[attempt.turn_id])
        humour = {
            kind: {
                "landed": c["landed"],
                "missed": c["missed"],
                "sessions": len(c["s"]),
                "mean": (1 + c["landed"]) / (2 + c["landed"] + c["missed"]),
            }
            for kind, c in counts.items()
        }
        rule = self._config.humour_lands
        by_type = {
            trait.scope_tags[0]: trait
            for trait in traits.values()
            if trait.family == "humour_lands" and trait.scope_tags and trait.stage != "retired"
        }
        for kind, row in humour.items():
            trait = by_type.get(kind)
            if trait is None and row["mean"] >= rule["adopt_posterior_mean"]:
                trait = _candidate("humour_lands", kind, [kind], now, now)
            if trait is not None:
                traits[trait.trait_id] = trait.model_copy(
                    update={"attempts": row["landed"] + row["missed"], "landed": row["landed"]}
                )
        return humour

    async def _learning(self, traits: dict[str, Trait], since: float, now: float) -> dict:
        rule = self._config.interest
        window = rule["window_predictions"]
        graded: defaultdict[str, list] = defaultdict(list)
        for prediction in await self._store.personality.predictions(since):
            if prediction.outcome is not None:
                topic = await self._topics.resolve(prediction.topic, prediction.source_ref)
                graded[topic].append(prediction)
        lp = {}
        for topic, predictions in graded.items():
            if len(predictions) >= rule["min_predictions"]:
                scores = [
                    OUTCOME_SCORE[p.outcome]
                    for p in sorted(predictions, key=lambda p: p.graded_ts or p.ts)
                ]
                recent, earlier = scores[-window:], scores[-2 * window : -window]
                lp[topic] = abs(sum(recent) / len(recent) - sum(earlier) / len(earlier))
        interests = [
            trait
            for trait in traits.values()
            if trait.family == "interest" and trait.stage != "retired"
        ]
        for trait in interests:
            scores = [lp[tag] for tag in trait.scope_tags if tag in lp]
            if scores:
                traits[trait.trait_id] = trait.model_copy(
                    update={"lp_score": max(scores), "last_support_ts": now}
                )
        covered = {tag for trait in interests for tag in trait.scope_tags}
        top = sorted((topic for topic in lp if lp[topic] > 0), key=lambda t: (-lp[t], t))
        for topic in top[: rule["max_active"]]:
            if topic not in covered:
                trait = _candidate("interest", topic, [topic], now, now)
                traits[trait.trait_id] = trait.model_copy(update={"lp_score": lp[topic]})
        return lp

    def _decay(self, traits: dict[str, Trait], last: float, now: float) -> list[TraitRevision]:
        stages = self._config.stages
        days = (now - last) / DAY_S
        before_hash = TraitExport.trait_hash(list(traits.values()))
        revisions = []
        for trait_id, trait in list(traits.items()):
            if trait.stage not in LIVE_STAGES or trait.pinned:
                continue
            if trait.last_support_ts is not None and trait.last_support_ts >= last:
                continue
            half_life = self._config.decay_half_life_days[trait.family]
            strength = trait.strength * 2 ** (-days / half_life)
            stage = trait.stage
            if stage == "seed":
                strength = max(strength, stages["seed_floor"])
            elif strength < stages["retired_below"]:
                stage = "retired"
            elif strength < stages["fading_below"]:
                stage = "fading"
            moved = stage != trait.stage
            supported = datetime.fromtimestamp(trait.last_support_ts or trait.first_ts)
            traits[trait_id] = trait.model_copy(
                update={
                    "strength": strength,
                    "stage": stage,
                    "version": trait.version + moved,
                    "updated_ts": now,
                }
            )
            if moved:
                revisions.append(
                    TraitRevision(
                        rev_id=new_id("RV"),
                        trait_id=trait_id,
                        version=trait.version + 1,
                        op="retire" if stage == "retired" else "fade",
                        author="personality:nightly",
                        model=None,
                        effort=None,
                        reason=(
                            f"Strength fell to {strength:.2f} without support since "
                            f"{supported:%Y-%m-%d}."
                        ),
                        old_text=trait.text,
                        new_text=trait.text,
                        old_strength=trait.strength,
                        new_strength=strength,
                        personality_version="",
                        before_hash=before_hash,
                        ts=now,
                        run_id=None,
                    )
                )
        return revisions

    def _due(
        self,
        traits: dict[str, Trait],
        spans: dict[str, float],
        humour: dict,
        lp: dict,
        now: float,
    ) -> list[str]:
        config = self._config
        rule = config.humour_lands
        active_interests = sum(
            trait.family == "interest" and trait.stage == "active" for trait in traits.values()
        )
        top = sorted((t for t in lp if lp[t] > 0), key=lambda t: (-lp[t], t))
        top = top[: config.interest["max_active"]]
        due = []
        for trait in traits.values():
            if trait.stage == "retired" or trait.pinned:
                continue
            if trait.cooldown_until is not None and trait.cooldown_until > now:
                continue
            if trait.family == "humour_lands":
                row = humour.get(trait.scope_tags[0]) if trait.scope_tags else None
                ready = (
                    row is not None
                    and row["landed"] + row["missed"] >= rule["min_attempts"]
                    and row["sessions"] >= rule["min_sessions"]
                    and (
                        row["mean"] >= rule["adopt_posterior_mean"]
                        if trait.stage == "candidate"
                        else row["mean"] <= rule["drop_posterior_mean"]
                    )
                )
            elif trait.family == "interest":
                ready = (
                    trait.stage == "candidate"
                    and any(tag in top for tag in trait.scope_tags)
                    and active_interests < config.interest["max_active"]
                )
            else:
                pressure, appraisals, sessions, span_days = config.thresholds[trait.family]
                ready = (
                    abs(trait.pressure) >= pressure
                    and len(trait.appraisal_ids) + len(trait.counter_ids) >= appraisals
                    and trait.n_sessions >= sessions
                    and spans.get(trait.trait_id, 0.0) >= span_days
                )
            if ready:
                due.append(trait)
        return [trait.trait_id for trait in sorted(due, key=lambda trait: -abs(trait.pressure))]

    def _session(self, appraisal: Appraisal) -> str:
        if appraisal.conversation_id is not None:
            return appraisal.conversation_id
        day = datetime.fromtimestamp(appraisal.ts, self._zone).date()
        return f"{appraisal.source_kind}:{day}"


def _candidate(family: str, text: str, tags: list[str], first_ts: float, now: float) -> Trait:
    return Trait(
        trait_id=new_id("TR"),
        family=family,
        text=text,
        example=None,
        strength=0.0,
        stage="candidate",
        origin="evolved",
        version=0,
        scope_tags=tags,
        first_ts=first_ts,
        last_support_ts=None,
        cooldown_until=None,
        lp_score=None,
        attempts=None,
        landed=None,
        created_ts=now,
        updated_ts=now,
    )
