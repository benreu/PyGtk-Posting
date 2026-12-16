import unittest
from unittest import mock
from datetime import date
from decimal import Decimal
import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from ledger_fixtures import LedgerTestCase

# years no real company here has entries or fiscal years in
BEFORE = date(1989, 12, 30)
MARCH = date(1990, 3, 5)
JUNE = date(1990, 6, 15)
NEXT_YEAR = date(1991, 1, 4)
NO_YEAR = date(1980, 2, 2)


class YearsTestCase(LedgerTestCase):
	'''a fiscal year of its own, 1990, and 1991 after it'''

	def setUp(self):
		super().setUp()
		self.year, self.next_year = [self.one("INSERT INTO fiscal_years "
					"(name, start_date, end_date, active) VALUES (%s, %s, %s, True) "
					"RETURNING id", (str(year), date(year, 1, 1),
					date(year, 12, 31))) for year in (1990, 1991)]
		self.cash = self.new_account('Test cash', 1)
		self.card = self.new_account('Test card', 5)
		self.sales = self.new_account('Test sales', 4)
		self.supplies = self.new_account('Test supplies', 3)
		self.DB.commit()


class AccountTransactionsTestCase(YearsTestCase):
	def setUp(self):
		super().setUp()
		import account_transactions
		self.gui = account_transactions.GUI()
		self.store = self.gui.account_treestore
		self.choose_year(self.year)

	def get(self, name):
		return self.gui.builder.get_object(name)

	def choose_year(self, year):
		self.get('combobox2').set_active_id(str(year))

	def choose_account(self, number):
		self.DB.commit() # the window rolls back once it has read
		for row in self.gui.completion_liststore:
			if row[0] == str(number):
				self.gui.account_match_selected(None,
										self.gui.completion_liststore, row.iter)
				return
		self.fail('account %s is not in the list' % number)

	def show(self, how):
		self.get({'monthly': 'radiobutton1', 'daily': 'radiobutton2',
					'individually': 'radiobutton3'}[how]).set_active(True)

	def rows(self):
		'''(date, amount, balance) of the rows on the top level'''
		return [(row[0] if row[1] != 'Brought forward' else row[1],
					round(row[4], 2), round(row[5], 2)) for row in self.store]


class AccountTransactionsTest(AccountTransactionsTestCase):
	def test_a_line_goes_by_its_own_date(self):
		'''an invoice posted in one year and paid in the next: its transaction is
		dated the first, its income the second, and that is where Profit and loss
		has it too'''
		transaction = self.new_transaction(JUNE)
		self.entry(NEXT_YEAR, Decimal('80.00'), credit = self.sales,
					transaction_id = transaction)
		self.show('individually')
		self.choose_account(self.sales)
		self.assertEqual(self.rows(), [])
		self.choose_year(self.next_year)
		self.assertEqual(self.rows(), [('1991-01-04', 80.0, 80.0)])

	def test_the_balance_takes_off_what_goes_the_other_way(self):
		self.entry(MARCH, Decimal('100.00'), debit = self.cash,
					credit = self.sales)
		self.entry(JUNE, Decimal('30.00'), debit = self.supplies,
					credit = self.cash)
		self.show('individually')
		self.choose_account(self.cash)
		self.assertEqual(self.rows(), [('Brought forward', 0.0, 0.0),
										('1990-03-05', 100.0, 100.0),
										('1990-06-15', 30.0, 70.0)])

	def test_income_and_debts_read_as_positive(self):
		'''they grow with a credit. The amount of a line is never negative, only
		the balance goes down'''
		self.entry(MARCH, Decimal('100.00'), debit = self.supplies,
					credit = self.card)
		self.entry(JUNE, Decimal('40.00'), debit = self.card,
					credit = self.cash)
		self.entry(MARCH, Decimal('75.00'), debit = self.cash,
					credit = self.sales)
		self.show('individually')
		self.choose_account(self.card)
		self.assertEqual(self.rows()[1:], [('1990-03-05', 100.0, 100.0),
											('1990-06-15', 40.0, 60.0)])
		self.choose_account(self.sales)
		self.assertEqual(self.rows(), [('1990-03-05', 75.0, 75.0)])
		self.show('monthly')
		self.assertEqual(self.rows(), [('1990-03-01', 75.0, 75.0)])

	def test_a_year_starts_from_what_was_there(self):
		self.entry(BEFORE, Decimal('500.00'), debit = self.cash,
					credit = self.sales)
		self.entry(MARCH, Decimal('20.00'), debit = self.supplies,
					credit = self.cash)
		for how in ('individually', 'daily', 'monthly'):
			with self.subTest(how = how):
				self.show(how)
				self.choose_account(self.cash)
				self.assertEqual(self.rows()[0],
									('Brought forward', 0.0, 500.0))
				self.assertEqual(self.rows()[-1][2], 480.0)

	def test_income_starts_every_year_at_zero(self):
		self.entry(BEFORE, Decimal('500.00'), debit = self.cash,
					credit = self.sales)
		self.entry(MARCH, Decimal('20.00'), debit = self.cash,
					credit = self.sales)
		self.show('individually')
		self.choose_account(self.sales)
		self.assertEqual(self.rows(), [('1990-03-05', 20.0, 20.0)])

	def test_all_years_leave_nothing_out(self):
		'''not even a line whose date is in no fiscal year, which no year shows'''
		self.entry(NO_YEAR, Decimal('7.00'), debit = self.cash,
					credit = self.sales)
		self.entry(MARCH, Decimal('20.00'), debit = self.cash,
					credit = self.sales)
		self.show('individually')
		self.choose_account(self.cash)
		self.get('fiscal_checkbutton').set_active(True)
		self.assertEqual(self.rows(), [('1980-02-02', 7.0, 7.0),
										('1990-03-05', 20.0, 27.0)])
		self.choose_year(self.next_year) # unchecks All
		self.assertEqual(self.rows(), [('Brought forward', 0.0, 27.0)])

	def test_the_row_brought_forward_has_no_amount(self):
		self.choose_account(self.cash)
		cell = mock.Mock()
		self.gui.amount_cell_func(None, cell, self.store, self.store[0].iter,
									None)
		cell.set_property.assert_called_once_with('text', '')

	def test_an_entry_with_the_account_on_both_sides_changes_nothing(self):
		self.entry(MARCH, Decimal('15.00'), debit = self.cash,
					credit = self.cash)
		for how in ('individually', 'daily', 'monthly'):
			with self.subTest(how = how):
				self.show(how)
				self.choose_account(self.cash)
				self.assertEqual(self.rows()[-1][2], 0.0)

	def test_a_large_balance_keeps_its_cents(self):
		self.entry(MARCH, Decimal('1234567.89'), debit = self.cash,
					credit = self.sales)
		self.choose_account(self.cash)
		cell = mock.Mock()
		self.gui.balance_cell_func(None, cell, self.store, self.store[-1].iter,
									None)
		cell.set_property.assert_called_once_with('text', '1,234,567.89')

	def test_every_view_ends_on_the_figure_of_the_trial_balance(self):
		from db import ledger
		self.entry(BEFORE, Decimal('250.00'), debit = self.cash,
					credit = self.card)
		self.entry(MARCH, Decimal('100.00'), debit = self.cash,
					credit = self.sales)
		self.entry(MARCH, Decimal('33.10'), debit = self.supplies,
					credit = self.card)
		self.entry(JUNE, Decimal('300.00'), debit = self.card,
					credit = self.cash)
		self.entry(JUNE, Decimal('12.25'), debit = self.sales,
					credit = self.cash)
		self.entry(NEXT_YEAR, Decimal('9.00'), debit = self.supplies,
					credit = self.cash)
		self.DB.commit()
		trial = {row[0]: row for row in ledger.account_balances(date(1990, 1, 1),
														date(1990, 12, 31))}
		for number, sign, figure in ((self.cash, 1, 37.75),
									(self.card, -1, -16.90),
									(self.sales, -1, 87.75),
									(self.supplies, 1, 33.10)):
			opening, debits, credits = trial[number][4:]
			closing = float(sign * (opening + debits - credits))
			self.assertEqual(closing, figure)
			for how in ('individually', 'daily', 'monthly'):
				with self.subTest(number = number, how = how):
					self.show(how)
					self.choose_account(number)
					self.assertEqual(self.rows()[-1][2], figure)

	def test_looking_up_skips_rows_that_are_no_entry(self):
		entry = self.entry(MARCH, Decimal('20.00'), debit = self.cash,
							credit = self.sales)
		self.show('individually')
		self.choose_account(self.cash)
		selection = self.gui.treeview.get_selection()
		with mock.patch.object(self.gui, 'selection_changed'), \
				mock.patch('gi.repository.Gtk.Menu.popup_at_pointer'), \
				mock.patch('reports.gl_entry_lookup.GlEntryLookupGUI') as lookup:
			selection.select_path(0)
			self.gui.gl_entry_lookup_activated(None)
			lookup.assert_not_called()
			selection.select_path(1)
			self.gui.gl_entry_lookup_activated(None)
			lookup.assert_called_once_with((entry,))


class AccountTotalsTest(AccountTransactionsTestCase):
	'''the totals of parent accounts, and the accounts summary'''

	def total(self, number, rows = None):
		for row in rows or self.store:
			if row[2] == number:
				return round(row[4], 2)
			found = self.total(number, list(row.iterchildren())) \
						if row.model.iter_has_child(row.iter) else None
			if found != None:
				return found

	def test_an_account_below_zero_takes_off_from_its_parent(self):
		drawers = self.new_account('Test drawers', 1)
		full = self.new_account('Test full drawer', 1, drawers)
		empty = self.new_account('Test empty drawer', 1, drawers)
		self.entry(MARCH, Decimal('100.00'), debit = full, credit = self.sales)
		self.entry(MARCH, Decimal('30.00'), debit = self.supplies, credit = empty)
		self.DB.commit()
		self.gui.account_summary_clicked(None)
		self.assertEqual(self.total(full), 100.0)
		self.assertEqual(self.total(empty), -30.0)
		self.assertEqual(self.total(drawers), 70.0)

	def test_a_parent_shows_what_was_posted_to_itself(self):
		parent = self.new_account('Test parent', 3)
		child = self.new_account('Test child', 3, parent)
		self.entry(MARCH, Decimal('11.00'), debit = child, credit = self.cash)
		self.entry(MARCH, Decimal('4.00'), debit = parent, credit = self.cash)
		self.DB.commit()
		self.gui.completion_liststore.append([str(parent), 'Test parent', True])
		self.show('individually')
		self.choose_account(parent)
		top = self.store[0]
		self.assertEqual(round(top[4], 2), 15.0)
		below = list(top.iterchildren())
		self.assertEqual([(row[2], round(row[4], 2)) for row in below],
							[(parent, 4.0), (child, 11.0)])
		# and its entries can be reached from there
		self.gui.cursor_double_clicked(None, below[0].path, None)
		self.assertEqual(self.rows(), [('1990-03-05', 4.0, 4.0)])
		# an expense starts over, so the next year has no row for it
		self.choose_year(self.next_year)
		self.choose_account(parent)
		self.assertEqual([row[2] for row in self.store[0].iterchildren()],
							[child])

	def test_the_summary_follows_the_year(self):
		self.entry(MARCH, Decimal('100.00'), debit = self.cash,
					credit = self.sales)
		self.entry(NEXT_YEAR, Decimal('60.00'), debit = self.cash,
					credit = self.sales)
		self.DB.commit()
		self.gui.account_summary_clicked(None)
		self.assertEqual(self.total(self.cash), 100.0)
		self.assertEqual(self.total(self.sales), 100.0)
		self.choose_year(self.next_year)
		self.assertEqual(self.total(self.cash), 160.0)
		self.assertEqual(self.total(self.sales), 60.0)


class ReportsTest(YearsTestCase):
	'''Net worth and Profit and loss add up the same accounts'''

	def amounts(self, store, number_column, name_column, amount_column):
		found = {}
		def note (model, path, iter_):
			row = model[iter_]
			found[row[name_column]] = Decimal(row[amount_column])
		store.foreach(note)
		return found

	def test_net_worth_is_assets_less_what_is_owed(self):
		from reports import net_worth
		def read ():
			self.DB.commit()
			gui = net_worth.NetWorthGUI()
			return (Decimal(gui.get_object('income_amount_label').get_label()),
					self.amounts(gui.account_treestore, 0, 1, 2))
		before, accounts = read()
		self.entry(MARCH, Decimal('100.00'), debit = self.cash,
					credit = self.sales)
		# paid the card 25.00 more than was on it, out of the same cash
		self.entry(JUNE, Decimal('25.00'), debit = self.card,
					credit = self.cash)
		after, accounts = read()
		self.assertEqual(accounts['Test cash'], Decimal('75.00'))
		self.assertEqual(accounts['Test card'], Decimal('-25.00'))
		self.assertEqual(after - before, Decimal('100.00'))

	def test_net_worth_counts_an_opening_balance_once(self):
		from reports import net_worth
		def read ():
			self.DB.commit()
			gui = net_worth.NetWorthGUI()
			return (Decimal(gui.get_object('income_amount_label').get_label()),
					self.amounts(gui.account_treestore, 0, 1, 2))
		equity = self.new_account('Test opening balances', 2)
		before, accounts = read()
		self.entry(MARCH, Decimal('100.00'), debit = equity,
					credit = self.card)
		after, accounts = read()
		self.assertEqual(accounts['Test card'], Decimal('100.00'))
		self.assertEqual(accounts['Test opening balances'], Decimal('-100.00'))
		self.assertEqual(after - before, Decimal('-100.00'))

	def test_profit_and_loss_takes_off_what_came_back(self):
		from reports import profit_loss_report
		parent = self.new_account('Test household', 3)
		refunds = self.new_account('Test refunds', 3, parent)
		self.entry(MARCH, Decimal('200.00'), debit = self.cash,
					credit = self.sales)
		self.entry(MARCH, Decimal('50.00'), debit = self.supplies,
					credit = self.cash)
		self.entry(JUNE, Decimal('8.00'), debit = self.cash, credit = refunds)
		self.entry(JUNE, Decimal('3.00'), debit = parent, credit = self.cash)
		self.entry(NEXT_YEAR, Decimal('999.00'), debit = self.cash,
					credit = self.sales)
		self.DB.commit()
		gui = profit_loss_report.ProfitLossReportGUI()
		gui.fiscal = str(self.year)
		gui.load_profit_loss()
		expenses = self.amounts(gui.get_object('expense_store'), 0, 1, 3)
		self.assertEqual(expenses['Test supplies'], Decimal('50.00'))
		self.assertEqual(expenses['Test refunds'], Decimal('-8.00'))
		self.assertEqual(expenses['Test household, posted to it directly'],
							Decimal('3.00'))
		self.assertEqual(expenses['Test household'], Decimal('-5.00'))
		self.assertEqual(Decimal(gui.get_object('expense_store')[0][3]),
							Decimal('45.00'))
		self.assertEqual(Decimal(gui.get_object('revenue_store')[0][3]),
							Decimal('200.00'))
		self.assertEqual(gui.get_object('income_amount_label').get_label(),
							'$155.00')


if __name__ == '__main__':
	unittest.main()
