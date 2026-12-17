import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from datetime import date
from decimal import Decimal
from harness import DBTestCase

START = date(2026, 1, 1)

class LoanTestCase (DBTestCase):
	'''accounts, a lender and loans of its own. 2025 is a closed year and 2026 an
	open one, whatever the copy has'''

	def setUp (self):
		super().setUp()
		from db import loan_ledger, transactor
		self.loan_ledger = loan_ledger
		self.transactor = transactor
		self.cursor.execute("DELETE FROM fiscal_years WHERE id NOT IN "
								"(SELECT fiscal_id FROM budgets UNION "
								"SELECT fiscal_id FROM inventory.count_summaries)")
		self.cursor.execute("UPDATE fiscal_years SET (start_date, end_date) = "
								"('1901-01-01', '1901-12-31')")
		self.cursor.execute("INSERT INTO fiscal_years "
								"(name, start_date, end_date, active) VALUES "
								"('Closed', '2025-01-01', '2025-12-31', False), "
								"('Open', '2026-01-01', '2100-12-31', True)")
		self.lender_id = self.new_contact('Test lender')
		self.bank = self.new_account('Loan test bank', 1, bank_account = True)
		self.cash = self.new_account('Loan test cash', 1, cash_account = True)
		self.house = self.new_account('Loan test house', 1)
		self.card = self.new_account('Loan test card', 5,
										credit_card_account = True)
		self.liability = self.new_account('Loan test liability', 5)
		self.interest = self.new_account('Loan test interest', 3)
		self.equity = self.new_account('Loan test equity', 2)
		self.DB.commit()

	def new_contact (self, name):
		return self.one("INSERT INTO contacts (name, markup_percent_id, "
								"terms_and_discounts_id) "
							"SELECT %s, (SELECT id FROM customer_markup_percent "
								"ORDER BY id LIMIT 1), "
							"(SELECT id FROM terms_and_discounts "
								"ORDER BY id LIMIT 1) RETURNING id", (name,))

	def new_account (self, name, type_, **flags):
		"a top level account with no children"
		number = self.one("SELECT COALESCE(MAX(number), %s) + 1 "
							"FROM gl_accounts WHERE number BETWEEN %s AND %s",
							(type_ * 1000, type_ * 1000, type_ * 1000 + 999))
		self.cursor.execute("INSERT INTO gl_accounts (name, type, number) "
							"VALUES (%s, %s, %s)", (name, type_, number))
		for flag in flags:
			self.cursor.execute("UPDATE gl_accounts SET %s = True "
								"WHERE number = %d" % (flag, number))
		return number

	def new_loan (self, amount = '1000.00', day = START, rate = None,
					period = 'month', due = None, into = None, payment = None,
					description = 'Test tractor loan'):
		entry_id = self.transactor.create_loan(day, Decimal(amount),
											self.liability, into or self.bank)
		loan_id = self.one("INSERT INTO loans (description, contact_id, "
								"date_received, amount, period, gl_entries_id, "
								"last_payment_date, next_payment_date, "
								"liability_account, interest_account, "
								"interest_rate, payment_amount) "
							"VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
								"%s, %s) RETURNING id",
							(description, self.lender_id, day, amount, period,
							entry_id, day, due, self.liability, self.interest,
							rate, payment))
		self.DB.commit()
		return loan_id

	def pay (self, loan_id, principal, interest, day, estimated = False):
		"a transfer from the bank, as the payment window posts it"
		principal, interest = Decimal(principal), Decimal(interest)
		payment = self.transactor.LoanPayment(day, principal + interest,
												self.lender_id)
		interest_id = payment.interest(self.interest, interest)
		principal_id = payment.principal(self.liability, principal)
		total_id = payment.bank_transfer(self.bank, 'TR-1')
		finished = self.transactor.record_loan_payment(loan_id, day,
								principal_id, interest_id, total_id,
								self.lender_id, estimated)
		self.DB.commit()
		return finished

	def last_payment (self, loan_id):
		return self.loan_ledger.payments(loan_id)[-1]

	def balance (self, account):
		"debits less credits"
		return self.one("SELECT COALESCE(SUM("
							"CASE WHEN debit_account = %s THEN amount "
								"ELSE 0 END - "
							"CASE WHEN credit_account = %s THEN amount "
								"ELSE 0 END), 0) FROM gl_entries",
							(account, account))

	def assert_the_books_balance (self):
		self.assertEqual(self.one("SELECT COALESCE(SUM("
							"CASE WHEN debit_account IS NULL THEN 0 "
								"ELSE amount END - "
							"CASE WHEN credit_account IS NULL THEN 0 "
								"ELSE amount END), 0) FROM gl_entries "
							"WHERE gl_transaction_id IN "
								"(SELECT gl_transaction_id FROM gl_entries "
								"WHERE %s IN (debit_account, credit_account))",
							(self.liability,)), 0)

	def assert_the_ledger_agrees (self):
		"what the loans owe is what their account has"
		for check in self.loan_ledger.account_checks():
			if check.number == self.liability:
				self.assertEqual(check.owed, check.ledger)
				return
		self.fail('the account of the loans is not checked')
