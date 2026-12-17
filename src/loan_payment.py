# loan_payment.py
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

from decimal import Decimal
from gi.repository import Gtk, Gdk, GLib, GObject
import printing
from check_writing import get_written_check_amount_text, get_check_number
from dateutils import DateTimeCalendar
from db import loan_ledger, transactor
from db_connection import DB
from constants import ui_directory, template_dir
import gui_utils
import open_file
import user_manual

UI_FILE = ui_directory + "/loan_payment.ui"

class Item(object):#this is used by py3o library see their example for more info
	pass

class LoanPaymentGUI:
	'''One payment on one loan. The loan says which account it is owed on, so
	only the amounts are asked for, and the account of the interest.

	What is typed first leads. With a payment, the interest and the principal
	always add up to it. With only those two, the payment is what they add up
	to.'''
	def __init__(self, loan_id = None):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)

		self.calendar = DateTimeCalendar()
		self.calendar.connect('day-selected', self.calendar_day_selected)
		self.calendar.attach (self.builder.get_object('entry1'))
		self.date = None
		self.loan_id = None
		self.loan = None
		self.total = Decimal('0.00')
		# what the payment is: 'typed', the 'usual' one of the loan, 'all' that
		# is owed, or '' when it is only the sum of the other two
		self.payment_is = ''
		self.interest_typed = False # so it is not worked out any more
		self.filling = False # the amounts are being set from here
		self.loan_store = self.builder.get_object('loan_store')
		self.cash_store = self.builder.get_object('cash_store')
		self.bank_store = self.builder.get_object('bank_store')
		self.expense_store = self.builder.get_object('expense_store')
		self.populate_stores()
		
		self.window = self.builder.get_object('window1')
		user_manual.bind_f1(self.window, "loan_payment")
		self.window.show_all()

		if loan_id != None:
			self.builder.get_object('combobox1').set_active_id(str(loan_id))

	def spinbutton_focus_in_event (self, entry, event):
		GLib.idle_add(entry.select_region, 0, -1)

	def destroy (self, widget):
		pass

	def populate_stores (self):
		cursor = DB.cursor()
		cursor.execute("SELECT l.id::text, l.description, c.id::text, c.name "
							"FROM loans AS l "
							"JOIN contacts AS c ON c.id = l.contact_id "
							"WHERE finished = False ORDER BY description")
		for row in cursor.fetchall():
			self.loan_store.append(row)
		cursor.execute("SELECT number::text, name FROM gl_accounts "
							"WHERE bank_account = True")
		for row in cursor.fetchall():
			self.bank_store.append(row)
		cursor.execute("SELECT number::text, name FROM gl_accounts "
							"WHERE cash_account = True")
		for row in cursor.fetchall():
			self.cash_store.append(row)
		cursor.execute("SELECT number::text, name FROM gl_accounts "
							"WHERE type = 3 AND parent_number IS NULL "
							"ORDER BY number")
		for row in cursor.fetchall():
			parent_tree = self.expense_store.append(None, row)
			self.get_child_accounts (self.expense_store, row[0], parent_tree)
		cursor.close()
		DB.rollback()

	def get_child_accounts (self, store, parent_number, parent_tree):
		cursor = DB.cursor()
		cursor.execute("SELECT number::text, name FROM gl_accounts "
							"WHERE parent_number = %s ORDER BY number",
							(parent_number,))
		for row in cursor.fetchall():
			parent = store.append(parent_tree, row)
			self.get_child_accounts (store, row[0], parent)
		cursor.close()

	def loan_combo_changed (self, combo):
		loan_id = combo.get_active_id()
		if loan_id != None:
			self.loan_id = loan_id
			self.loan = loan_ledger.loan(loan_id)
			DB.rollback()
			self.contact_id = self.loan.contact_id
			self.builder.get_object('label16').set_label(self.loan.lender)
			self.builder.get_object('owed_entry').set_text(
										'{:,.2f}'.format(self.loan.owed))
			self.builder.get_object('pay_all_button').set_sensitive(True)
			self.select_interest_account (self.loan.interest_account)
			self.builder.get_object('estimated_checkbutton').set_active(
										self.loan.interest_rate != None)
			usual = self.loan.payment_amount
			self.interest_typed = False
			self.payment_is = 'usual' if usual else ''
			usual_text = ''
			if usual:
				usual_text = 'Usually ${:,.2f}'.format(usual)
			self.builder.get_object('usual_payment_label').set_label(usual_text)
			self.fill_amounts(Decimal('0.00'), Decimal('0.00'), Decimal('0.00'))
			self.split_payment()

	def select_interest_account (self, number):
		combo = self.builder.get_object('interest_account_combo')
		combo.set_active(-1)
		def select (model, path, iter_):
			if model[iter_][0] == str(number):
				combo.set_active_iter(iter_)
				return True
		self.expense_store.foreach(select)

	def interest_account_changed (self, combo):
		self.check_if_all_requirements_valid ()

	### the amounts

	def amount (self, name):
		return Decimal('%.2f' % self.builder.get_object(name).get_value())

	def fill_amounts (self, total, interest, principal):
		self.filling = True
		self.builder.get_object('total_spinbutton').set_value(total)
		self.builder.get_object('spinbutton2').set_value(interest)
		self.builder.get_object('spinbutton1').set_value(principal)
		self.filling = False
		self.calculate_payment_total()

	def suggested_interest (self):
		if self.loan == None or self.date == None:
			return Decimal('0.00')
		suggested = loan_ledger.suggested_interest(self.loan_id, self.date)
		DB.rollback()
		return suggested or Decimal('0.00')

	def split_payment (self):
		"the payment into interest, as much as is due by then, and principal"
		principal = self.amount('spinbutton1')
		if self.interest_typed:
			interest = self.amount('spinbutton2')
		elif self.payment_is or principal != 0:
			interest = self.suggested_interest()
		else:
			interest = Decimal('0.00') # nothing is being paid yet
		if self.payment_is == '':
			self.fill_amounts(principal + interest, interest, principal)
			return
		if self.payment_is == 'all':
			total = self.loan.owed + interest
		elif self.payment_is == 'usual': # or what is left, the last time
			total = min(self.loan.payment_amount, self.loan.owed + interest)
		else:
			total = self.amount('total_spinbutton')
		interest = min(interest, total)
		self.fill_amounts(total, interest, total - interest)

	def total_spinbutton_changed (self, spinbutton):
		if self.filling:
			return
		if self.amount('total_spinbutton') == 0: # begin again
			self.payment_is, self.interest_typed = '', False
			self.builder.get_object('spinbutton1').set_value(0)
		else:
			self.payment_is = 'typed'
		self.split_payment()

	def interest_spinbutton_changed (self, spinbutton):
		if self.filling:
			return
		self.interest_typed = True
		if self.payment_is != 'all' and \
				self.amount('spinbutton2') > self.amount('total_spinbutton'):
			self.payment_is = ''
		self.split_payment()

	def principal_spinbutton_changed (self, spinbutton):
		if self.filling:
			return
		total, principal = (self.amount('total_spinbutton'),
							self.amount('spinbutton1'))
		if self.payment_is and principal <= total:
			self.payment_is, self.interest_typed = 'typed', True
			self.fill_amounts(total, total - principal, principal)
		else:
			self.payment_is = ''
			self.split_payment()

	def pay_all_clicked (self, button):
		self.payment_is = 'all'
		self.split_payment()

	def calculate_payment_total (self):
		self.total = self.amount('total_spinbutton')
		formatted_total = '{:,.2f}'.format(self.total)
		money_text = get_written_check_amount_text (formatted_total)
		self.builder.get_object('label15').set_label(money_text)
		self.builder.get_object('entry4').set_text(formatted_total)
		self.builder.get_object('entry5').set_text(formatted_total)
		self.builder.get_object('entry6').set_text(formatted_total)
		after = ''
		if self.loan != None:
			left = self.loan.owed - self.amount('spinbutton1')
			after = 'Leaves ${:,.2f}'.format(left) if left >= 0 else \
					'More than is owed'
		self.builder.get_object('owed_after_label').set_label(after)
		self.check_if_all_requirements_valid ()

	### paying

	def bank_combo_changed (self, combo):
		bank_account = combo.get_active_id()
		if bank_account != None:
			self.builder.get_object('entry3').set_sensitive(True)
			check_number = get_check_number(bank_account)
			self.builder.get_object('entry7').set_text(str(check_number))
		self.check_if_all_requirements_valid ()

	def check_if_all_requirements_valid (self):
		check_button = self.builder.get_object('button3')
		transfer_button = self.builder.get_object('button4')
		cash_button = self.builder.get_object('button5')
		post_check_button = self.builder.get_object('button6')
		check_button.set_sensitive(False)
		transfer_button.set_sensitive(False)
		cash_button.set_sensitive(False)
		post_check_button.set_sensitive(False)
		message = self.why_not ()
		if message != '':
			self.set_button_message(message)
			return
		cash_account = self.builder.get_object('combobox3').get_active_id()
		if cash_account != None:
			self.builder.get_object('button5').set_label('Cash payment')
			self.builder.get_object('button5').set_sensitive(True)
		else:
			self.builder.get_object('button5').set_label('No cash account selected')
		bank_account = self.builder.get_object('combobox4').get_active_id()
		if bank_account != None:
			if self.builder.get_object('entry3').get_text() != '':
				self.builder.get_object('button4').set_label('Transfer payment')
				self.builder.get_object('button4').set_sensitive(True)
			else:
				self.builder.get_object('button4').set_label('No transfer number')
			self.builder.get_object('button3').set_sensitive(True)
			self.builder.get_object('button3').set_label('Print check')
			self.builder.get_object('button6').set_sensitive(True)
		else:
			self.builder.get_object('button3').set_label('No bank account selected')
			self.builder.get_object('button4').set_label('No bank account selected')

	def why_not (self):
		"what is still missing before this can be paid, however it is paid"
		if self.loan == None:
			return 'No loan selected'
		if self.loan.liability_account == None:
			return 'Edit this loan in Loans and choose its account'
		if self.date == None:
			return self.calendar.why_not ()
		if self.date < self.loan.date_received:
			return 'The loan started after this date'
		if self.total == 0:
			return 'The payment is $0.00'
		if self.amount('spinbutton1') > self.loan.owed:
			return 'Only ${:,.2f} is owed'.format(self.loan.owed)
		if self.amount('spinbutton2') != 0:
			combo = self.builder.get_object('interest_account_combo')
			iter_ = combo.get_active_iter()
			if iter_ == None:
				return 'No interest account selected'
			if self.expense_store.iter_has_child(iter_):
				return 'Interest parent account selected'
		return ''

	def set_button_message (self, message):
		self.builder.get_object('button3').set_label(message)
		self.builder.get_object('button4').set_label(message)
		self.builder.get_object('button5').set_label(message)

	def cash_payment_clicked (self, button):
		self.principal_and_interest_payment ()
		cash_account = self.builder.get_object('combobox3').get_active_id()
		self.total_id = self.loan_payment.cash (cash_account)
		self.finish_payment ()

	def transfer_payment_clicked (self, button):
		self.principal_and_interest_payment ()
		transaction_number = self.builder.get_object('entry3').get_text()
		bank_account = self.builder.get_object('combobox4').get_active_id()
		self.total_id = self.loan_payment.bank_transfer(bank_account, transaction_number)
		self.finish_payment ()

	def print_check_clicked (self, button):
		result = self.print_check ()
		if result != "user canceled":
			self.post_check ()

	def post_check_without_printing_clicked (self, button):
		self.post_check ()

	def print_check (self):
		check_number = self.builder.get_object('entry7').get_text()
		bank_account = self.builder.get_object('combobox4').get_active_id()
		active = self.builder.get_object('combobox1').get_active()
		loan_description = self.loan_store[active][1]
		cursor = DB.cursor()
		cursor.execute("SELECT "
								"name, "
								"checks_payable_to, "
								"address, "
								"city, "
								"state, "
								"zip, "
								"phone "
							"FROM contacts WHERE id = %s", (self.contact_id,))
		lender = Item()
		for line in cursor.fetchall():
			lender.name = line[0]
			lender.pay_to = line[1] or line[0] # checks_payable_to defaults to ''
			lender.street = line[2]
			lender.city = line[3]
			lender.state = line[4]
			lender.zip = line[5]
			lender.phone = line[6]
		cursor.close()
		items = list()
		for part, spinbutton in (('principal', 'spinbutton1'),
									('interest', 'spinbutton2')):
			item = Item()
			item.po_number = loan_description + ' ' + part
			item.amount = '{:,.2f}'.format(self.amount(spinbutton))
			item.date = self.date
			items.append(item)
		amount = '{:,.2f}'.format(self.total)
		check = Item()
		check.check_number = check_number
		check.checking_account = bank_account
		check.date = self.date
		check.amount = amount
		check.amount_text = get_written_check_amount_text (amount)
		from py3o.template import Template
		data = dict(contact = lender, check = check, items = items)
		check_file = open_file.new_path("loan_check%s.odt" % self.loan_id)
		t = Template(template_dir+"/vendor_check_template.odt", check_file, True)
		t.render(data)
		check_pdf = open_file.convert_to_pdf(check_file)
		p = printing.Operation(settings_file = 'Vendor_check')
		p.set_file_to_print(check_pdf)
		p.set_parent(self.window)
		return p.print_dialog()

	def post_check (self):
		self.principal_and_interest_payment ()
		bank_account = self.builder.get_object('combobox4').get_active_id()
		check_number = self.builder.get_object('entry7').get_text()
		active = self.builder.get_object('combobox1').get_active()
		contact_name = self.loan_store[active][3]
		self.total_id = self.loan_payment.bank_check (bank_account, check_number, contact_name)
		self.finish_payment ()

	def principal_and_interest_payment (self):
		self.loan_payment = transactor.LoanPayment(self.date,
													self.total, self.contact_id)
		interest = self.amount('spinbutton2')
		self.interest_id = None
		if interest != 0:
			combo = self.builder.get_object('interest_account_combo')
			self.interest_account = combo.get_active_id()
			self.interest_id = self.loan_payment.interest (
										self.interest_account, interest)
		self.principal_id = self.loan_payment.principal (
										self.loan.liability_account,
										self.amount('spinbutton1'))

	def finish_payment (self):
		"the payment is posted, so the loan gets it, and the window is done"
		estimated = self.builder.get_object('estimated_checkbutton')
		finished = transactor.record_loan_payment(self.loan_id, self.date,
								self.principal_id, self.interest_id,
								self.total_id, self.contact_id,
								estimated.get_active())
		if self.interest_id != None and self.loan.interest_account == None:
			cursor = DB.cursor()
			cursor.execute("UPDATE loans SET interest_account = %s "
							"WHERE id = %s", (self.interest_account, self.loan_id))
			cursor.close()
		DB.commit()
		if finished:
			gui_utils.message(self.window, Gtk.MessageType.INFO,
								"%s is paid off. It is finished now, and there "
								"will be no more reminders of it."
								% self.loan.description)
		self.window.destroy()

	def cash_combo_changed (self, combo):
		self.check_if_all_requirements_valid ()

	def transaction_number_changed (self, entry):
		self.check_if_all_requirements_valid ()

	def calendar_day_selected(self, calendar):
		self.date = calendar.get_date()
		if not self.interest_typed:
			self.split_payment()
		self.check_if_all_requirements_valid()
