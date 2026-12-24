import unittest

import money_units


class MoneyUnits(unittest.TestCase):
    def test_quarterly_cents_matches_old_factor(self):
        # The old inline conversion was annual * 25 (100 cents per unit
        # over 4 quarters), unrounded at the call site.
        for annual in (0, 1, 37, 1000, 12345, 999999):
            self.assertEqual(money_units.quarterly_cents(annual), annual * 25)
        self.assertEqual(money_units.QUARTERLY_CENTS_PER_ANNUAL_UNIT, 25)

    def test_expense_reserve_matches_old_expression(self):
        # The old inline reserve was round(annual_expenses * 25 * .25).
        for annual in (0, 1, 2, 3, 37, 100, 1000, 12345, 999999):
            self.assertEqual(money_units.expense_reserve_cents(annual),
                             round(annual * 25 * .25))
        self.assertEqual(money_units.EXPENSE_RESERVE_FRACTION, .25)

    def test_mining_reserve_matches_old_expression(self):
        # The old inline mining reserve was round(annual_expenses * 20).
        for annual in (0, 1, 3, 37, 100, 1000, 12345, 999999):
            self.assertEqual(
                money_units.expense_reserve_cents(
                    annual, money_units.MINING_RESERVE_FRACTION),
                round(annual * 20))
        self.assertEqual(money_units.MINING_RESERVE_FRACTION, .8)

    def test_due_fraction_value(self):
        self.assertEqual(money_units.DUE_FRACTION_OF_QUARTERLY_EXPENSES, .92)


if __name__ == '__main__':
    unittest.main()
