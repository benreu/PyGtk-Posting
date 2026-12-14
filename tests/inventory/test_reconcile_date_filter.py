import unittest
import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase

# dates nothing else in the restore copy was reconciled on
OWN_A = '2031-03-14'	# only on account a
OWN_B = '2031-04-02'	# only on account b
SHARED = '2031-05-09'	# on both


class ReconcileDateFilter:
	'''Filter by reconcile date, in Reports > Credit card statement history and
	Reports > Bank statements, offers only the chosen account's statement
	dates, and its completion finds a date by any part of it as shown'''

	flag = None # the gl_accounts column that puts an account in the window
	date_column = None # statement_store's date_reconciled::text

	def make_gui(self):
		raise NotImplementedError

	def setUp(self):
		super().setUp()
		# the restore copy holds the user's own settings
		self.cursor.execute("UPDATE settings SET date_format = 'FMMon DD YYYY'")
		self.a = self.new_account('Reconcile filter A')
		self.b = self.new_account('Reconcile filter B')
		self.tx = self.one("INSERT INTO gl_transactions (date_inserted) "
							"VALUES (%s) RETURNING id", (OWN_A,))
		self.entry(self.a, OWN_A)
		self.entry(self.a, SHARED)
		self.entry(self.a, None)
		self.entry(self.b, OWN_B)
		self.entry(self.b, SHARED)
		self.DB.commit()
		self.gui = self.make_gui()
		# Linked loads on a thread of its own connection, which cannot see
		# this test's rows
		self.widget('radiobutton_single').set_active(True)

	def new_account(self, name):
		number = self.one("SELECT COALESCE(MAX(number), 1000) + 1 "
							"FROM gl_accounts WHERE number BETWEEN 1000 AND 1999")
		return self.one("INSERT INTO gl_accounts (name, type, number, "
						"parent_number, %s) VALUES (%%s, 1, %%s, 1000, True) "
						"RETURNING number" % self.flag, (name, number))

	def entry(self, account, date_reconciled):
		self.cursor.execute("INSERT INTO gl_entries (amount, debit_account, "
							"date_inserted, reconciled, date_reconciled, "
							"transaction_description, gl_transaction_id) "
							"VALUES (10.00, %s, %s, %s, %s, 'reconcile filter', "
							"%s)", (account, OWN_A, date_reconciled is not None,
							date_reconciled, self.tx))

	def widget(self, name):
		builder = getattr(self.gui, 'builder', self.gui)
		return builder.get_object(name)

	def choose_account(self, account):
		self.assertTrue(self.widget('combobox1').set_active_id(str(account)))

	def offered(self):
		return [row[0] for row in self.widget('reconcile_date_store')]

	def row_for(self, date_sort):
		store = self.widget('reconcile_date_store')
		for row in store:
			if row[0] == date_sort:
				return row.iter
		self.fail('%s is not offered' % date_sort)

	def matches(self, key, date_sort):
		completion = self.widget('reconcile_date_completion')
		return self.gui.reconcile_date_match_func(completion, key,
												self.row_for(date_sort))

	def loaded_reconcile_dates(self):
		return {row[self.date_column] for row in self.widget('statement_store')}

	def test_only_the_chosen_accounts_dates_are_offered(self):
		self.choose_account(self.a)
		self.assertEqual(self.offered(), ['0', '1', '2', OWN_A, SHARED])
		self.choose_account(self.b)
		self.assertEqual(self.offered(), ['0', '1', '2', OWN_B, SHARED])

	def test_a_date_the_next_account_lacks_falls_back_to_no_filter(self):
		self.choose_account(self.a)
		self.widget('reconcile_date_combo').set_active_id(OWN_A)
		self.assertEqual(self.loaded_reconcile_dates(), {OWN_A})
		self.choose_account(self.b)
		combo = self.widget('reconcile_date_combo')
		self.assertEqual(combo.get_active_id(), '0')
		self.assertEqual(self.gui.date_filter, '')
		self.assertEqual(self.widget('reconcile_date_combo_entry').get_text(),
							'No filter')
		self.assertEqual(self.loaded_reconcile_dates(), {OWN_B, SHARED})

	def test_a_date_the_next_account_has_is_kept(self):
		self.choose_account(self.a)
		self.widget('reconcile_date_combo').set_active_id(SHARED)
		self.choose_account(self.b)
		self.assertEqual(self.widget('reconcile_date_combo').get_active_id(),
							SHARED)
		self.assertEqual(self.loaded_reconcile_dates(), {SHARED})

	def test_typed_text_is_replaced_by_the_filter_in_use(self):
		self.choose_account(self.a)
		self.widget('reconcile_date_combo').set_active_id(SHARED)
		# typing leaves the combo with no active row; the filter stays
		self.widget('reconcile_date_combo_entry').set_text('mar')
		self.assertIsNone(self.widget('reconcile_date_combo').get_active_id())
		self.choose_account(self.b)
		self.assertEqual(self.widget('reconcile_date_combo').get_active_id(),
							SHARED)
		self.assertEqual(self.widget('reconcile_date_combo_entry').get_text(),
							'May 09 2031')

	def test_the_month_day_or_year_finds_a_date(self):
		self.choose_account(self.a)
		for key in ('mar', '14', '2031', 'mar 2031', '14 mar', 'mar 14 2031'):
			self.assertTrue(self.matches(key, OWN_A), key)
		for key in ('apr', 'mar 15', '2030', '04'):
			self.assertFalse(self.matches(key, OWN_A), key)

	def test_the_fixed_filters_match_their_names_not_their_ids(self):
		self.choose_account(self.a)
		self.assertTrue(self.matches('no', '0'))
		self.assertTrue(self.matches('all', '1'))
		self.assertTrue(self.matches('unrec', '2'))
		self.assertFalse(self.matches('1', '1'))
		self.assertFalse(self.matches('2', '2'))

	def test_picking_a_completion_applies_the_filter(self):
		self.choose_account(self.a)
		entry = self.widget('reconcile_date_combo_entry')
		entry.set_text('mar') # what typing does: the combo loses its row
		completion = self.widget('reconcile_date_completion')
		completion.emit('match-selected', self.widget('reconcile_date_store'),
							self.row_for(OWN_A))
		self.assertEqual(self.widget('reconcile_date_combo').get_active_id(),
							OWN_A)
		self.assertEqual(self.gui.date_filter,
							"WHERE date_reconciled = '%s'" % OWN_A)
		self.assertEqual(entry.get_text(), 'Mar 14 2031')
		self.assertEqual(self.loaded_reconcile_dates(), {OWN_A})


class CreditCardStatementHistoryTest(ReconcileDateFilter, DBTestCase):
	flag = 'credit_card_account'
	date_column = 5

	def make_gui(self):
		from reports import credit_card_statement_history
		return credit_card_statement_history.CreditCardHistoryGUI()


class BankStatementsTest(ReconcileDateFilter, DBTestCase):
	flag = 'deposits'
	date_column = 6

	def make_gui(self):
		from reports import bank_statements
		return bank_statements.BankStatementsGUI()


if __name__ == '__main__':
	unittest.main()
