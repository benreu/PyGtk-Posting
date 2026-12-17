# loan_edit.py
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

from decimal import Decimal
from gi.repository import Gtk, GLib
from dateutils import DateTimeCalendar, format_day
from db import loan_ledger, transactor
from db_connection import DB
from constants import ui_directory
from loans import fill_accounts, money
import gui_utils
import user_manual

UI_FILE = ui_directory + "/loan_edit.ui"

# what the loan does to Net worth, by where the money went
WENT_HINTS = {
	'bank': "The money is in the account, and as much is owed. Net worth stays "
			"the same.",
	'loan': "One debt takes the place of another. Net worth stays the same.",
	'asset': "The company owns something that cost as much as is owed on it. Net "
				"worth stays the same.",
	'card': "One debt takes the place of another. Net worth stays the same.",
	'expense': "The expense counts on the day the loan started. Profit and Net "
				"worth go down by the loan.",
	'equity': "For a loan from before the books began, or one that was used "
				"privately. Net worth goes down by the loan, and profit stays "
				"the same.",
}

class LoanEditGUI:
	'''A new loan, or with loan_id the terms of one there is. What was posted is
	not changed here: the amount, the day and the accounts'''
	def __init__(self, loan_id = None, parent = None, saved = None):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.loan_id = loan_id
		self.loan = None
		self.saved = saved # called when there is something new to show
		self.contact_id = None
		self.date = None
		self.due = None
		self.due_typed = False # so it does not follow the start any more
		self.loading = True
		self.contact_store = self.builder.get_object('contact_store')
		self.populate_contacts ()
		fill_accounts(self.builder.get_object('liability_account_store'), (5,))
		fill_accounts(self.builder.get_object('interest_account_store'), (3,))
		DB.rollback()
		self.builder.get_object('contact_completion').set_match_func(
													self.contact_match_func)

		self.calendar = DateTimeCalendar()
		self.calendar.connect('day-selected', self.day_selected)
		self.calendar.attach (self.builder.get_object('entry1'))
		# reminds and posts nothing, so next year need not be open yet
		self.next_calendar = DateTimeCalendar(override = True)
		self.next_calendar.connect('day-selected', self.next_day_selected)
		self.next_calendar.attach (self.builder.get_object('next_entry'))
		self.went_kind_changed (self.builder.get_object('went_kind_combo'))

		self.window = self.builder.get_object('window1')
		self.window.set_transient_for(parent)
		user_manual.bind_f1(self.window, "loans")
		if loan_id != None:
			self.load_loan ()
		self.window.show_all()
		self.loading = False
		if loan_id == None:
			self.calendar.set_today()
		self.changed ()

	def window_destroy (self, window):
		pass

	def cancel_clicked (self, button):
		self.window.destroy()

	def spinbutton_focus_in_event(self, spinbutton, event):
		GLib.idle_add(spinbutton.select_region, 0, -1)

	def populate_contacts (self):
		cursor = DB.cursor()
		cursor.execute("SELECT id::text, name, ext_name FROM contacts "
							"WHERE NOT deleted OR id = "
								"(SELECT contact_id FROM loans WHERE id = %s) "
							"ORDER BY name", (self.loan_id,))
		for row in cursor.fetchall():
			self.contact_store.append(row)
		cursor.close()

	def load_loan (self):
		self.loan = loan = loan_ledger.loan(self.loan_id)
		DB.rollback()
		get = self.builder.get_object
		self.window.set_title("Edit loan")
		get('combobox1').set_active_id(str(loan.contact_id))
		get('entry2').set_text(loan.description)
		get('spinbutton1').set_value(loan.amount)
		get('entry1').set_text(format_day(loan.date_received))
		self.select_account ('combobox2', loan.liability_account)
		self.select_account ('interest_account_combo', loan.interest_account)
		# the ledger has these. A loan that never got its account still can
		for name in ('entry1', 'spinbutton1'):
			get(name).set_sensitive(False)
		get('combobox2').set_sensitive(loan.liability_account == None)
		for name in ('went_label', 'went_kind_combo', 'went_combo',
						'went_hint_label'):
			get(name).set_no_show_all(True)
			get(name).hide()
		get('schedule_checkbutton').set_active(loan.period != None)
		get('period_amount_spin').set_value(loan.period_amount)
		get('comboboxtext1').set_active_id(loan.period or 'month')
		self.next_calendar.show_date(loan.next_payment_date)
		self.due, self.due_typed = loan.next_payment_date, True
		get('payment_spin').set_value(loan.payment_amount or 0)
		get('rate_spin').set_value(loan.interest_rate or 0)

	def select_account (self, name, number):
		combo = self.builder.get_object(name)
		def select (model, path, iter_):
			if model[iter_][0] == str(number):
				combo.set_active_iter(iter_)
				return True
		combo.get_model().foreach(select)

	### the lender

	def contact_combo_changed (self, combobox):
		self.contact_id = combobox.get_active_id()
		self.changed ()

	def contact_match_selected (self, completion, model, iter_):
		self.builder.get_object('combobox1').set_active_id(model[iter_][0])
		return True

	def contact_match_func(self, completion, key, iter_):
		for text in key.split():
			if text not in self.contact_store[iter_][1].lower():
				return False
		return True

	### where the money went

	def went_kind_changed (self, combo):
		kind = combo.get_active_id()
		store = self.builder.get_object('went_store')
		store.clear()
		cursor = DB.cursor()
		if kind == 'loan':
			for loan in loan_ledger.loans():
				store.append(None, [str(loan.id), '%s, %s owed'
									% (loan.description, money(loan.owed))])
		elif kind == 'expense':
			fill_accounts(store, (3,))
		else:
			condition = {'bank': "(bank_account OR cash_account)",
						# what invoices, checks to deposit and stock are posted
						# to is kept by Posting, and adds up to them
						'asset': "type = 1 AND NOT bank_account "
									"AND NOT cash_account "
									"AND NOT inventory_account "
									"AND number NOT IN (SELECT account "
										"FROM gl_account_flow)",
						'card': "type = 5 AND credit_card_account",
						'equity': "type = 2"}[kind]
			cursor.execute("SELECT number::text, name FROM gl_accounts AS a "
							"WHERE " + condition + " AND NOT EXISTS "
								"(SELECT 1 FROM gl_accounts AS child "
								"WHERE child.parent_number = a.number) "
							"ORDER BY number")
			for row in cursor.fetchall():
				store.append(None, row)
		cursor.close()
		DB.rollback()
		hint = WENT_HINTS[kind]
		if len(store) == 0:
			hint = "There is no such account yet. Add one in Accounts, under "
			hint += {'asset': "Assets", 'equity': "Equities"}.get(kind,
																"its kind")
			hint += ", and choose this again."
			if kind == 'loan':
				hint = "There is no other loan to pay off."
		self.builder.get_object('went_hint_label').set_label(hint)
		self.changed ()

	### the schedule

	def schedule_toggled (self, checkbutton):
		self.builder.get_object('schedule_grid').set_sensitive(
													checkbutton.get_active())
		self.changed ()

	def period (self):
		return (self.builder.get_object('period_amount_spin').get_value_as_int(),
				self.builder.get_object('comboboxtext1').get_active_id())

	def day_selected (self, calendar):
		self.date = calendar.get_date()
		self.follow_start ()

	def period_changed (self, widget):
		self.follow_start ()

	def follow_start (self):
		"the first payment is a period after the start, until a day is typed"
		if not self.due_typed and not self.loading and self.date != None:
			self.due = loan_ledger.add_periods(self.date, *self.period())
			self.next_calendar.show_date(self.due)
		self.changed ()

	def next_day_selected (self, calendar):
		self.due, self.due_typed = calendar.get_date(), True
		self.changed ()

	### saving

	def amount (self, name):
		return Decimal('%.2f' % self.builder.get_object(name).get_value())

	def chosen_account (self, name):
		"(id, whether it can be used): a parent account is not posted to"
		combo = self.builder.get_object(name)
		iter_ = combo.get_active_iter()
		if iter_ == None:
			return None, False
		model = combo.get_model()
		return model[iter_][0], not model.iter_has_child(iter_)

	def why_not (self):
		"what is still missing"
		get = self.builder.get_object
		if self.contact_id == None:
			return 'Choose the lender'
		if get('entry2').get_text().strip() == '':
			return 'Type a description'
		if self.loan == None and self.date == None:
			return self.calendar.why_not()
		if self.amount('spinbutton1') == 0:
			return 'Type the amount'
		if not self.chosen_account('combobox2')[1]:
			return 'Choose the account it is owed on, not one with others below it'
		if self.loan == None:
			went, usable = self.chosen_account('went_combo')
			if not usable:
				return 'Choose where the money went'
			if get('went_kind_combo').get_active_id() == 'loan':
				owed = loan_ledger.loan(went).owed
				DB.rollback()
				if self.amount('spinbutton1') > owed:
					return 'Only $%s is owed on the other loan' % money(owed)
		interest, usable = self.chosen_account('interest_account_combo')
		if interest != None and not usable:
			return 'The interest account has others below it, choose one of them'
		if get('schedule_checkbutton').get_active() and self.due == None:
			return 'Type when the next payment is due'
		return ''

	def changed (self, widget = None):
		if self.loading:
			return
		message = self.why_not ()
		self.builder.get_object('message_label').set_label(message)
		self.builder.get_object('button1').set_sensitive(message == '')

	def terms (self):
		"the columns that can be changed at any time"
		get = self.builder.get_object
		count, period = self.period()
		if not get('schedule_checkbutton').get_active():
			period = None
		return {'contact_id': self.contact_id,
				'description': get('entry2').get_text().strip(),
				'liability_account': self.chosen_account('combobox2')[0],
				'interest_account':
								self.chosen_account('interest_account_combo')[0],
				'interest_rate': Decimal('%.3f' % get('rate_spin').get_value())
									or None,
				'payment_amount': self.amount('payment_spin') or None,
				'period': period,
				'period_amount': count,
				'next_payment_date': self.due if period != None else None}

	def save_clicked (self, button):
		if self.loan == None:
			self.calendar.accept_typed()
		self.next_calendar.accept_typed()
		message = self.why_not ()
		if message != '':
			gui_utils.show_error(self.window, message)
			return
		if self.loan == None:
			if not self.create_loan ():
				return
		else:
			self.write (self.terms(), "WHERE id = %s", (self.loan_id,))
		DB.commit()
		if self.saved != None:
			self.saved()
		self.window.destroy()

	def write (self, values, condition, args = ()):
		columns = ', '.join(values)
		places = ', '.join(['%s'] * len(values))
		cursor = DB.cursor()
		cursor.execute("UPDATE loans SET (%s) = ROW (%s) " % (columns, places)
						+ condition, tuple(values.values()) + args)
		cursor.close()

	def create_loan (self):
		"returns False when it is not to be saved after all"
		amount = self.amount('spinbutton1')
		liability = self.chosen_account('combobox2')[0]
		went = self.chosen_account('went_combo')[0]
		kind = self.builder.get_object('went_kind_combo').get_active_id()
		day, entry_id = self.date, None
		if kind != 'loan':
			posted = loan_ledger.entry_already_posted(liability, amount, day)
			DB.rollback()
			if posted != None:
				answer = self.ask_about_entry (amount, *posted[1:])
				if answer == Gtk.ResponseType.YES:
					entry_id, day, _ = posted
				elif answer != Gtk.ResponseType.NO:
					return False
		if entry_id == None:
			debit = went
			if kind == 'loan':
				debit = loan_ledger.loan(went).liability_account
			entry_id = transactor.create_loan(day, amount, liability, debit,
												self.contact_id)
			if kind == 'loan':
				transactor.refinance_loan(entry_id, went, day)
		values = self.terms()
		values.update(date_received = day, amount = amount,
						last_payment_date = day, gl_entries_id = entry_id)
		cursor = DB.cursor()
		cursor.execute("INSERT INTO loans (%s) VALUES (%s) RETURNING id"
						% (', '.join(values), ', '.join(['%s'] * len(values))),
						tuple(values.values()))
		self.loan_id = cursor.fetchone()[0]
		cursor.close()
		return True

	def ask_about_entry (self, amount, day, description):
		'''the deposit can be in the books from the bank statement, and posting
		it once more would count the money and the debt twice'''
		text = "The ledger already has $%s borrowed on this account, dated %s" \
				% (money(amount), format_day(day))
		if description:
			text += ' ("%s")' % description
		dialog = Gtk.MessageDialog(transient_for = self.window, modal = True,
									message_type = Gtk.MessageType.QUESTION,
									text = text + ", and it is no loan's yet.")
		dialog.format_secondary_text("If that is this loan, use it. Posting it "
										"again would count the money twice.")
		dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL,
							"Post another", Gtk.ResponseType.NO,
							"Use it", Gtk.ResponseType.YES)
		dialog.set_default_response(Gtk.ResponseType.YES)
		answer = dialog.run()
		dialog.destroy()
		return answer
