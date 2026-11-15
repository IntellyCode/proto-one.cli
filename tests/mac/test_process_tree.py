from jarvis.mac.process_tree import ProcessTree


def tree(table: dict[int, int]) -> ProcessTree:
    return ProcessTree(lambda pid: table.get(pid, 0))


def test_the_lineage_lists_the_process_and_its_ancestors_nearest_first():
    assert tree({900: 800, 800: 700, 700: 1}).lineage(900) == [900, 800, 700]


def test_the_tmux_client_chain_follows_the_own_chain():
    parents = {900: 800, 800: 1, 700: 600, 600: 1}
    lineage = ProcessTree(lambda pid: parents.get(pid, 0), lambda: [700]).lineage(900)
    assert lineage == [900, 800, 700, 600]


def test_a_cycle_ends_the_lineage():
    assert tree({900: 800, 800: 900}).lineage(900) == [900, 800]
