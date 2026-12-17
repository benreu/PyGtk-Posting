# loans.py
#
# Copyright (C) 2018 - reuben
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
from dateutils import DateTimeCalendar, fiscal_check
from db import loan_ledger, transactor
from db_connection import DB, broadcaster
from constants import ui_directory
import gui_utils
import user_manual

UI_FILE = ui_directory + "/loans.ui"

BOLD, NORMAL = 700, 400 # Pango weights

# what it means to end a loan against an account of that type
FINISH_HINTS = {
	2: "Equity: the loan was forgiven, or paid with money that is not in these "
		"books. It is not income.",
	3: "An expense goes down by this much. Use it when some of what was paid as "
		"interest was principal.",
	4: "It counts as income on that day.",
}

def money (amount):
	return '{:,.2f}'.format(amount)

def fill_accounts (store, types, parent_number = None, parent = None):
	"the accounts of these types as a tree, the accounts without a parent first"
	cursor = DB.cursor()
	cursor.execute("SELECT number::text, name FROM gl_accounts "
					"WHERE type = ANY(%s) "
						"AND parent_number IS NOT DISTINCT FROM %s "
					"ORDER BY number", (list(types), parent_number))
	for row in cursor.fetchall():
		fill_accounts(store, types, row[0], store.append(parent, row))
	cursor.close()

class LoanGUI :
	def __init__(self):
		
		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.loan_store = self.builder.get_object('loan_store')
		self.check_store = self.builder.get_object('check_store')
		self.selection = self.builder.get_object('loan_selection')
		self.edit_window = None

		self.calendar = DateTimeCalendar()
		self.calendar.connect('day-selected', self.finish_changed)
		self.calendar.attach (self.builder.get_object('finish_date_entry'))

		self.handler_id = broadcaster.connect("loans_changed",
												self.loans_changed)
		self.populate_loans ()
		
		self.window = self.builder.get_object('window1')
		user_manual.bind_f1(self.window, "loans")
		user_manual.bind_f1(self.builder.get_object('finish_dialog'), "loans")
		self.window.show_all()

	def window_destroy (self, window):
		broadcaster.disconnect(self.handler_id)

	def loans_changed (self, broadcaster, loan_id, is_remote):
		self.populate_loans ()

	### the loans

	def show_finished_toggled (self, checkbutton):
		self.populate_loans ()

	def populate_loans (self):
		selected = self.selected_loan_id ()
		finished = self.builder.get_object(
								'show_finished_checkbutton').get_active()
		self.builder.get_object('finished_column').set_visible(finished)
		loans = loan_ledger.loans(finished)
		days = self.formatted_days (loans)
		self.loan_store.clear()
		for loan in loans:
			due = None if loan.finished else loan.next_payment_date
			rate = ''
			if loan.interest_rate != None:
				rate = '{:f}%'.format(loan.interest_rate.normalize())
			iter_ = self.loan_store.append([loan.id,
									loan.lender,
									str(loan.date_received),
									days[loan.date_received],
									loan.description,
									loan.amount,
									money(loan.amount),
									loan.owed,
									money(loan.owed),
									rate,
									str(due or ''),
									days.get(due, ''),
									loan.estimates,
									str(loan.estimates or ''),
									loan.finished])
			if loan.id == selected:
				self.selection.select_iter(iter_)
		self.populate_checks ()
		DB.rollback()
		self.loan_selection_changed (self.selection)

	def formatted_days (self, loans):
		"{date: the way Settings has it shown}"
		days = [loan.date_received for loan in loans]
		days += [loan.next_payment_date for loan in loans
					if loan.next_payment_date != None]
		cursor = DB.cursor()
		cursor.execute("SELECT DISTINCT day, format_date(day) "
						"FROM unnest(%s::date[]) AS day", (days,))
		formatted = dict(cursor.fetchall())
		cursor.close()
		return formatted

	def selected_loan_id (self):
		model, iter_ = self.selection.get_selected()
		return None if iter_ == None else model[iter_][0]

	def loan_selection_changed (self, selection):
		model, iter_ = selection.get_selected()
		chosen = iter_ != None
		finished = chosen and model[iter_][14]
		for name in ('edit_button', 'history_button', 'finish_button',
						'delete_button'):
			self.builder.get_object(name).set_sensitive(chosen)
		self.builder.get_object('pay_button').set_sensitive(
													chosen and not finished)
		self.builder.get_object('statement_button').set_sensitive(
										chosen and model[iter_][12] != 0)
		self.builder.get_object('finish_button').set_label(
										'Reopen' if finished else 'Finish')

	### the check against the ledger

	def populate_checks (self):
		'''the accounts loans are owed on. Where the ledger has something else
		than the loans, what was posted there without being part of a loan is
		listed below it'''
		self.check_store.clear()
		wrong = False
		for check in loan_ledger.account_checks():
			difference = check.ledger - check.owed
			parent = self.check_store.append(None, [check.name,
										money(check.owed), money(check.ledger),
										money(difference),
										BOLD if difference else NORMAL, 0])
			if difference:
				wrong = True
				entries = loan_ledger.loose_entries(check.number)
				days = [entry[2] for entry in entries]
				cursor = DB.cursor()
				cursor.execute("SELECT day, format_date(day) "
								"FROM unnest(%s::date[]) AS day", (days,))
				days = dict(cursor.fetchall())
				cursor.close()
				for id_, _, day, description, amount in entries:
					text = days[day]
					if description:
						text += '   ' + description
					self.check_store.append(parent, [text, '', money(amount), '',
												NORMAL, id_])
		if wrong:
			message = ("The ledger has something else on a loan account than the "
						"loans do. What is listed below that account was posted "
						"to it without being a loan or a payment on one.")
		else:
			message = "The loans and the ledger agree."
		self.builder.get_object('check_label').set_label(message)
		self.builder.get_object('check_treeview').expand_all()

	def check_row_activated (self, treeview, path, column):
		entry_id = self.check_store[path][5]
		if entry_id != 0:
			from reports import gl_entry_lookup
			gl_entry_lookup.GlEntryLookupGUI([entry_id])

	### what can be done with one

	def open_loan (self, loan_id = None):
		import loan_edit
		self.edit_window = loan_edit.LoanEditGUI(loan_id, self.window,
													self.populate_loans)

	def new_clicked (self, button):
		self.open_loan ()

	def edit_clicked (self, button):
		self.open_loan (self.selected_loan_id())

	def loan_row_activated (self, treeview, path, column):
		self.open_loan (self.loan_store[path][0])

	def pay_clicked (self, button):
		import loan_payment
		loan_payment.LoanPaymentGUI(self.selected_loan_id())

	def statement_clicked (self, button):
		import loan_statement
		loan_statement.LoanStatementGUI(self.selected_loan_id(), self.window,
										self.populate_loans)

	def history_clicked (self, button):
		from reports import loan_payments
		loan_payments.LoanPaymentsGUI(self.selected_loan_id())

	def finish_clicked (self, button):
		loan = loan_ledger.loan(self.selected_loan_id())
		DB.rollback()
		if loan.finished or loan.owed <= 0:
			self.set_finished (loan.id, not loan.finished)
			return
		if loan.liability_account == None:
			gui_utils.show_error(self.window, "Edit this loan first and choose "
									"the account it is owed on.")
			return
		self.finish_loan (loan)

	def set_finished (self, loan_id, finished):
		cursor = DB.cursor()
		cursor.execute("UPDATE loans SET finished = %s WHERE id = %s",
						(finished, loan_id))
		cursor.close()
		DB.commit()
		self.populate_loans ()

	def finish_loan (self, loan):
		"asks what became of the part that is still owed"
		self.builder.get_object('finish_label').set_label(
					"$%s is still owed on %s. To finish it, choose the account "
					"that takes the rest." % (money(loan.owed),
												loan.description))
		store = self.builder.get_object('finish_account_store')
		store.clear()
		fill_accounts(store, FINISH_HINTS)
		DB.rollback()
		self.calendar.set_today()
		self.finish_changed ()
		dialog = self.builder.get_object('finish_dialog')
		result = dialog.run()
		self.calendar.accept_typed() # Enter does not leave the entry
		dialog.hide()
		if result != Gtk.ResponseType.ACCEPT:
			return
		# what was just typed can be a day that nothing is posted on
		if not self.builder.get_object('finish_post_button').get_sensitive():
			gui_utils.show_error(self.window, self.builder.get_object(
						'finish_hint_label').get_label() or
						"Choose the account that takes the rest.")
			return
		combo = self.builder.get_object('finish_account_combo')
		transactor.write_off_loan(loan.id, self.calendar.get_date(),
									combo.get_active_id())
		DB.commit()
		self.populate_loans ()

	def finish_account_changed (self, combo):
		self.finish_changed ()

	def finish_changed (self, calendar = None):
		"the account has to be one that is posted to, and the day one to post on"
		combo = self.builder.get_object('finish_account_combo')
		iter_ = combo.get_active_iter()
		hint, ready = '', False
		if self.calendar.get_date() == None:
			hint = self.calendar.why_not()
		elif iter_ != None and combo.get_model().iter_has_child(iter_):
			hint = 'Choose one of the accounts below this one.'
		elif iter_ != None:
			cursor = DB.cursor()
			cursor.execute("SELECT type FROM gl_accounts WHERE number = %s",
							(combo.get_active_id(),))
			hint = FINISH_HINTS[cursor.fetchone()[0]]
			cursor.close()
			DB.rollback()
			ready = True
		self.builder.get_object('finish_hint_label').set_label(hint)
		self.builder.get_object('finish_post_button').set_sensitive(ready)

	def delete_clicked (self, button):
		loan = loan_ledger.loan(self.selected_loan_id())
		refused = self.why_not_deleted (loan)
		DB.rollback()
		if refused:
			gui_utils.show_error(self.window, refused)
			return
		cursor = DB.cursor()
		cursor.execute("SELECT ge.debit_account IS NOT NULL, "
							"(SELECT string_agg(l.description, ', ') "
								"FROM loan_payments AS lp "
								"JOIN loans AS l ON l.id = lp.loan_id "
								"WHERE lp.gl_entries_principal_id = ge.id) "
						"FROM gl_entries AS ge WHERE ge.id = %s",
						(loan.gl_entries_id,))
		posted_here, paid_off = cursor.fetchone()
		cursor.close()
		DB.rollback()
		if posted_here:
			text = "The $%s is taken out of the ledger as well." % money(
																loan.amount)
			if paid_off:
				text += " It paid on %s, which is owed again." % paid_off
		else:
			text = "The deposit of $%s stays in the ledger." % money(loan.amount)
		if self.confirm ("Delete %s?\n\n%s" % (loan.description, text)):
			transactor.delete_loan(loan.id)
			DB.commit()
			self.populate_loans ()

	def why_not_deleted (self, loan):
		"deleting is for a loan that was entered by mistake, not for one paid off"
		if loan_ledger.payments(loan.id) != []:
			return ("There are payments on %s. Finish it instead."
					% loan.description)
		cursor = DB.cursor()
		cursor.execute("SELECT loan_entry.date_inserted, "
							"bool_or(ge.reconciled) "
						"FROM gl_entries AS loan_entry "
						"JOIN gl_entries AS ge ON ge.gl_transaction_id = "
							"loan_entry.gl_transaction_id "
						"WHERE loan_entry.id = %s GROUP BY loan_entry.id",
						(loan.gl_entries_id,))
		day, reconciled = cursor.fetchone()
		cursor.close()
		problem, _ = fiscal_check(day)
		if problem:
			return problem
		if reconciled:
			return ("The money of %s is reconciled with the bank, so it stays in "
					"the books." % loan.description)
		return ''

	def confirm (self, text):
		dialog = Gtk.MessageDialog(transient_for = self.window, modal = True,
									message_type = Gtk.MessageType.QUESTION,
									buttons = Gtk.ButtonsType.OK_CANCEL,
									text = text)
		result = dialog.run()
		dialog.destroy()
		return result == Gtk.ResponseType.OK
