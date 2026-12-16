# test_posting_dates.py
#
# gl_entries.date_inserted was NOT NULL DEFAULT now() until 0.7.48, so a posting
# that forgot to pass it filed its line under today while the transaction
# carried the date chosen in the window. Every line of these has to be on the
# chosen date.

import os, sys
import unittest
from datetime import date, timedelta
from decimal import Decimal

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase
from db import transactor

LAST_WEEK = date.today() - timedelta(days = 7)
BANK, CASH, EXPENSE, LOAN, CARD = 19901, 19902, 39901, 59901, 59902
TOTAL = Decimal('12.35')


class PostingDatesTest (DBTestCase):

	def setUp (self):
		super().setUp()
		for number, name, type_ in ((BANK, 'Test bank', 1),
									(CASH, 'Test cash', 1),
									(EXPENSE, 'Test expense', 3),
									(LOAN, 'Test loan', 5),
									(CARD, 'Test credit card', 5)):
			self.cursor.execute("INSERT INTO gl_accounts (number, name, type) "
							"VALUES (%s, %s, %s)", (number, name, type_))
		self.DB.commit()
		self.last = self.one("SELECT COALESCE(max(id), 0) FROM gl_entries")

	def assert_dated (self, count):
		"count lines were posted, and they are on the day chosen"
		self.cursor.execute("SELECT ge.date_inserted, gt.date_inserted "
							"FROM gl_entries AS ge JOIN gl_transactions AS gt "
							"ON gt.id = ge.gl_transaction_id "
							"WHERE ge.id > %s", (self.last,))
		self.assertEqual(self.cursor.fetchall(),
							[(LAST_WEEK, LAST_WEEK)] * count)

	def test_deposit (self):
		deposit = transactor.Deposit(LAST_WEEK)
		deposit.check(TOTAL)
		deposit.cash(TOTAL, CASH)
		deposit.bank(TOTAL * 2, BANK)
		self.assert_dated(3)

	def test_loan_payment (self):
		contact_id = self.one("SELECT id FROM contacts ORDER BY id LIMIT 1")
		payment = transactor.LoanPayment(LAST_WEEK, TOTAL, contact_id)
		payment.principal(LOAN, TOTAL)
		payment.interest(EXPENSE, TOTAL)
		payment.credit_card(CARD)
		payment.cash(CASH)
		payment.bank_check(BANK, 5150, 'Test lender')
		payment.bank_transfer(BANK, 'Test transfer')
		self.assert_dated(6)

	def test_vendor_payment (self):
		def payment ():
			return transactor.VendorPayment(LAST_WEEK, TOTAL, 'Test vendor')
		payment().cash(CASH)
		payment().credit_card(CARD, TOTAL, LAST_WEEK, 'Test vendor')
		payment().check(BANK, 5150, 'Test vendor')
		payment().debit(BANK, 'Test transfer')
		self.assert_dated(6) # cash and card have a line for each side

	def test_bank_charge (self):
		transactor.bank_charge(BANK, LAST_WEEK, TOTAL, 'Test fee', EXPENSE)
		self.assert_dated(1)

	def test_voided_check (self):
		transactor.post_voided_check(BANK, LAST_WEEK, 5150)
		self.assert_dated(1)


if __name__ == '__main__':
	unittest.main()
