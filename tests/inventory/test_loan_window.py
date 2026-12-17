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

from harness import DBTestCase
from loan_fixtures import LoanTestCase
from gi.repository import Gtk

LOAN_DAY = date(2026, 3, 9) # not today: the entry's own default is now ()


class CreateLoanTest(DBTestCase):
	'''a loan is money borrowed, which is a liability and an asset at once.
	transactor.create_loan wrote only the liability until 0.7.34, so every loan
	ever entered put the trial balance out by its own amount'''

	def setUp(self):
		super().setUp()
		from db import transactor
		from db import ledger
		self.transactor = transactor
		self.ledger = ledger
		self.liability = self.new_account('Test note payable', 5)
		self.bank = self.new_account('Test loan proceeds', 1, bank = True)

	def new_account(self, name, type_, bank = False):
		number = self.one("SELECT COALESCE(MAX(number), %s) + 1 "
							"FROM gl_accounts WHERE number BETWEEN %s AND %s",
							(type_ * 1000, type_ * 1000, type_ * 1000 + 999))
		return self.one("INSERT INTO gl_accounts (name, type, number, "
						"parent_number, bank_account) "
						"VALUES (%s, %s, %s, %s, %s) RETURNING number",
						(name, type_, number, type_ * 1000, bank))

	def post(self, amount = Decimal('2500.00'), day = LOAN_DAY):
		entry_id = self.transactor.create_loan(day, amount, self.liability,
												self.bank)
		self.DB.commit()
		return entry_id

	def test_both_sides_are_posted(self):
		entry_id = self.post()
		self.cursor.execute("SELECT debit_account, credit_account, amount "
							"FROM gl_entries WHERE id = %s", (entry_id,))
		debit, credit, amount = self.cursor.fetchone()
		self.assertEqual(debit, self.bank, 'the money went nowhere')
		self.assertEqual(credit, self.liability)
		self.assertEqual(amount, Decimal('2500.00'))

	def test_the_entry_is_dated_the_day_the_loan_started(self):
		'''gl_entries.date_inserted defaults to now (), so leaving it out dated
		the ledger line today while its header carried the loan's start date -
		the two halves of one transaction filed into different periods'''
		entry_id = self.post()
		self.cursor.execute("SELECT e.date_inserted, t.date_inserted "
							"FROM gl_entries AS e "
							"JOIN gl_transactions AS t "
								"ON t.id = e.gl_transaction_id "
							"WHERE e.id = %s", (entry_id,))
		entry_date, header_date = self.cursor.fetchone()
		self.assertEqual(entry_date, LOAN_DAY)
		self.assertEqual(header_date, LOAN_DAY)

	def test_a_side_without_an_account_is_not_posted(self):
		before = self.one("SELECT count(*) FROM gl_entries")
		for liability, went in ((self.liability, None), (None, self.bank)):
			with self.assertRaises(ValueError):
				self.transactor.create_loan(LOAN_DAY, Decimal('5.00'), liability,
											went)
		self.assertEqual(self.one("SELECT count(*) FROM gl_entries"), before)

	def test_the_loan_is_one_entry_and_balances(self):
		'''one row carrying both accounts, not a sibling pair:
		loans.gl_entries_id is a single reference to it'''
		entry_id = self.post()
		transaction_id = self.one("SELECT gl_transaction_id FROM gl_entries "
									"WHERE id = %s", (entry_id,))
		self.assertEqual(self.one("SELECT count(*) FROM gl_entries "
									"WHERE gl_transaction_id = %s",
									(transaction_id,)), 1)
		listed = [row[0] for row in self.ledger.unbalanced_transactions()]
		self.assertNotIn(transaction_id, listed,
							'a new loan still unbalances the ledger')


class LoanEditTest (LoanTestCase):
	'''the form has to ask where the money went, and must not offer to save a
	loan before it has. A loan that bought a house had no account to choose, so
	it went into the books with one side'''

	def setUp (self):
		super().setUp()
		self.before = self.one("SELECT COALESCE(MAX(id), 0) FROM loans")
		self.DB.commit()
		self.saved = mock.Mock()

	def window (self, loan_id = None):
		import loan_edit
		gui = loan_edit.LoanEditGUI(loan_id, None, self.saved)
		self.addCleanup(gui.window.destroy)
		self.get = gui.builder.get_object
		return gui

	def new (self, kind, went, amount = 500, day = LOAN_DAY):
		"everything filled in, the way the window asks for it"
		gui = self.window()
		self.get('combobox1').set_active_id(str(self.lender_id))
		self.get('entry2').set_text('Test loan')
		gui.calendar.set_date(day)
		self.get('spinbutton1').set_value(amount)
		gui.select_account('combobox2', self.liability)
		self.get('went_kind_combo').set_active_id(kind)
		gui.select_account('went_combo', went)
		return gui

	def save (self, gui):
		self.assertEqual(gui.why_not(), '')
		self.assertTrue(self.get('button1').get_sensitive())
		with mock.patch.object(gui.window, 'destroy') as destroy:
			gui.save_clicked(None)
		return destroy

	def made (self):
		self.cursor.execute("SELECT id FROM loans WHERE id > %s", (self.before,))
		ids = self.cursor.fetchall()
		self.assertEqual(len(ids), 1)
		return self.loan_ledger.loan(ids[0][0])

	def entry (self, loan):
		self.cursor.execute("SELECT debit_account, credit_account, amount, "
								"date_inserted FROM gl_entries WHERE id = %s",
								(loan.gl_entries_id,))
		return self.cursor.fetchone()

	def choices (self):
		return [row[0] for row in self.get('went_store')]

	def test_every_place_the_money_can_go (self):
		expense = self.new_account('Loan test expense', 3)
		self.DB.commit()
		for kind, account in (('bank', self.bank), ('bank', self.cash),
								('asset', self.house), ('card', self.card),
								('expense', expense), ('equity', self.equity)):
			with self.subTest(kind = kind):
				self.before = self.one("SELECT MAX(id) FROM loans") or 0
				# not the same amount twice, which it would ask about
				amount = Decimal(account)
				self.save(self.new(kind, account, amount)).assert_called_once()
				loan = self.made()
				self.assertEqual(self.entry(loan), (account, self.liability,
													amount, LOAN_DAY))
				self.assertEqual((loan.contact_id, loan.description,
									loan.date_received, loan.owed,
									loan.liability_account),
								(self.lender_id, 'Test loan', LOAN_DAY, amount,
									self.liability))
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()

	def test_accounts_posting_keeps_itself_are_not_offered (self):
		gui = self.window()
		self.get('went_kind_combo').set_active_id('asset')
		choices = self.choices()
		self.assertIn(str(self.house), choices)
		self.assertNotIn(str(self.bank), choices)
		receivable = self.one("SELECT account::text FROM gl_account_flow "
								"WHERE function = 'post_invoice'")
		self.assertNotIn(receivable, choices)

	def test_refinancing_pays_off_the_other_loan (self):
		self.before = old = self.new_loan('500.00', description = 'Old loan')
		self.save(self.new('loan', old))
		self.assertEqual(self.entry(self.made())[:3],
							(self.liability, self.liability, Decimal('500.00')))
		paid = self.loan_ledger.loan(old)
		self.assertEqual((paid.owed, paid.finished), (0, True))
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()

	def test_more_than_the_other_loan_owes (self):
		old = self.new_loan('499.99')
		gui = self.new('loan', old)
		self.assertIn('Only $499.99 is owed', gui.why_not())
		self.assertFalse(self.get('button1').get_sensitive())

	def test_what_is_missing (self):
		gui = self.window()
		for message, step in (
				('lender', lambda: self.get('combobox1').set_active_id(
														str(self.lender_id))),
				('description', lambda: self.get('entry2').set_text('A loan')),
				('amount', lambda: self.get('spinbutton1').set_value(5)),
				('owed on', lambda: gui.select_account('combobox2',
														self.liability)),
				('where the money went', lambda: gui.select_account(
													'went_combo', self.bank))):
			self.assertIn(message, gui.why_not())
			self.assertIn(message, self.get('message_label').get_label())
			self.assertFalse(self.get('button1').get_sensitive())
			step()
		self.assertTrue(self.get('button1').get_sensitive())
		gui.calendar.set_date(date(2025, 5, 1))
		self.assertIn('closed', gui.why_not())
		gui.calendar.set_date(LOAN_DAY)
		gui.next_calendar.set_date(None)
		self.assertIn('next payment', gui.why_not())
		self.get('schedule_checkbutton').set_active(False)
		self.assertEqual(gui.why_not(), '')

	def test_the_terms_are_kept (self):
		gui = self.new('bank', self.bank)
		self.assertEqual(gui.due, date(2026, 4, 9), 'not a month after it began')
		self.get('period_amount_spin').set_value(3)
		self.assertEqual(gui.due, date(2026, 6, 9))
		gui.next_calendar.set_date(date(2026, 5, 1))
		self.get('period_amount_spin').set_value(2)
		self.assertEqual(gui.due, date(2026, 5, 1), 'the typed day was lost')
		self.get('payment_spin').set_value(45.5)
		self.get('rate_spin').set_value(5.875)
		gui.select_account('interest_account_combo', self.interest)
		self.save(gui)
		loan = self.made()
		self.assertEqual((loan.period_amount, loan.period,
							loan.next_payment_date, loan.payment_amount,
							loan.interest_rate, loan.interest_account),
						(2, 'month', date(2026, 5, 1), Decimal('45.50'),
							Decimal('5.875'), self.interest))

	def test_a_loan_without_schedule_or_interest (self):
		gui = self.new('bank', self.bank)
		self.get('schedule_checkbutton').set_active(False)
		self.save(gui)
		loan = self.made()
		self.assertEqual((loan.period, loan.next_payment_date,
							loan.payment_amount, loan.interest_rate,
							loan.interest_account), (None,) * 5)

	def deposit (self):
		"the loan's money, entered on the bank statement the day after"
		transaction_id = self.one("INSERT INTO gl_transactions (date_inserted) "
							"VALUES (%s) RETURNING id", (date(2026, 3, 10),))
		self.one("INSERT INTO gl_entries (debit_account, amount, "
					"gl_transaction_id, transaction_description) "
					"VALUES (%s, 500.00, %s, 'From the bank') RETURNING id",
					(self.bank, transaction_id))
		entry_id = self.one("INSERT INTO gl_entries (credit_account, amount, "
								"gl_transaction_id) VALUES (%s, 500.00, %s) "
								"RETURNING id", (self.liability, transaction_id))
		self.DB.commit()
		return entry_id

	def test_a_deposit_in_the_books_already_is_used (self):
		entry_id = self.deposit()
		gui = self.new('bank', self.bank)
		with mock.patch('gi.repository.Gtk.MessageDialog') as dialog:
			dialog.return_value.run.return_value = Gtk.ResponseType.YES
			self.save(gui)
		self.assertIn('already has $500.00', dialog.call_args[1]['text'])
		self.assertIn('From the bank', dialog.call_args[1]['text'])
		loan = self.made()
		self.assertEqual((loan.gl_entries_id, loan.date_received),
							(entry_id, date(2026, 3, 10)))
		self.assertEqual(self.balance(self.bank), Decimal('500.00'))
		self.assert_the_ledger_agrees()

	def test_or_posted_again_or_not_at_all (self):
		self.deposit()
		for answer, balance, saved in ((Gtk.ResponseType.CANCEL, '500.00', False),
										(Gtk.ResponseType.NO, '1000.00', True)):
			gui = self.new('bank', self.bank)
			with mock.patch('gi.repository.Gtk.MessageDialog') as dialog:
				dialog.return_value.run.return_value = answer
				self.assertEqual(self.save(gui).called, saved)
			self.assertEqual(self.balance(self.bank), Decimal(balance))

	def test_editing_changes_the_terms_and_not_the_ledger (self):
		loan_id = self.new_loan('500.00', day = date(2026, 1, 5),
								due = date(2026, 2, 1), rate = '5.000')
		other = self.new_contact('Another lender')
		self.DB.commit()
		gui = self.window(loan_id)
		for name in ('entry1', 'spinbutton1', 'combobox2'):
			self.assertFalse(self.get(name).get_sensitive(), name)
		self.assertEqual(gui.why_not(), '')
		self.get('combobox1').set_active_id(str(other))
		self.get('entry2').set_text('Renamed')
		self.get('rate_spin').set_value(0)
		self.get('schedule_checkbutton').set_active(False)
		before = self.loan_ledger.loan(loan_id)
		self.save(gui)
		self.saved.assert_called_once()
		loan = self.loan_ledger.loan(loan_id)
		self.assertEqual((loan.lender, loan.description, loan.interest_rate,
							loan.period, loan.next_payment_date),
						('Another lender', 'Renamed', None, None, None))
		self.assertEqual((loan.amount, loan.date_received, loan.gl_entries_id,
							loan.liability_account, loan.interest_account),
						(before.amount, before.date_received,
							before.gl_entries_id, before.liability_account,
							before.interest_account))

	def test_a_loan_that_has_no_account_yet_can_get_it (self):
		loan_id = self.new_loan(due = date(2026, 2, 1))
		self.cursor.execute("UPDATE loans SET liability_account = NULL "
							"WHERE id = %s", (loan_id,))
		self.DB.commit()
		gui = self.window(loan_id)
		self.assertTrue(self.get('combobox2').get_sensitive())
		self.assertNotEqual(gui.why_not(), '')
		gui.select_account('combobox2', self.liability)
		self.save(gui)
		self.assertEqual(self.loan_ledger.loan(loan_id).liability_account,
							self.liability)


class LoanWindowTest (LoanTestCase):

	def window (self, select = None):
		import loans
		gui = loans.LoanGUI()
		self.addCleanup(gui.window.destroy)
		self.get = gui.builder.get_object
		if select != None:
			self.select(gui, select)
		return gui

	def select (self, gui, loan_id):
		for row in gui.loan_store:
			if row[0] == loan_id:
				gui.selection.select_iter(row.iter)
				return row
		self.fail('loan %s is not listed' % loan_id)

	def test_what_is_listed (self):
		loan_id = self.new_loan('1000.00', rate = '5.500',
								due = date(2026, 2, 1))
		self.pay(loan_id, '100.00', '5.00', date(2026, 2, 1), estimated = True)
		paid = self.new_loan('10.00')
		self.pay(paid, '10.00', '0.00', date(2026, 2, 1))
		gui = self.window(loan_id)
		row = self.select(gui, loan_id)
		self.assertEqual((row[1], row[4], row[6], row[8], row[9], row[10],
							row[12], row[14]),
						('Test lender', 'Test tractor loan', '1,000.00',
							'900.00', '5.5%', '2026-03-01', 1, False))
		self.assertNotIn(paid, [row[0] for row in gui.loan_store])
		self.get('show_finished_checkbutton').set_active(True)
		self.assertEqual(gui.selected_loan_id(), loan_id, 'lost the selection')
		self.assertTrue(self.select(gui, paid)[14])
		self.assertEqual(self.get('finish_button').get_label(), 'Reopen')
		self.assertFalse(self.get('pay_button').get_sensitive())

	def checks (self, gui):
		store = self.get('check_store')
		for row in store:
			if row[0] == 'Loan test liability':
				return tuple(row)[1:4], [tuple(child)[:3] for child in
												row.iterchildren()]

	def test_the_check_shows_what_is_no_loan (self):
		self.new_loan('20.00')
		gui = self.window()
		self.assertEqual(self.checks(gui), (('20.00', '20.00', '0.00'), []))
		self.transactor.create_loan(date(2026, 1, 2), Decimal('20.00'),
									self.liability, self.bank)
		self.DB.commit()
		gui.populate_loans()
		totals, entries = self.checks(gui)
		self.assertEqual(totals, ('20.00', '40.00', '20.00'))
		self.assertEqual([entry[2] for entry in entries], ['20.00'])
		self.assertIn('something else', self.get('check_label').get_label())

	def test_a_loan_that_is_paid_is_only_marked (self):
		loan_id = self.new_loan('10.00')
		self.pay(loan_id, '10.00', '0.00', date(2026, 2, 1))
		gui = self.window()
		self.get('show_finished_checkbutton').set_active(True)
		for finished in (False, True):
			self.select(gui, loan_id)
			with mock.patch.object(gui, 'finish_loan') as finish_loan:
				gui.finish_clicked(None)
			finish_loan.assert_not_called()
			self.assertEqual(self.loan_ledger.loan(loan_id).finished, finished)

	def finish (self, gui, account, response = Gtk.ResponseType.ACCEPT,
					day = date(2026, 5, 1)):
		def run (dialog):
			self.assertFalse(self.get('finish_post_button').get_sensitive())
			for row in self.get('finish_account_store'):
				if row[0] == str(account):
					self.get('finish_account_combo').set_active_iter(row.iter)
			gui.calendar.set_date(day)
			self.ready = self.get('finish_post_button').get_sensitive()
			return response
		with mock.patch.object(Gtk.Dialog, 'run', run), \
				mock.patch('gui_utils.show_error') as show_error:
			gui.finish_clicked(None)
		return show_error.call_args and show_error.call_args[0][1]

	def test_what_is_left_goes_to_the_account_chosen (self):
		loan_id = self.new_loan('1000.00')
		self.pay(loan_id, '300.00', '0.00', date(2026, 2, 1))
		gui = self.window(loan_id)
		self.finish(gui, self.equity, Gtk.ResponseType.CANCEL)
		self.assertFalse(self.loan_ledger.loan(loan_id).finished)
		self.assertIn('Closed is closed', self.finish(gui, self.equity,
													day = date(2025, 5, 1)))
		self.assertFalse(self.ready)
		self.assertFalse(self.loan_ledger.loan(loan_id).finished)
		self.assertIn('Choose the account', self.finish(gui, None),
						'one side of it went nowhere')
		self.assertFalse(self.loan_ledger.loan(loan_id).finished)
		self.finish(gui, self.equity)
		self.assertTrue(self.ready)
		self.assertIn('forgiven', self.get('finish_hint_label').get_label())
		self.assertTrue(self.loan_ledger.loan(loan_id).finished)
		self.assertEqual(self.balance(self.equity), Decimal('-700.00'))
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()

	def test_a_loan_entered_by_mistake_is_deleted (self):
		loan_id = self.new_loan('1000.00')
		gui = self.window(loan_id)
		with mock.patch.object(gui, 'confirm', return_value = False):
			gui.delete_clicked(None)
		self.assertIsNotNone(self.loan_ledger.loan(loan_id))
		with mock.patch.object(gui, 'confirm', return_value = True) as confirm:
			gui.delete_clicked(None)
		self.assertIn('taken out of the ledger', confirm.call_args[0][0])
		self.assertIsNone(self.loan_ledger.loan(loan_id))
		self.assertEqual(self.balance(self.liability), 0)
		self.assertEqual(self.balance(self.bank), 0)

	def test_deleting_a_refinance_gives_the_old_loan_back (self):
		old = self.new_loan('1000.00', description = 'Old loan')
		entry_id = self.transactor.create_loan(date(2026, 2, 1),
							Decimal('1000.00'), self.liability, self.liability)
		new = self.one("INSERT INTO loans (description, contact_id, "
							"date_received, amount, period, gl_entries_id, "
							"last_payment_date, liability_account) "
						"VALUES ('New loan', %s, '2026-02-01', 1000.00, "
							"'month', %s, '2026-02-01', %s) RETURNING id",
							(self.lender_id, entry_id, self.liability))
		self.transactor.refinance_loan(entry_id, old, date(2026, 2, 1))
		self.DB.commit()
		gui = self.window(new)
		with mock.patch.object(gui, 'confirm', return_value = True) as confirm:
			gui.delete_clicked(None)
		self.assertIn('It paid on Old loan', confirm.call_args[0][0])
		loan = self.loan_ledger.loan(old)
		self.assertEqual((loan.owed, loan.finished), (Decimal('1000.00'), False))
		self.assert_the_ledger_agrees()

	def test_a_deposit_the_loan_was_given_stays (self):
		transaction_id = self.one("INSERT INTO gl_transactions (date_inserted) "
									"VALUES ('2026-01-01') RETURNING id")
		self.one("INSERT INTO gl_entries (debit_account, amount, "
					"gl_transaction_id) VALUES (%s, 10.00, %s) RETURNING id",
					(self.bank, transaction_id))
		entry_id = self.one("INSERT INTO gl_entries (credit_account, amount, "
								"gl_transaction_id) VALUES (%s, 10.00, %s) "
								"RETURNING id", (self.liability, transaction_id))
		loan_id = self.new_loan('10.00')
		self.cursor.execute("UPDATE loans SET gl_entries_id = %s WHERE id = %s",
							(entry_id, loan_id))
		self.DB.commit()
		gui = self.window(loan_id)
		with mock.patch.object(gui, 'confirm', return_value = True) as confirm:
			gui.delete_clicked(None)
		self.assertIn('stays in the ledger', confirm.call_args[0][0])
		self.assertIsNone(self.loan_ledger.loan(loan_id))
		self.assertIsNotNone(self.one("SELECT id FROM gl_entries WHERE id = %s",
										(entry_id,)))

	def test_what_is_not_deleted (self):
		paid = self.new_loan()
		self.pay(paid, '1.00', '0.00', date(2026, 2, 1))
		closed = self.new_loan(day = date(2025, 5, 1))
		reconciled = self.new_loan()
		self.cursor.execute("UPDATE gl_entries SET reconciled = True WHERE id = "
								"(SELECT gl_entries_id FROM loans WHERE id = %s)",
								(reconciled,))
		self.DB.commit()
		gui = self.window()
		for loan_id, reason in ((paid, 'payments'), (closed, 'is closed'),
								(reconciled, 'reconciled')):
			self.select(gui, loan_id)
			with mock.patch('gui_utils.show_error') as show_error:
				gui.delete_clicked(None)
			self.assertIn(reason, show_error.call_args[0][1])
			self.assertIsNotNone(self.loan_ledger.loan(loan_id))

	def test_the_buttons_open_the_loan_that_is_selected (self):
		loan_id = self.new_loan()
		gui = self.window(loan_id)
		with mock.patch('loan_payment.LoanPaymentGUI') as payment, \
				mock.patch('reports.loan_payments.LoanPaymentsGUI') as history, \
				mock.patch('loan_edit.LoanEditGUI') as edit:
			gui.pay_clicked(None)
			gui.history_clicked(None)
			gui.edit_clicked(None)
			gui.new_clicked(None)
		payment.assert_called_once_with(loan_id)
		history.assert_called_once_with(loan_id)
		self.assertEqual([call[0][0] for call in edit.call_args_list],
							[loan_id, None])

	def test_a_change_from_elsewhere_is_shown (self):
		from db_connection import broadcaster
		gui = self.window()
		connected = len(broadcaster.connected('loans_changed'))
		loan_id = self.new_loan()
		broadcaster.emit('loans_changed', loan_id, True)
		self.select(gui, loan_id)
		gui.window_destroy(None)
		self.assertEqual(len(broadcaster.connected('loans_changed')),
							connected - 1)
		gui.handler_id = None


if __name__ == '__main__':
	unittest.main()
