# loan_statement.py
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

from decimal import Decimal, InvalidOperation
from gi.repository import Gtk, GLib, Pango
from dateutils import fiscal_check, format_day
from db import loan_ledger, transactor
from db_connection import DB
from constants import ui_directory
import gui_utils
import user_manual

UI_FILE = ui_directory + "/loan_statement.ui"

def money (amount):
	return '{:,.2f}'.format(amount)

class LoanStatementGUI:
	'''The lender's statement says what the interest really was, of payments that
	were entered with an estimate. The payments that are on it are checked, and
	are no estimate any more when saved. Those that came after it stay one.'''
	def __init__ (self, loan_id = None, parent = None, saved = None):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.saved = saved # called when there is something new to show
		self.loan = None
		self.payments = [] # every one of the loan, the confirmed ones too
		self.interest = {} # {payment id: interest} of the estimates
		self.confirmed = set() # ids of those that are on the statement
		self.closed = {} # {payment id: why its interest can not be changed}
		self.store = self.builder.get_object('payment_store')
		self.populate_loans (loan_id)

		self.window = self.builder.get_object('window1')
		self.window.set_transient_for(parent)
		user_manual.bind_f1(self.window, "loan_statement")
		self.window.show_all()
		if loan_id != None:
			self.builder.get_object('loan_combo').set_active_id(str(loan_id))

	def window_destroy (self, window):
		pass

	def cancel_clicked (self, button):
		self.window.destroy()

	def spinbutton_focus_in_event (self, spinbutton, event):
		GLib.idle_add(spinbutton.select_region, 0, -1)

	def populate_loans (self, loan_id):
		"those with an estimate to confirm, and the one asked for"
		store = self.builder.get_object('loan_store')
		for loan in loan_ledger.loans(finished = True):
			if loan.estimates != 0 or str(loan.id) == str(loan_id):
				store.append([str(loan.id), loan.description])
		DB.rollback()

	def loan_combo_changed (self, combo):
		self.loan = loan_ledger.loan(combo.get_active_id())
		self.payments = loan_ledger.payments(self.loan.id)
		estimates = [p for p in self.payments if p.estimated and not p.whole]
		self.interest = {p.id: p.interest for p in estimates}
		self.confirmed = set()
		self.closed = {}
		for payment in estimates:
			problem, _ = fiscal_check(payment.date)
			if problem:
				self.closed[payment.id] = problem
		self.days = {p.id: format_day(p.date) for p in estimates}
		DB.rollback()
		self.builder.get_object('closed_label').set_label(
									', '.join(sorted(set(self.closed.values()))))
		self.builder.get_object('statement_spin').set_value(0)
		self.builder.get_object('estimate_button').set_sensitive(
									self.loan.interest_rate != None)
		self.show_payments ()

	### the figures

	def balances (self):
		"{payment id: what is owed after it}, with the interest as it is here"
		owed, after = self.loan.amount, {}
		for payment in self.payments:
			if payment.id in self.interest:
				owed -= payment.total - self.interest[payment.id]
			else:
				owed -= payment.principal
			after[payment.id] = owed
		return after

	def show_payments (self):
		'''every estimate, rewritten in place, since this is called while one of
		them is being typed'''
		after = self.balances()
		rows = []
		for payment in self.payments:
			if payment.id not in self.interest:
				continue
			interest = self.interest[payment.id]
			confirmed = payment.id in self.confirmed
			rows.append([payment.id, confirmed, self.days[payment.id],
							money(payment.total), interest, money(interest),
							money(payment.total - interest),
							money(after[payment.id]),
							payment.id not in self.closed,
							Pango.Style.NORMAL if confirmed
								else Pango.Style.ITALIC])
		if [row[0] for row in self.store] != [row[0] for row in rows]:
			self.store.clear()
			for row in rows:
				self.store.append(row)
		else:
			for line, row in zip(self.store, rows):
				self.store.set(line.iter, dict(enumerate(row)))
		self.show_difference (after)

	def owed_by_the_payments (self, after):
		'''after the last payment that is on the statement. None while there is
		none'''
		last = [p.id for p in self.payments if p.id in self.confirmed][-1:]
		return after[last[0]] if last else None

	def show_difference (self, after = None):
		if self.loan == None:
			return
		owed = self.owed_by_the_payments (after or self.balances())
		self.builder.get_object('owed_entry').set_text(
										'' if owed == None else money(owed))
		statement = Decimal('%.2f' % self.builder.get_object(
												'statement_spin').get_value())
		text = ''
		if owed != None and statement != 0:
			difference = statement - owed
			if difference == 0:
				text = 'They agree.'
			else:
				text = ('The statement has $%s %s. Check the interest of each '
						'payment.' % (money(abs(difference)),
							'more' if difference > 0 else 'less'))
		self.builder.get_object('difference_label').set_label(text)
		changed = any(self.interest[p.id] != p.interest for p in self.payments
						if p.id in self.interest)
		self.builder.get_object('save_button').set_sensitive(
											bool(self.confirmed) or changed)

	def statement_changed (self, spinbutton):
		self.show_difference ()

	### changing them

	def confirmed_toggled (self, renderer, path):
		id_ = self.store[path][0]
		self.confirmed ^= {id_}
		self.show_payments ()

	def interest_editing_started (self, renderer, spinbutton, path):
		spinbutton.set_numeric(True)
		spinbutton.set_value(self.store[path][4])

	def interest_edited (self, renderer, path, text):
		id_ = self.store[path][0]
		total = [p.total for p in self.payments if p.id == id_][0]
		try:
			interest = Decimal(text.replace(',', '')).quantize(Decimal('0.01'))
		except InvalidOperation:
			return
		if not 0 <= interest <= total:
			gui_utils.show_error(self.window, "The interest has to be between "
								"$0.00 and the payment of $%s." % money(total))
			return
		self.interest[id_] = interest
		self.confirmed.add(id_) # it was read off the statement
		self.show_payments ()

	def estimate_clicked (self, button):
		"the interest of what is not on the statement, from the balance it has now"
		owed, since = self.loan.amount, self.loan.date_received
		for payment in self.payments:
			if payment.id in self.interest and payment.id not in self.confirmed \
					and payment.id not in self.closed:
				interest = loan_ledger.interest_for(owed,
										self.loan.interest_rate,
										max((payment.date - since).days, 0))
				self.interest[payment.id] = min(interest, payment.total)
			if payment.id in self.interest:
				owed -= payment.total - self.interest[payment.id]
			else:
				owed -= payment.principal
			since = payment.date
		self.show_payments ()

	def save_clicked (self, button):
		before = {p.id: p.interest for p in self.payments}
		interest = {id_: amount for id_, amount in self.interest.items()
					if id_ in self.confirmed or amount != before[id_]}
		try:
			transactor.correct_loan_interest(self.loan.id, interest,
										set(interest) - self.confirmed)
		except gui_utils.UserError as e:
			DB.rollback()
			gui_utils.show_error(self.window, e)
			return
		DB.commit()
		if self.saved != None:
			self.saved()
		self.window.destroy()
