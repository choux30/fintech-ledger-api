from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from tests.helpers import balances, counts, payment, reverse_path


def race(n, send):
    start = Barrier(n, timeout=10)

    def worker(i):
        start.wait()
        return send(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(worker, range(n)))


def test_concurrent_duplicates_post_exactly_once(write):
    before = counts()
    results = race(8, lambda _: write(payment(), "same"))
    assert {r.status_code for r in results} == {201}
    assert len({r.content for r in results}) == 1
    assert tuple(b - a for a, b in zip(before, counts(), strict=True)) == (0, 1, 2, 3, 1)


def test_concurrent_posts_have_no_lost_updates(client, write):
    results = race(10, lambda i: write(payment(i + 1)))
    assert all(r.status_code == 201 for r in results)
    assert balances(client)["1010"] == balances(client)["4010"] == 55


def test_only_one_competing_withdrawal_can_spend_cash(client, write):
    write(payment(100))
    results = race(2, lambda _: write(payment(75, "5010", "1010")))
    assert sorted(r.status_code for r in results) == [201, 422]
    assert balances(client)["1010"] == 25


def test_concurrent_reversals_have_one_winner(client, write):
    path = reverse_path(write(payment()).json())
    results = race(2, lambda _: write(path=path))
    assert sorted(r.status_code for r in results) == [201, 409]
    assert balances(client)["1010"] == 0


def test_opposite_lock_orders_finish_with_exact_balances(client, write):
    write(payment(200))
    results = race(8, lambda i: write(payment(10, "4010", "1010") if i % 2 else payment(10)))
    assert all(r.status_code == 201 for r in results)
    assert balances(client)["1010"] == 200


def test_competing_bodies_under_one_key_conflict(client, write):
    results = race(2, lambda i: write(payment(i + 1), "collision"))
    assert sorted(r.status_code for r in results) == [201, 409]
    winner = next(r.json() for r in results if r.status_code == 201)
    assert balances(client)["1010"] == winner["postings"][0]["amount_cents"]
