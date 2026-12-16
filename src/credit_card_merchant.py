# credit_card_merchant.py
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

from gi.repository import Gtk, Gdk, GLib, GObject
from dateutils import DateTimeCalendar
from db.transactor import DoubleEntryTransaction
from db_connection import DB
from constants import ui_directory
from money import to_cents
import user_manual

UI_FILE = ui_directory + "/credit_card_merchant.ui"
DEBIT_TITLE = 'Debit    |    Expenses+  Bank+ '
CREDIT_TITLE = 'Credit    |    Revenue+  Bank- '


class CreditCardMerchantGUI:
	def __init__(self):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)

		self.calendar = DateTimeCalendar()
		self.calendar.connect('day-selected', self.calendar_day_selected)
		self.calendar.attach (self.builder.get_object('entry1'))
		self.calendar.set_today()
		self.contact_id = 0

		self.exists = True
		self.populate_stores()
		
		self.window = self.builder.get_object('window1')
		user_manual.bind_f1(self.window, "credit_card_merchant")
		self.window.show_all()

	def destroy (self, window = None):
		self.exists = False

	def help_clicked (self, button):
		user_manual.show("credit_card_merchant", self.window)

	def populate_stores (self):
		cursor = DB.cursor()
		# debit accounts
		store = self.builder.get_object('debit_account_store')
		store.clear()
		cursor.execute("SELECT number, name FROM gl_accounts "
							"WHERE (type = 3) "
							"AND parent_number IS NULL "
							"OR bank_account "
							"ORDER BY number")
		for row in cursor.fetchall():
			account_number = row[0]
			tree_parent = store.append(None, row)
			self.get_child_accounts (store, account_number, tree_parent)
		# credit accounts
		store = self.builder.get_object('credit_account_store')
		store.clear()
		cursor.execute("SELECT number, name FROM gl_accounts "
							"WHERE (type = 4) "
							"AND parent_number IS NULL "
							"OR bank_account "
							"ORDER BY number")
		for row in cursor.fetchall():
			account_number = row[0]
			tree_parent = store.append(None, row)
			self.get_child_accounts (store, account_number, tree_parent)
		cursor.close()
		DB.rollback()

	def get_child_accounts (self, store, parent_number, tree_parent):
		cursor = DB.cursor()
		cursor.execute("SELECT number, name FROM gl_accounts "
							"WHERE parent_number = %s", (parent_number,))
		for row in cursor.fetchall():
			account_number = row[0]
			parent = store.append(tree_parent, row)
			self.get_child_accounts (store, account_number, parent)
		cursor.close()

	def selected_account (self, selection_id):
		"(number, name, whether it has accounts under it), or None"
		selection = self.builder.get_object(selection_id)
		model, treeiter = selection.get_selected()
		if treeiter == None:
			return None
		number, name = model[treeiter]
		return number, name, model.iter_has_child(treeiter)

	def check_if_all_requirements_valid (self):
		post_button = self.builder.get_object('button2')
		post_button.set_sensitive(False)
		if self.date == None:
			post_button.set_label (self.calendar.why_not ())
			return
		amount = self.builder.get_object('spinbutton1').get_value()
		if amount == 0.00:
			post_button.set_label ('Amount is $0.00')
			return
		credit = self.selected_account('treeview-selection3')
		if credit == None:
			post_button.set_label ('No credit account selected')
			return
		if credit[2]:
			post_button.set_label('Credit parent account selected')
			return
		debit = self.selected_account('treeview-selection2')
		if debit == None:
			post_button.set_label ('No debit account selected')
			return
		if debit[2]:
			post_button.set_label('Debit parent account selected')
			return
		if debit[0] == credit[0]: # the bank accounts are on both sides
			post_button.set_label ('Debit and credit are the same account')
			return
		post_button.set_sensitive (True)
		post_button.set_label ('Post transaction')

	# The heading of each list names the account that will be posted to, so it
	# follows the selection, which the arrow keys move as well as the mouse

	def debit_selection_changed (self, selection):
		account = self.selected_account('treeview-selection2')
		title = '%s+' % account[1] if account else DEBIT_TITLE
		self.builder.get_object('treeviewcolumn1').set_title(title)
		self.check_if_all_requirements_valid ()

	def credit_selection_changed (self, selection):
		account = self.selected_account('treeview-selection3')
		title = CREDIT_TITLE
		if account:
			# a credit adds to revenue, and takes out of a bank account
			sign = '+' if str(account[0]).startswith('4') else '-'
			title = account[1] + sign
		self.builder.get_object('treeviewcolumn2').set_title(title)
		self.check_if_all_requirements_valid ()

	def amount_value_changed (self, entry):
		self.check_if_all_requirements_valid ()

	def post_transaction_clicked (self, button):
		self.calendar.accept_typed() # what is still being typed counts too
		self.check_if_all_requirements_valid ()
		if not button.get_sensitive():
			return
		amount = to_cents(self.builder.get_object('spinbutton1').get_value())
		debit_account = self.selected_account('treeview-selection2')[0]
		credit_account = self.selected_account('treeview-selection3')[0]
		# the window asks for no description, and a bank statement line without
		# one says nothing about where it came from
		transaction = DoubleEntryTransaction (self.date, 'Credit card merchant')
		transaction.post_debit_entry (amount, debit_account)
		transaction.post_credit_entry (amount, credit_account)
		DB.commit()
		self.window.destroy()

	def refresh_accounts_clicked (self, button):
		self.populate_stores () # which empties the lists, and so the selections

	def calendar_day_selected(self, calendar):
		self.date = calendar.get_date()
		self.check_if_all_requirements_valid ()
