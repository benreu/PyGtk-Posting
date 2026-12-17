# loan_payments.py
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

from decimal import Decimal, InvalidOperation
from gi.repository import Gtk
from dateutils import fiscal_check, format_day
from db import loan_ledger, transactor
from db_connection import DB, broadcaster
from constants import ui_directory
import gui_utils
import user_manual
import admin_utils

UI_FILE = ui_directory + "/reports/loan_payments.ui"

class LoanPaymentsGUI(Gtk.Builder):
	def __init__(self, loan_id = None):

		Gtk.Builder.__init__(self)
		self.add_from_file(UI_FILE)
		self.connect_signals(self)

		self.loan_payment_store = self.get_object('loan_payments_store')
		self.loan_store = self.get_object('loan_store')
		self.loan_id = None
		self.populate_loans ()
		self.handler_ids = list()
		for connection in (("admin_changed", self.admin_changed), ):
			handler = broadcaster.connect(connection[0], connection[1])
			self.handler_ids.append(handler)

		column = self.get_object ('treeviewcolumn2')
		renderer = self.get_object ('cellrenderertext2')
		column.set_cell_data_func(renderer, self.cell_func, 2)

		column = self.get_object ('treeviewcolumn3')
		renderer = self.get_object ('principal_cellrenderer')
		column.set_cell_data_func(renderer, self.cell_func, 3)

		column = self.get_object ('treeviewcolumn4')
		renderer = self.get_object ('cellrenderertext4')
		column.set_cell_data_func(renderer, self.cell_func, 4)
		
		column = self.get_object ('balance_column')
		renderer = self.get_object ('balance_renderer')
		column.set_cell_data_func(renderer, self.cell_func, 9)

		self.window = self.get_object('window1')
		user_manual.bind_f1(self.window, "loan_payments")
		self.window.show_all()
		if loan_id != None:
			self.get_object('loan_combo').set_active_id(str(loan_id))

	def destroy (self, widget):
		for handler in self.handler_ids:
			broadcaster.disconnect(handler)

	def cell_func (self, column, cellrenderer, model, iter1, index):
		amount = "{:,.2f}".format(model[iter1][index])
		cellrenderer.set_property("text", amount)

	def populate_loans (self):
		cursor = DB.cursor()
		cursor.execute("SELECT l.id::text, l.description "
							"FROM loans AS l "
							"ORDER BY description")
		for row in cursor.fetchall():
			self.loan_store.append(row)
		cursor.close()
		DB.rollback()

	def loan_combo_changed (self, combo):
		loan_id = combo.get_active_id ()
		if loan_id != None :
			self.loan_id = loan_id
			self.populate ()

	def populate (self):
		if self.loan_id == None:
			return
		self.populate_loan_payments()
		self.populate_loan_totals()
		DB.rollback()

	def populate_loan_payments (self):
		selection = self.get_object('loan_payment_selection')
		model, iter_ = selection.get_selected()
		path = None
		if iter_ != None:
			path = model.get_path(iter_)
		self.loan_payment_store.clear()
		for payment in loan_ledger.payments(self.loan_id):
			self.loan_payment_store.append([payment.id,
											payment.lender,
											payment.total,
											payment.principal,
											payment.interest,
											str(payment.date),
											format_day(payment.date),
											payment.paid_from,
											payment.reconciled,
											payment.balance,
											payment.estimated])
		if path != None:
			selection.select_path(path)
			treeview = self.get_object('treeview1')
			treeview.scroll_to_cell(path, None, True, 0.5, 0.5)

	def populate_loan_totals (self):
		loan = loan_ledger.loan(self.loan_id)
		payments = loan_ledger.payments(self.loan_id)
		c = DB.cursor()
		c.execute("SELECT name FROM gl_accounts WHERE number = %s",
					(loan.liability_account,))
		account = c.fetchone()
		c.close()
		period = 'No schedule'
		if loan.period != None:
			period = '%s %s(s)' % (loan.period_amount, loan.period)
		for name, text in (
				('date_started_entry', format_day(loan.date_received)),
				('payment_period_entry', period),
				('contact_name_entry', loan.lender),
				('liability_account_entry', account[0] if account else ''),
				('loan_total_entry', self.money(loan.amount)),
				('principal_paid_entry', self.money(loan.amount - loan.owed)),
				('principal_unpaid_entry', self.money(loan.owed)),
				('interest_paid_entry', self.money(sum(p.interest
												for p in payments)))):
			self.get_object(name).set_text(text)
		self.get_object('finished_checkbutton').set_active(loan.finished)

	def money (self, amount):
		return '${:,.2f}'.format(amount)

	def statement_clicked (self, button):
		import loan_statement
		loan_statement.LoanStatementGUI(self.loan_id, self.window,
										self.populate)

### admin section

	def help_clicked (self, menuitem):
		user_manual.show("loan_payments", self.window)

	def edit_mode_toggled (self, checkmenuitem):
		if checkmenuitem.get_active() == False:
			self.get_object('treeview_menu').set_visible(False)
			return # Warning, only check for admin when toggling to True
		if not admin_utils.check_admin(self.window):
			checkmenuitem.set_active(False)
			return True
		'''some wierdness going on with showing a dialog without letting the
		checkmenuitem update its state'''
		checkmenuitem.set_active(True)
		self.get_object('treeview_menu').set_visible(True)

	def admin_changed (self, broadcast_object, value):
		self.get_object('edit_mode_checkbutton').set_active(False)

	def treeview_button_release_event (self, treeview, event):
		if self.get_object('edit_mode_checkbutton').get_active() == False:
			return
		if event.button == 3:
			menu = self.get_object('treeview_menu')
			menu.popup_at_pointer()

	def edit_amount_activated (self, menuitem):
		model, iter_ = self.get_object('loan_payment_selection').get_selected()
		if iter_ == None:
			return
		renderer = self.get_object('principal_cellrenderer')
		renderer.set_property('editable', True)
		path = model.get_path(iter_)
		treeview = self.get_object('treeview1')
		column = treeview.get_column(2)
		treeview.set_cursor(path, column, True)

	def principal_editing_canceled (self, cellrenderer):
		self.get_object('principal_cellrenderer').set_property('editable', False)

	def principal_editing_started (self, cellrenderer, spinbutton, path):
		spinbutton.set_numeric(True)
		spinbutton.connect('destroy', self.principal_editing_canceled)

	def principal_edited (self, cellrenderertext, path, text):
		model, iter_ = self.get_object('loan_payment_selection').get_selected()
		if iter_ == None:
			return
		renderer = self.get_object('principal_cellrenderer')
		renderer.set_property('editable', False)
		payment = [p for p in loan_ledger.payments(self.loan_id)
					if p.id == model[iter_][0]][0]
		problem, _ = fiscal_check(payment.date)
		DB.rollback()
		if problem:
			gui_utils.show_error(self.window, problem)
			return
		try:
			principal = Decimal(text.replace(',', ''))
		except InvalidOperation:
			return
		estimates = [payment.id] if payment.estimated else []
		try:
			transactor.correct_loan_interest(self.loan_id,
									{payment.id: payment.total - principal},
									estimates)
		except gui_utils.UserError as e:
			DB.rollback()
			gui_utils.show_error(self.window, e)
			return
		DB.commit()
		self.populate()
