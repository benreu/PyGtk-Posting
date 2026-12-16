# documents_to_invoice.py
#
# Copyright (C) 2016 - reuben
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
import psycopg2
import invoice_window
from db_connection import DB
from constants import ui_directory
import user_manual

UI_FILE = ui_directory + "/documents_to_invoice.ui"

class DocumentsToInvoiceGUI:
	def __init__(self):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)

		cursor = DB.cursor()
		cursor.execute("SELECT refresh_documents_price_on_import FROM settings")
		price_togglebutton = self.builder.get_object('togglebutton1')
		price_togglebutton.set_active(cursor.fetchone()[0])
		cursor.close()

		self.documents_store = self.builder.get_object('documents_to_invoice_store')
		self.populate_document_store ()
		
		self.window = self.builder.get_object('window1')
		user_manual.bind_f1(self.window, "documents_to_invoice")
		self.window.show_all()

	def destroy (self, widget):
		pass

	def focus(self, window, event):
		self.populate_document_store ()

	def populate_document_store(self):
		self.documents_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT "
								"d.id, "
								"contact_id, "
								"c.name, "
								"d.name, "
								"date_created::text, "
								"format_date(date_created::date) "
							"FROM documents AS d "
							"JOIN contacts AS c ON c.id = d.contact_id "
							"WHERE (canceled, invoiced, pending_invoice) = "
							"(False, False, True)")
		for row in cursor.fetchall():
			self.documents_store.append(row)
		cursor.close()
		DB.rollback()

	def import_to_invoice_clicked(self, button):
		model, path = self.builder.get_object('treeview-selection1').get_selected_rows()
		if path == []:
			return
		document_id = model[path][0]
		customer_id = model[path][1]
		customer_name = model[path][2]
		cursor = DB.cursor()
		cursor.execute("SELECT id FROM invoices WHERE (customer_id, posted) = (%s, False)", (customer_id,))
		for row in cursor.fetchall():
			invoice_id = row[0]
			self.builder.get_object('label1').set_label("There is an unposted invoice for %s.\n\
Do you want to append the document items?" % customer_name) 
			invoice_exists_dialog = self.builder.get_object('dialog1')
			result = invoice_exists_dialog.run()
			if result == Gtk.ResponseType.ACCEPT:
				self.import_document_items_to_invoice(document_id, invoice_id)
			invoice_exists_dialog.hide()
			break
		else:
			invoice_id = invoice_window.create_new_invoice(customer_id)
			self.import_document_items_to_invoice(document_id, invoice_id)
		cursor.close()

	def import_document_items_to_invoice(self, document_id, invoice_id):
		refresh_prices = self.builder.get_object('togglebutton1').get_active()
		cursor = DB.cursor()
		# priced in SQL: pricing.get_customer_product_price rolls back, which
		# would undo the lines inserted so far and a new invoice with them
		cursor.execute("SELECT "
								"di.qty, "
								"di.product_id, "
								"di.remark, "
								"CASE WHEN %s "
									"THEN customer_product_price"
										"(d.contact_id, di.product_id) "
									"ELSE di.price END, "
								# the customer's newest exemption, the one the
								# invoice window starts on; the a_check_tax_rate_id
								# trigger swaps in the product's own rate when it
								# is not exemptible or this is null
								"(SELECT tax_rate_id "
									"FROM customer_tax_exemptions AS cte "
									"WHERE cte.customer_id = d.contact_id "
									"ORDER BY cte.id DESC LIMIT 1) "
							"FROM document_items AS di "
							"JOIN documents AS d ON d.id = di.document_id "
							"WHERE di.document_id = %s ORDER BY di.id",
							(refresh_prices, document_id))
		for row in cursor.fetchall():
			qty = row[0]
			product_id = row[1]
			remark = row[2]
			price = row[3]
			tax_rate_id = row[4]
			ext_price = qty * price
			ext_price = round(ext_price, 2)
			cursor.execute("INSERT INTO invoice_items (invoice_id, qty, product_id, remark, price, tax, ext_price, canceled, imported, tax_rate_id) VALUES (%s, %s, %s, %s, %s, %s, %s, False, True, %s)", (invoice_id, qty, product_id, remark, price, 0.00, ext_price, tax_rate_id))
		cursor.execute("UPDATE documents SET invoiced = True WHERE id = %s", (document_id,))
		cursor.close()
		DB.commit()
		self.populate_document_store()

	def price_togglebutton_toggled (self, togglebutton):
		toggle_state = togglebutton.get_active()
		if toggle_state is True:
			togglebutton.set_label("Refresh prices")
		else:
			togglebutton.set_label("Use document prices")
		cursor = DB.cursor()
		cursor.execute("UPDATE settings SET refresh_documents_price_on_import = %s", (toggle_state,))
		cursor.close()
		DB.commit()



