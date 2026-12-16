# invoice_window.py
# Copyright (C) 2016 reuben
# 
# invoice_window is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
# 
# invoice_window is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
# See the GNU General Public License for more details.
# 
# You should have received a copy of the GNU General Public License along
# with this program.  If not, see <http://www.gnu.org/licenses/>.


from gi.repository import Gtk, Gdk, GLib
import logging, subprocess, psycopg2, re
from datetime import datetime
from decimal import Decimal
from invoice import invoice_create
from db import transactor
from dateutils import DateTimeCalendar
from pricing import get_customer_product_price
import spell_check
import calculator
from db_connection import DB, broadcaster
from constants import ui_directory
import gui_utils
import user_manual

log = logging.getLogger(__name__)

UI_FILE = ui_directory + "/invoice_window.ui"

def make_invoice_name (document_prefix, invoice_id, contact_name, date):
	'''eg. Inv_1234_joesmi_2026-10-05, 3 letters of each word in the name'''
	abbreviation = "".join(word[0:3] for word in contact_name.split(' ')).lower()
	return "%s_%s_%s_%s" % (document_prefix[0:3], invoice_id, abbreviation, str(date)[0:10])

def create_new_invoice (customer_id):
	cursor = DB.cursor()
	cursor.execute ("INSERT INTO invoices "
					"(customer_id, paid, canceled, "
					"posted, doc_type, comments) "
					"VALUES (%s, False, False, False, 'Invoice', '') "
					"RETURNING id", (customer_id,))
	invoice_id = cursor.fetchone()[0]
	cursor.execute("SELECT name FROM contacts WHERE id = %s", (customer_id,))
	name = cursor.fetchone()[0]
	doc_name = make_invoice_name ("Inv", invoice_id, name, datetime.today())
	cursor.execute("UPDATE invoices SET name = %s WHERE id = %s", (doc_name, invoice_id))
	cursor.close()
	return invoice_id

class Item(object):#this is used by py3o library see their example for more info
	pass

class InvoiceGUI:
	def __init__(self, invoice_id = None, date_editable = True):

		self.invoice_id = 0
		self.comment_timeout = None
		self.pending_comment = None
		self.posted = False # whether the invoice was posted when it was loaded
		self.negative_stock_message = None # the shortage the user was told about
		self.loading = False # True while the window is being filled with an existing invoice
		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.window = self.builder.get_object('window')
		user_manual.bind_f1(self.window, "invoice")
		user_manual.bind_f1(self.builder.get_object('document_list_window'),
							"invoice")
		self.edited_renderer_text = 1
		self.qty_renderer_value = 1

		self.populating = False
		self.shipping_addresses = {} # combo id: address, as the box shows it
		self.setting_location = False # True while the location combo is refilled
		self.invoice_store = self.builder.get_object('invoice_store')
		self.location_store = self.builder.get_object('location_store')
		self.document_list_store = self.builder.get_object('document_list_store')
		
		enforce_target = Gtk.TargetEntry.new('text/plain', Gtk.TargetFlags(1), 129)
		self.treeview = self.builder.get_object('invoice_treeview')
		self.treeview.drag_dest_set(Gtk.DestDefaults.ALL, [enforce_target], Gdk.DragAction.COPY)
		self.treeview.connect("drag-data-received", self.on_drag_data_received)
		self.treeview.drag_dest_set_target_list([enforce_target])
		
		self.handler_ids = list()
		for connection in (("contacts_changed", self.populate_customer_store ), 
						   ("products_changed", self.populate_product_store ), 
						   ("invoices_changed", self.show_reload_infobar )):
			handler = broadcaster.connect(connection[0], connection[1])
			self.handler_ids.append(handler)
		self.customer_id = None # the combo ids are text, so it is text once picked
		self.fax_number = None # confirmed before posting, see fax_invoice_activated
		self.fax_customer_id = None # the customer that number was confirmed for
		self.exemption_customer_id = None # customer the exemption combo was filled for
		self.tax_rate_id = '0'
		
		textview = self.builder.get_object('comment_textview')
		spell_check.add_checker_to_widget (textview)
			
		self.customer_store = self.builder.get_object('customer_store')
		self.product_store = self.builder.get_object('product_store')
		self.barcodes_not_found_store = self.builder.get_object('barcodes_not_found_store')
		self.scan_choices = [] # codes on several products, waiting to be asked about
		self.choosing_scan = False # True while one of them is being asked about
		product_completion = self.builder.get_object('product_completion')
		product_completion.set_match_func(self.product_match_func)
		customer_completion = self.builder.get_object('customer_completion')
		customer_completion.set_match_func(self.customer_match_func)

		self.document_type = "Invoice"
		self.populate_location_store ()
		self.populate_customer_store ()
		self.populate_product_store ()
		self.builder.get_object('location_combo').set_active(0)

		self.calendar = DateTimeCalendar(override = not date_editable)
		if date_editable:
			self.calendar.connect('day-selected', self.calendar_day_selected)
			self.calendar.attach (self.builder.get_object('date_entry'))
		self.datetime = datetime.today()

		if invoice_id != None:  # edit an existing invoice; put all the existing items in the liststore
			header = self.load_invoice_header (invoice_id)
			# an already posted invoice keeps the location it took its stock from
			cursor = DB.cursor()
			cursor.execute("SELECT it.location_id FROM inventory_transactions AS it "
								"JOIN invoice_items AS ii ON ii.id = it.invoice_line_id "
								"WHERE ii.invoice_id = %s LIMIT 1", (invoice_id,))
			for row in cursor.fetchall():
				self.builder.get_object('location_combo').set_active_id(str(row[0]))
			cursor.close()
			DB.rollback()
			# the combo is set while there is still no invoice id, so restoring the
			# location cannot make the window rewrite the ledger it just read
			self.invoice_id = invoice_id
			self.apply_invoice_header (header)
			self.show_creation_date ()
			self.set_widgets_sensitive ()
			self.populate_invoice_items(save_totals = False)
			
		self.calendar.set_datetime(self.datetime)

		self.tax = 0
		self.window.show_all()
		self.calculate_totals (save = False)
		
		GLib.idle_add(self.load_settings)

	def load_settings (self):
		cursor = DB.cursor()
		cursor.execute("SELECT column_id, visible FROM settings.invoice_columns")
		for row in cursor.fetchall():
			column_id = row[0]
			visible = row[1]
			self.builder.get_object(column_id).set_visible(visible)
		cursor.execute("SELECT print_direct, email_when_possible FROM settings")
		print_direct, email = cursor.fetchone()
		cursor.close()
		self.builder.get_object('print_directly_menuitem').set_active(print_direct) #set the direct print checkbox
		self.email_when_possible = email
		# through set_email_sensitivity, not set_active: this runs from an idle
		# callback, so it lands after the customer has already been loaded and
		# setting the box directly would tick it again for a customer who has
		# no address to send to
		self.set_email_sensitivity (
						self.builder.get_object('entry_email').get_text())
		DB.rollback()

	def widget_focus_in_event (self, widget, event):
		GLib.idle_add(widget.select_region, 0, -1)

	def populate_location_store (self):
		location_combo = self.builder.get_object('location_combo')
		active_location = location_combo.get_active_id()
		self.setting_location = True # emptying the combo is not a move of the stock
		self.location_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT id, name FROM locations ORDER BY name")
		for row in cursor.fetchall():
			location_id = row[0]
			location_name = row[1]
			self.location_store.append([str(location_id), location_name])
		cursor.close()
		location_combo.set_active_id(active_location)
		self.setting_location = False
		DB.rollback()

	def location_combo_changed (self, combo):
		'''moving a posted invoice to another location moves the stock it took'''
		if self.setting_location == True:
			return # the store is only being refilled, nothing was moved
		self.resync_posted_invoice ()

	def transfer_invoice_activated (self, menuitem):
		if self.invoice_id == 0:
			self.show_error_dialog ("There is no invoice to transfer yet.")
			return
		dialog = self.builder.get_object('transfer_invoice_dialog')
		result = dialog.run()
		dialog.hide()
		if result == Gtk.ResponseType.ACCEPT:
			combo = self.builder.get_object('transfer_customer_combo')
			transfer_customer_id = combo.get_active_id()
			if transfer_customer_id is None:
				return # no customer chosen
			cursor = DB.cursor()
			# the shipping address belongs to the contact being left behind
			cursor.execute("UPDATE invoices SET (customer_id, shipping_address_id) "
								"= (%s, NULL) "
								"WHERE id = %s",
								(transfer_customer_id, self.invoice_id))
			cursor.close()
			DB.commit()
			combo = self.builder.get_object('customer_combo')
			self.loading = True # stay on this invoice, don't look for the new customer's draft
			combo.set_active_id(transfer_customer_id)
			self.loading = False
			self.populate_shipping_address_combo () # the old list is gone
			self.update_invoice_name ("Inv")
			self.populate_document_list ()

	def invoice_transfer_match_selected (self, completion, model, iter):
		transfer_customer_id = model[iter][0]
		combo = self.builder.get_object('transfer_customer_combo')
		combo.set_active_id(transfer_customer_id)

	def barcode_entry_key_pressed (self, entry, event):
		keyname = Gdk.keyval_name(event.keyval)
		if keyname != 'Return' and keyname != "KP_Enter": # enter key(s)
			if event.get_state() & Gdk.ModifierType.CONTROL_MASK:
				# process keypresses with CTRL held down
				entry.delete_selection()
				position = entry.get_position()
				number = re.sub("[^0-9]", "", keyname)
				entry.insert_text(number, position)
				entry.set_position(position + 1)
			return
		state = event.get_state()
		if not state & (Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.CONTROL_MASK):
			return # plain enter is handled by barcode_entry_activate
		barcode = entry.get_text()
		if barcode == "":
			return # blank barcode
		if state & Gdk.ModifierType.SHIFT_MASK: #shift held down
			self.scan_code (barcode, self.take_one_off)
		elif state & Gdk.ModifierType.CONTROL_MASK: #ctrl held down
			selection = self.builder.get_object('invoice_selection')
			model, paths = selection.get_selected_rows()
			if paths == []:
				return # no line to change, so nobody is asked which product
			line_id = model[paths[0]][0]
			self.scan_code (barcode, lambda product_id:
							self.change_line_product (line_id, product_id))
		entry.select_region(0,-1)

	def barcode_entry_activate (self, entry):
		self.check_invoice_id()
		barcode = entry.get_text()
		entry.select_region(0,-1)
		if barcode == "":
			return # blank barcode
		if not self.scan_code (barcode, self.add_scanned_product):
			self.barcode_not_found (barcode)

	def scanned_products (self, code):
		'''(id, name, ext_name, vendors) of each product a scanned code names: the
		product whose barcode it is, or else every product that has it as a
		vendor's order number or barcode. Those are typed by hand, so capitals and
		spaces around them do not count. The vendor join is the one the order
		numbers window shows, so a row hidden there is not found here either.'''
		cursor = DB.cursor()
		cursor.execute("SELECT id, name, ext_name, '' FROM products "
							"WHERE (barcode, deleted) = (%s, False)", (code,))
		products = cursor.fetchall()
		if products == []:
			cursor.execute("SELECT p.id, p.name, p.ext_name, "
								"string_agg(DISTINCT c.name, ', ') "
								"FROM vendor_product_numbers AS vpn "
								"JOIN products AS p ON p.id = vpn.product_id "
								"JOIN contacts AS c ON c.id = vpn.vendor_id "
									"AND c.vendor = True "
								"WHERE (vpn.deleted, p.deleted) = (False, False) "
								"AND trim(%(code)s) != '' "
								"AND lower(trim(%(code)s)) IN "
									"(lower(trim(vpn.vendor_sku)), "
									"lower(trim(vpn.vendor_barcode))) "
								"GROUP BY p.id, p.name, p.ext_name "
								"ORDER BY p.name, p.ext_name", {'code': code})
			products = cursor.fetchall()
		cursor.close()
		DB.rollback()
		return products

	def scan_code (self, code, use_product):
		'''Hand the id of the product a scanned code names to use_product, and
		return False when it names none. A code on several products asks which
		was meant. That question has a scan box of its own so scanning can go on
		while it is open; a code scanned there that needs asking about as well
		waits its turn, and is asked as soon as the open question is answered.'''
		products = self.scanned_products (code)
		if products == []:
			return False
		if len(products) == 1:
			use_product (products[0][0])
			return True
		self.scan_choices.append((code, products, use_product))
		if self.choosing_scan:
			return True # asked once the open question is answered
		self.choosing_scan = True
		try:
			while self.scan_choices != []:
				code, products, use_product = self.scan_choices.pop(0)
				product_id = self.choose_scanned_product (code, products)
				if product_id is not None:
					use_product (product_id)
		finally:
			self.choosing_scan = False
			self.scan_choices.clear() # only left over if one of them raised
		return True

	def choose_scanned_product (self, code, products):
		'''ask which of the products a scanned code meant: its id, or None'''
		store = self.builder.get_object('scan_choice_store')
		store.clear()
		for row in products:
			store.append(list(row))
		self.builder.get_object('scan_choice_label').set_text(
					"%s is on more than one product. Which one did you mean?"
					% code.strip())
		selection = self.builder.get_object('scan_choice_selection')
		selection.select_path(Gtk.TreePath(0))
		entry = self.builder.get_object('scan_choice_entry')
		entry.set_text('')
		entry.grab_focus() # where a scanner's next code has to land
		dialog = self.builder.get_object('scan_choice_dialog')
		response = dialog.run()
		dialog.hide()
		if response != Gtk.ResponseType.OK:
			return None
		model, iter_ = selection.get_selected()
		if iter_ is None:
			return None
		return model[iter_][0]

	def scan_choice_row_activated (self, treeview, path, column):
		self.builder.get_object('scan_choice_dialog').response(Gtk.ResponseType.OK)

	def scan_choice_treeview_key_pressed (self, treeview, event):
		'''A scan typed into the product list would end on Enter and pick the
		highlighted product, so typing there starts a scan in the scan box'''
		if event.get_state() & (Gdk.ModifierType.CONTROL_MASK |
								Gdk.ModifierType.MOD1_MASK):
			return False
		character = Gdk.keyval_to_unicode(event.keyval)
		if character == 0 or not chr(character).isprintable():
			return False # arrows, Enter (13) and the like still work the list
		entry = self.builder.get_object('scan_choice_entry')
		entry.grab_focus_without_selecting()
		entry.set_text(chr(character)) # a new scan replaces the last one
		entry.set_position(-1)
		return True

	def add_scanned_product (self, product_id):
		'''one more of the product, on its existing line if it has one'''
		cursor = DB.cursor()
		cursor.execute("SELECT process_invoice_product(%s, %s)",
							(product_id, self.invoice_id))
		row_id = cursor.fetchone()[0]
		tax_rate_id = self.builder.get_object('tax_exemption_combo').get_active_id()
		cursor.execute("UPDATE invoice_items SET (price, tax_rate_id) = "
						"(customer_product_price(%s, product_id), %s) "
						"WHERE id = %s", 
						(self.customer_id, tax_rate_id, row_id))
		cursor.close()
		DB.commit() # populate_invoice_items rolls back, so save first
		self.populate_invoice_items()
		for row in self.invoice_store:   #select the item we scanned
			if row[0] == row_id:
				treeview = self.builder.get_object('invoice_treeview')
				c = treeview.get_column(0)
				treeview.set_cursor(row.path, c, False)
				break
		self.resync_posted_invoice ()

	def take_one_off (self, product_id):
		'''one fewer on the product's line, a scan's shift+enter'''
		for row in self.invoice_store:
			if row[2] == product_id:
				qty = str(Decimal(row[1]) - 1)
				self.qty_edited (None, row.path, qty) # saves to the database
				break

	def change_line_product (self, line_id, product_id):
		'''a scan's ctrl+enter; found by id, because a scan made while the
		product was being chosen reloads the lines'''
		for row in self.invoice_store:
			if row[0] == line_id:
				self.product_selected (product_id, row.path)
				break

	def barcode_not_found (self, barcode):
		for not_found_row in self.barcodes_not_found_store:
			if not_found_row[2] == barcode:
				not_found_row[1] += 1
				break
		else:
			self.barcodes_not_found_store.append([0, 1, barcode])
		self.builder.get_object('barcode_error_entry').grab_focus()
		barcode_error_dialog = self.builder.get_object('barcode_error_dialog')
		barcode_error_dialog.run()
		barcode_error_dialog.hide()

	def import_time_clock_window(self, widget):
		self.check_invoice_id ()
		from invoice import import_time_clock_entries as itce
		tax_rate_id = self.builder.get_object('tax_exemption_combo').get_active_id()
		self.time_clock_import = itce.ImportGUI(self.window, self.customer_id,
												self.invoice_id, tax_rate_id)

	def on_drag_data_received(self, widget, drag_context, x,y, data,info, time):
		list_ = data.get_text().split(' ')
		if len(list_) != 2:
			raise Exception("invalid drag data received")
			return
		if self.customer_id is None:
			return
		qty, product_id = list_[0], list_[1]
		self.check_invoice_id()
		iter_ = self.invoice_store.append([0, qty, int(product_id), '',
											'', '', '1', '1', '1', '', 
											True, '', False, ''])
		self.check_invoice_item_id (iter_)
		treeview = self.builder.get_object('invoice_treeview')
		c = self.builder.get_object('treeviewcolumn1')
		path = self.invoice_store.get_path(iter_)
		treeview.set_cursor(path, c, True)
		self.product_selected (product_id, path)

	def cancel_activated (self, menuitem):
		self.window.destroy()

	def destroy(self, window):
		self.flush_comment ()
		for handler in self.handler_ids:
			broadcaster.disconnect(handler)

	def focus (self, window, event):
		self.populate_location_store ()

	def treeview_button_release_event (self, treeview, event):
		if event.button == 3:
			selection = self.builder.get_object("invoice_selection")
			model, path = selection.get_selected_rows ()
			cancel_time_import_menuitem = self.builder.get_object("cancel_time_clock_import_menuitem")
			cancel_time_import_menuitem.set_visible(False)
			if path != []:
				line_id = model[path][0]
				cursor = DB.cursor()
				cursor.execute("SELECT id FROM time_clock_entries "
									"WHERE invoice_line_id = %s LIMIT 1",
									(line_id,))
				self.time_clock_entries_ids = cursor.fetchall()
				cursor.close()
				for row in self.time_clock_entries_ids:
					cancel_time_import_menuitem.set_visible(True)
			menu = self.builder.get_object('invoice_item_menu')
			menu.popup_at_pointer()
		DB.rollback()

	def cancel_time_clock_import_activated (self, menuitem):
		cursor = DB.cursor()
		for row in self.time_clock_entries_ids:
			cursor.execute("UPDATE time_clock_entries "
								"SET (invoiced, invoice_line_id) = "
								"(False, NULL) WHERE id = %s", (row[0],))
		cursor.close()
		DB.commit()

	def refresh_price_activated (self, menuitem):
		selection = self.builder.get_object("invoice_selection")
		model, path = selection.get_selected_rows ()
		if path == []:
			return
		self.set_product_price (path)
		self.calculate_totals ()
		self.resync_posted_invoice ()

	def customer_combo_populate_popup (self, entry, menu):
		separator = Gtk.SeparatorMenuItem ()
		separator.show ()
		menu.prepend(separator)
		contact_hub_menu = Gtk.MenuItem.new_with_label("Contact hub")
		contact_hub_menu.connect("activate", self.contact_hub_clicked)
		contact_hub_menu.show()
		menu.prepend(contact_hub_menu)

	def contact_hub_clicked (self, menuitem):
		if self.customer_id is not None:
			import contact_hub
			contact_hub.ContactHubGUI(self.customer_id)

	def product_hub_activated (self, menuitem):
		selection = self.builder.get_object("invoice_selection")
		model, path = selection.get_selected_rows ()
		if path == []:
			return
		product_id = model[path][2]
		import product_hub
		product_hub.ProductHubGUI(product_id)

	def move_up_activated (self, menuitem):
		selection = self.builder.get_object('invoice_selection')
		model, path = selection.get_selected_rows()
		if path == []:
			return
		iter_ = model.get_iter(path)
		iter_prev = model.iter_previous(iter_)
		if iter_prev == None:
			return
		model.swap(iter_, iter_prev)
		self.save_row_ordering()

	def move_down_activated (self, menuitem):
		selection = self.builder.get_object('invoice_selection')
		model, path = selection.get_selected_rows()
		if path == []:
			return
		iter_ = model.get_iter(path)
		iter_next = model.iter_next(iter_)
		if iter_next == None:
			return
		model.swap(iter_, iter_next)
		self.save_row_ordering()

	def save_row_ordering (self):
		cursor = DB.cursor()
		for row_count, row in enumerate (self.invoice_store):
			row_id = row[0]
			cursor.execute("UPDATE invoice_items "
								"SET sort = %s WHERE id = %s",
								(row_count, row_id))
		cursor.close()
		DB.commit()

	def tax_exemption_window (self, widget):
		import customer_tax_exemptions as cte
		cte.CustomerTaxExemptionsGUI(self.window, self.customer_id)
		self.populate_tax_exemption_combo ()

	def product_clicked (self, menuitem):
		import products_overview
		products_overview.ProductsOverviewGUI()

	def document_list_clicked (self, menuitem):
		self.show_document_list_window ()

	def show_document_list_window (self):
		self.populate_document_list ()
		pos = self.window.get_position()
		x, y = pos[0], pos[1]
		x_size = self.window.get_size()[0]
		x = int(x) + int(x_size)
		window = self.builder.get_object('document_list_window')
		window.show_all()
		window.present()
		window.move(x , int(y))

	def populate_document_list (self):
		selection = self.builder.get_object('document_list_selection')
		self.document_list_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT id, name, doc_type, active "
							"FROM invoices "
							"WHERE (customer_id, posted, canceled) = "
							"(%s, False, False)", (self.customer_id,))
		for row in cursor.fetchall():
			self.document_list_store.append (row)
		cursor.close()
		for row in self.document_list_store:
			if row[0] == self.invoice_id:
				selection.select_path(row.path)
		DB.rollback()

	def active_cell_renderer_toggled (self, renderer, path):
		active = self.document_list_store[path][3]
		invoice_id = self.document_list_store[path][0]
		self.document_list_store[path][3] = not active
		cursor = DB.cursor()
		cursor.execute("UPDATE invoices SET active = %s WHERE id = %s",
							(not active, invoice_id))
		cursor.close()
		DB.commit()

	def document_window_delete (self, window, event):
		window.hide()
		return True

	def document_list_row_activated (self, treeview, path, column):
		self.flush_comment ()
		self.invoice_id = self.document_list_store[path][0]
		self.set_fax_number (None) # it was for the invoice being left
		cursor = DB.cursor()
		cursor.execute("SELECT "
								"comments, "
								"COALESCE(dated_for, now()) "
							"FROM invoices WHERE id = %s",
							(self.invoice_id,))
		for row in cursor.fetchall():
			comments = row[0]
			date = row[1]
			self.builder.get_object("comment_buffer").set_text(comments)
			self.calendar.set_date(date)
		cursor.close()
		self.show_creation_date ()
		self.document_type = self.document_list_store[path][2]
		self.populate_shipping_address_combo ()
		self.populate_invoice_items(save_totals = False)
		DB.rollback()

	def update_invoice_name (self, document_prefix):
		cursor = DB.cursor()
		cursor.execute("SELECT name FROM contacts WHERE id = %s", (self.customer_id,))
		name = cursor.fetchone()[0]
		doc_name = make_invoice_name (document_prefix, self.invoice_id, name, self.datetime)
		cursor.execute("UPDATE invoices SET name = %s WHERE id = %s", (doc_name, self.invoice_id))
		cursor.close()
		DB.commit()

	def document_type_edited(self, cell_renderer, path, text):
		self.document_type = text
		self.update_invoice_name (text)
		cursor = DB.cursor()
		cursor.execute("UPDATE invoices SET doc_type = %s "
							"WHERE id = %s", (text, self.invoice_id))
		cursor.close()
		DB.commit()
		self.populate_document_list()
		
	def contacts_window(self, widget):
		import contacts_overview
		contacts_overview.ContactsOverviewGUI()

	def delete_invoice_clicked (self, button):
		selection = self.builder.get_object('document_list_selection')
		model, path = selection.get_selected_rows()
		if path == []:
			return # no document selected
		invoice_id = model[path][0]
		cursor = DB.cursor()
		cursor.execute("SELECT posted FROM invoices WHERE id = %s", (invoice_id,))
		posted = cursor.fetchone()[0]
		cursor.close()
		DB.rollback()
		if posted:
			self.show_error_dialog ("A posted invoice can not be deleted here.")
			return
		dialog = Gtk.MessageDialog(	message_type = Gtk.MessageType.QUESTION,
									buttons = Gtk.ButtonsType.YES_NO)
		dialog.set_transient_for(self.window)
		dialog.set_markup ("Delete the selected document?")
		result = dialog.run()
		dialog.destroy()
		if result != Gtk.ResponseType.YES:
			return
		cursor = DB.cursor()
		cursor.execute("UPDATE invoices SET canceled = True "
							"WHERE id = %s", (invoice_id,))
		cursor.close()
		DB.commit()
		if invoice_id == self.invoice_id:
			self.clear_invoice () # also refreshes the document list
		else:
			self.populate_document_list ()

	def new_invoice_clicked (self, button):
		self.clear_invoice ()

	def clear_invoice (self):
		'''leave the current invoice and show a blank one for the same customer'''
		self.flush_comment ()
		self.loading = True # don't write the cleared comments to the old invoice
		self.builder.get_object('comment_buffer').set_text('')
		self.loading = False
		self.invoice_id = 0
		self.set_fax_number (None) # it was for the invoice being left
		self.show_creation_date ()
		self.negative_stock_message = None
		self.document_type = "Invoice"
		self.datetime = datetime.today()
		self.calendar.set_today()
		self.invoice_store.clear()
		self.populate_shipping_address_combo () # back to this customer's default
		self.calculate_totals ()
		self.populate_document_list ()

	def comment_textbuffer_changed (self, buf):
		if self.loading:
			return
		start = buf.get_start_iter()
		end = buf.get_end_iter()
		comment = buf.get_text(start, end, True)
		# remember which invoice it was typed for, the window may move on first
		self.pending_comment = (self.invoice_id, comment)
		if self.comment_timeout is not None:
			GLib.source_remove(self.comment_timeout)
		self.comment_timeout = GLib.timeout_add(500, self.save_pending_comment)

	def save_pending_comment (self):
		self.comment_timeout = None
		if self.pending_comment is not None:
			invoice_id, comment = self.pending_comment
			self.pending_comment = None
			if invoice_id != 0: # check_invoice_id saves comments typed before the invoice existed
				cursor = DB.cursor()
				cursor.execute("UPDATE invoices SET comments = %s WHERE id = %s",
															(comment, invoice_id))
				cursor.close()
				DB.commit()
		return False

	def flush_comment (self):
		'''save a comment still waiting for its typing pause'''
		if self.comment_timeout is not None:
			GLib.source_remove(self.comment_timeout)
		self.save_pending_comment ()

	def invoice_has_items (self):
		if self.invoice_id == 0 or len(self.invoice_store) == 0:
			self.show_error_dialog ("Add at least one item to the invoice first.")
			return False
		return True

	def invoice_has_date (self):
		'''the menu leaves what was typed in the date entry unread, and a date that
		can not be used leaves the invoice without one'''
		self.calendar.accept_typed ()
		if self.datetime == None:
			self.show_error_dialog (self.calendar.problem or
									"Choose a date for the invoice first.")
			return False
		return True

	def live_comment (self):
		'''the comment as it is typed, not as invoices.comments has it: the save
		waits on a 500ms typing pause, so the column can be a sentence behind'''
		buf = self.builder.get_object('comment_buffer')
		start = buf.get_start_iter()
		end = buf.get_end_iter()
		return buf.get_text(start, end, True)

	def create_invoice_document (self):
		'''a fresh pdf of what is on screen, so nothing printed can be stale'''
		comment = self.live_comment ()
		return invoice_create.Setup(self.invoice_store, 
									self.customer_id, 
									comment, 
									self.datetime, 
									self.invoice_id, 
									self, 
									self.document_type)

	def view_invoice(self, widget):
		if not self.invoice_has_items () or not self.invoice_has_date ():
			return
		self.create_invoice_document ().view()

	def packing_list_activated (self, menuitem):
		'''a pick sheet of what is on screen. Nothing here stamps date_printed
		or touches the invoice's totals, see invoice.packing_list'''
		if not self.invoice_has_items () or not self.invoice_has_date ():
			return
		from invoice import packing_list
		packing_list.Setup (self.invoice_store, self.invoice_id,
							self.datetime, self.live_comment ()).view ()

	def post_invoice(self, widget):
		if not self.invoice_has_items () or not self.invoice_has_date ():
			return
		location_id = self.builder.get_object('location_combo').get_active_id()
		if location_id is None:
			self.show_error_dialog ("Select a location to take the stock from first.")
			return
		from inventory import inventorying
		message = inventorying.fractional_quantity_message (self.invoice_store)
		DB.rollback()
		if message != None:
			self.show_error_dialog (message)
			return
		message = inventorying.negative_stock_message (self.invoice_store, location_id)
		DB.rollback()
		if message != None and not self.confirm_negative_stock (message):
			return
		self.flush_comment ()
		self.calculate_totals () # posting copies the saved total to amount due
		invoice = self.create_invoice_document ()
		# the print dialog is where the user can choose not to post, so it comes first
		if self.builder.get_object('print_directly_menuitem').get_active() == True:
			result = invoice.print_directly(self.window)
		else:
			result = invoice.print_dialog(self.window)
		if result == "user canceled":
			DB.rollback()
			return # "Cancel printing and posting" was checked
		try:
			# the stock moves before the ledger does, so that the sale rows exist
			# for post_invoice_cogs to relieve inventory from. The cash based and
			# back posted paths already satisfy this, their rows were written here
			from inventory import inventorying
			inventorying.sell(self.invoice_store, location_id, 
								self.customer_id, self.datetime)
			invoice.post()
			DB.commit()
		except Exception as e:
			DB.rollback()
			log.exception("the invoice was not posted")
			self.show_error_dialog ("The invoice was not posted:\n%s" % 
									GLib.markup_escape_text(str(e)))
			return
		if self.fax_number:
			invoice.fax(self.window, self.fax_number) # only after it is saved
		if self.builder.get_object('email_invoice_menuitem').get_active() == True:
			self.email_posted_invoice (invoice) # only after it is saved
		self.window.destroy()

	def email_posted_invoice (self, invoice):
		'''Open a message for the invoice that was just posted, with the
		invoice attached, for the user to look over and send.

		Nothing leaves on its own. What gets written to a customer is theirs
		to word, and the wording that belongs on one invoice does not belong
		on the next - a short note about a part being back-ordered, or that
		this one supersedes the last. An invoice posted to the wrong contact
		can still be caught here too, before anything has gone out.

		The attachment is read back out of invoices.pdf_data rather than taken
		off the path invoice_create wrote it to. That path is keyed on the
		invoice name, so two windows open on the same customer write the same
		file and the second overwrites the first; the column cannot be the
		wrong invoice, and it is the copy that was archived.'''
		import email_window, emailing
		email = self.builder.get_object('entry_email').get_text().strip()
		if not emailing.valid_address(email):
			return False
		cursor = DB.cursor()
		cursor.execute("SELECT c.name, i.name, i.pdf_data FROM invoices AS i "
							"JOIN contacts AS c ON c.id = i.customer_id "
							"WHERE i.id = %s", (self.invoice_id,))
		row = cursor.fetchone()
		cursor.close()
		DB.rollback()
		if row == None:
			return False
		customer_name, invoice_name, pdf_data = row
		if pdf_data == None:
			return False
		total = invoice.total
		total = '${:.2f}'.format(float(total)) if total is not None else ''
		name = invoice_name or str(self.invoice_id)
		cursor = DB.cursor()
		cursor.execute("SELECT name FROM company_info")
		company = cursor.fetchone()
		cursor.close()
		DB.rollback()
		# the wording is settings.email_messages, edited in Settings, Mail
		# accounts, Invoice message - not written here, where only changing
		# the source could change it and every customer got the same four
		# lines whatever this business's terms or sign-off actually are
		subject, body = emailing.filled_message('invoice',
						{'customer': customer_name, 'invoice': name,
							'total': total,
							'company': company[0] if company else ''})
		email_window.EmailGUI(contact_id = self.customer_id, to = email,
						subject = subject, body = body,
						attachments = [("%s.pdf" % name, bytes(pdf_data))],
						links = [('invoice_id', self.invoice_id)])
		return True

	def fax_invoice_activated (self, menuitem):
		'''the number is settled here, while the invoice can still be checked
		against it, and posting faxes to it without asking again. Opened again,
		it changes the number or takes the fax back'''
		import faxing
		if not faxing.queue_available():
			faxing.show_message(self.window, Gtk.MessageType.ERROR,
								faxing.missing_queue_message())
			return
		cursor = DB.cursor()
		cursor.execute("SELECT name, fax FROM contacts WHERE id = %s",
						(self.customer_id,))
		name, fax = cursor.fetchone()
		cursor.close()
		DB.rollback()
		dialog = faxing.FaxDialog(self.window, name, fax,
									number = self.fax_number,
									send_label = "Fax when posted",
									can_stop = self.fax_number is not None)
		number = dialog.get_number()
		if number == '':
			self.set_fax_number (None)
		elif number is not None:
			self.set_fax_number (number)

	def set_fax_number (self, number):
		'''None for no fax. The number belongs to the customer it was confirmed
		for, so every way of leaving that customer or this invoice clears it'''
		import faxing
		self.fax_number = number
		self.fax_customer_id = self.customer_id if number else None
		menuitem = self.builder.get_object('fax_invoice_menuitem')
		if number:
			menuitem.set_label("Fax invoice to %s..." % faxing.display(number))
		else:
			menuitem.set_label("Fax invoice...")

	def resync_posted_invoice (self):
		'''a posted invoice can still be edited and every change is saved as it is
		typed, so each handler that changes a line has to follow its change into the
		inventory ledger and into the general ledger both. The invoice is read back
		from the database, so a draft is left alone no matter which invoice this
		window thinks it is holding'''
		if self.invoice_id == 0:
			return # nothing is saved yet, there is nothing to follow
		location_id = self.builder.get_object('location_combo').get_active_id()
		from inventory import inventorying
		try:
			# the stock moves before the ledger does, the order post_invoice uses: the
			# sale rows have to be final before the cost entries are rewritten from
			# them. The two share the one commit below, a transaction published between
			# them would carry a receivable with no revenue under it
			inventorying.resync_invoice_inventory (self.invoice_id, location_id)
			transactor.resync_invoice_accounts (self.invoice_id)
			DB.commit()
		except Exception as e:
			DB.rollback() # an aborted transaction would poison every later query
			log.exception("the invoice was not updated")
			self.show_error_dialog ("The invoice was not updated:\n%s" %
									GLib.markup_escape_text(str(e)))
			return
		# only now that the ledger is rewritten does every row this invoice owns
		# belong to a line that is still on screen, which is what the check assumes
		message = inventorying.negative_stock_message (self.invoice_store,
														location_id)
		DB.rollback()
		if message != None and message != self.negative_stock_message:
			self.show_negative_stock_warning (message) # a new shortage, not the same one
		self.negative_stock_message = message

	def show_negative_stock_warning (self, message):
		'''the edit is already saved, so this only tells the user'''
		dialog = Gtk.MessageDialog(	message_type = Gtk.MessageType.WARNING,
									buttons = Gtk.ButtonsType.CLOSE)
		dialog.set_transient_for(self.window)
		dialog.set_markup ("This change takes stock below zero:\n\n%s\n\n"
							"The stock count may be off." %
							GLib.markup_escape_text(message))
		dialog.run()
		dialog.destroy()

	def populate_invoice_items (self, save_totals = True):
		self.invoice_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT ili.id, qty, product_id, products.name, "
							"ext_name, remark, price::text, tax::text, ext_price::text, "
							"ili.tax_rate_id, COALESCE(tax_letter, ''), "
							"products.invoice_serial_numbers, "
							"COALESCE(NULLIF(u.abbreviation, ''), u.name) "
							"FROM invoice_items AS ili "
							"JOIN products ON products.id = ili.product_id "
							"JOIN units AS u ON u.id = products.unit "
							"LEFT JOIN tax_rates "
							"ON tax_rates.id = ili.tax_rate_id "
							"WHERE (invoice_id, canceled) = (%s, False) "
							"ORDER BY ili.sort, ili.id", (self.invoice_id,))
		for row in cursor.fetchall():
			id = row[0]
			qty = row[1]
			product_id = row[2]
			product_name = row[3]
			ext_name = row[4]
			remark = row[5]
			price = row[6]
			tax = row[7]
			ext_price = row[8]
			tax_rate_id = str(row[9])
			tax_letter = row[10]
			serial_number = row[11]
			unit = row[12]
			if serial_number == True:
				self.builder.get_object('serial_column').set_visible(True)
				qty = int(qty)
			self.invoice_store.append([id, str(qty), product_id, product_name, 
										ext_name, remark, price, tax, 
										ext_price, tax_rate_id, False,
										tax_letter, serial_number, unit])
		cursor.close()
		self.check_serial_numbers()
		self.calculate_totals(save = save_totals)
		DB.rollback()

	def tax_exemption_combo_changed(self, combo):
		'''if tax_rate_id = 0, trigger will use default tax rate'''
		if self.populating == True:
			return
		self.tax_rate_id = combo.get_active_id()
		cursor = DB.cursor()
		cursor.execute("UPDATE invoice_items SET tax_rate_id = %s "
							"WHERE invoice_id = %s",
							(self.tax_rate_id, self.invoice_id))
		cursor.close()
		DB.commit()
		self.populate_invoice_items ()
		self.calculate_totals ()
		self.resync_posted_invoice ()

	################## start customer

	def populate_customer_store (self, m=None, i=None):
		self.customer_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT "
								"id::text, "
								"name, "
								"ext_name "
							"FROM contacts "
							"WHERE (deleted, customer) = "
							"(False, True) ORDER BY name")
		for row in cursor.fetchall():
			self.customer_store.append(row)
		cursor.close()
		DB.rollback()
		
	def customer_match_selected(self, completion, model, iter):
		self.customer_id = model[iter][0]
		self.customer_selected (self.customer_id)

	def customer_match_func(self, completion, key, iter_):
		split_search_text = key.split()
		for text in split_search_text:
			if text not in self.customer_store[iter_][1].lower():
				return False
		return True

	def customer_combobox_changed(self, widget, toggle_button=None): #updates the customer
		customer_id = widget.get_active_id()
		if customer_id != None:
			self.customer_id = customer_id
			self.customer_selected (self.customer_id)

	def populate_tax_exemption_combo (self):
		'''a new customer gets their own exemption, the same customer keeps the 
		selection. Existing lines are not touched, only new lines use the choice'''
		self.populating = True
		exemption_combo = self.builder.get_object('tax_exemption_combo')
		active = exemption_combo.get_active_id()
		exemption_combo.remove_all()
		exemption_combo.append('0', "No exemption")
		final_id = '0'
		ids = ['0']
		cursor = DB.cursor()
		cursor.execute("SELECT tax_rates.id, tax_rates.name FROM "
							"customer_tax_exemptions "
							"JOIN tax_rates "
							"ON customer_tax_exemptions.tax_rate_id = "
							"tax_rates.id "
							"WHERE customer_tax_exemptions.customer_id = (%s) "
							# the last is chosen: the newest, as posting a job or
							# a document picks
							"ORDER BY customer_tax_exemptions.id",
							(self.customer_id,))
		for row in cursor.fetchall():
			exemption_combo.append(str(row[0]), row[1])
			ids.append(str(row[0]))
			final_id = str(row[0])
		cursor.close()
		DB.rollback()
		if self.exemption_customer_id == self.customer_id and active in ids:
			choice = active
		else:
			choice = final_id
		self.exemption_customer_id = self.customer_id
		exemption_combo.set_active_id(choice)
		self.tax_rate_id = choice
		self.populating = False

	def populate_shipping_address_combo (self):
		self.populating = True
		combo = self.builder.get_object('comboboxtext_shipping')
		combo.remove_all()
		combo.append('0', "Billing address")
		self.shipping_addresses = {'0': ''} # the billing box already shows it
		selected_id = None
		cursor = DB.cursor()
		if self.invoice_id != 0:
			cursor.execute("SELECT shipping_address_id FROM invoices "
								"WHERE id = %s", (self.invoice_id,))
			row = cursor.fetchone()
			if row and row[0] != None:
				selected_id = str(row[0])
		# an address retired since still belongs on this invoice, the printed
		# Ship To block does not filter sa.deleted either
		cursor.execute("SELECT id, description, address, city, state, zip "
							"FROM contact_shipping_addresses "
							"WHERE contact_id = %s "
								"AND (deleted = False OR id::text = %s) "
							"ORDER BY standard DESC, description",
							(self.customer_id, selected_id))
		default_id = '0'
		first = True
		for row in cursor.fetchall():
			address_id = str(row[0])
			combo.append(address_id, row[1])
			self.shipping_addresses[address_id] = "{}\n{}, {} {}".format(
													row[2], row[3], row[4], row[5])
			if first:
				default_id = address_id
				first = False
		cursor.close()
		DB.rollback()
		if selected_id not in self.shipping_addresses:
			selected_id = None # it belongs to a contact this invoice has left
		combo.set_active_id(selected_id if selected_id != None else default_id)
		self.populating = False
		self.show_shipping_address ()

	def show_shipping_address (self):
		'''the box follows the combo; "Billing address" leaves it blank, the
		billing box beside it is already showing that address'''
		combo = self.builder.get_object('comboboxtext_shipping')
		address = self.shipping_addresses.get(combo.get_active_id(), '')
		self.builder.get_object('shipping_address_box').get_buffer().set_text(
																			address)

	def shipping_address_combo_changed (self, combo):
		if self.populating == True:
			return # only being refilled, populate_ sets the box itself
		self.show_shipping_address () # never between the UPDATE and the commit
		shipping_address_id = combo.get_active_id()
		if shipping_address_id == '0':
			shipping_address_id = None
		if self.invoice_id == 0:
			return #nothing to persist yet; applied when the invoice row is created
		cursor = DB.cursor()
		cursor.execute("UPDATE invoices SET shipping_address_id = %s "
							"WHERE id = %s",
							(shipping_address_id, self.invoice_id))
		cursor.close()
		DB.commit()

	def customer_selected(self, name_id):
		self.flush_comment ()
		if self.fax_number and str(name_id) != str(self.fax_customer_id):
			self.set_fax_number (None) # it was the last customer's fax
		cursor = DB.cursor()
		cursor.execute("SELECT address, phone, city, state, zip, email "
							"FROM contacts WHERE id = (%s)",(name_id,))
		for row in cursor.fetchall() :
			address, phone, city, state, zip_code, email = row
			self.builder.get_object('phone_entry').set_text(phone)
			self.builder.get_object('entry_email').set_text(email or '')
			self.set_email_sensitivity (email or '')
			formatted_address = "{}\n{}, {} {}".format(
				address, city, state, zip_code)
			self.builder.get_object('address_box').get_buffer().set_text(
				formatted_address)
		cursor.execute("SELECT "
							"(( SELECT COALESCE(SUM(amount_due), 0.00) "
							"FROM invoices "
							"WHERE (canceled, posted, customer_id) = "
							"(False, True, %s)) - "
							"(( SELECT COALESCE(SUM(amount - discount_cash_back), 0.00) "
							"FROM payments_incoming "
							"WHERE (customer_id, misc_income) = "
							"(%s, False)) + "
							"( SELECT COALESCE(SUM(amount_owed), 0.00) "
							"FROM credit_memos "
							"WHERE (customer_id, posted) = "
							"(%s, True)) ))::money",
							(name_id, name_id, name_id))
		for row in cursor.fetchall():
			self.builder.get_object('entry_unpaid').set_text(row[0])
		self.populate_tax_exemption_combo ()
		self.set_widgets_sensitive ()
		if self.loading: # the invoice is already known, don't look for a draft
			cursor.close()
			DB.rollback()
			return
		cursor.execute("SELECT id, comments, doc_type FROM invoices "
							"WHERE (customer_id, posted, canceled) = "
							"(%s, False, False) ",
							(name_id,))
		tupl = cursor.fetchall()
		if len(tupl) > 1:
			self.invoice_id = 0
			self.document_type = "Invoice"
			self.show_document_list_window ()
			self.builder.get_object("comment_buffer").set_text('')
		elif len(tupl) == 1:
			self.invoice_id = tupl[0][0]
			comments = tupl[0][1]
			self.document_type = tupl[0][2] or "Invoice"
			self.builder.get_object("comment_buffer").set_text(comments or '')
		else:
			self.invoice_id = 0
			self.document_type = "Invoice"
			self.builder.get_object("comment_buffer").set_text('')
		self.populate_shipping_address_combo ()
		self.populate_invoice_items(save_totals = False)
		cursor.execute("SELECT dated_for FROM invoices WHERE id = %s "
							"AND dated_for IS NOT NULL", (self.invoice_id,))
		for row in cursor.fetchall():
			date = row[0]
			self.calendar.set_date(date)
			break
		else:
			self.calendar.set_today()
		cursor.close()
		DB.rollback()
		self.show_creation_date ()

	def set_email_sensitivity (self, email):
		'''Only offer to email the invoice when there is an address to email
		it to. contacts.email is '' when nobody filled it in, never null, and
		the send used to be skipped silently after the invoice had already
		posted - so nobody found out until the customer asked where it was.
		The menu item goes back to what the setting asks for as soon as a
		customer with an address is chosen.'''
		import emailing
		menuitem = self.builder.get_object('email_invoice_menuitem')
		usable = emailing.valid_address(email)
		menuitem.set_sensitive(usable)
		menuitem.set_active(usable and getattr(self, 'email_when_possible', False))
		menuitem.set_tooltip_text(None if usable else
									"This customer has no email address")

	def email_button_clicked (self, button):
		"a message to this customer with nothing of the invoice attached"
		import email_window
		email_window.EmailGUI(contact_id = self.customer_id,
						to = self.builder.get_object('entry_email').get_text())

	################## start qty

	def whole_quantity_required (self, path):
		'''inventory is counted in whole units, so a fraction of a tracked product
		would be truncated into the ledger. Serial numbered products are counted one
		by one whether they are tracked or not'''
		if self.invoice_store[path][12] == True:
			return True
		cursor = DB.cursor()
		cursor.execute("SELECT inventory_enabled FROM products WHERE id = %s",
						(self.invoice_store[path][2],))
		inventory_enabled = cursor.fetchone()[0]
		cursor.close()
		DB.rollback()
		return inventory_enabled

	def whole_quantity_message (self, path, text, qty):
		'''returns a message when the quantity is a fraction, or None. It names
		what was typed, which may be a sum like 3/2'''
		if qty != qty.to_integral_value():
			return ("'%s' is counted in whole units, so its quantity cannot be %s"
					% (self.invoice_store[path][3], text))
		return None

	def qty_edited(self, widget, path, text):
		try:
			qty = calculator.evaluate (text) # a sum like 2x12 is its result
		except ValueError as e:
			self.show_error_dialog (GLib.markup_escape_text(str(e)))
			return False
		# read before check_invoice_item_id, the lookup ends in a rollback
		whole_only = self.whole_quantity_required (path)
		if whole_only:
			message = self.whole_quantity_message (path, text, qty)
			if message != None:
				self.show_error_dialog (GLib.markup_escape_text(message))
				return False
			qty = int(qty) # only whole numbers for inventory
		iter_ = self.invoice_store.get_iter (path)
		self.check_invoice_item_id (iter_)
		line_id = self.invoice_store[iter_][0]
		cursor = DB.cursor()
		try:
			cursor.execute("UPDATE invoice_items SET qty = %s "
								"WHERE id = %s;"
								"SELECT qty::text, price::text, "
									"ext_price::text, tax::text "
								"FROM invoice_items WHERE id = %s",
								(qty, line_id, line_id))
			DB.commit()
		except psycopg2.DataError as e:
			self.show_error_dialog (str(e))
			cursor.close()
			DB.rollback()
			return
		for row in cursor.fetchall():
			qty = row[0]
			price = row[1]
			ext_price = row[2]
			tax = row[3]
			if whole_only:
				qty = qty.split('.')[0] # only whole numbers for inventory
			self.invoice_store[iter_][1] = qty
			self.invoice_store[iter_][6] = price
			self.invoice_store[iter_][7] = tax
			self.invoice_store[iter_][8] = ext_price
		cursor.close()
		self.check_serial_numbers ()
		self.calculate_totals ()
		self.resync_posted_invoice ()

	################## start remark

	def remark_edited(self, widget, path, text):
		iter_ = self.invoice_store.get_iter(path)
		self.invoice_store[iter_][5] = text
		line_id = self.invoice_store[iter_][0]
		cursor = DB.cursor()
		cursor.execute("UPDATE invoice_items SET remark = %s "
							"WHERE id = %s", (text, line_id))
		cursor.close()
		DB.commit()

	################## start price
		
	def price_edited(self, widget, path, text):
		iter_ = self.invoice_store.get_iter(path)
		line_id = self.invoice_store[iter_][0]
		cursor = DB.cursor()
		try:
			cursor.execute("UPDATE invoice_items SET price = %s "
								"WHERE id = %s;"
								"SELECT price::text, ext_price::text, tax::text "
								"FROM invoice_items WHERE id = %s",
								(text, line_id, line_id))
			DB.commit()
		except psycopg2.DataError as e:
			self.show_error_dialog (str(e))
			cursor.close()
			DB.rollback()
			return
		for row in cursor.fetchall():
			price = row[0]
			ext_price = row[1]
			tax = row[2]
			self.invoice_store[iter_][6] = price
			self.invoice_store[iter_][7] = tax
			self.invoice_store[iter_][8] = ext_price
		cursor.close()
		self.calculate_totals()
		self.resync_posted_invoice ()

	################## end price
	
	def product_match_func(self, completion, key, tree_iter):
		split_search_text = key.split()
		for text in split_search_text:
			if text not in self.product_store[tree_iter][1].lower():
				return False
		return True

	def product_match_selected(self, completion, model, iter_):
		product_id = self.product_store[iter_][0]
		selection = self.builder.get_object('invoice_selection')
		model, path = selection.get_selected_rows()
		self.product_selected (product_id, path)
		return gui_utils.entry_gone(completion)

	def product_renderer_started (self, renderer, combo, path):
		completion = self.builder.get_object('product_completion')
		entry = combo.get_child()
		entry.set_completion(completion)
		
	def product_renderer_changed (self, widget, path, iter_):
		product_id = self.product_store[iter_][0]
		self.product_selected (product_id, path)

	def product_selected (self, product_id, path):
		invoice_line_id = self.invoice_store[path][0]
		cursor = DB.cursor()
		cursor.execute("UPDATE serial_numbers "
							"SET invoice_item_id = NULL "
							"WHERE invoice_item_id = %s",
							(invoice_line_id,))
		cursor.execute("SELECT products.name, ext_name, "
							"invoice_serial_numbers, "
							"COALESCE(NULLIF(u.abbreviation, ''), u.name) "
							"FROM products "
							"JOIN units AS u ON u.id = products.unit "
							"WHERE products.id = %s", (product_id,))
		# the exemption id (or 0); the database trigger swaps in the new 
		# product's own tax rate when no exemption applies to it
		tax_rate_id = self.builder.get_object('tax_exemption_combo').get_active_id()
		for row in cursor.fetchall ():
			product_name = row[0]
			ext_name = row[1]
			serial_number = row[2]
			unit = row[3]
			iter_ = self.invoice_store.get_iter(path)
			if serial_number == True:
				self.builder.get_object('serial_column').set_visible(True)
				#allow only whole numbers for inventory
				qty = self.invoice_store[iter_][1].split('.')[0] 
				self.invoice_store[iter_][1] = qty
			self.invoice_store[iter_][2] = int(product_id)
			self.invoice_store[iter_][3] = product_name
			self.invoice_store[iter_][4] = ext_name
			self.invoice_store[iter_][10] = False
			self.invoice_store[iter_][12] = serial_number
			self.invoice_store[iter_][13] = unit
			self.set_product_price (iter_)
			line_id = self.invoice_store[iter_][0]
			cursor.execute("UPDATE invoice_items "
								"SET (product_id, tax_rate_id) = "
								"(%s, %s) WHERE id = %s;"
								"SELECT ili.price::text, ili.tax::text, "
									"ili.ext_price::text, ili.tax_rate_id, "
									"COALESCE(tax_rates.tax_letter, '') "
								"FROM invoice_items AS ili "
								"LEFT JOIN tax_rates "
									"ON tax_rates.id = ili.tax_rate_id "
								"WHERE ili.id = %s",
								(product_id, tax_rate_id, line_id, line_id))
			for row in cursor.fetchall():
				price = row[0]
				tax = row[1]
				ext_price = row[2]
				self.invoice_store[iter_][6] = price
				self.invoice_store[iter_][7] = tax
				self.invoice_store[iter_][8] = ext_price
				self.invoice_store[iter_][9] = str(row[3]) # trigger may change it
				self.invoice_store[iter_][11] = row[4]
			DB.commit()
			self.set_serial_number_box_state(serial_number)
			break
		else: # product not found, leave the line as it was
			cursor.close()
			DB.rollback()
			return
		cursor.close()
		self.check_serial_numbers ()
		self.populate_serial_numbers ()
		self.calculate_totals()
		# retrieve path again after all sorting has happened for the updates
		path = self.invoice_store.get_path(iter_)
		treeview = self.builder.get_object('invoice_treeview')
		c = self.builder.get_object('treeviewcolumn3')
		treeview.set_cursor(path, c, True)
		self.resync_posted_invoice ()

	def populate_serial_numbers (self):
		serial_number_store = self.builder.get_object('serial_number_store')
		serial_number_store.clear()
		selection = self.builder.get_object('invoice_selection')
		model, path = selection.get_selected_rows()
		if path == []:
			return # no row selected
		invoice_line_id = model[path][0]
		product_id = model[path][2]
		product_name = model[path][3]
		cursor = DB.cursor()
		cursor.execute("SELECT id, serial_number FROM serial_numbers "
							"WHERE invoice_item_id = %s",
							(invoice_line_id,))
		for row in cursor.fetchall():
			id_ = row[0]
			serial_number = row[1]
			serial_number_store.append([product_id, invoice_line_id, product_name, serial_number, id_])
		cursor.close()
		DB.rollback()

	def check_serial_numbers (self):
		mismatch = False
		box = self.builder.get_object('serial_number_box')
		cursor = DB.cursor()
		for row in self.invoice_store:
			if row[12] == True:
				box.set_visible(True)
				invoice_line_id = row[0]
				qty = int(row[1].split('.')[0]) # only whole numbers for serial numbers
				product_id = row[2]
				product_name = row[3]
				cursor.execute("SELECT COUNT(id) FROM serial_numbers "
									"WHERE invoice_item_id = %s",
									(invoice_line_id,))
				ser_qty = cursor.fetchone()[0]
				if qty != ser_qty:
					mismatch = True
					break
		cursor.close()
		button = self.builder.get_object('post_button')
		if mismatch == True:
			button.set_label('Qty/serial number mismatch')
			button.set_sensitive(False)
		else:
			button.set_label('Post invoice')
			button.set_sensitive(True)
		DB.rollback()

	def invoice_item_row_activated (self, treeview, path, column):
		store = treeview.get_model()
		invoice_item_id = store[path][0]
		if invoice_item_id == 0:
			return # no valid invoice item yet
		enforce_serial_numbers = store[path][12]
		self.set_serial_number_box_state(enforce_serial_numbers)
		product_id = store[path][2]
		self.check_serial_numbers()
		self.populate_serial_numbers ()

	def set_serial_number_box_state (self, sensitive):
		box = self.builder.get_object('serial_number_box')
		box.set_sensitive(sensitive)

	def serial_number_entry_activated (self, entry):
		serial_number = entry.get_text()
		item_selection = self.builder.get_object('invoice_selection')
		model, path = item_selection.get_selected_rows()
		if path == []:
			self.show_error_dialog ("No invoice item selected!")
			return # no invoice item selected
		invoice_line_id = model[path][0]
		product_id = model[path][2]
		cursor = DB.cursor()
		cursor.execute("SELECT c.name, i.id FROM serial_numbers AS sn "
							"JOIN invoice_items AS ili "
							"ON ili.id = sn.invoice_item_id "
							"JOIN invoices AS i ON i.id = ili.invoice_id "
							"JOIN contacts AS c ON c.id = i.customer_id "
							"WHERE (sn.product_id, sn.serial_number) = (%s, %s) ",
							(product_id, serial_number))
		for row in cursor.fetchall():
			customer_name = row[0]
			invoice_number = row[1]
			error = "Serial number %s is in use on invoice number %s, "\
			"customer name %s.\n Most likely you entered the serial number "\
			"twice or maybe the serial number\n got entered wrong now, or "\
			"sometime before today."\
			%(serial_number, invoice_number, customer_name)
			self.show_error_dialog(error)
			cursor.close()
			return  # serial number is in use
		cursor.execute("UPDATE serial_numbers "
							"SET invoice_item_id = %s "
							"WHERE (product_id, serial_number) = (%s, %s) "
							"AND invoice_item_id IS NULL RETURNING id",
							(invoice_line_id, product_id, serial_number ))
		for row in cursor.fetchall():
			product_serial_number_id = row[0]
			break
		else:
			error = ("That serial number was not found in the system.\n "
			"This means it was not manufactured or received yet.\n "
			"If you want to add it manually, you can go to\n "
			"General>Serial Numbers on the main window.")
			self.show_error_dialog(error)
			cursor.close()
			return  # no serial number found in the system
		cursor.close()
		DB.commit()
		self.check_serial_numbers ()
		self.populate_serial_numbers ()
		entry.select_region(0, -1)
		entry.grab_focus()

	def confirm_negative_stock (self, message):
		dialog = Gtk.MessageDialog(	message_type = Gtk.MessageType.WARNING,
									buttons = Gtk.ButtonsType.YES_NO)
		dialog.set_transient_for(self.window)
		dialog.set_markup ("This sale takes stock below zero:\n\n%s\n\n"
							"The stock count may be off. Post anyway?" %
							GLib.markup_escape_text(message))
		result = dialog.run()
		dialog.destroy()
		return result == Gtk.ResponseType.YES

	def show_error_dialog (self, error):
		dialog = Gtk.MessageDialog(	message_type = Gtk.MessageType.ERROR,
									buttons = Gtk.ButtonsType.CLOSE)
		dialog.set_transient_for(self.window)
		dialog.set_markup (error)
		dialog.run()
		dialog.destroy()

	def serial_number_treeview_row_activated (self, treeview, path, column):
		entry = self.builder.get_object('serial_number_entry')
		entry.select_region(0, -1)
		entry.grab_focus()

	def remove_serial_number_clicked (self, button):
		selection = self.builder.get_object('serial_number_selection')
		model, path = selection.get_selected_rows()
		if path != []:
			product_serial_number_id = model[path][4]
			cursor = DB.cursor()
			cursor.execute("UPDATE serial_numbers "
								"SET invoice_item_id = NULL "
								"WHERE id = %s", (product_serial_number_id,))
			cursor.close()
			DB.commit()
		self.check_serial_numbers ()
		self.populate_serial_numbers ()

	def populate_product_store(self, m=None, i=None):
		self.product_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT id::text, name || '{' || ext_name || '}' "
							"FROM products "
							"WHERE (deleted, sellable) = (False, True) "
							"ORDER BY name")
		for row in cursor.fetchall():
			self.product_store.append(row)
		cursor.close()
		DB.rollback()

	def set_product_price (self, iter_):
		product_id = self.invoice_store[iter_][2]
		price = get_customer_product_price (self.customer_id, product_id)
		line_id = self.invoice_store[iter_][0]
		cursor = DB.cursor()
		# the trigger works out ext_price and tax after the update, so read them back
		cursor.execute("UPDATE invoice_items SET price = %s "
							"WHERE id = %s;"
							"SELECT price::text, ext_price::text, tax::text "
							"FROM invoice_items WHERE id = %s",
							(price, line_id, line_id))
		for row in cursor.fetchall():
			self.invoice_store[iter_][6] = row[0]
			self.invoice_store[iter_][7] = row[2]
			self.invoice_store[iter_][8] = row[1]
		cursor.close()
		DB.commit()

	################## end product

	def set_widgets_sensitive (self):
		self.builder.get_object('tax_exemption_button').set_sensitive(True)
		self.builder.get_object('post_button').set_sensitive(True)
		self.builder.get_object('new_item_button').set_sensitive(True)
		self.builder.get_object('delete_item_menuitem').set_sensitive(True)
		self.builder.get_object('barcode_entry').set_sensitive(True)
		self.builder.get_object('view_invoice_menuitem').set_sensitive(True)
		self.builder.get_object('import_time_clock_menuitem').set_sensitive(True)
		self.builder.get_object('refresh_all_prices_menuitem').set_sensitive(True)
		self.builder.get_object('document_list_menuitem').set_sensitive(True)
		self.builder.get_object('packing_list_menuitem').set_sensitive(True)
		self.builder.get_object('fax_invoice_menuitem').set_sensitive(True)
		self.builder.get_object('comment_textview').set_sensitive(True)

	def refresh_all_prices_clicked (self, menuitem):
		for row in self.invoice_store:
			self.set_product_price (row.path)
		self.populate_invoice_items ()
		self.resync_posted_invoice ()
	
	def calculate_totals (self, widget = None, save = True):
		'''show the totals; save them to the invoice unless it is only being opened'''
		c = DB.cursor()
		c.execute("WITH totals AS "
					"(SELECT COALESCE(SUM(ext_price), 0.00) AS subtotal, "
					"COALESCE(SUM(tax), 0.00) AS tax, "
					"(COALESCE(SUM(ext_price) + SUM(tax), 0.00)) "
					"AS total FROM invoice_items "
					"WHERE invoice_id = %s"
					"),"
					"update AS "
					"(UPDATE invoices SET (subtotal, tax, total) = "
						"((SELECT subtotal FROM totals), "
						"(SELECT tax FROM totals), "
						"(SELECT total FROM totals)) "
					"WHERE id = %s AND %s AND "
						"(subtotal, tax, total) IS DISTINCT FROM "
						"((SELECT subtotal FROM totals), "
						"(SELECT tax FROM totals), "
						"(SELECT total FROM totals))"
					")"
					"SELECT * FROM totals",
					(self.invoice_id, self.invoice_id, save))
		for row in c.fetchall():
			self.subtotal = row[0]
			self.tax = row[1]
			self.total = row[2]
		c.close()
		DB.commit()
		subtotal = '${:,.2f}'.format(self.subtotal)
		tax = '${:,.2f}'.format(self.tax)
		total = '${:,.2f}'.format(self.total)
		self.builder.get_object('subtotal_entry').set_text(subtotal)
		self.builder.get_object('tax_entry').set_text(tax)
		self.builder.get_object('total_entry').set_text(total)

	def check_invoice_item_id (self, iter_):
		id = self.invoice_store[iter_][0]
		qty = self.invoice_store[iter_][1]
		product_id = self.invoice_store[iter_][2]
		remark = self.invoice_store[iter_] [5]
		price = self.invoice_store[iter_][6]
		tax = self.invoice_store[iter_][7]
		ext_price = self.invoice_store[iter_][8]
		tax_rate_id = self.builder.get_object('tax_exemption_combo').get_active_id()
		if id == 0:
			self.check_invoice_id()
			cursor = DB.cursor()
			cursor.execute("INSERT INTO invoice_items "
								"(invoice_id, qty, product_id, remark, price, "
								"canceled, tax_rate_id) "
								"VALUES (%s, %s, %s, %s, %s, %s, %s) "
								"RETURNING id",
								(self.invoice_id, qty, product_id, remark,
								price, False, tax_rate_id))
			self.invoice_store[iter_][0] = cursor.fetchone()[0]
			cursor.close()
			DB.commit()
			self.resync_posted_invoice () # a line added to a posted invoice

	def check_invoice_id (self):
		if self.invoice_id == 0:
			self.invoice_id = create_new_invoice(self.customer_id)
			self.flush_comment () # drop the pending write, it was typed for no invoice
			buf = self.builder.get_object('comment_buffer')
			comment = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
			shipping_address_id = self.builder.get_object('comboboxtext_shipping').get_active_id()
			if shipping_address_id == '0':
				shipping_address_id = None
			if comment != '' or shipping_address_id != None:
				cursor = DB.cursor()
				if comment != '':
					cursor.execute("UPDATE invoices SET comments = %s WHERE id = %s",
									(comment, self.invoice_id))
				if shipping_address_id != None:
					cursor.execute("UPDATE invoices SET shipping_address_id = %s "
										"WHERE id = %s",
										(shipping_address_id, self.invoice_id))
				cursor.close()
			DB.commit()
			self.show_creation_date ()
			self.populate_document_list()

	def new_item_clicked (self, button):
		cursor = DB.cursor()
		cursor.execute("SELECT products.id, products.name, "
							"COALESCE(NULLIF(u.abbreviation, ''), u.name) "
							"FROM products "
							"JOIN units AS u ON u.id = products.unit "
							"WHERE (products.deleted, products.sellable, "
									"products.stock) = (False, True, True) "
							"ORDER BY products.invoice_serial_numbers ASC, "
									"products.id ASC "
							"LIMIT 1")
		for row in cursor.fetchall():
			product_id = row[0]
			product_name = row[1]
			unit = row[2]
			iter_ = self.invoice_store.append([0, '1', product_id, product_name,
												"", "", '1', '1', '1', "", 
												True, '', False, unit])
			self.check_invoice_item_id (iter_)
			treeview = self.builder.get_object('invoice_treeview')
			c = self.builder.get_object('treeviewcolumn1')
			path = self.invoice_store.get_path(iter_)
			treeview.set_cursor(path, c, True)
		cursor.close()
		self.set_serial_number_box_state(False)
		DB.rollback()

	def delete_line_item_activated (self, menuitem):
		selection = self.builder.get_object("invoice_selection")
		model, path = selection.get_selected_rows ()
		if path == []:
			return
		row_id = model[path][0]
		c = DB.cursor()
		c.execute("WITH deleted AS "
					"(UPDATE invoice_items "
					"SET (qty, price, ext_price, tax, canceled) "
						"= (0, 0, 0, 0, True) WHERE id = %s "
					"RETURNING gl_entries_id) "
					"UPDATE gl_entries SET amount = 0.00 WHERE id = "
					"(SELECT gl_entries_id FROM deleted)"
					, (row_id,))
		c.close()
		DB.commit()
		self.populate_invoice_items ()
		self.resync_posted_invoice ()

	def column_is_editable (self, column):
		for cell in column.get_cells():
			if isinstance(cell, Gtk.CellRendererText) and cell.get_property('editable'):
				return True
		return False

	def key_tree_tab(self, treeview, event):
		'''Tab moves to the next editable cell, wrapping to the next row'''
		if Gdk.keyval_name(event.keyval) != "Tab":
			return False
		path, col = treeview.get_cursor()
		if path is None or col is None:
			return False
		# only visible columns that can be edited
		columns = [c for c in treeview.get_columns() 
					if c.get_visible() and self.column_is_editable (c)]
		if col in columns and columns.index(col) + 1 < len(columns):
			next_column = columns[columns.index(col) + 1]
		else: # last column, move to the first column of the next row
			model = treeview.get_model()
			titer = model.iter_next(model.get_iter(path))
			if titer is None:
				titer = model.get_iter_first()
			path = model.get_path(titer)
			next_column = columns[0]
		# save the cell being edited, then edit the next one
		cell_editable = self.window.get_focus()
		while cell_editable is not None and cell_editable is not treeview:
			if isinstance(cell_editable, Gtk.CellEditable):
				cell_editable.editing_done()
				break
			cell_editable = cell_editable.get_parent()
		GLib.idle_add(treeview.set_cursor, path, next_column, True)
		return True # don't let Tab move the focus to the next widget

	def help_clicked (self, widget):
		user_manual.show("invoice", self.window)

	def window_key_event(self, window, event):
		keyname = Gdk.keyval_name(event.keyval)
		if event.get_state() & Gdk.ModifierType.CONTROL_MASK: #Ctrl held down
			if keyname == "h":
				self.product_hub_activated (None)
			elif keyname == "Down":
				self.move_down_activated (None)
			elif keyname == "Up":
				self.move_up_activated (None)
		elif keyname == 'F2':
			self.new_item_clicked (None)
		elif keyname == 'F3':
			self.delete_line_item_activated (None)

	def calendar_day_selected (self, calendar):
		self.datetime = calendar.get_date()

	def load_invoice_header (self, invoice_id):
		'''the saved fields of an invoice that are not line items, None if it is gone'''
		cursor = DB.cursor()
		cursor.execute("SELECT customer_id, "
							"COALESCE(dated_for, CURRENT_DATE), "
							"format_date(COALESCE(dated_for, CURRENT_DATE)), "
							"comments, doc_type, posted, canceled "
						"FROM invoices WHERE id = %s", (invoice_id,))
		row = cursor.fetchone()
		cursor.close()
		DB.rollback()
		if row is None:
			return None
		return {'customer_id': row[0], 'date': row[1], 'date_text': row[2],
				'comments': row[3] or '', 'doc_type': row[4] or "Invoice",
				'posted': row[5], 'canceled': row[6]}

	def apply_invoice_header (self, header):
		'''show a loaded header without any of it being saved or another invoice picked'''
		self.loading = True # customer_selected must not swap in another invoice
		self.datetime = header['date'] # load separately from calendar, in case date has a problem
		self.builder.get_object('date_entry').set_text(header['date_text'])
		self.builder.get_object('customer_combo').set_active_id(str(header['customer_id']))
		self.builder.get_object('comment_buffer').set_text(header['comments'])
		self.document_type = header['doc_type']
		self.posted = header['posted']
		self.loading = False
		self.populate_shipping_address_combo () # customer_selected bailed out

	def show_creation_date (self):
		'''blank until the invoice row is made by its first line'''
		entry = self.builder.get_object('creation_date_entry')
		entry.set_text('')
		if self.invoice_id == 0:
			return
		cursor = DB.cursor()
		cursor.execute("SELECT format_date(date_created) FROM invoices "
						"WHERE id = %s", (self.invoice_id,))
		for row in cursor.fetchall():
			entry.set_text(row[0])
		cursor.close()
		DB.rollback()

	def show_reload_infobar (self, broadcaster, invoice_id, is_remote):
		if invoice_id != self.invoice_id or not is_remote:
			return
		header = self.load_invoice_header (self.invoice_id)
		if header is None or header['canceled']:
			self.close_invoice_window ("This invoice has been deleted elsewhere.")
			return
		# a posted invoice can be edited, only someone else posting it is a problem
		if header['posted'] and not self.posted:
			self.close_invoice_window ("This invoice has already been posted elsewhere.")
			return
		infobar = self.builder.get_object('invoice_changed_infobar')
		infobar.set_revealed(True)

	def close_invoice_window (self, message):
		self.builder.get_object('post_button').set_sensitive(False)
		dialog = Gtk.MessageDialog(	message_type = Gtk.MessageType.WARNING,
										buttons = Gtk.ButtonsType.CLOSE)
		dialog.set_transient_for(self.window)
		dialog.set_markup(message + "\nThis window will now close.")
		dialog.run()
		dialog.destroy()
		self.pending_comment = None # it belongs to an invoice that is not ours to write to
		self.window.destroy()

	def info_bar_close (self, infobar):
		infobar.set_revealed(False)

	def info_bar_response (self, infobar, response):
		if response == Gtk.ResponseType.APPLY:
			self.reload_invoice ()
		infobar.set_revealed(False)

	def reload_invoice (self):
		'''show what is saved now, the other change wins over a comment still being typed'''
		if self.comment_timeout is not None:
			GLib.source_remove(self.comment_timeout)
			self.comment_timeout = None
		self.pending_comment = None
		header = self.load_invoice_header (self.invoice_id)
		if header is None or header['canceled']:
			self.close_invoice_window ("This invoice has been deleted elsewhere.")
			return
		self.apply_invoice_header (header)
		self.calendar.set_datetime(self.datetime)
		self.populate_invoice_items (save_totals = False)

