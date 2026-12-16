# test_payment_amount.py
#
# Correcting a payment's amount in Payments received. Its SQL put an UPDATE
# inside a WHERE, which Postgres does not take, so it failed every time. Now
# the payment and the ledger change together, and the books stay in balance.

import os, sys
import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase
from db import transactor

DAY = date.today()
BANK, REVENUE, OTHER_REVENUE = 19901, 49901, 49902
OLD, NEW = Decimal('100.00'), Decimal('90.00')


class PaymentAmountTest (DBTestCase):

	def setUp (self):
		super().setUp()
		for number, name, type_ in ((BANK, 'Test bank', 1),
									(REVENUE, 'Test revenue', 4),
									(OTHER_REVENUE, 'Test other revenue', 4)):
			self.cursor.execute("INSERT INTO gl_accounts (number, name, type) "
							"VALUES (%s, %s, %s)", (number, name, type_))
		self.customer_id = self.one("SELECT id FROM contacts ORDER BY id LIMIT 1")
		self.DB.commit()

	def payment (self, misc_income):
		return self.one("INSERT INTO payments_incoming (customer_id, amount, "
							"date_inserted, check_payment, misc_income) "
							"VALUES (%s, %s, %s, True, %s) RETURNING id",
							(self.customer_id, OLD, DAY, misc_income))

	def invoice_payment (self):
		payment_id = self.payment(False)
		transactor.CustomerInvoicePayment(DAY, OLD).bank_check(payment_id)
		self.DB.commit()
		return payment_id

	def revenue (self, *rows):
		payment_id = self.payment(True)
		transaction = transactor.MiscRevenueTransaction(DAY)
		transaction.post_misc_credit_card_payment(OLD, payment_id, BANK)
		for account, amount in rows:
			transaction.post_credit_entry(account, amount)
		self.DB.commit()
		return payment_id

	def amounts (self, payment_id):
		"of the payment, and of every line in its transaction"
		self.cursor.execute("SELECT p.amount, array_agg(ge.amount ORDER BY ge.id) "
							"FROM payments_incoming AS p "
							"JOIN gl_entries AS own ON own.id = p.gl_entries_id "
							"JOIN gl_entries AS ge "
								"ON ge.gl_transaction_id = own.gl_transaction_id "
							"WHERE p.id = %s GROUP BY p.id", (payment_id,))
		return self.cursor.fetchone()

	def type_amount (self, payment_id, text):
		"as it is typed into the list; what the window says about it, or None"
		from reports.payments_received import PaymentsReceivedGUI
		self.gui = PaymentsReceivedGUI()
		self.addCleanup(self.gui.window.destroy)
		store = self.gui.payment_store
		store.clear()
		store.append([payment_id, '', '', 'Test customer', float(OLD), str(OLD),
						'Check', '', '', False, True])
		store.append([0, '', '', 'Another', 5.0, '5.00', 'Cash', '', '',
						False, True])
		with mock.patch.object(self.gui, 'show_error_dialog') as error:
			self.gui.amount_edited(None, '0', text)
		self.DB.rollback() # what was not committed is not there any more
		return error.call_args[0][0] if error.called else None

	def test_an_invoice_payment (self):
		payment_id = self.invoice_payment()
		self.assertIsNone(self.type_amount(payment_id, '90'))
		self.assertEqual(self.amounts(payment_id), (NEW, [NEW]))
		self.assertEqual(tuple(self.gui.payment_store[0])[4:6], (90.0, '90.00'))
		self.assertEqual(self.gui.builder.get_object('label2').get_label(),
							'$95.00')

	def test_revenue_on_one_row (self):
		payment_id = self.revenue((REVENUE, OLD))
		self.assertIsNone(self.type_amount(payment_id, '90'))
		self.assertEqual(self.amounts(payment_id), (NEW, [NEW, NEW]))

	def refused (self, payment_id, reason, amounts):
		self.assertIn(reason, self.type_amount(payment_id, '90') or 'changed')
		self.assertEqual(self.amounts(payment_id), amounts)
		self.assertEqual(self.gui.payment_store[0][5], str(OLD))

	def test_revenue_split_over_rows (self):
		payment_id = self.revenue((REVENUE, Decimal('60.00')),
									(OTHER_REVENUE, Decimal('40.00')))
		self.refused(payment_id, 'split over several rows',
							(OLD, [OLD, Decimal('60.00'), Decimal('40.00')]))

	def test_deposited_since_the_window_was_filled (self):
		payment_id = self.invoice_payment()
		self.cursor.execute("UPDATE payments_incoming SET deposit = True "
							"WHERE id = %s", (payment_id,))
		self.DB.commit()
		self.refused(payment_id, 'already deposited', (OLD, [OLD]))

	def test_reconciled_with_the_bank (self):
		payment_id = self.revenue((REVENUE, OLD))
		self.cursor.execute("UPDATE gl_entries SET reconciled = True WHERE id = "
							"(SELECT gl_entries_id FROM payments_incoming "
								"WHERE id = %s)", (payment_id,))
		self.DB.commit()
		self.refused(payment_id, 'already reconciled', (OLD, [OLD, OLD]))

	def test_posted_in_a_closed_year (self):
		# the payment's own date can be moved to an open year, see date_edited
		payment_id = self.invoice_payment()
		self.cursor.execute("UPDATE gl_entries SET date_inserted = '1991-03-05' "
							"WHERE id = (SELECT gl_entries_id "
								"FROM payments_incoming WHERE id = %s)",
							(payment_id,))
		self.DB.commit()
		self.refused(payment_id, 'already closed', (OLD, [OLD]))

	def test_what_is_not_an_amount (self):
		payment_id = self.invoice_payment()
		with mock.patch('gui_utils.show_error') as error:
			self.assertIsNone(self.type_amount(payment_id, 'ninety'))
		error.assert_called_once()
		self.assertEqual(self.amounts(payment_id), (OLD, [OLD]))


if __name__ == '__main__':
	unittest.main()
