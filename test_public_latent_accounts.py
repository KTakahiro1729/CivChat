import unittest
import engine as e
import community as c
import latent


class PublicAccounts(unittest.TestCase):
    """B-05: public departments 11/12/13 receive their budget in full,
    so their expenditure due must not carry the .92 factor."""

    def setUp(self):
        self.w = e.init(40001, 44, 'full')
        e.begin(self.w)

    def expected_due(self, k, factor):
        w = self.w
        a = w['actors'][k]
        reg = w['regions'][e.site_region(w, a['location'])]
        return e.cents(a['finances']['annual_expenses'] / 4
                       * reg['cost_index'] / a['cost_base'] * factor)

    def test_public_due_has_no_expenditure_factor(self):
        for k in c.PUBLIC:
            self.assertEqual(self.w['actors'][k]['due'],
                             self.expected_due(k, 1))

    def test_other_due_keeps_expenditure_factor(self):
        k = next(k for k, a in self.w['actors'].items()
                 if k not in c.PUBLIC and a['type'] == 'person')
        self.assertEqual(self.w['actors'][k]['due'],
                         self.expected_due(k, .92))


class LatentAccounts(unittest.TestCase):
    """B-06: a latent account is not gated by its balance in either
    direction, so it is not a one-way sink."""

    def setUp(self):
        self.w = e.init(40001, 44, 'full')
        e.begin(self.w)

    def test_latent_account_can_pay_from_zero_balance(self):
        w = self.w
        w['money']['latent:U-test'] = 0
        before = w['money']['01']
        self.assertTrue(e.pay(w, 'latent:U-test', '01', 5000, 'L-test'))
        self.assertEqual(w['money']['latent:U-test'], -5000)
        self.assertEqual(w['money']['01'], before + 5000)
        e.audit(w)

    def test_latent_run_conserves_money(self):
        w = self.w
        w['latent_version'] = 1
        total = sum(w['money'].values())
        for _ in range(8):
            latent.run(w, e)
            w['period'] += 1
        self.assertEqual(sum(w['money'].values()), total)


if __name__ == '__main__':
    unittest.main()
