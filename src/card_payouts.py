# card_payouts.py
#
# Copyright (C) 2017 - reuben
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

from gi.repository import Gtk
from decimal import Decimal
from dateutils import DateTimeCalendar
from db import transactor
from db_connection import DB
from constants import ui_directory
from money import amount_so_far, to_cents
from accounts import expense_tree
import user_manual

UI_FILE = ui_directory + "/card_payouts.ui"

# payment_store
ID, DATE, DATE_TEXT, CONTACT, REFERENCE, AMOUNT, ACCOUNT, PAID_OUT = range(8)


class CardPayoutsGUI:
	'''The card payments a processor has not paid out yet, and what it paid into
	the bank for the ones ticked. What is missing from that is its fee'''
	def __init__ (self):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.payment_store = self.builder.get_object('payment_store')
		self.payment_store.set_sort_func(AMOUNT, by_amount)
		self.amount_entry = self.builder.get_object('spinbutton1')
		self.bank_combo = self.builder.get_object('comboboxtext1')
		self.fee_combo = self.builder.get_object('combobox1')

		self.exists = True
		self.date = None
		self.calendar = DateTimeCalendar()
		self.calendar.connect('day-selected', self.day_selected)
		self.calendar.attach (self.builder.get_object('entry1'))

		self.fee_combo.set_model(expense_tree)
		self.populate_bank_accounts ()
		self.choose_fee_account ()
		self.populate_payments ()

		self.window = self.builder.get_object('window1')
		user_manual.bind_f1(self.window, "card_payouts")
		self.window.show_all()
		# GTK leaves the sort arrows out of the list's first layout, which
		# cut the Amount off, and counts them in every one after it
		self.builder.get_object('treeview1').columns_autosize()
		self.check_payout ()

	def destroy (self, widget):
		self.exists = False

	def focus (self, window, event):
		if self.fee_combo.get_active_iter() == None:
			self.choose_fee_account () # the accounts were loaded again
		self.populate_payments ()

	def help_clicked (self, button):
		user_manual.show("card_payouts", self.window)

	def populate_bank_accounts (self):
		cursor = DB.cursor()
		cursor.execute("SELECT number::text, name FROM gl_accounts "
							"WHERE deposits = True ORDER BY number")
		for number, name in cursor.fetchall():
			self.bank_combo.append(number, name)
		cursor.close()
		DB.rollback()
		if len(self.bank_combo.get_model()) == 1:
			self.bank_combo.set_active(0)

	def choose_fee_account (self):
		"the account the last fee went to"
		cursor = DB.cursor()
		cursor.execute("SELECT COALESCE(debit_account, credit_account)::text "
							"FROM gl_entries "
							"WHERE source_type = 'card_payout_fee' "
							"ORDER BY id DESC LIMIT 1")
		row = cursor.fetchone()
		cursor.close()
		DB.rollback()
		if row == None:
			return
		def choose (model, path, iter_):
			if model[iter_][0] == row[0]:
				self.fee_combo.set_active_iter(iter_)
				return True
		expense_tree.foreach(choose)

	def populate_payments (self):
		'''the payments waiting, keeping the ticks. Returns whether anything is
		different from what the window showed.

		A transfer sets the same flag as a card payment, but went straight to an
		account that takes deposits, so it is not waiting; payment_type () tells
		the two apart in the same way'''
		cursor = DB.cursor()
		cursor.execute("SELECT p.id, p.date_inserted::text, "
							"format_date(p.date_inserted), c.name, "
							"p.payment_text, p.amount::text, ge.debit_account "
						"FROM payments_incoming AS p "
						"JOIN contacts AS c ON c.id = p.customer_id "
						"JOIN gl_entries AS ge ON ge.id = p.gl_entries_id "
						"JOIN gl_accounts AS a ON a.number = ge.debit_account "
						"WHERE p.credit_card_payment AND NOT a.deposits "
							"AND p.gl_entries_deposit_id IS NULL "
						"ORDER BY p.date_inserted, p.id")
		rows = cursor.fetchall()
		cursor.close()
		DB.rollback()
		if rows == sorted((tuple(row)[:PAID_OUT] for row in self.payment_store),
							key = lambda row: (row[DATE], row[ID])):
			return False
		ticked = [row[ID] for row in self.payment_store if row[PAID_OUT]]
		self.payment_store.clear()
		for row in rows:
			self.payment_store.append(row + (row[ID] in ticked,))
		self.check_payout ()
		return True

	def paid_out_toggled (self, renderer, path):
		self.payment_store[path][PAID_OUT] = not self.payment_store[path][PAID_OUT]
		self.check_payout ()

	def day_selected (self, calendar):
		self.date = calendar.get_date()
		self.check_payout ()

	def entry_changed (self, widget):
		self.check_payout ()

	def ticked (self):
		return [row for row in self.payment_store if row[PAID_OUT]]

	def bank_amount (self):
		return to_cents(amount_so_far(self.amount_entry.get_text()))

	def check_payout (self):
		amounts = [Decimal(row[AMOUNT]) for row in self.ticked()]
		self.total = sum(amounts, Decimal('0.00'))
		self.refunds = -sum(amount for amount in amounts if amount < 0)
		self.fee = self.total - self.bank_amount()
		self.builder.get_object('total_label').set_label(
					'%s for a total of %s' % ('1 payment' if len(amounts) == 1
						else '%d payments' % len(amounts), dollars(self.total)))
		fee = ''
		if amounts != [] and self.bank_amount() != 0:
			fee = dollars(self.fee)
			if self.total > 0:
				fee += ' ({:.1f}%)'.format(self.fee / self.total * 100)
		self.builder.get_object('fee_label').set_label(fee)
		why_not = self.why_not ()
		button = self.builder.get_object('button1')
		button.set_label(why_not or 'Post payout')
		button.set_sensitive(why_not == None)

	def why_not (self):
		"what stops this payout from being posted, or None"
		if self.ticked() == []:
			return 'No payments selected'
		if self.bank_amount() == 0:
			return 'Bank amount is $0.00'
		# a processor can give back its fee on a refund, but never more than
		# the refund itself
		if self.fee < 0 and -self.fee >= self.refunds:
			return 'More than the payments come to'
		if self.date == None:
			return self.calendar.why_not ()
		if self.bank_combo.get_active_id() == None:
			return 'No bank account selected'
		if self.fee != 0:
			fee_account = self.fee_combo.get_active_iter()
			if fee_account == None:
				return 'No fee account selected'
			if expense_tree.iter_has_child(fee_account):
				return 'Parent fee account selected'
		return None

	def post_clicked (self, button):
		self.amount_entry.update() # the amount is still being typed
		if self.populate_payments ():
			return # changed at another workstation, so it needs another look
		self.check_payout ()
		if self.why_not () != None:
			return
		payout = transactor.CardPayout(self.date)
		deposit_id = payout.bank (self.bank_amount(),
									self.bank_combo.get_active_id())
		if self.fee != 0:
			fee_account = expense_tree[self.fee_combo.get_active_iter()][0]
			payout.fee (self.fee, fee_account)
		holding = {} # more than one if the account was ever changed
		for row in self.ticked():
			holding[row[ACCOUNT]] = (holding.get(row[ACCOUNT], 0)
										+ Decimal(row[AMOUNT]))
		for account, amount in holding.items():
			if amount != 0:
				payout.payments (amount, account)
		if payout.paid_out ([row[ID] for row in self.ticked()], deposit_id):
			DB.commit()
			self.amount_entry.set_value(0)
			self.calendar.set_date(None)
		else:
			DB.rollback()
		self.populate_payments ()

def by_amount (model, iter_a, iter_b, data = None):
	"the store holds amounts as text, where 100.00 comes before 20.00"
	a, b = Decimal(model[iter_a][AMOUNT]), Decimal(model[iter_b][AMOUNT])
	return (a > b) - (a < b)

def dollars (amount):
	return ('-' if amount < 0 else '') + '${:,.2f}'.format(abs(amount))
