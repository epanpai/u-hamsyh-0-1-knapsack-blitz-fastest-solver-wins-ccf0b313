#!/usr/bin/env python3
"""Exact 0/1 knapsack solver for a batch of cases.

Reads the only file in /input (T cases; each case is N, W, then N
weight/value pairs) and writes one maximum total value per case to
/output/<id>.out.

Method, chosen per case by estimated cost (every case is guaranteed to
meet a bound that makes one of these fast):
  * every usable item fits      -> sum of values
  * branch and bound            -> tried first, with a node budget
  * DP over capacities          -> packed into one big integer
  * DP over values (min weight) -> packed into one big integer
  * meet in the middle          -> for few items, huge weights/values

Branch and bound (items in value-per-weight order, exact integer
fractional-knapsack bound from prefix sums) settles most cases in a
few hundred nodes.  It is only a shortcut: if it spends its node
budget -- tightly correlated values, where the bound is weak -- the
case falls through to a DP or meet in the middle, which the case
bounds guarantee is fast.  Exactness never depends on the budget.

Packed DP: the whole DP table lives in one Python int, one fixed-width
field per capacity (or per value), with a guard bit at the top of each
field.  One item transition is a shift, an add, and a parallel
field-wise max (or min) built from a subtraction against the guard
bits, so the inner loop runs in C big-integer code instead of Python.
Field widths are chosen so no field ever carries into its neighbour:
in the capacity DP a field holds a subset value (at most the total
value, below the guard bit), and in the value DP a field holds a
subset weight or an "infinity" of W + 1 plus subset weights, all far
below the 2**63 guard bit of its 64-bit fields.
"""

import os
from bisect import bisect_right
from itertools import accumulate


def capacity_dp(items, cap, total_value):
    """Max value within cap; items are (weight, value), weight <= cap."""
    # Field width: a multiple of 8 bits, guard bit above total_value.
    width = ((total_value.bit_length() + 8) // 8) * 8
    nbytes = width // 8
    fields = cap + 1
    guard = int.from_bytes(
        (1 << (width - 1)).to_bytes(nbytes, "little") * fields, "little"
    )
    ones = int.from_bytes(
        (b"\x01" + b"\x00" * (nbytes - 1)) * fields, "little"
    )
    full = int.from_bytes(b"\xff" * (nbytes * fields), "little")
    field_mask = (1 << width) - 1
    masks = {}
    dp = 0
    for weight, value in items:
        mask = masks.get(weight)
        if mask is None:
            # Fields below `weight` may not take this item; fields
            # above `cap` are cut off by `full`.
            mask = full ^ ((1 << (weight * width)) - 1)
            masks[weight] = mask
        cand = ((dp << (weight * width)) + value * ones) & mask
        # Guard bit of a field is set exactly where dp >= cand there.
        take_dp = (((dp | guard) - cand) & guard) >> (width - 1)
        take_dp *= field_mask  # expand each guard bit to its field
        dp = (dp & take_dp) | (cand & ~take_dp)
    return (dp >> (cap * width)) & field_mask


def value_dp(items, cap, total_value):
    """Max value whose minimum weight is at most cap (64-bit fields)."""
    from array import array

    width = 64
    fields = total_value + 1
    inf = cap + 1
    guard = int.from_bytes((b"\x00" * 7 + b"\x80") * fields, "little")
    ones = int.from_bytes((b"\x01" + b"\x00" * 7) * fields, "little")
    full = int.from_bytes(b"\xff" * (8 * fields), "little")
    inf_fields = inf * ones
    masks = {}
    dp = inf_fields - inf  # field 0 is weight 0, the rest infinity
    for weight, value in items:
        pair = masks.get(value)
        if pair is None:
            high = full ^ ((1 << (value * width)) - 1)
            pair = (high, inf_fields & (full ^ high))
            masks[value] = pair
        high, low_inf = pair
        cand = (((dp << (value * width)) + weight * ones) & high) | low_inf
        # Guard bit of a field is set exactly where cand >= dp there,
        # i.e. where the old (smaller or equal) weight stays.
        take_dp = (((cand | guard) - dp) & guard) >> (width - 1)
        take_dp *= (1 << width) - 1
        dp = (dp & take_dp) | (cand & ~take_dp)
    weights = array("Q")
    weights.frombytes(dp.to_bytes(8 * fields, "little"))
    for value in range(total_value, -1, -1):
        if weights[value] <= cap:
            return value
    return 0


def pareto(items, cap, shift, value_mask):
    """Pareto frontier of subset (weight, value) pairs, weight <= cap.

    Subsets are encoded as single ints (weight << shift | value) so
    enumeration and sorting stay in C loops.
    """
    keys = [0]
    for weight, value in items:
        delta = (weight << shift) | value
        keys += [key + delta for key in keys]
    keys.sort()
    weights = []
    values = []
    best = -1
    limit = ((cap + 1) << shift) - 1
    for key in keys:
        if key > limit:
            break
        value = key & value_mask
        if value > best:
            best = value
            weights.append(key >> shift)
            values.append(value)
    return weights, values


def meet_in_the_middle(items, cap, total_value):
    shift = max(1, total_value.bit_length())
    value_mask = (1 << shift) - 1
    half = len(items) // 2
    left_w, left_v = pareto(items[:half], cap, shift, value_mask)
    right_w, right_v = pareto(items[half:], cap, shift, value_mask)
    if len(left_w) > len(right_w):
        left_w, right_w = right_w, left_w
        left_v, right_v = right_v, left_v
    best = 0
    for weight, value in zip(left_w, left_v):
        idx = bisect_right(right_w, cap - weight) - 1
        total = value + right_v[idx]
        if total > best:
            best = total
    return best


def compress_by_weight(items, cap):
    """Keep, per weight, only the values that could ever be taken.

    At most cap // weight items of one weight fit, and a solution
    using that many of them uses the most valuable ones.
    """
    groups = {}
    for weight, value in items:
        group = groups.get(weight)
        if group is None:
            groups[weight] = [value]
        else:
            group.append(value)
    kept = []
    for weight, values in groups.items():
        limit = cap // weight
        if len(values) > limit:
            values.sort(reverse=True)
            del values[limit:]
        kept.extend((weight, value) for value in values)
    return kept


def branch_and_bound(items, cap, node_limit):
    """Exact search in value-per-weight order, or None past the budget.

    The bound at a node is the fractional knapsack over the remaining
    items, floored to an integer: whole items that fit (found by
    binary search in the prefix weights) plus a floored fraction of
    the next item.  No integer solution beats that bound, so pruning
    nodes whose bound cannot beat the incumbent is exact.
    """
    ordered = sorted(items, key=lambda item: item[1] / item[0], reverse=True)
    n = len(ordered)
    ws = [w for w, _ in ordered]
    vs = [v for _, v in ordered]
    prefix_w = [0, *accumulate(ws)]
    prefix_v = [0, *accumulate(vs)]
    # Greedy incumbent: take in order whatever still fits.
    best = 0
    room = cap
    for w, v in ordered:
        if w <= room:
            room -= w
            best += v
    nodes = 0
    stack = [(0, cap, 0)]
    while stack:
        idx, room, value = stack.pop()
        nodes += 1
        if nodes > node_limit:
            return None
        if value > best:
            best = value
        if idx >= n:
            continue
        # Whole remaining items that fit, then a fraction of the next.
        end = bisect_right(prefix_w, prefix_w[idx] + room, idx, n + 1) - 1
        bound = value + (prefix_v[end] - prefix_v[idx])
        if end < n:
            bound += (room - (prefix_w[end] - prefix_w[idx])) * vs[end] // ws[end]
        if bound <= best:
            continue
        stack.append((idx + 1, room, value))
        if ws[idx] <= room:
            stack.append((idx + 1, room - ws[idx], value + vs[idx]))
    return best


def solve_case(weights, values, cap):
    if cap == 0 or not weights:
        return 0
    total_weight = sum(weights)
    if total_weight <= cap:
        return sum(values)
    if max(weights) <= cap and min(values) > 0:
        items = list(zip(weights, values))
        total_value = sum(values)
    else:
        items = [
            (w, v) for w, v in zip(weights, values) if w <= cap and v > 0
        ]
        if not items:
            return 0
        total_weight = sum(w for w, _ in items)
        total_value = sum(v for _, v in items)
        if total_weight <= cap:
            return total_value
    n = len(items)
    if n == 1:
        return items[0][1]
    # Estimated fallback work: packed-DP bytes touched, or subsets
    # enumerated for meet in the middle, in comparable units.
    field_bytes = (total_value.bit_length() + 8) // 8
    cap_cost = n * (cap + 1) * field_bytes
    value_cost = n * (total_value + 1) * 8
    mitm_cost = (1 << ((n + 1) // 2)) * 96 if n <= 32 else None
    fallback_cost = min(cap_cost, value_cost)
    if mitm_cost is not None:
        fallback_cost = min(fallback_cost, mitm_cost)
    if n > 600 and cap_cost <= value_cost:
        # Few distinct weights can matter when the capacity is the
        # small side; this also shrinks the branch-and-bound sort.
        items = compress_by_weight(items, cap)
        n = len(items)
        if sum(w for w, _ in items) <= cap:
            return sum(v for _, v in items)
        cap_cost = n * (cap + 1) * field_bytes
        fallback_cost = min(cap_cost, value_cost)
    if n <= 2000:
        # Skip the search when values are tightly proportional to
        # weights (the fractional bound then barely prunes) -- the
        # fallback is guaranteed fast for exactly those cases.
        ratios = [v / w for w, v in items]
        if max(ratios) > min(ratios) * 1.002:
            budget = min(60000, max(3000, fallback_cost // 150))
            answer = branch_and_bound(items, cap, budget)
            if answer is not None:
                return answer
    if mitm_cost is not None and mitm_cost <= cap_cost and mitm_cost <= value_cost:
        return meet_in_the_middle(items, cap, total_value)
    if cap_cost <= value_cost:
        return capacity_dp(items, cap, total_value)
    return value_dp(items, cap, total_value)


def main():
    name = os.listdir("/input")[0]
    with open("/input/" + name, "rb") as handle:
        data = handle.read()
    numbers = list(map(int, data.split()))
    answers = []
    pos = 1
    for _ in range(numbers[0]):
        count = numbers[pos]
        cap = numbers[pos + 1]
        pos += 2
        segment = numbers[pos:pos + 2 * count]
        pos += 2 * count
        answers.append(solve_case(segment[0::2], segment[1::2], cap))
    stem = name[:-3] if name.endswith(".in") else name
    os.makedirs("/output", exist_ok=True)
    with open("/output/" + stem + ".out", "wb") as handle:
        handle.write(("\n".join(map(str, answers)) + "\n").encode())


if __name__ == "__main__":
    main()
