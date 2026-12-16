# apply_credits.py
#
# Copyright (C) 2026 - reuben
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

'''A payment only pays invoices that are posted by then. When the customer pays
first, the money stays on their account and the invoice posted after it stays
unpaid. This window puts the two together.'''

from gi.repository import Gtk
from collections import namedtuple
from decimal import Decimal
from dateutils import DateTimeCalendar
from db import transactor
from db_connection import DB
from constants import ui_directory
import gui_utils
import user_manual

UI_FILE = ui_directory + "/apply_credits.ui"

# invoice_store: a row for each customer, with their invoices under it
ID, APPLY, NAME, DATE, AMOUNT, PAID_BY, CAN_APPLY = range(7)

Customer = namedtuple('Customer', 'id name invoices credits')
Invoice = namedtuple('Invoice', 'id name date amount')
# a payment, or a credit memo when payment_id is None
Credit = namedtuple('Credit', 'payment_id text amount')

ZERO = Decimal('0.00')


def take (credits, amount):
	'''amount out of credits, the first ones first, as far as they go: what is
	left of each, and the amount still missing'''
	left = []
	for credit in credits:
		part = min(max(credit.amount, ZERO), amount)
		left.append(credit._replace(amount = credit.amount - part))
		amount -= part
	return left, amount

def what_is_left (credits, paid):
	'''credits, oldest first, less the invoices they paid. paid is the total of
	the customer's paid invoices by payment_id.

	An invoice names one payment, though more may have gone into it: one payment
	can have paid more than it came to, with the help of an earlier one. And some
	name the payment of another customer. What cannot be taken off the payment
	it names comes off the oldest others, so that what is left always adds up to
	the customer's credit'''
	paid = dict(paid)
	payments, memos = [], []
	for credit in credits:
		if credit.payment_id == None:
			memos.append(credit)
		else:
			used = paid.pop(credit.payment_id, ZERO)
			payments.append(credit._replace(amount = credit.amount - used))
	memos, missing = take(memos, paid.pop(None, ZERO))
	missing += sum(paid.values(), ZERO)
	missing -= sum(p.amount for p in payments if p.amount < 0)
	left = {credit[:2]: credit.amount for credit in payments + memos}
	in_order = [credit._replace(amount = max(left[credit[:2]], ZERO))
				for credit in credits]
	left, missing = take(in_order, missing)
	return [credit for credit in left if credit.amount > 0]

def match (invoices, credits):
	'''which credits pay which of invoices, both oldest first, and what is left
	after: {invoice id: credits used}, amount. An invoice for exactly what is
	left of a payment is most likely what it was for, so those go first, and
	then the oldest. One that does not fit is passed over: an invoice is paid
	whole or not at all'''
	used = {}
	for invoice in invoices:
		for index, credit in enumerate(credits):
			if credit.amount == invoice.amount != 0:
				used[invoice.id] = [credit]
				credits = credits[:index] + credits[index + 1:]
				break
	for invoice in invoices:
		if invoice.id in used:
			continue
		left, missing = take(credits, invoice.amount)
		if missing == 0:
			used[invoice.id] = [before for before, after in zip(credits, left)
								if before.amount != after.amount]
			credits = left
	return used, sum((credit.amount for credit in credits), ZERO)


def customers_with_credit (cursor):
	'''(id, name) of the customers with an unpaid invoice that their credit
	covers. The credit is what every balance counts: payments and credit memos,
	less the invoices already paid'''
	cursor.execute("SELECT c.id, c.name FROM contacts AS c "
					"JOIN (SELECT customer_id, MIN(amount_due) AS smallest "
							"FROM invoices "
							"WHERE (posted, paid, canceled) = (True, False, False) "
							"AND amount_due >= 0 "
							"GROUP BY customer_id) AS unpaid "
						"ON unpaid.customer_id = c.id "
					"WHERE unpaid.smallest <= "
						"(SELECT COALESCE(SUM(amount - discount_cash_back), 0.00) "
							"FROM payments_incoming "
							"WHERE (customer_id, misc_income) = (c.id, False)) "
						"+ (SELECT COALESCE(SUM(amount_owed), 0.00) "
							"FROM credit_memos "
							"WHERE (customer_id, posted) = (c.id, True)) "
						"- (SELECT COALESCE(SUM(amount_due), 0.00) "
							"FROM invoices "
							"WHERE (customer_id, paid, canceled) = "
								"(c.id, True, False)) "
					"ORDER BY c.name, c.id")
	return cursor.fetchall()

def read_customer (cursor, customer_id, name):
	cursor.execute("SELECT id, name, format_date(dated_for), amount_due "
					"FROM invoices "
					"WHERE (customer_id, posted, paid, canceled) = "
						"(%s, True, False, False) "
					"AND amount_due >= 0 "
					"ORDER BY dated_for, id", (customer_id,))
	invoices = [Invoice(*row) for row in cursor.fetchall()]
	cursor.execute("SELECT payment_id, "
						"description || ', ' || format_date(dated) || "
							"CASE WHEN comments = '' THEN '' "
								"ELSE ' (' || comments || ')' END, "
						"amount "
					"FROM (SELECT id AS payment_id, id, date_inserted AS dated, "
							"payment_info(id) AS description, "
							"btrim(comments) AS comments, "
							"amount - discount_cash_back AS amount "
						"FROM payments_incoming "
						"WHERE (customer_id, misc_income) = (%s, False) "
						"UNION ALL "
						"SELECT NULL, id, COALESCE(dated_for, date_created), "
							"'Credit memo ' || id, '', amount_owed "
						"FROM credit_memos "
						"WHERE (customer_id, posted) = (%s, True)) AS credits "
					"ORDER BY dated, id", (customer_id, customer_id))
	credits = [Credit(*row) for row in cursor.fetchall()]
	cursor.execute("SELECT payments_incoming_id, SUM(amount_due) FROM invoices "
					"WHERE (customer_id, paid, canceled) = (%s, True, False) "
					"GROUP BY payments_incoming_id", (customer_id,))
	return Customer(customer_id, name, invoices,
					what_is_left(credits, cursor.fetchall()))


class ApplyCreditsGUI:
	'''The customers with money on account that covers an unpaid invoice, and
	which payment would pay which invoice'''
	def __init__ (self):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.invoice_store = self.builder.get_object('invoice_store')
		self.treeview = self.builder.get_object('treeview1')

		self.exists = True
		self.customers = None
		self.applied = set() # the ids of the invoices that are checked
		self.date = None
		self.calendar = DateTimeCalendar()
		self.calendar.connect('day-selected', self.day_selected)
		self.calendar.attach (self.builder.get_object('entry1'))
		self.calendar.set_today ()
		self.populate_invoices ()

		self.window = self.builder.get_object('window1')
		user_manual.bind_f1(self.window, "apply_credits")
		self.window.show_all()

	def destroy (self, widget):
		self.exists = False

	def focus (self, window, event):
		self.populate_invoices ()

	def help_clicked (self, button):
		user_manual.show("apply_credits", self.window)

	def populate_invoices (self):
		'''read the list again, keeping what is checked as far as the credit
		still covers it. Returns whether anything is different from what the
		window showed'''
		cursor = DB.cursor()
		customers = [read_customer(cursor, *row)
						for row in customers_with_credit(cursor)]
		cursor.close()
		DB.rollback()
		if customers == self.customers:
			return False
		self.customers = customers
		checked, self.applied = self.applied, set()
		self.invoice_store.clear()
		for customer in customers:
			used, left = match([invoice for invoice in customer.invoices
								if invoice.id in checked], customer.credits)
			self.applied.update(used)
			parent = self.invoice_store.append(None, (customer.id, False,
											customer.name, '', '', '', True))
			for invoice in customer.invoices:
				self.invoice_store.append(parent, (invoice.id, False,
											invoice.name, invoice.date,
											'{:,.2f}'.format(invoice.amount),
											'', False))
			self.show_customer (self.invoice_store[parent])
		self.treeview.expand_all()
		self.check_invoices ()
		return True

	def checked (self, customer):
		return [invoice for invoice in customer.invoices
					if invoice.id in self.applied]

	def show_customer (self, row):
		"what is checked for a customer, what pays it, and what else still fits"
		customer = self.customers[row.path.get_indices()[0]]
		used, left = match(self.checked(customer), customer.credits)
		row[APPLY] = used != {}
		row[PAID_BY] = 'Credit left ${:,.2f}'.format(left)
		for invoice, child in zip(customer.invoices, row.iterchildren()):
			child[APPLY] = invoice.id in used
			child[CAN_APPLY] = invoice.id in used or invoice.amount <= left
			if invoice.id in used:
				child[PAID_BY] = ' + '.join(credit.text for credit
									in used[invoice.id]) or 'Nothing due'
			elif not child[CAN_APPLY]:
				child[PAID_BY] = 'More than the credit left'
			else:
				child[PAID_BY] = ''

	def apply_toggled (self, renderer, path):
		row = self.invoice_store[path]
		parent = row.get_parent()
		if parent != None:
			self.applied ^= {row[ID]}
		else: # a customer: what is suggested for them, or nothing
			customer = self.customers[row.path.get_indices()[0]]
			if row[APPLY]:
				self.applied -= {invoice.id for invoice in customer.invoices}
			else:
				self.applied |= set(match(customer.invoices, customer.credits)[0])
		self.show_customer (parent or row)
		self.check_invoices ()

	def day_selected (self, calendar):
		self.date = calendar.get_date()
		self.check_invoices ()

	def why_not (self):
		"what stops the invoices from being marked paid, or None"
		if not self.customers:
			return 'No customer has credit to apply'
		if not self.applied:
			return 'No invoices selected'
		if self.date == None:
			return self.calendar.why_not ()
		return None

	def check_invoices (self):
		why_not = self.why_not ()
		button = self.builder.get_object('button1')
		button.set_label(why_not or ('Mark 1 invoice paid'
									if len(self.applied) == 1 else
									'Mark %s invoices paid' % len(self.applied)))
		button.set_sensitive(why_not == None)

	def mark_paid_clicked (self, button):
		if self.populate_invoices ():
			self.show_changed ()
			return
		if self.why_not () != None:
			return
		for customer in self.customers:
			invoices = self.checked(customer)
			used, left = match(invoices, customer.credits)
			for invoice in invoices:
				payment_ids = [credit.payment_id for credit in used[invoice.id]
								if credit.payment_id != None]
				if not transactor.pay_invoice_with_credit (invoice.id,
									payment_ids[0] if payment_ids else None,
									self.date):
					DB.rollback()
					self.populate_invoices ()
					self.show_changed ()
					return
		DB.commit()
		self.applied.clear()
		self.populate_invoices ()

	def show_changed (self):
		gui_utils.message(self.window, Gtk.MessageType.INFO,
							"The invoices or payments have changed since they "
							"were listed, so nothing was marked paid. Check the "
							"list again.")
