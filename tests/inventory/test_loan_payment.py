import unittest
from datetime import date
from decimal import Decimal
from unittest import mock
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from loan_fixtures import LoanTestCase, START
from gi.repository import Gtk

DAY = date(2026, 6, 15)

class LoanPaymentTest(LoanTestCase):
	'''Accounting > Loan payment's Print button posted the check payment and
	printed nothing, and wrote the amount in words from a float total, so
	1.15 + 2.30 came out as 44 cents. Every payment, check or not, gave its
	transaction the loan's id as its contact'''
	def setUp(self):
		super().setUp()
		import loan_payment
		self.loan_payment = loan_payment
		self.loan_id = self.new_loan()

	def open(self, loan_id = None, day = DAY):
		gui = self.loan_payment.LoanPaymentGUI(loan_id or self.loan_id)
		self.addCleanup(gui.window.destroy)
		if day != None:
			gui.calendar.set_date(day)
		return gui

	def window(self):
		'''the window opened on the test loan with everything filled in, ready
		to pay 1.15 principal and 2.30 interest by check'''
		gui = self.open()
		gui.builder.get_object('spinbutton1').set_value(1.15)
		gui.builder.get_object('spinbutton2').set_value(2.30)
		gui.builder.get_object('combobox4').set_active_id(str(self.bank))
		gui.builder.get_object('entry7').set_text('5150')
		return gui

	def amounts(self, gui):
		return tuple(str(gui.amount(name)) for name in
						('total_spinbutton', 'spinbutton2', 'spinbutton1'))

	def type(self, gui, name, amount):
		gui.builder.get_object(name).set_value(float(amount))

	def convert(self, odt):
		return odt.replace('.odt', '.pdf')

	def test_a_check_that_is_not_made_is_not_posted(self):
		"the previous check was printed instead, and this one posted"
		from gui_utils import UserError
		gui = self.window()
		with mock.patch.object(self, 'convert', side_effect = UserError('no')):
			with self.assertRaises(UserError):
				self.click(gui, 'print_check_clicked')
		self.assertEqual(self.payments(), [])

	def click(self, gui, handler, result = Gtk.PrintOperationResult.APPLY):
		'''click a check button with the check stubbed out, so no odt is
		rendered and no print dialog opens'''
		with mock.patch('printing.Operation') as Operation, \
				mock.patch('py3o.template.Template') as Template, \
				mock.patch('open_file.convert_to_pdf',
							side_effect = self.convert) as call, \
				mock.patch.object(gui.window, 'destroy') as destroy:
			Operation.return_value.print_dialog.return_value = result
			getattr(gui, handler)(None)
		self.Operation, self.Template, self.call = Operation, Template, call
		return destroy

	def payments(self):
		self.cursor.execute("SELECT ge.credit_account, ge.amount, "
								"ge.check_number "
							"FROM loan_payments AS lp "
							"JOIN gl_entries AS ge "
								"ON ge.id = lp.gl_entries_total_id "
							"WHERE lp.loan_id = %s", (self.loan_id,))
		return self.cursor.fetchall()

	def test_the_check_buttons_wait_for_a_bank_account(self):
		gui = self.window()
		self.assertTrue(gui.builder.get_object('button3').get_sensitive())
		self.assertTrue(gui.builder.get_object('button6').get_sensitive())
		gui.builder.get_object('combobox4').set_active(-1)
		gui.check_if_all_requirements_valid()
		self.assertFalse(gui.builder.get_object('button3').get_sensitive())
		self.assertFalse(gui.builder.get_object('button6').get_sensitive())

	def test_print_check_prints_and_posts(self):
		gui = self.window()
		destroy = self.click(gui, 'print_check_clicked')
		self.Operation.assert_called_once_with(settings_file = 'Vendor_check')
		odt = self.call.call_args[0][0]
		self.assertEqual(self.Template.call_args[0][1], odt)
		self.Operation.return_value.set_file_to_print.assert_called_once_with(
											odt.replace('.odt', '.pdf'))
		self.assertEqual(self.payments(),
						[(self.bank, Decimal('3.45'), 5150)])
		destroy.assert_called_once()

	def test_the_check_is_written_out_to_the_cent(self):
		gui = self.window()
		self.click(gui, 'print_check_clicked')
		data = self.Template.return_value.render.call_args[0][0]
		self.assertEqual(data['contact'].pay_to, 'Test lender')
		check = data['check']
		self.assertEqual((check.check_number, check.checking_account,
							check.date, check.amount),
						('5150', str(self.bank), DAY, '3.45'))
		self.assertEqual(check.amount_text, 'Three dollars and 45 cents')
		self.assertEqual([(line.po_number, line.amount, line.date)
							for line in data['items']],
						[('Test tractor loan principal', '1.15', DAY),
						('Test tractor loan interest', '2.30', DAY)])
		# the check on screen says the same
		self.assertEqual(gui.builder.get_object('label15').get_label(),
						'Three dollars and 45 cents')

	def test_a_payable_to_name_goes_on_the_check(self):
		self.cursor.execute("UPDATE contacts SET checks_payable_to = "
							"'Test Lending Co.' WHERE id = %s", (self.lender_id,))
		self.DB.commit()
		gui = self.window()
		self.click(gui, 'print_check_clicked')
		data = self.Template.return_value.render.call_args[0][0]
		self.assertEqual(data['contact'].pay_to, 'Test Lending Co.')

	def test_a_canceled_print_posts_nothing(self):
		gui = self.window()
		destroy = self.click(gui, 'print_check_clicked', 'user canceled')
		self.assertEqual(self.payments(), [])
		destroy.assert_not_called()

	def test_the_dialogs_own_cancel_still_posts(self):
		gui = self.window()
		destroy = self.click(gui, 'print_check_clicked',
								Gtk.PrintOperationResult.CANCEL)
		self.assertEqual(len(self.payments()), 1)
		destroy.assert_called_once()

	def test_post_without_printing_prints_nothing(self):
		gui = self.window()
		destroy = self.click(gui, 'post_check_without_printing_clicked')
		self.Operation.assert_not_called()
		self.Template.assert_not_called()
		self.call.assert_not_called()
		self.assertEqual(self.payments(),
						[(self.bank, Decimal('3.45'), 5150)])
		destroy.assert_called_once()

	def test_every_payment_is_the_lenders_transaction(self):
		for handler in ('cash_payment_clicked', 'transfer_payment_clicked',
						'print_check_clicked',
						'post_check_without_printing_clicked'):
			gui = self.window()
			gui.builder.get_object('combobox3').set_active_id(str(self.cash))
			gui.builder.get_object('entry3').set_text('TR-1')
			self.click(gui, handler)
		self.cursor.execute("SELECT gt.contact_id FROM loan_payments AS lp "
							"JOIN gl_entries AS ge "
								"ON ge.id = lp.gl_entries_total_id "
							"JOIN gl_transactions AS gt "
								"ON gt.id = ge.gl_transaction_id "
							"WHERE lp.loan_id = %s", (self.loan_id,))
		self.assertEqual([row[0] for row in self.cursor.fetchall()],
						[self.lender_id] * 4)

	### the amounts

	def test_the_loan_fills_in_what_it_knows(self):
		loan_id = self.new_loan('36500.00', rate = '10.000', payment = '450.00')
		gui = self.open(loan_id, date(2026, 1, 21))
		self.assertEqual(self.amounts(gui), ('450.00', '200.00', '250.00'))
		combo = gui.builder.get_object('interest_account_combo')
		self.assertEqual(combo.get_active_id(), str(self.interest))
		self.assertTrue(gui.builder.get_object(
								'estimated_checkbutton').get_active())
		gui.calendar.set_date(date(2026, 1, 11))
		self.assertEqual(self.amounts(gui), ('450.00', '100.00', '350.00'))
		gui.builder.get_object('combobox1').set_active_id(str(self.loan_id))
		self.assertEqual(self.amounts(gui), ('0.00', '0.00', '0.00'))
		self.assertFalse(gui.builder.get_object(
								'estimated_checkbutton').get_active())

	def test_the_parts_add_up_to_the_payment(self):
		gui = self.open()
		self.type(gui, 'total_spinbutton', '215')
		self.assertEqual(self.amounts(gui), ('215.00', '0.00', '215.00'))
		self.type(gui, 'spinbutton2', '45')
		self.assertEqual(self.amounts(gui), ('215.00', '45.00', '170.00'))
		self.type(gui, 'spinbutton1', '200')
		self.assertEqual(self.amounts(gui), ('215.00', '15.00', '200.00'))
		self.type(gui, 'spinbutton1', '300')
		self.assertEqual(self.amounts(gui), ('315.00', '15.00', '300.00'))
		self.type(gui, 'total_spinbutton', '0')
		self.assertEqual(self.amounts(gui), ('0.00', '0.00', '0.00'))

	def test_the_payment_is_the_sum_when_only_the_parts_are_typed(self):
		gui = self.open()
		self.type(gui, 'spinbutton2', '50')
		self.assertEqual(self.amounts(gui), ('50.00', '50.00', '0.00'))
		self.type(gui, 'spinbutton1', '400')
		self.assertEqual(self.amounts(gui), ('450.00', '50.00', '400.00'))
		gui.calendar.set_date(date(2026, 7, 1))
		self.assertEqual(self.amounts(gui), ('450.00', '50.00', '400.00'),
							'typed interest was worked out again')

	def test_the_last_payment_is_what_is_left(self):
		loan_id = self.new_loan('100.00', rate = '36.500', payment = '450.00')
		gui = self.open(loan_id, date(2026, 1, 11))
		self.assertEqual(self.amounts(gui), ('101.00', '1.00', '100.00'))
		gui.calendar.set_date(date(2026, 1, 21))
		self.assertEqual(self.amounts(gui), ('102.00', '2.00', '100.00'))

	def test_paying_all_of_it_finishes_the_loan(self):
		loan_id = self.new_loan('365.00', rate = '10.000', due = START)
		gui = self.open(loan_id, date(2026, 1, 11))
		gui.pay_all_clicked(None)
		self.assertEqual(self.amounts(gui), ('366.00', '1.00', '365.00'))
		gui.builder.get_object('combobox3').set_active_id(str(self.cash))
		self.assertTrue(gui.builder.get_object('button5').get_sensitive())
		with mock.patch('gui_utils.message') as message, \
				mock.patch.object(gui.window, 'destroy'):
			gui.cash_payment_clicked(None)
		self.assertIn('is paid off', message.call_args[0][2])
		loan = self.loan_ledger.loan(loan_id)
		self.assertEqual((loan.owed, loan.finished), (0, True))
		self.assertEqual(self.balance(self.cash), Decimal('-366.00'))
		self.assertEqual(self.balance(self.interest), Decimal('1.00'))
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()

	def test_what_can_not_be_paid(self):
		gui = self.open(day = None)
		gui.builder.get_object('combobox3').set_active_id(str(self.cash))
		pay = gui.builder.get_object('button5')
		def refused(message):
			self.assertIn(message, pay.get_label())
			self.assertFalse(pay.get_sensitive())
		refused('date')
		gui.calendar.set_date(DAY)
		refused('The payment is $0.00')
		self.type(gui, 'total_spinbutton', '1000.01')
		refused('Only $1,000.00 is owed')
		self.type(gui, 'spinbutton2', '0.01')
		self.assertTrue(pay.get_sensitive())
		gui.builder.get_object('interest_account_combo').set_active(-1)
		refused('No interest account selected')
		self.cursor.execute("UPDATE loans SET date_received = %s WHERE id = %s",
							(date(2026, 6, 16), self.loan_id))
		self.DB.commit()
		refused_gui = self.open()
		self.assertEqual(refused_gui.why_not(),
							'The loan started after this date')
		self.cursor.execute("UPDATE loans SET liability_account = NULL "
							"WHERE id = %s", (self.loan_id,))
		self.DB.commit()
		self.assertIn('choose its account', self.open().why_not())

	def test_the_posted_payment_keeps_that_it_is_an_estimate(self):
		loan_id = self.new_loan('36500.00', rate = '10.000', payment = '450.00',
								due = date(2026, 2, 1))
		for estimate in (True, False):
			gui = self.open(loan_id, date(2026, 1, 31))
			gui.builder.get_object('estimated_checkbutton').set_active(estimate)
			gui.builder.get_object('combobox3').set_active_id(str(self.cash))
			with mock.patch.object(gui.window, 'destroy'):
				gui.cash_payment_clicked(None)
		self.assertEqual([p.estimated for p in
							self.loan_ledger.payments(loan_id)], [True, False])
		self.assertEqual(self.loan_ledger.loan(loan_id).next_payment_date,
							date(2026, 3, 1))

	def test_a_loan_without_interest_has_no_line_for_it(self):
		gui = self.open()
		self.type(gui, 'total_spinbutton', '25')
		gui.builder.get_object('combobox3').set_active_id(str(self.cash))
		with mock.patch.object(gui.window, 'destroy'):
			gui.cash_payment_clicked(None)
		self.assertIsNone(self.one("SELECT gl_entries_interest_id "
									"FROM loan_payments WHERE loan_id = %s",
									(self.loan_id,)))
		self.assertEqual(self.balance(self.liability), Decimal('-975.00'))

	def test_the_first_interest_account_is_remembered(self):
		self.cursor.execute("UPDATE loans SET interest_account = NULL "
							"WHERE id = %s", (self.loan_id,))
		self.DB.commit()
		gui = self.window()
		combo = gui.builder.get_object('interest_account_combo')
		self.assertIsNone(combo.get_active_id())
		gui.select_interest_account(self.interest)
		self.click(gui, 'post_check_without_printing_clicked')
		self.assertEqual(self.loan_ledger.loan(self.loan_id).interest_account,
							self.interest)


class ReminderTest (LoanTestCase):

	def reminders (self):
		import main_window
		store = Gtk.ListStore(str, int, object, object)
		window = mock.Mock()
		window.builder.get_object.return_value = store
		main_window.MainGUI.refresh_loan_reminders(window)
		return [row[1] for row in store]

	def test_only_what_is_due (self):
		due = self.new_loan(due = date(2026, 2, 1))
		later = self.new_loan(due = date(2099, 2, 1))
		no_schedule = self.new_loan(period = None)
		paid = self.new_loan(due = date(2026, 2, 1))
		self.pay(paid, '1000.00', '0.00', date(2026, 2, 1))
		found = self.reminders()
		self.assertIn(due, found)
		for loan_id in (later, no_schedule, paid):
			self.assertNotIn(loan_id, found)


if __name__ == '__main__':
	unittest.main()
