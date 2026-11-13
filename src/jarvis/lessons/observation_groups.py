import numpy as np

from jarvis.config.lessons_config import LessonsConfig
from jarvis.contracts import Memory
from jarvis.lessons.rule_attrs import RuleAttrs

DAY_S = 86_400.0


class ObservationGroups:
    """Groups observations that code places together, for a model to judge as one rule.

    Two observations link when they share kind and polarity, their unit vectors meet
    `cluster_cosine`, and they were created within `cluster_window_days`; two lessons also link
    when they share an `error_class` other than None and "other" and were created within
    `error_class_window_days`. A group is a connected set of two or more observations, its
    observations in creation order, and the groups in the order of their first observation.

    Args:
        config: The grouping thresholds and windows.
    """

    def __init__(self, config: LessonsConfig) -> None:
        self._cosine = config.cluster_cosine
        self._window = config.cluster_window_days * DAY_S
        self._error_window = config.error_class_window_days * DAY_S

    def groups(self, observations: list[Memory], vectors: np.ndarray) -> list[list[Memory]]:
        """Returns the groups of `observations`, each holding two or more observations.

        Args:
            observations: The observations to group, in creation order.
            vectors: One unit vector per observation, in the same order.
        """
        parent = list(range(len(observations)))
        attrs = [RuleAttrs.of(observation) for observation in observations]

        def find(index: int) -> int:
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        for left in range(len(observations)):
            for right in range(left + 1, len(observations)):
                if self._linked(
                    observations[left],
                    observations[right],
                    attrs[left],
                    attrs[right],
                    vectors[left],
                    vectors[right],
                ):
                    parent[find(right)] = find(left)
        members: dict[int, list[Memory]] = {}
        for index, observation in enumerate(observations):
            members.setdefault(find(index), []).append(observation)
        found = [
            sorted(group, key=lambda observation: observation.created_ts)
            for group in members.values()
            if len(group) > 1
        ]
        return sorted(found, key=lambda group: group[0].created_ts)

    def _linked(
        self,
        left: Memory,
        right: Memory,
        left_attrs: RuleAttrs,
        right_attrs: RuleAttrs,
        left_vector: np.ndarray,
        right_vector: np.ndarray,
    ) -> bool:
        gap = abs(left.created_ts - right.created_ts)
        if (
            left.kind == right.kind
            and left_attrs.polarity == right_attrs.polarity
            and gap <= self._window
            and float(left_vector @ right_vector) >= self._cosine
        ):
            return True
        error_class = left_attrs.error_class
        return (
            left.kind == "lesson"
            and error_class not in (None, "other")
            and error_class == right_attrs.error_class
            and gap <= self._error_window
        )
