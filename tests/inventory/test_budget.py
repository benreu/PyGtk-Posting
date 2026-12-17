import unittest
from datetime import date
from decimal import Decimal
import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from ledger_fixtures import LedgerTestCase


class BudgetTestCase(LedgerTestCase):
	'''a budget of 100.00 a month for 1990, a year no real company has here'''

	def setUp(self):
		super().setUp()
		self.cash = self.new_account('Test cash', 1)
		self.supplies = self.new_account('Test supplies', 3)
		self.budget, self.line = self.new_budget(date(1990, 1, 1),
													date(1990, 12, 31))

	def new_budget(self, start, end):
		year = self.one("INSERT INTO fiscal_years "
						"(name, start_date, end_date, active) "
						"VALUES ('Test year', %s, %s, True) RETURNING id",
						(start, end))
		budget = self.one("INSERT INTO budgets (name, fiscal_id, total) "
						"VALUES ('Test budget', %s, 400) RETURNING id", (year,))
		return budget, self.new_line(budget, 'Supplies', 100, self.supplies)

	def new_line(self, budget, name, amount, account):
		return self.one("INSERT INTO budget_amounts "
						"(budget_id, name, amount, account) "
						"VALUES (%s, %s, %s, %s) RETURNING id",
						(budget, name, amount, account))

	def months(self, budget = None, column = 1):
		'''{month: what is left of the line} as the window shows it'''
		import budget as budget_window
		self.DB.commit() # the window rolls back once it has read
		gui = budget_window.BudgetGUI()
		self.addCleanup(gui.window.destroy)
		gui.budget_id = budget or self.budget
		gui.populate_budget_treeview()
		return [(row[0], Decimal(row[column])) for row in
				gui.builder.get_object('budget_treeview').get_model()]

	def left(self, **kwargs):
		return [amount for month, amount in self.months(**kwargs)]

	def buy(self, day, amount, **kwargs):
		return self.entry(day, amount, debit = self.supplies,
							credit = self.cash, **kwargs)

	def refund(self, day, amount):
		return self.entry(day, amount, debit = self.cash,
							credit = self.supplies)


class BudgetTotalsTest(BudgetTestCase):
	def test_what_is_left_is_carried_from_month_to_month(self):
		self.buy(date(1990, 1, 5), 30)
		self.buy(date(1990, 1, 31), 20)
		self.buy(date(1990, 3, 1), 300)
		months = self.months()
		self.assertEqual(len(months), 12)
		self.assertEqual(months[:4], [('Jan 1990', 50), ('Feb 1990', 150),
										('Mar 1990', -50), ('Apr 1990', 50)])

	def test_a_refund_counts_once_however_many_purchases_there_are(self):
		for day in (3, 10, 17):
			self.buy(date(1990, 1, day), 30)
		self.refund(date(1990, 1, 20), 15)
		self.refund(date(1990, 2, 20), 5)
		self.assertEqual(self.left()[:3], [25, 130, 230])

	def test_an_entry_counts_in_the_month_of_its_own_date(self):
		transaction_id = self.new_transaction(date(1990, 4, 2))
		self.buy(date(1990, 3, 30), 40, transaction_id = transaction_id)
		self.assertEqual(self.left()[1:4], [200, 260, 360])

	def test_an_entry_counts_in_the_year_of_its_own_date(self):
		# in the year, though its transaction is in the next one
		transaction_id = self.new_transaction(date(1991, 1, 2))
		self.buy(date(1990, 12, 31), 40, transaction_id = transaction_id)
		# in the next year, though its transaction is in this one
		transaction_id = self.new_transaction(date(1990, 12, 28))
		self.buy(date(1991, 1, 1), 7, transaction_id = transaction_id)
		self.assertEqual(self.left()[-1], 1160)

	def test_a_year_that_starts_in_the_middle_of_a_month(self):
		budget, line = self.new_budget(date(1992, 3, 15), date(1993, 3, 14))
		self.buy(date(1992, 3, 14), 1) # the day before
		self.buy(date(1992, 4, 14), 10)
		self.buy(date(1992, 4, 15), 20)
		self.buy(date(1993, 3, 14), 40)
		self.buy(date(1993, 3, 15), 1) # the day after
		left = self.left(budget = budget)
		self.assertEqual(len(left), 12)
		self.assertEqual((left[0], left[1], left[-1]), (90, 170, 1130))

	def test_each_line_has_its_own_account(self):
		phone = self.new_account('Test phone', 3)
		self.new_line(self.budget, 'Phone', 10, phone)
		self.buy(date(1990, 1, 5), 30)
		self.entry(date(1990, 1, 6), 4, debit = phone, credit = self.cash)
		self.assertEqual(self.left()[0], 70)
		self.assertEqual(self.left(column = 2)[0], 6)


class BudgetConfigurationTest(BudgetTestCase):
	def setUp(self):
		super().setUp()
		self.DB.commit()
		import budget_configuration
		self.gui = budget_configuration.BudgetConfigurationGUI()
		self.addCleanup(self.gui.window.destroy)
		self.gui.budget_id = self.budget

	def percent(self):
		return self.gui.builder.get_object('total_percent_label').get_label()

	def lines(self):
		return [row[1] for row in self.gui.builder.get_object('amount_store')]

	def test_remove_takes_away_the_selected_line(self):
		self.new_line(self.budget, 'Phone', 20, self.supplies)
		self.DB.commit()
		self.gui.populate_budget_amounts()
		self.assertEqual((self.lines(), self.percent()),
							(['Supplies', 'Phone'], '30.00'))
		selection = self.gui.builder.get_object('amount_selection')
		selection.select_path(0)
		self.gui.remove_amount_clicked(None)
		self.assertEqual((self.lines(), self.percent()), (['Phone'], '5.00'))
		self.DB.rollback()
		self.assertIsNone(self.one("SELECT (SELECT id FROM budget_amounts "
									"WHERE id = %s)", (self.line,)))
		selection.select_path(0)
		self.gui.remove_amount_clicked(None)
		self.assertEqual((self.lines(), self.percent()), ([], '0.00'))

	def test_remove_with_nothing_selected_leaves_the_lines(self):
		self.gui.populate_budget_amounts()
		self.gui.builder.get_object('amount_selection').unselect_all()
		self.gui.remove_amount_clicked(None)
		self.assertEqual(self.lines(), ['Supplies'])


if __name__ == '__main__':
	unittest.main()
