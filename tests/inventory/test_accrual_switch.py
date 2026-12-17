import unittest
from datetime import date
from decimal import Decimal
import os, sys
# the harness is a directory up, beside the other test folders
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..'))

from harness import DBTestCase

INVOICED = date(2026, 3, 9)

class AccrualSwitchTest (DBTestCase):
	'''switching to accrual books posts the income of every invoice that is not
	paid yet. It gave each a receivable, also those that had one, so an old
	invoice and a finance charge were owed twice in the ledger'''

	REVENUE, TAXES, EXPENSE = 49901, 59901, 39901

	def setUp (self):
		super().setUp()
		from db import transactor
		self.transactor = transactor
		for number, name, type_ in ((self.REVENUE, 'Test revenue', 4),
									(self.TAXES, 'Test taxes', 5),
									(self.EXPENSE, 'Test expense', 3)):
			self.cursor.execute("INSERT INTO gl_accounts (number, name, type) "
								"VALUES (%s, %s, %s)", (number, name, type_))
		self.receivable, self.payable, self.finance_income = [self.one(
						"SELECT account FROM gl_account_flow WHERE function = %s",
						(function,)) for function in ('post_invoice',
							'post_purchase_order', 'finance_charge_income')]
		self.tax_rate_id = self.one("INSERT INTO tax_rates (name, rate, "
							"standard, tax_letter, tax_received_account) "
							"VALUES ('Test tax', 8, False, 'T', %s) RETURNING id",
							(self.TAXES,))
		self.product_id = self.one("SELECT id FROM products ORDER BY id LIMIT 1")
		self.cursor.execute("UPDATE products SET (revenue_account, "
							"inventory_enabled) = (%s, False) WHERE id = %s",
							(self.REVENUE, self.product_id))
		self.contact_id = self.one("SELECT min(id) FROM contacts")
		# only what a test makes is open
		self.cursor.execute("UPDATE invoices SET canceled = True WHERE "
							"(posted, paid, canceled) = (True, False, False)")
		self.cursor.execute("UPDATE purchase_orders SET canceled = True WHERE "
							"(paid, canceled, closed) = (False, False, True)")
		self.cursor.execute("UPDATE settings SET accrual_based = False")
		self.DB.commit()

	def invoice (self, **columns):
		"108.00, with 8.00 of it tax"
		columns = dict(dict(name = 'Test invoice', customer_id = self.contact_id,
							subtotal = 100, tax = 8, total = 108,
							amount_due = 108, posted = True,
							date_created = INVOICED, dated_for = INVOICED),
						**columns)
		invoice_id = self.one("INSERT INTO invoices (%s) VALUES (%s) RETURNING id"
								% (', '.join(columns),
									', '.join(['%s'] * len(columns))),
								tuple(columns.values()))
		if not columns.get('finance_charge'):
			self.cursor.execute("INSERT INTO invoice_items (invoice_id, qty, "
								"product_id, tax_rate_id, price) "
								"VALUES (%s, 1, %s, %s, 100)",
								(invoice_id, self.product_id, self.tax_rate_id))
		self.DB.commit()
		return invoice_id

	def switch (self):
		"the way Settings does it, and what that posted"
		last = self.one("SELECT max(id) FROM gl_entries")
		self.cursor.execute("UPDATE settings SET accrual_based = True")
		self.transactor.switch_to_accrual_based()
		self.DB.commit()
		self.cursor.execute("SELECT debit_account, credit_account, amount::text "
							"FROM gl_entries WHERE id > %s", (last,))
		return sorted(self.cursor.fetchall(), key = str)

	def transaction (self, invoice_id):
		"every line in the transaction of an invoice, and their days"
		self.cursor.execute("SELECT debit_account, credit_account, amount::text, "
								"date_inserted FROM gl_entries "
							"WHERE gl_transaction_id = (SELECT gl_transaction_id "
								"FROM gl_entries AS g JOIN invoices AS i "
								"ON i.gl_entries_id = g.id WHERE i.id = %s)",
							(invoice_id,))
		return sorted(self.cursor.fetchall(), key = str)

	def lines (self, *lines):
		return sorted(lines, key = str)

	def test_an_invoice_gets_all_of_it (self):
		self.invoice()
		self.assertEqual(self.switch(), self.lines(
									(self.receivable, None, '108.00'),
									(None, self.TAXES, '8.00'),
									(None, self.REVENUE, '100.00')))

	def test_a_receivable_that_is_there_is_not_posted_again (self):
		"as posted until 2023. Its line stays in the year it was made"
		entry_id = self.one("WITH t AS (INSERT INTO gl_transactions "
								"(date_inserted) VALUES (%s) RETURNING id) "
							"INSERT INTO gl_entries (debit_account, amount, "
								"gl_transaction_id, date_inserted) "
							"SELECT %s, 108, id, %s FROM t RETURNING id",
							(INVOICED, self.receivable, INVOICED))
		invoice_id = self.invoice(gl_entries_id = entry_id)
		self.assertEqual(self.switch(), self.lines(
									(None, self.TAXES, '8.00'),
									(None, self.REVENUE, '100.00')))
		self.assertEqual(self.one("SELECT gl_entries_id FROM invoices "
									"WHERE id = %s", (invoice_id,)), entry_id)
		self.assertEqual([line[:3] for line in self.transaction(invoice_id)],
							self.lines((self.receivable, None, '108.00'),
									(None, self.TAXES, '8.00'),
									(None, self.REVENUE, '100.00')))
		self.assertEqual(self.one("SELECT date_inserted FROM gl_entries "
									"WHERE id = %s", (entry_id,)), INVOICED)

	def test_a_finance_charge_has_its_income_already (self):
		invoice_id = self.invoice(finance_charge = True)
		self.transactor.post_finance_charge(invoice_id)
		self.DB.commit()
		self.assertEqual(self.switch(), [])
		self.assertEqual([line[:3] for line in self.transaction(invoice_id)],
					[(self.receivable, self.finance_income, '108.00')])

	def test_a_discount_is_not_taken_off_yet (self):
		'''the payment takes it off the receivable, so the whole total has to be
		there'''
		self.invoice(amount_due = 100)
		self.assertEqual(self.switch(), self.lines(
									(self.receivable, None, '108.00'),
									(None, self.TAXES, '8.00'),
									(None, self.REVENUE, '100.00')))

	def test_what_is_paid_or_not_posted_is_left_alone (self):
		self.invoice(paid = True)
		self.invoice(posted = False)
		self.invoice(canceled = True)
		self.assertEqual(self.switch(), [])

	def test_an_unpaid_order_gets_its_expense (self):
		po_id = self.one("INSERT INTO purchase_orders (name, vendor_id, total, "
							"amount_due, closed, invoiced, date_created) "
							"VALUES ('Test order', %s, 50, 50, True, True, %s) "
							"RETURNING id", (self.contact_id, INVOICED))
		self.cursor.execute("INSERT INTO purchase_order_items "
							"(purchase_order_id, qty, product_id, remark, price, "
								"ext_price, expense_account) "
							"VALUES (%s, 1, %s, '', 50, 50, %s)",
							(po_id, self.product_id, self.EXPENSE))
		self.transactor.post_purchase_order(Decimal('50.00'), po_id)
		self.DB.commit()
		self.assertEqual(self.switch(), [(self.EXPENSE, None, '50.00')])


if __name__ == '__main__':
	unittest.main()
