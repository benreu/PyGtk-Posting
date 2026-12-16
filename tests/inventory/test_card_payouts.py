# test_card_payouts.py
#
# A customer's card payment from the window it is taken in to the bank: it
# waits in a holding account until the processor pays it out, and the Card
# payouts window then puts the rest in the bank and the fee with the expenses.

import os, sys
import unittest
from datetime import date, timedelta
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


class CardPayoutTest (CardTestCase):

	def setUp (self):
		super().setUp()
		import accounts
		self.cursor.execute("UPDATE payments_incoming SET gl_entries_deposit_id = "
							"gl_entries_id WHERE credit_card_payment "
							"AND gl_entries_deposit_id IS NULL")
		self.DB.commit()
		accounts.populate_accounts() # expense_tree is only filled at startup
		self.last = self.one("SELECT max(id) FROM gl_transactions")

	def window (self, *ticked):
		import card_payouts
		gui = card_payouts.CardPayoutsGUI()
		self.addCleanup(gui.window.destroy)
		self.tick(gui, *ticked)
		return gui

	def tick (self, gui, *payment_ids):
		for row in gui.payment_store:
			if row[0] in payment_ids:
				gui.paid_out_toggled(None, row.path)

	def fill (self, gui, amount, day = DAY, fee_account = FEES):
		gui.amount_entry.set_text(str(amount)) # as it is typed
		gui.calendar.set_date(day)
		if fee_account != None:
			self.choose_fee_account(gui, fee_account)

	def choose_fee_account (self, gui, number):
		import accounts
		def choose (model, path, iter_):
			if model[iter_][0] == str(number):
				gui.fee_combo.set_active_iter(iter_)
				return True
		accounts.expense_tree.foreach(choose)

	def fee_account (self, gui):
		iter_ = gui.fee_combo.get_active_iter()
		return iter_ and gui.fee_combo.get_model()[iter_][0]

	def post (self, gui):
		button = gui.builder.get_object('button1')
		self.assertEqual(button.get_label(), 'Post payout')
		button.clicked()

	def refused (self, gui, reason):
		button = gui.builder.get_object('button1')
		self.assertEqual(button.get_label(), reason)
		self.assertFalse(button.get_sensitive())

	def posted (self):
		"what was posted since setUp by anything but a payment"
		self.cursor.execute("SELECT debit_account, credit_account, amount, "
								"source_type FROM gl_entries "
							"WHERE gl_transaction_id > %s "
							"AND id NOT IN (SELECT gl_entries_id "
								"FROM payments_incoming "
								"WHERE gl_entries_id IS NOT NULL) "
							"AND date_inserted = CURRENT_DATE "
							"ORDER BY id", (self.last,))
		return [(debit, credit, str(amount), source)
				for debit, credit, amount, source in self.cursor.fetchall()]

	def label (self, gui, name):
		return gui.builder.get_object(name).get_label()

	def test_a_sale_from_the_customer_to_the_bank (self):
		payment_id = self.pay(100, '4242')
		gui = self.window()
		self.assertEqual([tuple(row)[3:6] + (row[7],) for row in gui.payment_store],
							[('Test card customer', '4242', '100.00', False)])
		self.tick(gui, payment_id)
		self.fill(gui, '97.10')
		self.assertEqual(self.label(gui, 'total_label'),
							'1 payment for a total of $100.00')
		self.assertEqual(self.label(gui, 'fee_label'), '$2.90 (2.9%)')
		self.post(gui)
		self.assertEqual(self.posted(), [
							(BANK, None, '97.10', None),
							(FEES, None, '2.90', 'card_payout_fee'),
							(None, HOLDING, '100.00', 'card_payout')])
		self.assertEqual(self.balance(HOLDING), 0)
		self.assertEqual(self.balance(BANK), Decimal('97.10'))
		self.assertEqual(self.one("SELECT count(DISTINCT gl_transaction_id) "
							"FROM gl_entries WHERE gl_transaction_id > %s "
							"AND source_type LIKE 'card_payout%%'", (self.last,)), 1)
		self.assertEqual(len(gui.payment_store), 0)
		self.refused(gui, 'No payments selected')

	def test_one_payout_of_several_payments (self):
		first, second, later = self.pay(100), self.pay(35.50), self.pay(20)
		gui = self.window(first, second)
		self.fill(gui, '131.27')
		self.assertEqual(self.label(gui, 'fee_label'), '$4.23 (3.1%)')
		self.post(gui)
		self.assertEqual(self.balance(HOLDING), Decimal('20.00'))
		self.cursor.execute("SELECT array_agg(p.id ORDER BY p.id), "
								"bool_and(p.deposit), ge.debit_account, "
								"ge.transaction_description "
							"FROM payments_incoming AS p "
							"JOIN gl_entries AS ge ON ge.id = p.gl_entries_deposit_id "
							"WHERE p.customer_id = %s GROUP BY ge.id",
							(self.customer_id,))
		self.assertEqual(self.cursor.fetchall(),
							[([first, second], True, BANK, 'Card payout')])
		self.assertEqual([row[0] for row in gui.payment_store], [later])

	def test_a_refund_comes_off_the_payout (self):
		gui = self.window(self.pay(100), self.pay(-40))
		self.fill(gui, '57.10')
		self.assertEqual(self.label(gui, 'fee_label'), '$2.90 (4.8%)')
		self.post(gui)
		self.assertEqual(self.posted(), [
							(BANK, None, '57.10', None),
							(FEES, None, '2.90', 'card_payout_fee'),
							(None, HOLDING, '60.00', 'card_payout')])
		self.assertEqual(self.balance(HOLDING), 0)

	def test_more_refunded_than_sold (self):
		# a dispute: the sale taken back, and a fee for it
		gui = self.window(self.pay(-100))
		self.fill(gui, '-115')
		self.assertEqual(self.label(gui, 'fee_label'), '$15.00')
		self.post(gui)
		self.assertEqual(self.posted(), [
							(None, BANK, '115.00', None),
							(FEES, None, '15.00', 'card_payout_fee'),
							(HOLDING, None, '100.00', 'card_payout')])
		self.assertEqual(self.balance(HOLDING), 0)

	def test_a_fee_given_back_with_a_refund (self):
		gui = self.window(self.pay(-100))
		self.fill(gui, '-97.10')
		self.assertEqual(self.label(gui, 'fee_label'), '-$2.90')
		self.post(gui)
		self.assertEqual(self.posted()[1],
							(None, FEES, '2.90', 'card_payout_fee'))
		self.assertEqual(self.balance(FEES), Decimal('-2.90'))

	def test_no_fee_needs_no_account (self):
		gui = self.window(self.pay(100))
		self.fill(gui, 100, fee_account = None)
		self.post(gui)
		self.assertEqual(self.posted(), [(BANK, None, '100.00', None),
									(None, HOLDING, '100.00', 'card_payout')])

	def test_what_is_missing (self):
		payment_id = self.pay(100)
		self.cursor.execute("INSERT INTO gl_accounts (number, name, type, "
							"deposits) VALUES (%s, 'Test other bank', 1, True)",
							(OTHER_BANK,))
		self.DB.commit()
		gui = self.window()
		self.refused(gui, 'No payments selected')
		self.tick(gui, payment_id)
		self.refused(gui, 'Bank amount is $0.00')
		self.assertEqual(self.label(gui, 'fee_label'), '')
		gui.amount_entry.set_text('100.01')
		self.refused(gui, 'More than the payments come to')
		gui.amount_entry.set_text('97.10')
		self.refused(gui, 'No date selected')
		gui.calendar.set_date(DAY)
		self.refused(gui, 'No bank account selected') # two to choose from
		gui.bank_combo.set_active_id(str(OTHER_BANK))
		self.refused(gui, 'No fee account selected')
		self.choose_fee_account(gui, EXPENSES)
		self.refused(gui, 'Parent fee account selected')
		gui.builder.get_object('button1').clicked()
		self.assertEqual(self.posted(), [])
		self.choose_fee_account(gui, FEES)
		self.post(gui)
		self.assertEqual(self.balance(OTHER_BANK), Decimal('97.10'))

	def test_the_amount_typed_with_the_wrong_sign (self):
		gui = self.window(self.pay(-50))
		self.fill(gui, '50.30')
		self.refused(gui, 'More than the payments come to')

	def test_the_fee_account_is_the_last_one_used (self):
		gui = self.window(self.pay(100))
		self.assertIsNone(self.fee_account(gui))
		self.fill(gui, '97.10')
		self.post(gui)
		self.assertEqual(self.fee_account(self.window()), str(FEES))

	def test_paid_out_at_another_workstation (self):
		first, second = self.pay(100), self.pay(20)
		gui, other = self.window(first, second), self.window(first)
		self.fill(gui, 117)
		self.fill(other, 97)
		self.post(other)
		posted = self.posted()
		self.post(gui) # shows what is left instead
		self.assertEqual(self.posted(), posted)
		self.assertEqual([tuple(row)[0] for row in gui.ticked()], [second])
		self.refused(gui, 'More than the payments come to')

	def test_marking_a_payment_twice (self):
		from db.transactor import CardPayout
		payment_id = self.pay(100)
		payout = CardPayout(DAY)
		entry_id = payout.bank(Decimal('100.00'), BANK)
		self.assertTrue(payout.paid_out([payment_id], entry_id))
		self.assertFalse(payout.paid_out([payment_id], entry_id))

	def test_every_line_is_on_the_date_chosen (self):
		from db.transactor import CardPayout
		day = DAY - timedelta(days = 7)
		payout = CardPayout(day)
		payout.bank(Decimal('97.10'), BANK)
		payout.fee(Decimal('2.90'), FEES)
		payout.payments(Decimal('100.00'), HOLDING)
		self.cursor.execute("SELECT ge.date_inserted, gt.date_inserted "
							"FROM gl_entries AS ge JOIN gl_transactions AS gt "
							"ON gt.id = ge.gl_transaction_id "
							"WHERE gt.id = %s", (payout.transaction_id,))
		self.assertEqual(self.cursor.fetchall(), [(day, day)] * 3)

	def test_sorting_keeps_the_ticks_and_posts_the_same (self):
		from gi.repository import Gtk
		hundred, twenty = self.pay(100), self.pay(20)
		self.pay(-5)
		gui = self.window(twenty)
		gui.payment_store.set_sort_column_id(5, Gtk.SortType.ASCENDING)
		self.assertEqual([row[5] for row in gui.payment_store],
							['-5.00', '20.00', '100.00'])
		self.assertFalse(gui.populate_payments(), 'only the order is different')
		self.pay(50)
		self.assertTrue(gui.populate_payments())
		self.assertEqual([row[0] for row in gui.ticked()], [twenty])
		self.tick(gui, hundred)
		self.assertEqual(gui.total, Decimal('120.00'))

	def test_a_transfer_is_not_waiting (self):
		gui = self.customer_payment('credit_radio')
		gui.payment_method.credit_account_combo.set_active_id(str(BANK))
		gui.builder.get_object('amount_spinbutton').set_value(60)
		gui.builder.get_object('button1').clicked()
		self.assertEqual(len(self.window().payment_store), 0)

	def test_a_payment_waits_where_it_was_posted (self):
		# the holding account was changed with a payment still in the old one
		first = self.pay(100)
		self.cursor.execute("UPDATE gl_account_flow SET account = %s "
							"WHERE function = 'credit_card_payment'", (CHECKS,))
		self.DB.commit()
		gui = self.window(first, self.pay(10))
		self.fill(gui, 110)
		self.post(gui)
		self.assertEqual((self.balance(HOLDING), self.balance(CHECKS)), (0, 0))

	def test_the_deposits_report_adds_up (self):
		gui = self.window(self.pay(100, '4242'), self.pay(20))
		self.fill(gui, '116.40')
		self.post(gui)
		self.tick(gui, self.pay(-50))
		gui.populate_payments()
		self.tick(gui, *[row[0] for row in gui.payment_store])
		self.fill(gui, '-50.30')
		self.post(gui)
		from reports import deposits
		store = deposits.DepositsGUI().deposit_store
		payouts = [row for row in store if row[6] == 'Test bank']
		self.assertEqual([(row[4], row[5]) for row in payouts],
							[('116.40', 'Card payout'), ('-50.30', 'Card payout')])
		self.assertEqual([[(line[4], line[5], line[6])
							for line in row.iterchildren()] for row in payouts],
				[[('100.00', '4242', 'Test card customer'),
					('20.00', '', 'Test card customer'),
					('-3.60', 'Fee', 'Test card fees')],
				[('-50.00', '', 'Test card customer'),
					('-0.30', 'Fee', 'Test card fees')]])
		for row in payouts:
			self.assertEqual(Decimal(row[4]), sum(Decimal(line[4])
											for line in row.iterchildren()))

	def test_the_entries_say_what_they_are (self):
		from reports import gl_entry_lookup
		gui = self.window(self.pay(100))
		self.fill(gui, '97.10')
		self.post(gui)
		for source, label in (('card_payout', 'Card payout'),
								('card_payout_fee', 'Card payout fee')):
			entry_id = self.one("SELECT max(id) FROM gl_entries "
								"WHERE source_type = %s", (source,))
			self.cursor.execute("WITH wanted AS (SELECT %s::bigint AS id), "
						"earlier AS (SELECT NULL::bigint AS gl_entry_id) " +
						gl_entry_lookup.SOURCE_TYPE_BRANCH, (entry_id,))
			self.assertEqual(self.cursor.fetchone()[1], label)

	def test_the_menu_opens_one_window (self):
		import main_window
		open_ = main_window.MainGUI.card_payouts_activated
		open_(None, None)
		gui = main_window.card_payouts_window
		open_(None, None)
		self.assertIs(main_window.card_payouts_window, gui)
		gui.window.destroy()
		open_(None, None)
		self.assertIsNot(main_window.card_payouts_window, gui)
		main_window.card_payouts_window.window.destroy()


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
