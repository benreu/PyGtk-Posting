# budget_configuration.py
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


from gi.repository import Gtk, GLib
from db_connection import DB
from constants import ui_directory
import user_manual

UI_FILE = ui_directory + "/budget_configuration.ui"

class BudgetConfigurationGUI:
	def __init__(self):
		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.populate_budgets()
		self.populate_fiscals()
		self.account_store = self.builder.get_object('account_store')
		self.populate_accounts()
		DB.rollback()
		self.window = self.builder.get_object('window')
		user_manual.bind_f1(self.window, "budget")
		self.window.show_all()

	def destroy (self, widget):
		pass

	def spinbutton_focus_in_event (self, spinbutton, event):
		GLib.idle_add(spinbutton.select_region, 0, -1)

	def populate_accounts(self):
		cursor = DB.cursor()
		cursor.execute("SELECT number::text, name FROM gl_accounts "
							"WHERE parent_number IS NULL ORDER BY name")
		for row in cursor.fetchall():
			number = row[0]
			name = row[1]
			parent = self.account_store.append(None, row)
			self.populate_child_accounts(parent, number)
		cursor.close()
		DB.rollback()

	def populate_child_accounts (self, parent, number):
		cursor = DB.cursor()
		cursor.execute("SELECT number::text, name "
						"FROM gl_accounts WHERE parent_number = %s "
						"ORDER BY name", (number,))
		for row in cursor.fetchall():
			number = row[0]
			p = self.account_store.append(parent, row)
			self.populate_child_accounts (p, number)
		cursor.close()

	def add_budget_clicked (self, button):
		name = self.builder.get_object('budget_name_entry').get_text()
		fiscal_id = self.builder.get_object('fiscal_combo').get_active_id()
		total = self.builder.get_object('total_spinbutton').get_value()
		cursor = DB.cursor()
		cursor.execute("INSERT INTO budgets "
							"(name, fiscal_id, total) VALUES (%s, %s, %s)",
							(name, fiscal_id, total))
		cursor.close()
		DB.commit()
		self.populate_budgets ()

	def populate_budgets (self):
		budget_store = self.builder.get_object('budget_store')
		budget_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT id::text, name, total::text, active "
							"FROM budgets "
							"WHERE active = True "
							"ORDER BY name")
		for row in cursor.fetchall():
			budget_store.append(row)
		cursor.close()

	def populate_fiscals (self):
		fiscal_store = self.builder.get_object('fiscal_store')
		fiscal_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT id::text, name FROM fiscal_years "
							"WHERE active = True ORDER BY name")
		for row in cursor.fetchall():
			fiscal_store.append(row)
		cursor.close()

	def remove_amount_clicked (self, button):
		selection = self.builder.get_object('amount_selection')
		store, path = selection.get_selected_rows()
		if path == []:
			return
		cursor = DB.cursor()
		cursor.execute("DELETE FROM budget_amounts WHERE id = %s",
							(store[path][0],))
		cursor.close()
		DB.commit()
		self.populate_budget_amounts()

	def add_amount_clicked (self, button):
		store = self.builder.get_object('amount_store')
		name = self.builder.get_object('amount_name_entry').get_text()
		amount = self.builder.get_object('amount_spinbutton').get_value()
		account = self.builder.get_object('amount_account_combo').get_active_id()
		cursor = DB.cursor()
		cursor.execute("INSERT INTO budget_amounts "
							"(budget_id, name, amount, account) "
							"VALUES (%s, %s, %s, %s) ",
							(self.budget_id, name, amount, account))
		cursor.close()
		DB.commit()
		self.populate_budget_amounts()

	def amount_edited (self, cellrenderertext, path, amount):
		store = self.builder.get_object('amount_store')
		amount_id = store[path][0]
		cursor = DB.cursor()
		cursor.execute("UPDATE budget_amounts SET amount = %s "
							"WHERE id = %s", (amount, amount_id))
		cursor.close()
		DB.commit()
		self.populate_budget_amounts()

	def amount_name_edited (self, cellrenderertext, path, text):
		store = self.builder.get_object('amount_store')
		amount_id = store[path][0]
		cursor = DB.cursor()
		cursor.execute("UPDATE budget_amounts SET name = %s "
							"WHERE id = %s", (text, amount_id))
		cursor.close()
		DB.commit()
		self.populate_budget_amounts()

	def budget_combo_changed (self, combo):
		budget_id = combo.get_active_id ()
		store = combo.get_model()
		active_iter = combo.get_active_iter()
		self.budget_total = store[active_iter][2]
		if budget_id != None:
			self.budget_id = budget_id
		self.builder.get_object('amounts_edit_box').set_sensitive(True)
		label = self.builder.get_object('total_amount_label')
		label.set_label(str(self.budget_total))
		self.populate_budget_amounts ()

	def populate_budget_amounts (self):
		store = self.builder.get_object('amount_store')
		store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT "
							"ba.id, "
							"ba.name, "
							"gl.name, "
							"amount::text, "
							"ROUND((ba.amount/b.total)*100, 2)::varchar "
							"FROM budget_amounts AS ba "
							"JOIN gl_accounts AS gl ON gl.number = ba.account "
							"JOIN budgets AS b ON b.id = ba.budget_id "
							"WHERE budget_id = %s "
							"ORDER BY ba.id",
							(self.budget_id,))
		for row in cursor.fetchall():
			store.append(row)
		cursor.execute("SELECT "
							"ROUND((COALESCE(SUM(ba.amount), 0.00)/b.total)"
								"*100, 2)::varchar "
							"FROM budgets AS b "
							"LEFT JOIN budget_amounts AS ba "
								"ON ba.budget_id = b.id "
							"WHERE b.id = %s "
							"GROUP BY b.id, b.total",
							(self.budget_id,))
		for row in cursor.fetchall():
			self.builder.get_object('total_percent_label').set_label(row[-1])
		cursor.close()
		DB.rollback()




