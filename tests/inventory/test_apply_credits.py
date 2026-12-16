# test_apply_credits.py
#
# Money a customer paid before the invoice was posted sat on their account, and
# the invoice stayed unpaid: a payment only ever paid what was posted by then.
# Apply credits puts the two together. The first half here is the matching on
# its own, the rest is what the window posts.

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

from harness import DBTestCase
from apply_credits import Credit, Invoice, match, what_is_left
from db import transactor

TODAY = date.today()
REVENUE, TAXES, RECEIVED, INVENTORY, COST = 49901, 59901, 19901, 19902, 39901


def credit (payment_id, amount, text = ''):
	return Credit(payment_id, text or 'Payment %s' % payment_id, Decimal(amount))

def invoice (id_, amount):
	return Invoice(id_, 'Invoice %s' % id_, '', Decimal(amount))


class MatchTest (unittest.TestCase):

	def left (self, credits, paid):
		return [(c.payment_id, str(c.amount)) for c in what_is_left(credits,
						{id_: Decimal(amount) for id_, amount in paid.items()})]

	def matched (self, invoices, credits):
		used, left = match(invoices, credits)
		return {id_: [c.payment_id for c in credits]
				for id_, credits in used.items()}, str(left)

	def test_what_is_left_of_each_payment (self):
		self.assertEqual(self.left([credit(1, '100.00'), credit(2, '50.00'),
									credit(3, '20.00')], {1: '60.00', 2: '50.00'}),
							[(1, '40.00'), (3, '20.00')])

	def test_a_payment_that_paid_more_than_it_came_to (self):
		'the rest came out of the oldest credit before it'
		self.assertEqual(self.left([credit(1, '500.00'), credit(2, '500.00'),
									credit(3, '100.00')], {3: '700.00'}),
							[(2, '400.00')])

	def test_an_invoice_paid_by_another_customers_payment (self):
		self.assertEqual(self.left([credit(1, '100.00'), credit(2, '35.00')],
									{99: '30.00'}),
							[(1, '70.00'), (2, '35.00')])

	def test_a_refund_comes_off_what_is_left (self):
		self.assertEqual(self.left([credit(1, '100.00'), credit(2, '-40.00')], {}),
							[(1, '60.00')])

	def test_what_no_payment_paid_came_off_a_credit_memo (self):
		self.assertEqual(self.left([credit(1, '100.00'),
									credit(None, '50.00', 'Credit memo 7')],
									{None: '50.00'}),
							[(1, '100.00')])

	def test_the_invoice_a_payment_was_for_goes_before_an_older_one (self):
		self.assertEqual(self.matched([invoice(10, '30.00'), invoice(11, '35.00')],
										[credit(1, '5.00'), credit(2, '35.00')]),
							({11: [2]}, '5.00'))

	def test_the_oldest_go_first_and_one_that_does_not_fit_is_passed_over (self):
		self.assertEqual(self.matched([invoice(10, '40.00'), invoice(11, '80.00'),
										invoice(12, '50.00')],
										[credit(1, '60.00'), credit(2, '35.00')]),
							({10: [1], 12: [1, 2]}, '5.00'))

	def test_an_invoice_of_nothing_takes_no_credit (self):
		self.assertEqual(self.matched([invoice(10, '0.00')], []),
							({10: []}, '0.00'))
		self.assertEqual(self.matched([invoice(10, '0.00'), invoice(11, '35.00')],
										[credit(1, '35.00')]),
							({11: [1], 10: []}, '0.00'))


class ApplyCreditsTestCase (DBTestCase):

	def setUp (self):
		super().setUp()
		for number, name, type_ in ((REVENUE, 'Test revenue', 4),
									(TAXES, 'Test taxes', 5),
									(RECEIVED, 'Test checks to deposit', 1),
									(INVENTORY, 'Test inventory', 1),
									(COST, 'Test cost of goods', 3)):
			self.cursor.execute("INSERT INTO gl_accounts (number, name, type) "
								"VALUES (%s, %s, %s)", (number, name, type_))
		self.cursor.execute("UPDATE gl_account_flow SET account = %s "
							"WHERE function = 'check_payment'", (RECEIVED,))
		self.receivable = self.one("SELECT account FROM gl_account_flow "
									"WHERE function = 'post_invoice'")
		self.tax_rate_id = self.one("INSERT INTO tax_rates (name, rate, standard, "
							"tax_letter, tax_received_account) "
							"VALUES ('Test tax', 8, False, 'T', %s) RETURNING id",
							(TAXES,))
		self.product_id = self.one("SELECT id FROM products ORDER BY id LIMIT 1")
		self.cursor.execute("UPDATE products SET (revenue_account, "
							"inventory_account, default_expense_account, "
							"inventory_enabled) = (%s, %s, %s, False) WHERE id = %s",
							(REVENUE, INVENTORY, COST, self.product_id))
		self.cursor.execute("UPDATE settings SET (enforce_exact_payment, "
							"accrual_based) = (False, False)")
		# only what a test makes is listed
		self.cursor.execute("UPDATE invoices SET canceled = True "
							"WHERE (posted, paid, canceled) = (True, False, False)")
		self.customer_id = self.new_customer('Test credit customer')
		self.DB.commit()

	def new_customer (self, name):
		return self.one("INSERT INTO contacts (name, customer, "
							"markup_percent_id, terms_and_discounts_id) "
							"SELECT %s, True, "
							"(SELECT id FROM customer_markup_percent "
								"ORDER BY id LIMIT 1), "
							"(SELECT id FROM terms_and_discounts "
								"ORDER BY id LIMIT 1) RETURNING id", (name,))

	def pay (self, amount, check = '1234'):
		"a check entered in Customer payment, as it is when it comes in first"
		import customer_payment
		gui = customer_payment.GUI(self.customer_id)
		self.addCleanup(gui.window.destroy)
		gui.payment_method.check_entry.set_text(check)
		gui.builder.get_object('amount_spinbutton').set_value(amount)
		gui.post_payment_clicked(None)
		return gui.payment_id

	def invoice (self, price, dated_for = TODAY, name = 'Test invoice'):
		"posted, with 8% tax, so 100 comes to 108.00"
		invoice_id = self.one("INSERT INTO invoices (name, customer_id, "
							"date_created, dated_for) "
							"VALUES (%s, %s, %s, %s) RETURNING id",
							(name, self.customer_id, dated_for, dated_for))
		self.cursor.execute("INSERT INTO invoice_items (invoice_id, qty, "
							"product_id, tax_rate_id, price) "
							"VALUES (%s, 1, %s, %s, %s)",
							(invoice_id, self.product_id, self.tax_rate_id, price))
		self.cursor.execute("UPDATE invoices SET (subtotal, tax, total, "
							"amount_due, posted) = (t.price, t.tax, "
							"t.price + t.tax, t.price + t.tax, True) "
							"FROM (SELECT SUM(ext_price) AS price, SUM(tax) AS tax "
								"FROM invoice_items WHERE invoice_id = %s) AS t "
							"WHERE id = %s", (invoice_id, invoice_id))
		if self.one("SELECT accrual_based FROM settings"):
			transactor.post_invoice_accounts(dated_for, invoice_id,
					self.one("SELECT total FROM invoices WHERE id = %s",
								(invoice_id,)))
		self.DB.commit()
		return invoice_id

	def credit_memo (self, amount):
		memo_id = self.one("INSERT INTO credit_memos (customer_id, date_created, "
							"dated_for, total, amount_owed, posted) "
							"VALUES (%s, %s, %s, %s, %s, True) RETURNING id",
							(self.customer_id, TODAY, TODAY, amount, amount))
		self.DB.commit()
		return memo_id

	def window (self):
		import apply_credits
		gui = apply_credits.ApplyCreditsGUI()
		self.addCleanup(gui.window.destroy)
		self.last = self.one("SELECT max(id) FROM gl_entries")
		return gui

	def rows (self, gui):
		"customers and their invoices: checked, name, amount, paid by, can check"
		return [(row[1], row[2], row[4], row[5], row[6])
				for parent in gui.invoice_store
				for row in [parent] + list(parent.iterchildren())]

	def button (self, gui):
		button = gui.builder.get_object('button1')
		return button.get_label(), button.get_sensitive()

	def mark_paid (self, gui):
		self.assertTrue(self.button(gui)[1], self.button(gui)[0])
		gui.builder.get_object('button1').clicked()

	def paid (self, invoice_id):
		self.cursor.execute("SELECT paid, payments_incoming_id, date_paid "
							"FROM invoices WHERE id = %s", (invoice_id,))
		return self.cursor.fetchone()

	def posted (self):
		"what was posted since the window opened"
		self.cursor.execute("SELECT debit_account, credit_account, amount::text, "
								"date_inserted "
							"FROM gl_entries WHERE id > %s ORDER BY id",
							(self.last,))
		return self.cursor.fetchall()

	def assert_balanced (self, invoice_id):
		self.assertEqual(self.one("SELECT SUM(CASE WHEN ge.debit_account IS NULL "
									"THEN 0 ELSE ge.amount END) "
								"- SUM(CASE WHEN ge.credit_account IS NULL "
									"THEN 0 ELSE ge.amount END) "
							"FROM gl_entries AS ge WHERE ge.gl_transaction_id = "
								"(SELECT g.gl_transaction_id FROM invoices AS i "
								"JOIN gl_entries AS g ON g.id = i.gl_entries_id "
								"WHERE i.id = %s)", (invoice_id,)), 0)

	def balance (self):
		"what Customer statement says the customer owes"
		return self.one("SELECT "
					"(SELECT COALESCE(SUM(amount_due), 0) FROM invoices WHERE "
					"(canceled, posted, customer_id) = (False, True, %(id)s)) "
					"- (SELECT COALESCE(SUM(amount - discount_cash_back), 0) "
					"FROM payments_incoming WHERE customer_id = %(id)s) "
					"- (SELECT COALESCE(SUM(amount_owed), 0) FROM credit_memos "
					"WHERE (customer_id, posted) = (%(id)s, True))",
					{'id': self.customer_id})


class ApplyCreditsTest (ApplyCreditsTestCase):

	def test_paid_before_the_invoice_was_posted (self):
		payment_id = self.pay(108)
		invoice_id = self.invoice(100)
		self.assertEqual(self.paid(invoice_id), (False, None, None))
		balance = self.balance()
		gui = self.window()
		today = self.one("SELECT format_date(%s)", (TODAY,))
		self.assertEqual(self.rows(gui), [
				(False, 'Test credit customer', '', 'Credit left $108.00', True),
				(False, 'Test invoice', '108.00', '', True)])
		self.assertEqual(self.button(gui), ('No invoices selected', False))
		gui.apply_toggled(None, '0:0')
		self.assertEqual(self.rows(gui), [
				(True, 'Test credit customer', '', 'Credit left $0.00', True),
				(True, 'Test invoice', '108.00', 'Check 1234, ' + today, True)])
		self.assertEqual(self.button(gui), ('Mark 1 invoice paid', True))
		self.mark_paid(gui)
		self.assertEqual(self.paid(invoice_id), (True, payment_id, TODAY))
		self.assertEqual(self.posted(), [
							(self.receivable, None, '108.00', TODAY),
							(None, TAXES, '8.00', TODAY),
							(None, REVENUE, '100.00', TODAY)])
		self.assert_balanced(invoice_id)
		self.assertEqual(self.balance(), balance, 'the customer owes as before')
		self.assertEqual(self.rows(gui), [])
		self.assertEqual(self.button(gui),
							('No customer has credit to apply', False))

	def test_the_income_goes_on_the_date_chosen (self):
		self.cursor.execute("INSERT INTO fiscal_years (name, start_date, "
							"end_date, active) VALUES ('Test year', '1991-01-01', "
							"'1991-12-31', True)")
		self.DB.commit()
		self.pay(108)
		invoice_id = self.invoice(100)
		gui = self.window()
		gui.apply_toggled(None, '0')
		gui.calendar.set_date(date(1992, 3, 4))
		self.assertFalse(self.button(gui)[1])
		gui.calendar.set_date(date(1991, 3, 4))
		self.mark_paid(gui)
		self.assertEqual({row[3] for row in self.posted()}, {date(1991, 3, 4)})
		self.assertEqual(self.paid(invoice_id)[2], date(1991, 3, 4))

	def test_a_customer_is_checked_with_what_is_suggested (self):
		self.pay(50, '1')
		exact = self.pay(21.60, '2')
		old = self.invoice(100, TODAY - timedelta(days = 9), 'too much')
		fits = self.invoice(40, TODAY - timedelta(days = 8), 'the oldest')
		meant = self.invoice(20, TODAY - timedelta(days = 7), 'for check 2')
		gui = self.window()
		gui.apply_toggled(None, '0')
		self.assertEqual([row[:3] + row[4:] for row in self.rows(gui)], [
							(True, 'Test credit customer', '', True),
							(False, 'too much', '108.00', False),
							(True, 'the oldest', '43.20', True),
							(True, 'for check 2', '21.60', True)])
		self.assertEqual(self.rows(gui)[0][3], 'Credit left $6.80')
		gui.apply_toggled(None, '0')
		self.assertEqual([row[0] for row in self.rows(gui)], [False] * 4)
		gui.apply_toggled(None, '0')
		self.assertEqual(self.button(gui)[0], 'Mark 2 invoices paid')
		self.mark_paid(gui)
		self.assertFalse(self.paid(old)[0])
		self.assertTrue(self.paid(fits)[0])
		self.assertEqual(self.paid(meant)[:2], (True, exact))

	def test_no_more_can_be_checked_than_the_credit_covers (self):
		self.pay(120)
		self.invoice(100, TODAY - timedelta(days = 1))
		self.invoice(90)
		gui = self.window()
		self.assertEqual([row[4] for row in self.rows(gui)], [True] * 3)
		gui.apply_toggled(None, '0:1')
		self.assertEqual([row[4] for row in self.rows(gui)], [True, False, True])
		self.assertEqual(self.rows(gui)[1][3], 'More than the credit left')
		gui.apply_toggled(None, '0:1')
		self.assertEqual([row[4] for row in self.rows(gui)], [True] * 3)

	def test_a_customer_whose_credit_covers_nothing_is_not_listed (self):
		self.pay(107.99)
		self.invoice(100)
		self.assertEqual(self.rows(self.window()), [])

	def test_the_comment_on_a_payment_is_shown (self):
		payment_id = self.pay(108)
		self.cursor.execute("UPDATE payments_incoming SET comments = "
							"'Down payment' WHERE id = %s", (payment_id,))
		self.invoice(100)
		gui = self.window()
		gui.apply_toggled(None, '0')
		self.assertTrue(self.rows(gui)[1][3].endswith(' (Down payment)'))

	def test_accrual_books_have_the_income_already (self):
		self.cursor.execute("UPDATE settings SET accrual_based = True")
		self.DB.commit() # survive the window's own rollback after it reads
		payment_id = self.pay(108)
		invoice_id = self.invoice(100)
		gui = self.window()
		gui.apply_toggled(None, '0')
		self.mark_paid(gui)
		self.assertEqual(self.paid(invoice_id), (True, payment_id, TODAY))
		self.assertEqual(self.posted(), [])

	def test_an_old_invoice_with_only_its_receivable_posted (self):
		'a second transaction would leave the receivable in the books twice'
		self.pay(108)
		long_ago = TODAY - timedelta(days = 900)
		invoice_id = self.invoice(100, long_ago)
		entry_id = self.one("WITH t AS (INSERT INTO gl_transactions "
								"(date_inserted) VALUES (%s) RETURNING id) "
							"INSERT INTO gl_entries (debit_account, amount, "
								"gl_transaction_id, date_inserted) "
							"SELECT %s, 108, id, %s FROM t RETURNING id",
							(long_ago, self.receivable, long_ago))
		self.cursor.execute("UPDATE invoices SET gl_entries_id = %s WHERE id = %s",
							(entry_id, invoice_id))
		self.DB.commit()
		gui = self.window()
		gui.apply_toggled(None, '0')
		self.mark_paid(gui)
		self.assertEqual(self.posted(), [(None, TAXES, '8.00', TODAY),
											(None, REVENUE, '100.00', TODAY)])
		self.assertEqual(self.one("SELECT gl_entries_id FROM invoices "
									"WHERE id = %s", (invoice_id,)), entry_id)
		self.assert_balanced(invoice_id)

	def test_a_discounted_invoice (self):
		self.pay(100)
		invoice_id = self.invoice(100)
		self.cursor.execute("UPDATE invoices SET amount_due = 100 WHERE id = %s",
							(invoice_id,))
		self.DB.commit()
		discounts = self.one("SELECT account FROM gl_account_flow "
								"WHERE function = 'customer_discount'")
		gui = self.window()
		gui.apply_toggled(None, '0')
		self.mark_paid(gui)
		self.assertEqual(self.posted(), [
							(self.receivable, None, '108.00', TODAY),
							(None, TAXES, '8.00', TODAY),
							(None, REVENUE, '100.00', TODAY),
							(discounts, self.receivable, '8.00', TODAY)])
		self.assert_balanced(invoice_id)

	def test_a_finance_charge_posted_its_income_when_it_was_made (self):
		self.pay(5)
		invoice_id = self.one("INSERT INTO invoices (name, customer_id, total, "
							"amount_due, posted, dated_for, finance_charge) "
							"VALUES ('Test charge', %s, 5, 5, True, %s, True) "
							"RETURNING id", (self.customer_id, TODAY))
		transactor.post_finance_charge(invoice_id)
		self.DB.commit()
		gui = self.window()
		gui.apply_toggled(None, '0')
		self.mark_paid(gui)
		self.assertTrue(self.paid(invoice_id)[0])
		self.assertEqual(self.posted(), [])

	def test_an_invoice_of_nothing (self):
		invoice_id = self.invoice(0)
		gui = self.window()
		gui.apply_toggled(None, '0:0')
		self.assertEqual(self.rows(gui)[1][3], 'Nothing due')
		self.mark_paid(gui)
		self.assertEqual(self.paid(invoice_id), (True, None, TODAY))

	def test_a_credit_memo_pays_without_a_payment (self):
		memo_id = self.credit_memo(108)
		payment_id = self.pay(50)
		invoice_id = self.invoice(100)
		gui = self.window()
		gui.apply_toggled(None, '0')
		self.assertTrue(self.rows(gui)[1][3].startswith(
												'Credit memo %s, ' % memo_id))
		self.mark_paid(gui)
		self.assertEqual(self.paid(invoice_id), (True, None, TODAY))
		# and the payment still has all of its own left
		second = self.invoice(40)
		gui.populate_invoices()
		gui.apply_toggled(None, '0')
		self.mark_paid(gui)
		self.assertEqual(self.paid(second)[:2], (True, payment_id))

	def test_nothing_is_posted_when_the_credit_was_used_meanwhile (self):
		self.pay(108)
		first = self.invoice(100)
		second = self.invoice(100)
		gui = self.window()
		gui.apply_toggled(None, '0:0')
		self.cursor.execute("UPDATE invoices SET (paid, date_paid) = (True, %s) "
							"WHERE id = %s", (TODAY, second))
		self.DB.commit()
		with mock.patch('gui_utils.message') as message:
			self.mark_paid(gui)
		self.assertEqual(message.call_count, 1)
		self.assertFalse(self.paid(first)[0])
		self.assertEqual(self.posted(), [])
		self.assertEqual(self.rows(gui), [])

	def test_one_invoice_paid_at_that_moment_stops_them_all (self):
		self.pay(216)
		first = self.invoice(100)
		self.invoice(100)
		gui = self.window()
		gui.apply_toggled(None, '0')
		real = transactor.pay_invoice_with_credit
		def all_but_the_second (*args):
			return real(*args) if args[0] == first else False
		with mock.patch('gui_utils.message') as message, \
				mock.patch.object(transactor, 'pay_invoice_with_credit',
									all_but_the_second):
			self.mark_paid(gui)
		self.assertEqual(message.call_count, 1)
		self.assertFalse(self.paid(first)[0])
		self.assertEqual(self.posted(), [])

	def test_only_an_unpaid_invoice_is_paid (self):
		self.pay(108)
		invoice_id = self.invoice(100)
		for column in 'paid', 'canceled':
			self.cursor.execute("UPDATE invoices SET " + column + " = True "
								"WHERE id = %s", (invoice_id,))
			self.assertFalse(transactor.pay_invoice_with_credit(invoice_id, None,
																TODAY))
			self.cursor.execute("UPDATE invoices SET " + column + " = False "
								"WHERE id = %s", (invoice_id,))
		self.assertTrue(transactor.pay_invoice_with_credit(invoice_id, None,
															TODAY))

	def test_what_is_checked_stays_when_the_list_is_read_again (self):
		self.pay(108)
		first = self.invoice(50, TODAY - timedelta(days = 3), 'first')
		self.invoice(40, TODAY - timedelta(days = 2), 'second')
		gui = self.window()
		gui.apply_toggled(None, '0:1')
		self.assertFalse(gui.populate_invoices())
		self.invoice(10, TODAY, 'third')
		self.assertTrue(gui.populate_invoices())
		self.assertEqual([(row[1], row[0]) for row in self.rows(gui)][1:],
							[('first', False), ('second', True), ('third', False)])
		self.cursor.execute("UPDATE invoices SET paid = True WHERE id = %s",
							(first,))
		self.cursor.execute("UPDATE payments_incoming SET amount = 70 "
							"WHERE customer_id = %s", (self.customer_id,))
		self.DB.commit()
		gui.populate_invoices() # 16.00 left, so the second does not fit
		self.assertEqual([(row[1], row[0]) for row in self.rows(gui)][1:],
							[('second', False), ('third', False)])
		self.assertEqual(self.button(gui)[0], 'No invoices selected')


class UnpaidInvoicesButtonTest (ApplyCreditsTestCase):

	def setUp (self):
		super().setUp()
		import unpaid_invoices
		self.gui = unpaid_invoices.GUI()
		self.addCleanup(self.gui.window.destroy)

	def label (self):
		return self.gui.get_object('apply_credits_button').get_label()

	def test_the_button_counts_the_customers (self):
		self.assertEqual(self.label(), 'Apply credits')
		self.pay(108)
		self.invoice(100)
		self.invoice(100)
		self.gui.invoices_changed(None, 0, False)
		self.assertEqual(self.label(), 'Apply credits (1)')
		for amount, customers in (107, 1), (108, 2):
			self.customer_id = self.new_customer('Pays %s' % amount)
			self.DB.commit()
			self.pay(amount)
			self.invoice(100)
			self.gui.invoices_changed(None, 0, False)
			self.assertEqual(self.label(), 'Apply credits (%s)' % customers)

	def test_the_button_opens_one_window (self):
		button = self.gui.get_object('apply_credits_button')
		button.clicked()
		first = self.gui.apply_credits_window
		button.clicked()
		self.assertIs(self.gui.apply_credits_window, first)
		first.window.destroy()
		button.clicked()
		self.assertIsNot(self.gui.apply_credits_window, first)
		self.gui.apply_credits_window.window.destroy()


if __name__ == '__main__':
	unittest.main()
