import pytest

from cranediag.replay import evaluate

A = {"signal": "a", "op": "eq", "value": 1}
B = {"signal": "b", "op": "eq", "value": 1}

@pytest.mark.parametrize("left,right,conjunction,disjunction", [
    (None, 0, False, None), (None, 1, None, True), (None, None, None, None),
    (1, 0, False, True), (1, 1, True, True), (0, 0, False, False),
])
def test_three_value_truth_table(left, right, conjunction, disjunction):
    values = {"a": left, "b": right}
    def sample(name):
        return None if values[name] is None else {"value": values[name]}
    assert evaluate({"all": [A, B]}, sample) is conjunction
    assert evaluate({"any": [A, B]}, sample) is disjunction
    assert evaluate({"not": A}, sample) is (None if left is None else not bool(left))
