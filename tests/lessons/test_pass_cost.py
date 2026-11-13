from jarvis.lessons.pass_cost import PassCost


def test_a_pass_without_costs_totals_none():
    cost = PassCost()
    cost.add(None)
    assert cost.total is None


def test_the_first_cost_starts_the_sum_and_none_leaves_it():
    cost = PassCost()
    cost.add(None)
    cost.add(0.01)
    cost.add(None)
    assert cost.total == 0.01


def test_costs_add_in_order():
    cost = PassCost()
    cost.add(0.01)
    cost.add(0.02)
    assert cost.total == 0.01 + 0.02
