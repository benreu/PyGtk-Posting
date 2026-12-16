# test_vendor_payment.py
#
# A vendor's bill is paid out of Accounts Payable once, however it is paid, and
# the windows that show how an order was paid find the bank's side of it.

import os, sys
import unittest
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from ledger_fixtures import LedgerTestCase

TOTAL = Decimal('12.35')
LAST_WEEK = date.today() - timedelta(days = 7)


class VendorPaymentTest(LedgerTestCase):
	def setUp(self):
		super().setUp()
		from db import transactor
		self.transactor = transactor
		self.payable = self.one("SELECT account FROM gl_account_flow "
								"WHERE function = 'post_purchase_order'")
		self.bank = self.new_account('Test bank', 1)
		self.cash = self.new_account('Test cash', 1)
		self.card = self.new_account('Test card', 5)
		self.expense = self.new_account('Test parts', 3)
		self.cursor.execute("UPDATE gl_accounts SET bank_account = True "
							"WHERE number = %s", (self.bank,))
		self.cursor.execute("UPDATE gl_accounts SET cash_account = True "
							"WHERE number = %s", (self.cash,))
		self.cursor.execute("UPDATE gl_accounts SET credit_card_account = True "
							"WHERE number = %s", (self.card,))
		self.cursor.execute("UPDATE settings SET accrual_based = False")
		self.vendor_id = self.one("INSERT INTO contacts (name, vendor, "
										"markup_percent_id, terms_and_discounts_id) "
									"SELECT 'Test vendor', True, "
									"(SELECT id FROM customer_markup_percent "
										"ORDER BY id LIMIT 1), "
									"(SELECT id FROM terms_and_discounts "
										"ORDER BY id LIMIT 1) "
									"RETURNING id")
		self.po_id = self.one("INSERT INTO purchase_orders (name, vendor_id, "
									"closed, invoiced, total, amount_due, "
									"invoice_description) "
								"VALUES ('Test order', %s, True, True, %s, %s, "
									"'INV-1') RETURNING id",
								(self.vendor_id, TOTAL, TOTAL))
		self.cursor.execute("INSERT INTO purchase_order_items "
								"(purchase_order_id, qty, product_id, remark, "
								"price, ext_price, canceled, expense_account, "
								"order_number) "
							"VALUES (%s, 1, (SELECT id FROM products "
								"ORDER BY id LIMIT 1), '', %s, %s, False, %s, '')",
							(self.po_id, TOTAL, TOTAL, self.expense))
		self.DB.commit() # survive a window's own rollback after it reads

	def owed(self):
		return self.one("SELECT COALESCE(SUM(CASE WHEN credit_account = %s "
								"THEN amount ELSE 0 END) "
							"- SUM(CASE WHEN debit_account = %s "
								"THEN amount ELSE 0 END), 0.00) "
							"FROM gl_entries", (self.payable, self.payable))

	def lines(self, transaction_id):
		self.cursor.execute("SELECT debit_account, credit_account, amount, "
								"check_number, transaction_description, "
								"date_inserted FROM gl_entries "
							"WHERE gl_transaction_id = %s ORDER BY id",
							(transaction_id,))
		return self.cursor.fetchall()

	def post_bill(self):
		self.transactor.post_purchase_order(TOTAL, self.po_id)
		self.DB.commit()

	def window(self):
		'''the payment window, open on the bill, dated last week'''
		import vendor_payment
		gui = vendor_payment.GUI(self.po_id)
		self.addCleanup(gui.window.destroy)
		gui.date = LAST_WEEK
		combo = gui.builder.get_object('comboboxtext3')
		combo.append(str(self.bank), 'Test bank')
		combo.set_active_id(str(self.bank))
		return gui

	def paid_with(self):
		transaction_id = self.one("SELECT gl_transaction_payment_id "
									"FROM purchase_orders WHERE (id, paid) = "
									"(%s, True)", (self.po_id,))
		return self.lines(transaction_id)

	def test_a_check_takes_the_bill_off_once(self):
		before = self.owed()
		self.post_bill()
		self.assertEqual(self.owed() - before, TOTAL)
		gui = self.window()
		gui.builder.get_object('entry2').set_text('5150')
		gui.post_check()
		self.assertEqual(self.owed(), before)
		self.assertEqual(self.paid_with(), [(self.payable, self.bank, TOTAL,
								5150, 'Test vendor', LAST_WEEK)])

	def test_a_debit_takes_the_bill_off_once(self):
		before = self.owed()
		self.post_bill()
		gui = self.window()
		gui.builder.get_object('entry4').set_text('995004')
		gui.debit_payment_clicked(None)
		self.assertEqual(self.owed(), before)
		self.assertEqual(self.paid_with(), [(self.payable, self.bank, TOTAL,
								None, '995004', LAST_WEEK)])

	def test_cash_and_card_take_the_bill_off_once(self):
		before = self.owed()
		payment = self.transactor.VendorPayment(LAST_WEEK, TOTAL, 'INV-1')
		payment.cash(self.cash)
		self.assertEqual(before - self.owed(), TOTAL)
		self.assertEqual(self.lines(payment.transaction_id),
			[(self.payable, None, TOTAL, None, 'INV-1', LAST_WEEK),
			(None, self.cash, TOTAL, None, None, LAST_WEEK)])
		payment = self.transactor.VendorPayment(LAST_WEEK, TOTAL, 'INV-1')
		part = Decimal('2.35')
		payment.credit_card(self.card, part, LAST_WEEK, 'Test vendor')
		payment.credit_card(self.card, TOTAL - part, LAST_WEEK, 'Test vendor')
		self.assertEqual(before - self.owed(), TOTAL * 2)
		self.assertEqual(self.lines(payment.transaction_id),
			[(self.payable, None, TOTAL, None, 'INV-1', LAST_WEEK),
			(None, self.card, part, None, 'Test vendor', LAST_WEEK),
			(None, self.card, TOTAL - part, None, 'Test vendor', LAST_WEEK)])

	def test_an_order_saved_again_keeps_its_one_line(self):
		before = self.owed()
		self.post_bill()
		line = self.one("SELECT gl_entries_id FROM purchase_orders "
						"WHERE id = %s", (self.po_id,))
		self.transactor.post_purchase_order(TOTAL + 1, self.po_id)
		self.assertEqual(self.one("SELECT gl_entries_id FROM purchase_orders "
									"WHERE id = %s", (self.po_id,)), line)
		self.assertEqual(self.owed() - before, TOTAL + 1)

	def pay_by_check(self):
		self.post_bill()
		gui = self.window()
		gui.builder.get_object('entry2').set_text('5150')
		gui.post_check()

	def test_vendor_history_shows_the_check(self):
		from reports import vendor_history
		self.pay_by_check()
		gui = vendor_history.VendorHistoryGUI()
		self.addCleanup(gui.window.destroy)
		gui.vendor_id = self.vendor_id
		gui.populate_vendor_purchase_orders()
		self.assertEqual([(row[0], row[8]) for row in gui.po_store],
							[(self.po_id, 'Check #5150')])

	def test_payment_matching_shows_the_check(self):
		from reports import po_payment_matching
		self.pay_by_check()
		gui = po_payment_matching.PoPaymentMatchingGUI()
		self.addCleanup(gui.window.destroy)
		gui.vendor_id = self.vendor_id
		gui.load_purchase_order_payments()
		self.assertEqual([(row[0], row[8], row[9]) for row in
							gui.get_object('po_payment_store')],
							[(self.po_id, 'Test bank', '5150')])

	def test_the_lookup_finds_the_order(self):
		from reports import gl_entry_lookup
		self.pay_by_check()
		entry = self.one("SELECT id FROM gl_entries WHERE credit_account = %s",
							(self.bank,))
		gui = gl_entry_lookup.GlEntryLookupGUI((entry,))
		self.addCleanup(gui.window.destroy)
		rows = [list(row) for row in gui.builder.get_object('lookup_store')]
		self.assertEqual(len(rows), 1)
		self.assertIn('Vendor payment', rows[0])
		self.assertIn('PO %s' % self.po_id, rows[0])

	def test_the_bank_statement_has_the_check_to_reconcile(self):
		import bank_statement
		self.pay_by_check()
		gui = bank_statement.GUI()
		self.addCleanup(gui.window.destroy)
		combo = mock.Mock()
		combo.get_active_id.return_value = str(self.bank)
		gui.bank_account_changed(combo)
		rows = [list(row) for row in gui.bank_transaction_store]
		self.assertEqual(len(rows), 1)
		self.assertIn('5150', rows[0])
		self.assertIn('Test vendor', rows[0])
		self.assertEqual(gui.get_object('label13').get_label(), '-12.35')


if __name__ == '__main__':
	unittest.main()
