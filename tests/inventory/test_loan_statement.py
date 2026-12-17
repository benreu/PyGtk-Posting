import unittest
from datetime import date
from decimal import Decimal
from unittest import mock
import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from loan_fixtures import LoanTestCase

class LoanStatementTest (LoanTestCase):
	'''a lender that only tells the interest on a statement. The payments before
	it were entered with a guess, and the window puts in what it really was'''

	def setUp (self):
		super().setUp()
		self.loan_id = self.new_loan('1000.00', rate = '6.000')
		self.pay(self.loan_id, '95.00', '5.00', date(2026, 2, 1))
		for month in (3, 4, 5):
			self.pay(self.loan_id, '90.00', '10.00', date(2026, month, 1),
						estimated = True)
		(self.known, self.march, self.april, self.may) = [p.id for p in
								self.loan_ledger.payments(self.loan_id)]
		self.DB.commit()
		self.saved = mock.Mock()

	def window (self, loan_id = None):
		import loan_statement
		gui = loan_statement.LoanStatementGUI(loan_id or self.loan_id, None,
												self.saved)
		self.addCleanup(gui.window.destroy)
		self.get = gui.builder.get_object
		return gui

	def rows (self, gui):
		"(confirmed, interest, principal, owed after it) of every line"
		return [(row[1], row[5], row[6], row[7]) for row in gui.store]

	def save (self, gui):
		with mock.patch.object(gui.window, 'destroy') as destroy:
			gui.save_clicked(None)
		return destroy

	def posted (self):
		return [(p.interest, p.principal, p.estimated) for p in
					self.loan_ledger.payments(self.loan_id)]

	def test_only_the_estimates_are_listed (self):
		gui = self.window()
		self.assertEqual([row[0] for row in gui.store],
							[self.march, self.april, self.may])
		self.assertEqual(self.rows(gui)[0], (False, '10.00', '90.00', '815.00'))
		self.assertEqual(self.rows(gui)[2], (False, '10.00', '90.00', '635.00'))
		self.assertFalse(self.get('save_button').get_sensitive())
		self.assertEqual(self.get('owed_entry').get_text(), '')

	def test_the_loans_to_choose_from (self):
		self.new_loan('10.00', description = 'No estimates')
		other = self.new_loan('1000.00', description = 'Another with one')
		self.pay(other, '9.00', '1.00', date(2026, 2, 1), estimated = True)
		gui = self.window()
		names = [row[1] for row in self.get('loan_store')]
		self.assertIn('Another with one', names)
		self.assertIn('Test tractor loan', names)
		self.assertNotIn('No estimates', names)
		self.get('loan_combo').set_active_id(str(other))
		self.assertEqual(self.rows(gui), [(False, '1.00', '9.00', '991.00')])

	def test_the_balance_follows_the_interest (self):
		gui = self.window()
		gui.interest_edited(None, '0', '25.50')
		self.assertEqual(self.rows(gui), [(True, '25.50', '74.50', '830.50'),
										(False, '10.00', '90.00', '740.50'),
										(False, '10.00', '90.00', '650.50')])
		self.assertEqual(self.get('owed_entry').get_text(), '830.50',
							'only what is on the statement counts')
		self.assertTrue(self.get('save_button').get_sensitive())

	def test_what_can_not_be_the_interest (self):
		gui = self.window()
		with mock.patch('gui_utils.show_error') as show_error:
			gui.interest_edited(None, '0', '100.01')
		self.assertIn('between $0.00 and the payment of $100.00',
						show_error.call_args[0][1])
		gui.interest_edited(None, '0', '')
		self.assertEqual(self.rows(gui)[0], (False, '10.00', '90.00', '815.00'))

	def test_the_statements_balance_is_compared (self):
		gui = self.window()
		label = self.get('difference_label')
		self.get('statement_spin').set_value(820)
		self.assertEqual(label.get_label(), '', 'nothing is on it yet')
		gui.confirmed_toggled(None, '0')
		self.assertIn('$5.00 more', label.get_label())
		self.get('statement_spin').set_value(814.99)
		self.assertIn('$0.01 less', label.get_label())
		gui.interest_edited(None, '0', '15.00')
		self.get('statement_spin').set_value(820)
		self.assertEqual(label.get_label(), 'They agree.')
		gui.confirmed_toggled(None, '0')
		self.assertEqual(label.get_label(), '')

	def test_saving_corrects_the_ledger_and_takes_the_mark_off (self):
		bank = self.balance(self.bank)
		gui = self.window()
		gui.interest_edited(None, '0', '25.50')
		gui.confirmed_toggled(None, '1')
		destroy = self.save(gui)
		self.assertEqual(self.posted(), [
							(Decimal('5.00'), Decimal('95.00'), False),
							(Decimal('25.50'), Decimal('74.50'), False),
							(Decimal('10.00'), Decimal('90.00'), False),
							(Decimal('10.00'), Decimal('90.00'), True)])
		self.assertEqual(self.balance(self.bank), bank)
		self.assertEqual(self.balance(self.interest), Decimal('50.50'))
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()
		self.assertEqual(self.loan_ledger.loan(self.loan_id).estimates, 1)
		destroy.assert_called_once_with()
		self.saved.assert_called_once_with()

	def test_estimating_again_leaves_the_statement_alone (self):
		'''the payments after the statement get a better guess from the balance
		on it, and are still a guess'''
		gui = self.window()
		gui.interest_edited(None, '0', '25.50')
		gui.estimate_clicked(None)
		# 830.50 at 6% for the 31 days of March, then for the 30 of April
		april = Decimal('4.23')
		may = self.loan_ledger.interest_for(
						Decimal('830.50') - (100 - april), Decimal('6'), 30)
		self.assertEqual([row[1] for row in self.rows(gui)],
							['25.50', str(april), str(may)])
		self.save(gui)
		self.assertEqual([p[0] for p in self.posted()],
							[Decimal('5.00'), Decimal('25.50'), april, may])
		self.assertEqual([p[2] for p in self.posted()],
							[False, False, True, True])

	def test_without_a_rate_there_is_no_estimate (self):
		self.cursor.execute("UPDATE loans SET interest_rate = NULL "
							"WHERE id = %s", (self.loan_id,))
		self.DB.commit()
		self.window()
		self.assertFalse(self.get('estimate_button').get_sensitive())

	def test_a_closed_year_stays (self):
		'''the statement of last year came after the year was closed'''
		loan_id = self.new_loan('1000.00', day = date(2025, 11, 1),
								rate = '6.000', description = 'Closed one')
		self.pay(loan_id, '90.00', '10.00', date(2025, 12, 1), estimated = True)
		self.pay(loan_id, '90.00', '10.00', date(2026, 1, 1), estimated = True)
		gui = self.window(loan_id)
		self.assertEqual([row[8] for row in gui.store], [False, True])
		self.assertIn('Closed is closed', self.get('closed_label').get_label())
		gui.estimate_clicked(None)
		self.assertEqual(self.rows(gui)[0][1], '10.00')
		self.assertNotEqual(self.rows(gui)[1][1], '10.00')

	def test_more_principal_than_is_owed (self):
		'''less interest is more principal, and the loan has only so much'''
		loan_id = self.new_loan('100.00', description = 'Small one')
		self.pay(loan_id, '95.00', '10.00', date(2026, 2, 1), estimated = True)
		gui = self.window(loan_id)
		gui.interest_edited(None, '0', '4.00')
		with mock.patch('gui_utils.show_error') as show_error:
			destroy = self.save(gui)
		self.assertIn('$1.00 more principal than was owed',
						str(show_error.call_args[0][1]))
		destroy.assert_not_called()
		self.saved.assert_not_called()
		self.assertEqual(self.last_payment(loan_id).interest, Decimal('10.00'))

	def test_the_last_cent_finishes_the_loan_and_opens_it_again (self):
		loan_id = self.new_loan('100.00', description = 'Small one')
		self.pay(loan_id, '95.00', '10.00', date(2026, 2, 1), estimated = True)
		gui = self.window(loan_id)
		gui.interest_edited(None, '0', '5.00')
		self.save(gui)
		self.assertTrue(self.loan_ledger.loan(loan_id).finished)
		paid = self.new_loan('100.00', description = 'Paid too soon')
		self.pay(paid, '100.00', '5.00', date(2026, 2, 1), estimated = True)
		self.assertTrue(self.loan_ledger.loan(paid).finished)
		gui = self.window(paid)
		gui.interest_edited(None, '0', '6.00')
		self.save(gui)
		loan = self.loan_ledger.loan(paid)
		self.assertEqual((loan.finished, loan.owed), (False, Decimal('1.00')))

	def test_the_loans_window_offers_it_for_estimates_only (self):
		import loans
		plain = self.new_loan('10.00', description = 'No estimates')
		gui = loans.LoanGUI()
		self.addCleanup(gui.window.destroy)
		button = gui.builder.get_object('statement_button')
		self.assertFalse(button.get_sensitive())
		for loan_id, expected in ((plain, False), (self.loan_id, True)):
			for row in gui.loan_store:
				if row[0] == loan_id:
					gui.selection.select_iter(row.iter)
			self.assertEqual(button.get_sensitive(), expected)
		with mock.patch('loan_statement.LoanStatementGUI') as statement:
			gui.statement_clicked(None)
		statement.assert_called_once_with(self.loan_id, gui.window,
											gui.populate_loans)


if __name__ == '__main__':
	unittest.main()
