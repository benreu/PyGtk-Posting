# deposits.py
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
from db_connection import DB
from constants import ui_directory
import user_manual

UI_FILE = ui_directory + "/reports/deposits.ui"

class DepositsGUI(Gtk.Builder):
	def __init__(self):

		Gtk.Builder.__init__(self)
		self.add_from_file(UI_FILE)
		self.connect_signals(self)

		self.deposit_store = self.get_object('deposit_store')
		self.treeview = self.get_object('treeview1')
		self.populate_deposits_store ()

		window = self.get_object('window1')
		user_manual.bind_f1(window, "deposits_report")
		window.show_all()

	def destroy (self, widget):
		pass

	def populate_deposits_store (self):
		'''each deposit and card payout with the payments in it. A payout came
		to the bank less the processor's fee, so that has a line below zero
		among its payments. One that took money out of the bank, because more
		was refunded than sold, is on the credit side and shows below zero'''
		cursor = DB.cursor()
		cursor.execute ("SELECT "
								"gl_entries.id, "
								"date_inserted::text, "
								"format_date(date_inserted), "
								"signed.amount::float, "
								"signed.amount::text, "
								"CASE WHEN EXISTS (SELECT 1 FROM gl_entries AS ge "
									"WHERE ge.source_type = 'card_payout' "
									"AND ge.gl_transaction_id = "
										"gl_entries.gl_transaction_id) "
									"THEN 'Card payout' ELSE '' END, "
								"gl_accounts.name, "
								"gl_transaction_id "
							"FROM gl_entries "
							"JOIN gl_accounts ON gl_accounts.number = "
								"COALESCE(debit_account, credit_account) "
							"CROSS JOIN LATERAL (SELECT CASE "
								"WHEN debit_account IS NULL THEN -gl_entries.amount "
								"ELSE gl_entries.amount END AS amount) AS signed "
							"WHERE gl_entries.id IN "
								"(SELECT gl_entries_deposit_id FROM payments_incoming "
								"GROUP BY gl_entries_deposit_id ) "
							"ORDER BY date_inserted")
		for row in cursor.fetchall():
			row_id, transaction_id = row[0], row[-1]
			parent = self.deposit_store.append(None, row[:-1])
			cursor.execute("SELECT "
									"p.id, "
									"date_inserted::text, "
									"format_date(date_inserted), "
									"amount::float, "
									"amount::text, "
									"payment_text, "
									"c.name "
								"FROM payments_incoming AS p "
								"JOIN contacts AS c ON c.id = p.customer_id "
								"WHERE gl_entries_deposit_id = %s "
								"UNION ALL SELECT "
									"ge.id, "
									"ge.date_inserted::text, "
									"format_date(ge.date_inserted), "
									"signed.amount::float, "
									"signed.amount::text, "
									"'Fee', "
									"a.name "
								"FROM gl_entries AS ge "
								"JOIN gl_accounts AS a ON a.number = "
									"COALESCE(ge.debit_account, ge.credit_account) "
								"CROSS JOIN LATERAL (SELECT CASE "
									"WHEN ge.debit_account IS NULL THEN ge.amount "
									"ELSE -ge.amount END AS amount) AS signed "
								"WHERE ge.source_type = 'card_payout_fee' "
									"AND ge.gl_transaction_id = %s",
								(row_id, transaction_id))
			for row in cursor.fetchall():
				self.deposit_store.append(parent, row)
		cursor.close()
		DB.rollback()

	def help_clicked (self, menuitem):
		user_manual.show("deposits_report",
							self.get_object('window1'))

	def export_to_pdf_activated (self, menuitem):
		from reports import export_to_pdf
		export_to_pdf.ExportToPdfGUI(self.treeview)
		
	def collapse_all_activated (self, menuitem):
		self.treeview.collapse_all()

	def expand_all_activated (self, menuitem):
		self.treeview.expand_all()





