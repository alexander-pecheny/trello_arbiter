import pytest

from trello_arbiter import determine_longest_ordered_sublist


def show_vals(lst, sublist):
    return [lst[i] for i in sublist]


TEST_CASES = [
    ([1000, 999, 1, 2, 3, 5, 4, 6, 7, -123], [1, 2, 3, 5, 6, 7]),
    ([1000, 999, 1, 2, 3, 5, 4, 6, 7, -123, 8, 7, 12], [1, 2, 3, 5, 6, 7, 8, 12]),
    ([10, 9, 8, 7, 6, 5, 4, 3, 2, 1], [10]),
    ([], []),
    ([1, 2, 3, 4], [1, 2, 3, 4]),
    ([1, 2, 3, 2, 4, 7], [1, 2, 3, 4, 7]),
]


@pytest.mark.parametrize("lst,sublist", TEST_CASES)
def test_longest_sublist(lst, sublist):
    tested_sublist = determine_longest_ordered_sublist(lst)
    assert show_vals(lst, tested_sublist) == sublist
