"""Named money-unit conversions and reserve coefficients (review B-20).

Actor finances record annual receipts/expenses in whole currency units,
while balances (``w['money']``) are in cents and one period is a quarter
of a year.  Converting an annual figure to the cents due in one period
is therefore ``annual * 100 / 4 = annual * 25``; that factor used to be
written as a bare ``*25`` (and the reserve share as a bare ``*.25``)
across fifteen modules, so neither the conversion nor the coefficient
could be traced or changed in one place.

The helpers below keep the exact arithmetic of the expressions they
replace: ``quarterly_cents`` does not round (callers that rounded keep
rounding, comparisons that did not stay unrounded), and
``expense_reserve_cents`` rounds the same product the call sites used
to round inline.
"""

# Cents in one period per unit of an annual figure: 100 cents per
# currency unit over 4 periods (quarters) per year.
QUARTERLY_CENTS_PER_ANNUAL_UNIT = 25

# Share of one period's expenses kept back as a reserve before optional
# spending (the old inline ``*25*.25``).
EXPENSE_RESERVE_FRACTION = .25

# Larger reserve share used where mining work must not eat into working
# capital (the old inline ``*20``, i.e. 25 * .8).
MINING_RESERVE_FRACTION = .8

# Share of one period's expenses charged as the period's due amount;
# the rest is the household/ordinary overhead separated in engine.begin
# (the old inline ``*.92`` there).
DUE_FRACTION_OF_QUARTERLY_EXPENSES = .92


def quarterly_cents(annual):
    """One period's amount in cents for an annual figure, unrounded."""
    return annual * QUARTERLY_CENTS_PER_ANNUAL_UNIT


def expense_reserve_cents(annual_expenses, fraction=EXPENSE_RESERVE_FRACTION):
    """Reserve in cents: ``fraction`` of one period's expenses, rounded."""
    return round(quarterly_cents(annual_expenses) * fraction)
