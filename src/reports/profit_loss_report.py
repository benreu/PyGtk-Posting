# profit_loss_report.py
#
# Copyright (C) 2019 - reuben rissler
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
import os
from db_connection import DB
from db import ledger
from constants import ui_directory
import open_file
import user_manual
from decimal import Decimal

UI_FILE = ui_directory + "/reports/profit_loss_report.ui"

class ProfitLossReportGUI(Gtk.Builder):
	def __init__(self):

		Gtk.Builder.__init__(self)
		self.add_from_file(UI_FILE)
		self.connect_signals(self)
		self.populate_fiscals ()
		self.fiscal = None

		self.window = self.get_object("window")
		user_manual.bind_f1(self.window, "profit_loss_report")
		self.window.show_all()

	def destroy (self, widget):
		pass

	def populate_fiscals (self):
		fiscal_store = self.get_object('fiscal_store')
		cursor = DB.cursor()
		cursor.execute("SELECT id::text, name FROM fiscal_years "
							"ORDER BY name ")
		for account in cursor.fetchall():
			fiscal_store.append(account)
		cursor.close()
		DB.rollback()

	def fiscal_year_combo_changed (self, combobox):
		fiscal_id = combobox.get_active_id()
		if fiscal_id == None:
			return
		self.fiscal = fiscal_id
		self.load_profit_loss()

	def refresh_profit_loss_clicked (self, button):
		if self.fiscal == None:
			return
		self.load_profit_loss()

	def load_profit_loss(self):
		cursor = DB.cursor()
		cursor.execute("SELECT start_date, end_date FROM fiscal_years "
							"WHERE id = %s", (self.fiscal,))
		accounts = ledger.balance_tree(*cursor.fetchone())
		cursor.close()
		revenue = self.load_accounts("revenue_store", accounts, 4)
		expenses = self.load_accounts("expense_store", accounts, 3)
		income = revenue - expenses
		label = self.get_object("income_amount_label")
		label.set_label('${:,.2f}'.format(income))
		DB.rollback()

	def load_accounts (self, store_name, accounts, type_):
		store = self.get_object(store_name)
		store.clear()
		total = Decimal()
		for account in accounts:
			if account.type == type_:
				self.append_account(store, None, account)
				total += account.amount
		return total

	def append_account (self, store, parent, account):
		row = self.append_row(store, parent, account.number, account.name,
								account.amount)
		if account.own != None:
			self.append_row(store, row, account.number,
							account.name + ', posted to it directly',
							account.own)
		for child in account.children:
			self.append_account(store, row, child)

	def append_row (self, store, parent, number, name, amount):
		return store.append(parent, [number, name, float(amount), str(amount),
										False])

	def revenue_treeview_button_press_event (self, widget, event):
		if event.button == 3:
			menu = self.get_object('revenue_menu')
			menu.popup_at_pointer()
			return True

	def revenue_export_to_csv_activated (self, menuitem):
		selection = self.get_object('revenue_selection')
		model, paths = selection.get_selected_rows()
		if paths == []:
			return
		import csv
		dialog = self.get_object ('filechooserdialog1')
		uri = os.path.expanduser('~')
		dialog.set_current_folder_uri("file://" + uri)
		dialog.set_current_name("Revenue.csv")
		response = dialog.run()
		dialog.hide()
		if response != Gtk.ResponseType.ACCEPT:
			return
		selected_file = dialog.get_filename()
		with open_file.chosen_file(selected_file), \
								open(selected_file, 'w') as csvfile:
			exportfile = csv.writer(csvfile, 
									delimiter=',',
									quotechar='|', 
									quoting=csv.QUOTE_MINIMAL)
			for path in paths:
				row = model[path]
				exportfile.writerow(row)

	def expense_calculate_total_toggled (self, cellrenderertoggle, path):
		store = self.get_object("expense_store")
		store[path][4] = not store[path][4]
		total = Decimal()
		root_iter = store.get_iter_first()
		if store[root_iter][4] == True:
			total += Decimal(store[root_iter][3])
			if store.iter_has_child(root_iter):
				childiter = store.iter_children(root_iter)
				self.clear_children_total_toggle(store, childiter)
		else:
			total += self.get_children_totals(store, root_iter)
		label = self.get_object("expense_total_label")
		label.set_label("${:,.2f}".format(total))

	def revenue_calculate_total_toggled (self, cellrenderertoggle, path):
		store = self.get_object("revenue_store")
		store[path][4] = not store[path][4]
		total = Decimal()
		root_iter = store.get_iter_first()
		if store[root_iter][4] == True:
			total += Decimal(store[root_iter][3])
			if store.iter_has_child(root_iter):
				childiter = store.iter_children(root_iter)
				self.clear_children_total_toggle(store, childiter)
		else:
			total += self.get_children_totals(store, root_iter)
		label = self.get_object("revenue_total_label")
		label.set_label("${:,.2f}".format(total))

	def get_children_totals(self, store, tree_iter):
		child_amount = Decimal()
		while tree_iter != None:
			if store[tree_iter][4] == True:
				child_amount += Decimal(store[tree_iter][3])
				if store.iter_has_child(tree_iter):
					childiter = store.iter_children(tree_iter)
					self.clear_children_total_toggle(store, childiter)
			elif store.iter_has_child(tree_iter):
				childiter = store.iter_children(tree_iter)
				child_amount += self.get_children_totals(store, childiter)
			tree_iter = store.iter_next(tree_iter)
		return child_amount

	def clear_children_total_toggle(self, store, tree_iter):
		# unselect all children totals if parent total is selected
		while tree_iter != None:
			store[tree_iter][4] = False
			if store.iter_has_child(tree_iter):
				childiter = store.iter_children(tree_iter)
				self.clear_children_total_toggle(store, childiter)
			tree_iter = store.iter_next(tree_iter)

	def expense_treeview_button_press_event (self, widget, event):
		if event.button == 3:
			menu = self.get_object('expense_menu')
			menu.popup_at_pointer()
			return True

	def expense_export_to_csv_activated (self, menuitem):
		selection = self.get_object('expense_selection')
		model, paths = selection.get_selected_rows()
		if paths == []:
			return
		import csv
		dialog = self.get_object ('filechooserdialog1')
		uri = os.path.expanduser('~')
		dialog.set_current_folder_uri("file://" + uri)
		dialog.set_current_name("Expense.csv")
		response = dialog.run()
		dialog.hide()
		if response != Gtk.ResponseType.ACCEPT:
			return
		selected_file = dialog.get_filename()
		with open_file.chosen_file(selected_file), \
								open(selected_file, 'w') as csvfile:
			exportfile = csv.writer(csvfile, 
									delimiter=',',
									quotechar='|', 
									quoting=csv.QUOTE_MINIMAL)
			for path in paths:
				row = model[path]
				exportfile.writerow(row)

	def revenue_report_hub_clicked (self, button):
		treeview = self.get_object('revenue_treeview')
		from reports import report_hub
		report_hub.ReportHubGUI(treeview)
		
	def expense_report_hub_clicked (self, button):
		treeview = self.get_object('expense_treeview')
		from reports import report_hub
		report_hub.ReportHubGUI(treeview)



