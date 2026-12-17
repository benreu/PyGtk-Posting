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

class LoanReportTest (LoanTestCase):
	'''the payments of one loan. It was blank for a loan without payments or
	without an account, and left out whatever paid a loan without the bank'''

	def window (self, loan_id = None):
		from reports import loan_payments
		gui = loan_payments.LoanPaymentsGUI(loan_id)
		self.addCleanup(gui.window.destroy)
		self.get = gui.get_object
		return gui

	def rows (self, gui):
		"(date, total, principal, interest, owed after it, estimate)"
		return [(row[5], row[2], row[3], row[4], row[9], row[10])
				for row in gui.loan_payment_store]

	def test_what_is_owed_after_every_payment (self):
		loan_id = self.new_loan('1000.00')
		self.pay(loan_id, '95.00', '5.00', date(2026, 2, 1))
		self.pay(loan_id, '90.00', '10.00', date(2026, 3, 1), estimated = True)
		gui = self.window(loan_id)
		self.assertEqual(self.rows(gui), [
						('2026-02-01', 100.0, 95.0, 5.0, 905.0, False),
						('2026-03-01', 100.0, 90.0, 10.0, 815.0, True)])
		self.assertEqual([self.get(name + '_entry').get_text() for name in (
							'loan_total', 'principal_paid', 'principal_unpaid',
							'interest_paid', 'payment_period',
							'liability_account')],
						['$1,000.00', '$185.00', '$815.00', '$15.00',
							'1 month(s)', 'Loan test liability'])

	def test_a_loan_without_payments_or_account (self):
		loan_id = self.new_loan('1000.00', period = None)
		self.cursor.execute("UPDATE loans SET liability_account = NULL "
							"WHERE id = %s", (loan_id,))
		self.DB.commit()
		gui = self.window(loan_id)
		self.assertEqual(self.rows(gui), [])
		self.assertEqual([self.get(name + '_entry').get_text() for name in (
							'contact_name', 'loan_total', 'principal_unpaid',
							'interest_paid', 'payment_period',
							'liability_account')],
						['Test lender', '$1,000.00', '$1,000.00', '$0.00',
							'No schedule', ''])

	def test_a_loan_that_another_one_paid_off (self):
		old = self.new_loan('300.00', description = 'The old one')
		day = date(2026, 2, 1)
		entry_id = self.transactor.create_loan(day, Decimal('300.00'),
									self.liability, self.liability)
		self.transactor.refinance_loan(entry_id, old, day)
		self.DB.commit()
		gui = self.window(old)
		self.assertEqual(self.rows(gui), [
						('2026-02-01', 300.0, 300.0, 0.0, 0.0, False)])
		self.assertTrue(self.get('finished_checkbutton').get_active())

	def edit (self, gui, text):
		gui.get_object('loan_payment_selection').select_path(0)
		with mock.patch('gui_utils.show_error') as show_error:
			gui.principal_edited(None, '0', text)
		return show_error.call_args and str(show_error.call_args[0][1])

	def test_the_principal_can_be_corrected (self):
		loan_id = self.new_loan('1000.00')
		self.pay(loan_id, '95.00', '5.00', date(2026, 2, 1), estimated = True)
		gui = self.window(loan_id)
		self.assertEqual(self.edit(gui, '80.00'), None)
		self.assertEqual(self.rows(gui), [
						('2026-02-01', 100.0, 80.0, 20.0, 920.0, True)])
		self.assertEqual(self.balance(self.interest), Decimal('20.00'))
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()

	def test_but_not_to_more_than_was_paid_or_in_a_closed_year (self):
		loan_id = self.new_loan('1000.00')
		self.pay(loan_id, '95.00', '5.00', date(2026, 2, 1))
		gui = self.window(loan_id)
		self.assertIn('between $0.00 and the payment',
						self.edit(gui, '100.01'))
		self.assertEqual(self.rows(gui)[0][2:4], (95.0, 5.0))
		closed = self.new_loan('1000.00', day = date(2025, 1, 1))
		self.pay(closed, '95.00', '5.00', date(2025, 2, 1))
		gui = self.window(closed)
		self.assertIn('Closed is closed', self.edit(gui, '80.00'))
		self.assertEqual(self.last_payment(closed).principal, Decimal('95.00'))

	def test_the_statement_opens_for_this_loan (self):
		loan_id = self.new_loan('1000.00')
		gui = self.window(loan_id)
		with mock.patch('loan_statement.LoanStatementGUI') as statement:
			gui.statement_clicked(None)
		statement.assert_called_once_with(str(loan_id), gui.window,
											gui.populate)


if __name__ == '__main__':
	unittest.main()
