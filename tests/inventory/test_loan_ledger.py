import unittest
from datetime import date, timedelta
from decimal import Decimal
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from loan_fixtures import LoanTestCase, START
from gui_utils import UserError


class NextPaymentTest (unittest.TestCase):
	'''when the to do list reminds of the next payment. It went by the day the
	last one was typed in, so a payment made on May 30 for June was asked for
	again two days later'''

	def next (self, due, paid, count = 1, period = 'month'):
		from db.loan_ledger import next_payment
		return next_payment(due, count, period, paid)

	def test_a_payment_a_few_days_early_is_that_payment (self):
		self.assertEqual(self.next(date(2026, 6, 1), date(2026, 5, 30)),
							date(2026, 7, 1))

	def test_a_late_payment_is_that_payment (self):
		for day in (1, 4, 20, 30):
			self.assertEqual(self.next(date(2026, 6, 1), date(2026, 6, day)),
								date(2026, 7, 1))

	def test_something_extra_leaves_the_next_one_due (self):
		self.assertEqual(self.next(date(2026, 7, 1), date(2026, 6, 10)),
							date(2026, 7, 1))

	def test_months_that_were_missed_are_not_asked_for_one_by_one (self):
		self.assertEqual(self.next(date(2026, 2, 1), date(2026, 6, 5)),
							date(2026, 7, 1))

	def test_every_period (self):
		for count, period, after in ((10, 'day', date(2026, 1, 11)),
										(2, 'week', date(2026, 1, 15)),
										(3, 'month', date(2026, 4, 1)),
										(1, 'year', date(2027, 1, 1))):
			self.assertEqual(self.next(START, START, count, period), after)

	def test_a_short_month_gives_its_last_day (self):
		self.assertEqual(self.next(date(2026, 1, 31), date(2026, 1, 31)),
							date(2026, 2, 28))
		self.assertEqual(self.next(date(2026, 1, 31), date(2026, 3, 5)),
							date(2026, 3, 31), 'February moved the day for good')

	def test_no_schedule_has_no_next_payment (self):
		self.assertIsNone(self.next(None, START))
		self.assertIsNone(self.next(START, START, period = None))


class OwedTest (LoanTestCase):

	def test_a_loan_owes_what_was_not_paid_yet (self):
		loan_id = self.new_loan()
		self.assertEqual(self.loan_ledger.loan(loan_id).owed, Decimal('1000.00'))
		self.pay(loan_id, '100.00', '5.00', date(2026, 2, 1))
		self.pay(loan_id, '250.50', '4.00', date(2026, 3, 1), estimated = True)
		loan = self.loan_ledger.loan(loan_id)
		self.assertEqual((loan.owed, loan.estimates, loan.finished),
							(Decimal('649.50'), 1, False))
		self.assertEqual([(p.date, p.total, p.principal, p.interest, p.balance,
							p.estimated)
							for p in self.loan_ledger.payments(loan_id)],
			[(date(2026, 2, 1), Decimal('105.00'), Decimal('100.00'),
				Decimal('5.00'), Decimal('900.00'), False),
			(date(2026, 3, 1), Decimal('254.50'), Decimal('250.50'),
				Decimal('4.00'), Decimal('649.50'), True)])
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()

	def test_there_is_no_such_loan (self):
		self.assertIsNone(self.loan_ledger.loan(0))

	def test_finished_loans_are_listed_when_asked_for (self):
		loan_id = self.new_loan()
		self.pay(loan_id, '1000.00', '0.00', date(2026, 2, 1))
		self.assertNotIn(loan_id, [l.id for l in self.loan_ledger.loans()])
		self.assertIn(loan_id, [l.id for l in self.loan_ledger.loans(True)])

	def test_the_last_payment_finishes_the_loan (self):
		loan_id = self.new_loan(due = date(2026, 2, 1))
		self.assertFalse(self.pay(loan_id, '999.99', '1.00', date(2026, 2, 1)))
		self.assertTrue(self.pay(loan_id, '0.01', '0.00', date(2026, 3, 1)))
		self.assertTrue(self.loan_ledger.loan(loan_id).finished)

	def test_more_than_is_owed_is_not_posted (self):
		loan_id = self.new_loan()
		self.pay(loan_id, '900.00', '0.00', date(2026, 2, 1))
		with self.assertRaises(UserError) as raised:
			self.pay(loan_id, '100.01', '0.00', date(2026, 3, 1))
		self.DB.rollback()
		self.assertIn('Only $100.00 was still owed', str(raised.exception))
		self.assertEqual(len(self.loan_ledger.payments(loan_id)), 1)

	def test_the_dates_are_the_payments_own (self):
		'''last_payment_date was the day it was typed in. A payment entered late
		does not move it back'''
		loan_id = self.new_loan(due = date(2026, 2, 1))
		for day in (date(2026, 2, 3), date(2026, 1, 20)):
			self.pay(loan_id, '10.00', '0.00', day)
			self.cursor.execute("SELECT last_payment_date, next_payment_date "
								"FROM loans WHERE id = %s", (loan_id,))
			self.assertEqual(self.cursor.fetchone(),
								(date(2026, 2, 3), date(2026, 3, 1)))


class InterestTest (LoanTestCase):

	def test_interest_is_by_the_day (self):
		from db.loan_ledger import interest_for
		self.assertEqual(interest_for(Decimal('60254.11'), Decimal('6.000'), 41),
							Decimal('406.10'))
		self.assertEqual(interest_for(Decimal('-5.00'), Decimal('6.000'), 41),
							Decimal('0.00'))

	def test_nothing_is_suggested_without_a_rate (self):
		self.assertIsNone(self.loan_ledger.suggested_interest(self.new_loan(),
														date(2026, 2, 1)))
		self.assertIsNone(self.loan_ledger.suggested_interest(0, START))

	def test_the_days_count_from_the_payment_before (self):
		loan_id = self.new_loan('36500.00', rate = '10.000')
		suggest = self.loan_ledger.suggested_interest
		# 10.00 a day to begin with
		self.assertEqual(suggest(loan_id, date(2026, 1, 11)), Decimal('100.00'))
		self.pay(loan_id, '18250.00', '310.00', date(2026, 2, 1))
		self.assertEqual(suggest(loan_id, date(2026, 2, 11)), Decimal('50.00'))
		self.assertEqual(suggest(loan_id, date(2026, 1, 11)), Decimal('100.00'),
							'a payment after that day was counted')
		self.assertEqual(suggest(loan_id, date(2025, 12, 1)), Decimal('0.00'))

	def test_a_statement_changes_the_split_and_not_the_bank (self):
		loan_id = self.new_loan()
		self.pay(loan_id, '400.00', '50.00', date(2026, 2, 1), estimated = True)
		payment = self.last_payment(loan_id)
		self.transactor.correct_loan_interest(loan_id,
											{payment.id: Decimal('300.25')})
		after = self.last_payment(loan_id)
		self.assertEqual((after.total, after.principal, after.interest,
							after.balance, after.estimated),
						(Decimal('450.00'), Decimal('149.75'), Decimal('300.25'),
							Decimal('850.25'), False))
		self.assertEqual(self.balance(self.interest), Decimal('300.25'))
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()

	def test_a_payment_without_an_interest_line_gets_one (self):
		loan_id = self.new_loan()
		day = date(2026, 2, 1)
		payment = self.transactor.LoanPayment(day, Decimal('100.00'),
												self.lender_id)
		principal_id = payment.principal(self.liability, Decimal('100.00'))
		total_id = payment.cash(self.cash)
		self.transactor.record_loan_payment(loan_id, day, principal_id, None,
											total_id, self.lender_id)
		self.assertEqual(self.last_payment(loan_id).interest, 0)
		self.transactor.correct_loan_interest(loan_id,
						{self.last_payment(loan_id).id: Decimal('7.00')})
		self.assertEqual(self.last_payment(loan_id).interest, Decimal('7.00'))
		self.assertEqual(self.balance(self.interest), Decimal('7.00'))
		self.assert_the_books_balance()

	def test_what_can_not_be_interest (self):
		loan_id = self.new_loan()
		self.pay(loan_id, '400.00', '50.00', date(2026, 2, 1))
		payment_id = self.last_payment(loan_id).id
		for amount in ('-0.01', '450.01'):
			with self.assertRaises(UserError):
				self.transactor.correct_loan_interest(loan_id,
												{payment_id: Decimal(amount)})

	def test_the_loan_opens_and_closes_with_its_split (self):
		loan_id = self.new_loan('400.00')
		self.assertTrue(self.pay(loan_id, '400.00', '50.00', date(2026, 2, 1)))
		payment_id = self.last_payment(loan_id).id
		change = self.transactor.correct_loan_interest
		change(loan_id, {payment_id: Decimal('60.00')})
		loan = self.loan_ledger.loan(loan_id)
		self.assertEqual((loan.owed, loan.finished), (Decimal('10.00'), False))
		change(loan_id, {payment_id: Decimal('50.00')})
		self.assertTrue(self.loan_ledger.loan(loan_id).finished)
		with self.assertRaises(UserError) as raised:
			change(loan_id, {payment_id: Decimal('49.00')})
		self.assertIn('$1.00 more principal', str(raised.exception))


class WhereTheMoneyWentTest (LoanTestCase):

	def test_a_loan_can_pay_off_another (self):
		old = self.new_loan('1000.00', description = 'Old loan')
		self.pay(old, '250.00', '5.00', date(2026, 2, 1))
		day = date(2026, 3, 1)
		entry_id = self.transactor.create_loan(day, Decimal('750.00'),
							self.liability, self.liability, self.lender_id)
		self.one("INSERT INTO loans (description, contact_id, date_received, "
					"amount, period, gl_entries_id, last_payment_date, "
					"liability_account) VALUES ('New loan', %s, %s, 750.00, "
					"'month', %s, %s, %s) RETURNING id",
					(self.lender_id, day, entry_id, day, self.liability))
		self.assertTrue(self.transactor.refinance_loan(entry_id, old, day))
		self.assertEqual(self.loan_ledger.loan(old).owed, 0)
		payment = self.last_payment(old)
		self.assertEqual((payment.total, payment.principal, payment.interest,
							payment.whole),
						(Decimal('750.00'), Decimal('750.00'), 0, True))
		self.assertEqual(self.balance(self.liability), Decimal('-750.00'))
		self.assert_the_ledger_agrees()
		self.assert_the_books_balance()
		self.assertEqual(self.loan_ledger.loose_entries(self.liability), [])
		with self.assertRaises(UserError):
			self.transactor.correct_loan_interest(old,
											{payment.id: Decimal('1.00')})

	def test_a_loan_that_was_forgiven (self):
		loan_id = self.new_loan('1000.00')
		self.pay(loan_id, '300.00', '0.00', date(2026, 2, 1))
		written_off = self.transactor.write_off_loan(loan_id, date(2026, 3, 1),
														self.equity)
		self.assertEqual(written_off, Decimal('700.00'))
		loan = self.loan_ledger.loan(loan_id)
		self.assertEqual((loan.owed, loan.finished), (0, True))
		self.assertEqual(self.balance(self.equity), Decimal('-700.00'))
		self.assertEqual(self.balance(self.liability), 0)
		self.assert_the_books_balance()


class UpgradeTest (LoanTestCase):
	"the 0.7.50 block, which runs again at every upgrade after it"

	def upgrade (self):
		from harness import minor_update_block
		self.cursor.execute(minor_update_block('0.7.50'))

	def settings (self, loan_id):
		self.cursor.execute("SELECT interest_account, next_payment_date "
							"FROM loans WHERE id = %s", (loan_id,))
		return self.cursor.fetchone()

	def test_a_loan_gets_what_its_payments_say_and_only_once (self):
		loan_id = self.new_loan(day = date(2026, 1, 9))
		other = self.new_account('Another interest', 3)
		self.pay(loan_id, '10.00', '1.00', date(2026, 2, 14))
		self.pay(loan_id, '10.00', '0.00', date(2026, 2, 20))
		self.cursor.execute("UPDATE gl_entries SET debit_account = %s WHERE id = "
								"(SELECT gl_entries_interest_id "
								"FROM loan_payments WHERE loan_id = %s "
								"ORDER BY id DESC LIMIT 1)", (other, loan_id))
		self.cursor.execute("ALTER TABLE loans DROP COLUMN interest_account, "
							"DROP COLUMN interest_rate, "
							"DROP COLUMN payment_amount, "
							"DROP COLUMN next_payment_date CASCADE")
		self.upgrade()
		self.assertEqual(self.settings(loan_id),
							(self.interest, date(2026, 3, 1)))
		self.cursor.execute("UPDATE loans SET (period, interest_account, "
								"next_payment_date) = (NULL, NULL, NULL) "
							"WHERE id = %s", (loan_id,))
		self.upgrade()
		self.assertEqual(self.settings(loan_id), (None, None))


class AccountCheckTest (LoanTestCase):

	def deposit (self, amount, day, description = 'From the bank'):
		"the way a deposit entered on a bank statement is posted"
		transaction_id = self.one("INSERT INTO gl_transactions (date_inserted) "
									"VALUES (%s) RETURNING id", (day,))
		self.one("INSERT INTO gl_entries (debit_account, amount, "
					"gl_transaction_id, date_inserted, transaction_description) "
					"VALUES (%s, %s, %s, %s, %s) RETURNING id",
					(self.bank, amount, transaction_id, day, description))
		return self.one("INSERT INTO gl_entries (credit_account, amount, "
							"gl_transaction_id, date_inserted) "
						"VALUES (%s, %s, %s, %s) RETURNING id",
						(self.liability, amount, transaction_id, day))

	def check (self):
		return [c for c in self.loan_ledger.account_checks()
				if c.number == self.liability][0]

	def test_a_loan_in_the_books_twice_is_found (self):
		'''a Lyons loan was: the deposit on the bank statement, and the loan
		again in Loans a day later'''
		self.deposit('20000.00', START, 'Lyons loan')
		self.new_loan('20000.00', date(2026, 1, 2))
		check = self.check()
		self.assertEqual((check.owed, check.ledger),
							(Decimal('20000.00'), Decimal('40000.00')))
		loose = self.loan_ledger.loose_entries(self.liability)
		self.assertEqual([entry[2:] for entry in loose],
							[(START, 'Lyons loan', Decimal('20000.00'))])

	def test_a_repayment_that_is_not_on_the_loan (self):
		self.new_loan('500.00')
		self.deposit('-200.00', date(2026, 2, 1), 'Paid back')
		self.assertEqual(self.check().ledger, Decimal('300.00'))
		self.assertEqual([entry[4] for entry in
							self.loan_ledger.loose_entries(self.liability)],
							[Decimal('-200.00')])

	def test_the_deposit_that_is_this_loan (self):
		found = self.loan_ledger.entry_already_posted
		near = self.deposit('500.00', date(2026, 1, 20))
		self.deposit('500.00', date(2026, 2, 2))
		self.deposit('499.00', date(2026, 1, 18))
		day = date(2026, 1, 18)
		self.assertEqual(found(self.liability, Decimal('500.00'), day),
							(near, date(2026, 1, 20), 'From the bank'))
		self.assertIsNone(found(self.liability, Decimal('501.00'), day))
		self.assertIsNone(found(self.liability, Decimal('500.00'),
							date(2026, 1, 20) - timedelta(days = 32)))

	def test_a_deposit_of_another_loan_is_not_offered (self):
		self.new_loan('500.00')
		self.assertIsNone(self.loan_ledger.entry_already_posted(self.liability,
												Decimal('500.00'), START))


if __name__ == '__main__':
	unittest.main()
