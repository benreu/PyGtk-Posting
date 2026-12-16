# test_card_payouts.py
#
# A customer's card payment from the window it is taken in to the bank: it
# waits in a holding account until the processor pays it out, and the Card
# payouts window then puts the rest in the bank and the fee with the expenses.

import os, sys
import unittest
from datetime import date
from decimal import Decimal

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase, minor_update_block

DAY = date.today()
CHECKS, HOLDING, BANK, OTHER_BANK = 19901, 19902, 19903, 19904
EXPENSES, FEES, REVENUE = 399, 39901, 49901
CARD_NUMBERS = ('4111111111111111', '4111 1111 1111 1111',
				'card 3782-822463-10005')
REFERENCES = ('', '4242', 'x4242', '4VU22908UG6056143', # a PayPal payment
				'634909123456', # the 12 digit reference on a terminal's slip
				'717-555-0134')


class CardTestCase (DBTestCase):

	def setUp (self):
		super().setUp()
		self.cursor.execute("SELECT pg_get_constraintdef(oid) LIKE '%card_payout%' "
							"FROM pg_constraint "
							"WHERE conname = 'gl_entries_source_type_known'")
		if not self.cursor.fetchone()[0]:
			self.cursor.execute(minor_update_block('0.7.33'))
		self.cursor.execute(minor_update_block('0.7.45'))
		self.cursor.execute("UPDATE gl_accounts SET deposits = False")
		for number, name, type_, parent, deposits in (
							(CHECKS, 'Test checks to deposit', 1, None, False),
							(HOLDING, 'Test cards to deposit', 1, None, False),
							(BANK, 'Test bank', 1, None, True),
							(EXPENSES, 'Test expenses', 3, None, False),
							(FEES, 'Test card fees', 3, EXPENSES, False),
							(REVENUE, 'Test revenue', 4, None, False)):
			self.cursor.execute("INSERT INTO gl_accounts (number, name, type, "
							"parent_number, bank_account, deposits) "
							"VALUES (%s, %s, %s, %s, %s, %s)",
							(number, name, type_, parent, deposits, deposits))
		self.cursor.execute("UPDATE gl_account_flow SET account = %s "
							"WHERE function = 'credit_card_payment'", (HOLDING,))
		self.receivable = self.one("SELECT account FROM gl_account_flow "
									"WHERE function = 'post_invoice'")
		self.customer_id = self.one("INSERT INTO contacts (name, customer, "
							"markup_percent_id, terms_and_discounts_id) "
							"SELECT 'Test card customer', True, "
							"(SELECT id FROM customer_markup_percent "
								"ORDER BY id LIMIT 1), "
							"(SELECT id FROM terms_and_discounts "
								"ORDER BY id LIMIT 1) RETURNING id")
		self.cursor.execute("UPDATE settings SET enforce_exact_payment = False")
		self.DB.commit()

	def customer_payment (self, choose = 'card_radio'):
		import customer_payment
		gui = customer_payment.GUI(self.customer_id)
		self.addCleanup(gui.window.destroy)
		getattr(gui.payment_method, choose).set_active(True)
		return gui

	def pay (self, amount, reference = ''):
		"a card payment taken in Customer payment; the id of it"
		gui = self.customer_payment()
		gui.payment_method.card_entry.set_text(reference)
		gui.builder.get_object('amount_spinbutton').set_value(amount)
		button = gui.builder.get_object('button1')
		self.assertTrue(button.get_sensitive(), button.get_label())
		button.clicked()
		return gui.payment_id

	def revenue (self, amount, choose = 'card_radio'):
		"a payment taken in Miscellaneous revenue; the window, filled in"
		from miscellaneous_revenue import MiscellaneousRevenueGUI
		gui = MiscellaneousRevenueGUI()
		self.addCleanup(gui.window.destroy)
		gui.contact_id = str(self.customer_id)
		gui.calendar.set_date(DAY)
		gui.builder.get_object('spinbutton1').set_value(amount)
		gui.add_row_clicked(None)
		gui.builder.get_object('revenue_store')[0][0] = REVENUE
		getattr(gui.payment_method, choose).set_active(True)
		return gui

	def entry_of (self, payment_id):
		self.cursor.execute("SELECT debit_account, credit_account, ge.amount, "
								"ge.date_inserted "
							"FROM payments_incoming AS p "
							"JOIN gl_entries AS ge ON ge.id = p.gl_entries_id "
							"WHERE p.id = %s", (payment_id,))
		return self.cursor.fetchone()

	def balance (self, account):
		return self.one("SELECT COALESCE(sum(CASE WHEN debit_account = %(a)s "
							"THEN amount ELSE 0 END), 0) "
						"- COALESCE(sum(CASE WHEN credit_account = %(a)s "
							"THEN amount ELSE 0 END), 0) "
						"FROM gl_entries", {'a': account})


class CardPaymentTest (CardTestCase):

	def test_customer_payment (self):
		payment_id = self.pay(100, '4242')
		self.assertEqual(self.entry_of(payment_id), (HOLDING, self.receivable,
											Decimal('100.00'), DAY))
		self.assertEqual(self.one("SELECT payment_info(%s)", (payment_id,)),
							'Credit card 4242')

	def test_miscellaneous_revenue (self):
		gui = self.revenue(25)
		gui.payment_method.card_entry.set_text('R-1032')
		self.assertTrue(gui.builder.get_object('box_post_buttons').get_visible())
		gui.post_and_clear_clicked(None)
		payment_id = self.one("SELECT id FROM payments_incoming "
							"WHERE customer_id = %s", (self.customer_id,))
		self.assertEqual(self.entry_of(payment_id),
							(HOLDING, None, Decimal('25.00'), DAY))
		self.assertEqual(self.balance(REVENUE), Decimal('-25.00'))
		self.assertEqual(self.one("SELECT payment_info(%s)", (payment_id,)),
							'Credit card R-1032')
		self.assertEqual(gui.payment_method.card_entry.get_text(), '')

	def test_a_transfer_still_goes_to_the_bank (self):
		gui = self.customer_payment('credit_radio')
		button = gui.builder.get_object('button1')
		self.assertEqual(button.get_label(), 'No deposit account selected')
		gui.payment_method.credit_account_combo.set_active_id(str(BANK))
		gui.builder.get_object('amount_spinbutton').set_value(60)
		button.clicked()
		self.assertEqual(self.entry_of(gui.payment_id)[0], BANK)
		self.cursor.execute("SELECT payment_type(%(p)s), payment_info(%(p)s)",
							{'p': gui.payment_id})
		self.assertEqual(self.cursor.fetchone(),
							('Transfer', 'Transfer Test bank'))

	def test_checks_and_cash_read_as_they_did (self):
		for flag, text, info in (('check_payment', '1001', 'Check 1001'),
								('cash_payment', '', 'Cash'),
								('credit_card_payment', '', 'Credit card')):
			payment_id = self.one("INSERT INTO payments_incoming "
							"(customer_id, amount, payment_text, " + flag + ") "
							"VALUES (%s, 1, %s, True) RETURNING id",
							(self.customer_id, text))
			self.assertEqual(self.one("SELECT payment_info(%s)",
										(payment_id,)), info)

	def test_a_card_number_is_refused (self):
		gui = self.customer_payment()
		revenue = self.revenue(25)
		button = gui.builder.get_object('button1')
		gui.builder.get_object('amount_spinbutton').set_value(10)
		for text in CARD_NUMBERS:
			gui.payment_method.card_entry.set_text(text)
			self.assertEqual(button.get_label(), 'Do not enter a card number')
			self.assertFalse(button.get_sensitive(), text)
			revenue.payment_method.card_entry.set_text(text)
			self.assertEqual(revenue.builder.get_object('info_label').get_label(),
								'Do not enter a card number')
		for text in REFERENCES:
			gui.payment_method.card_entry.set_text(text)
			self.assertTrue(button.get_sensitive(), text)

	def test_choosing_the_contact_is_enough (self):
		import customer_payment
		gui = customer_payment.GUI()
		self.addCleanup(gui.window.destroy)
		gui.payment_method.card_radio.set_active(True)
		button = gui.builder.get_object('button1')
		self.assertEqual(button.get_label(), 'No contact selected')
		gui.builder.get_object('combobox1').set_active_id(str(self.customer_id))
		self.assertEqual(button.get_label(), 'Post payment')

	def test_one_entry_at_a_time (self):
		method = self.customer_payment().payment_method
		for radio, entry in (('card_radio', 'card_entry'),
							('credit_radio', 'credit_account_combo'),
							('cash_radio', 'cash_entry'),
							('check_radio', 'check_entry')):
			getattr(method, radio).set_active(True)
			self.assertEqual([name for name in ('check_entry', 'card_entry',
									'credit_account_combo', 'cash_entry')
								if getattr(method, name).get_sensitive()], [entry])

	def test_a_refund (self):
		self.pay(100)
		refund = self.pay(-40)
		self.assertEqual(self.entry_of(refund)[:3],
							(HOLDING, self.receivable, Decimal('-40.00')))
		self.assertEqual(self.balance(HOLDING), Decimal('60.00'))
		self.pay(-2500) # more than the box used to take

	def test_a_refund_of_miscellaneous_revenue (self):
		gui = self.revenue(-25)
		self.assertEqual(gui.builder.get_object('revenue_store')[0][3], '-25.00')
		self.assertTrue(gui.builder.get_object('box_post_buttons').get_visible())
		gui.post_revenue_clicked(None)
		self.assertEqual(self.balance(HOLDING), Decimal('-25.00'))
		self.assertEqual(self.balance(REVENUE), Decimal('25.00'))


class HoldingAccountTest (CardTestCase):
	'''0.7.45 gives card payments an account to wait in where they had none'''

	def flow (self):
		self.cursor.execute("SELECT a.number, a.name, a.parent_number, a.type, "
								"a.deposits FROM gl_account_flow AS f "
								"JOIN gl_accounts AS a ON a.number = f.account "
								"WHERE f.function = 'credit_card_payment'")
		return self.cursor.fetchone()

	def test_one_of_its_own_is_kept (self):
		self.cursor.execute(minor_update_block('0.7.45'))
		self.assertEqual(self.flow()[0], HOLDING)

	def test_the_deposit_account_is_replaced (self):
		self.cursor.execute("UPDATE gl_account_flow SET account = %s "
							"WHERE function = 'credit_card_payment'", (BANK,))
		self.cursor.execute("UPDATE gl_account_flow SET account = %s "
							"WHERE function = 'check_payment'", (CHECKS,))
		self.cursor.execute(minor_update_block('0.7.45'))
		# the next number after Checks to Deposit that nothing has
		new = (OTHER_BANK, 'Cards to Deposit', None, 1, False)
		self.assertEqual(self.flow(), new)
		# and the same one again, not a second
		self.cursor.execute("UPDATE gl_account_flow SET account = %s "
							"WHERE function = 'credit_card_payment'", (BANK,))
		self.cursor.execute(minor_update_block('0.7.45'))
		self.assertEqual(self.flow(), new)


if __name__ == '__main__':
	unittest.main()
