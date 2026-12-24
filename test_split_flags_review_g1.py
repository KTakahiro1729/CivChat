"""Large-review group 1, split-run / initial-condition pointers
72-76 and 105: Q6 and stance-proposal flags are year-zero-only,
the stripper recognises argparse abbreviations, and the
year-zero set is pinned by an independent enumeration so a
declaration omission is detectable (105)."""
import sys
import unittest
from pathlib import Path

import flag_declarations as fd

sys.path.insert(0, str(Path(__file__).resolve().parent
                       / '.github' / 'scripts'))
import sim_chain as chain

# Independent enumeration (105): this list is written from the
# review's findings, not derived from the declarations, so if a
# flag loses or never gains its year_zero_only declaration the
# comparison below fails instead of drifting with the table.
EXPECTED_YEAR_ZERO = {
    'prepare_only', 'sf_off', 'learning', 'learning_teaching',
    'learning_teach_trust_coef', 'history_records', 'econ_records',
    'precedent', 'governance_boundary', 'background_terms',
    'history_loss', 'history_archive_capacity',
    'history_reactivation_scale', 'history_reactivation_flat_rate',
    'norm_claims', 'world_records', 'stances', 'lifecourse',
    'media', 'institution_slots', 'separation_window',
    'q6_bothstop', 'q6_internal', 'q6_noprof', 'q6_notrade',
    'stance_proposals', 'axiom_records', 'rule_outcome_feedback',
}


class SplitFlagsReviewG1(unittest.TestCase):
    def test_year_zero_set_matches_independent_enumeration(self):
        declared = {f.dest for f in fd.FLAGS if f.year_zero_only}
        self.assertEqual(declared, EXPECTED_YEAR_ZERO)
        self.assertEqual(set(fd.YEAR_ZERO_ORDER), EXPECTED_YEAR_ZERO)

    def test_q6_and_stance_proposals_are_stripped(self):
        # 72/73: continuation segments must not carry these flags.
        stripped = chain.strip_year_zero_flags(
            '--q6-bothstop --q6-internal --q6-noprof --q6-notrade '
            '--stance-proposals --structural-evolution')
        self.assertEqual(stripped, '--structural-evolution')
        counts = fd.year_zero_value_counts()
        for opt in ('--q6-bothstop', '--q6-internal', '--q6-noprof',
                    '--q6-notrade', '--stance-proposals'):
            self.assertEqual(counts[opt], 0)

    def test_abbreviated_year_zero_flags_are_stripped(self):
        # 76: '--q6-both' uniquely abbreviates --q6-bothstop;
        # '--sf' uniquely abbreviates --sf-off.
        self.assertEqual(chain.strip_year_zero_flags(
            '--q6-both --structural-evolution'),
            '--structural-evolution')
        self.assertEqual(chain.strip_year_zero_flags(
            '--sf --structural-evolution'),
            '--structural-evolution')
        # An ambiguous abbreviation is not resolved here.
        self.assertEqual(chain.strip_year_zero_flags(
            '--stance --structural-evolution'),
            '--stance --structural-evolution')
        # An abbreviation of a non-year-zero flag is kept.
        self.assertEqual(chain.strip_year_zero_flags(
            '--struct --history-records'), '--struct')

    def test_abbreviated_value_flag_drops_its_value(self):
        # '--history-archive-cap' abbreviates a value flag: its
        # value token goes with it.
        self.assertEqual(chain.strip_year_zero_flags(
            '--history-archive-cap 5 --structural-evolution'),
            '--structural-evolution')


if __name__ == '__main__':
    unittest.main()
