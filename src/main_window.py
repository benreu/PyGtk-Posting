# main_window.py
# 
# Copyright (C) 2016 reuben 
# 
# main_window.py is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
# 
# main_window.py is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
# See the GNU General Public License for more details.
# 
# You should have received a copy of the GNU General Public License along
# with this program.  If not, see <http://www.gnu.org/licenses/>.

import gi
from gi.repository import Gtk, GLib, GObject, Gdk
import os, re, psycopg2
from db_connection import DB, db_name, broadcaster
from constants import ui_directory, dev_mode, modules_dir
import admin_utils
import user_manual
import logging

log = logging.getLogger(__name__)

UI_FILE = ui_directory + "/main_window.ui"

invoice_window = None
card_payouts_window = None

class MainGUI :
	time_clock_object = None
	keybinding = None
	prod_loc_class = None
	unpaid_invoices_window = None
	draft_invoices_window = None
	draft_po = None

	def __init__(self):
		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.window = self.builder.get_object('main_window')
		user_manual.bind_f1(self.window, "index")
		name = '%s - PyGtk Posting' % db_name
		self.window.set_title(name)
		GLib.set_application_name(name)
		self.window.show_all()
		self.window.set_default_icon_name("pygtk-posting") # app-wide icon
		admin_utils.main_class = self
		admin_utils.set_admin(dev_mode)
		self.populate_menu_features ()
		self.populate_modules ()
		self.check_db_version() 

	def present (self, keybinding):
		self.window.present()

	def populate_menu_features (self):
		menu = self.builder.get_object('menubar1')
		import keybindings
		self.keybinding = keybindings.KeybinderInit(self)
		import quick_command
		self.quick_command = quick_command.QuickCommand()
		self.quick_command.store.clear()
		# Create an invisible menuitem to show the main window 
		menuitem = Gtk.MenuItem()
		menuitem.connect('activate', self.present)
		self.keybinding.add_menu_keybinding ("Main window", menuitem)
		for child in menu.get_children():
			path = child.get_label().strip('_')
			self.populate_child_menu_shortcuts(child, path)
		self.keybinding.sqlite_conn.close()

	def populate_child_menu_shortcuts (self, parent, path):
		if parent.get_sensitive():
			for child in parent.get_submenu():
				if type(child) == gi.repository.Gtk.SeparatorMenuItem:
					continue # skip any separators
				label = child.get_label().strip('_')
				c_path = path + ' / ' + label
				submenus = child.get_submenu()
				if submenus:
					self.populate_child_menu_shortcuts(child, c_path)
				else:
					self.quick_command.store.append([label, c_path, child])
					self.keybinding.add_menu_keybinding (c_path, child)
	
	def quick_command_activate (self, menuitem):
		self.quick_command.show_all()
	
	def keyboard_shortcuts_activated (self, menuitem):
		if self.keybinding:
			self.keybinding.show_window()

	def check_db_version (self):
		from db import version
		version.CheckVersion(self)
		# avoid rollbacks during upgrade process by loading data afterwards
		self.initial_load()
		broadcaster.connect("invoices_changed", self.invoices_changed)
		broadcaster.connect("purchase_orders_changed", self.purchase_orders_changed)
		broadcaster.connect("job_sheets_changed", self.job_sheets_changed)
		broadcaster.connect("documents_changed", self.documents_changed)
		broadcaster.connect("loans_changed", self.loans_changed)
		broadcaster.connect("resources_changed", self.resources_changed)
		broadcaster.connect("reconnected", self.initial_load)
		GLib.timeout_add_seconds(3600, self.check_date_reminders_timer)
		self.start_fax_watcher ()
		self.start_mail_watcher()
		# idle, so that it comes once the main loop runs: an upgrade that was
		# turned down has asked that loop to quit, and is not followed by this
		GLib.idle_add(self.check_time_zone)

	def check_time_zone (self):
		from db import time_zone
		if time_zone.check(self.window):
			self.initial_load() # what is due today, by the new zone

	def start_fax_watcher (self):
		'''jobs printed to the fax queue from any program are held there, and
		this collects them into a Send fax window; see fax_queue'''
		import faxing
		if not faxing.queue_available ():
			return # no fax on this computer
		try:
			import fax_queue
		except ImportError as e: # python3-cups
			log.warning("fax jobs printed from other programs will not be "
						"collected: %s", e)
			return
		self.fax_watcher = fax_queue.Watcher()
		self.fax_watcher.start()

	def sql_window_activated (self, menuitem):
		from db import sql_window
		sql_window.SQLWindowGUI()

	def zebra_designer_activated (self, menuitem):
		# under Edit rather than Administration, and asks for admin the way
		# the label windows' Edit template buttons do, instead of sitting
		# greyed out until Admin login
		if not admin_utils.check_admin(self.window):
			return
		try:
			import zebra_designer
		except ImportError as e:
			# the designer lives in a git submodule that a plain clone leaves
			# empty; without this the traceback dies inside the Gtk callback
			dialog = Gtk.MessageDialog(message_type = Gtk.MessageType.ERROR,
										buttons = Gtk.ButtonsType.CLOSE)
			dialog.set_transient_for(self.window)
			dialog.set_markup(str(e))
			dialog.run()
			dialog.destroy()
			return
		zebra_designer.ZebraDesignerGUI()

	def complete_search_activated (self, menuitem):
		import complete_search
		complete_search.CompleteSearchGUI()

	def populate_modules (self):
		import importlib.util as i_utils
		cwd = os.getcwd()
		module_folder = modules_dir
		files = os.listdir(module_folder)
		menu = self.builder.get_object('menu11')
		for file_ in files:
			if file_.endswith(".py") and file_ != "__init__.py":
				file_name = file_.strip(".py")
				f_path = module_folder+file_
				spec = i_utils.spec_from_file_location(file_name , f_path)
				module = i_utils.module_from_spec(spec)
				spec.loader.exec_module(module)
				file_label = file_name.capitalize()
				file_label = file_label.replace("_", " ") 
				menuitem = Gtk.MenuItem.new_with_label(file_label)
				menuitem.connect("activate", module.GUI)
				menuitem.show()
				menu.append(menuitem)

	def open_company_activated (self, menuitem):
		import companies
		companies.OpenCompanyGUI()

	def finance_charge_activated (self, menuitem):
		import customer_finance_charge
		customer_finance_charge.CustomerFinanceChargeGUI()

	def card_payouts_activated (self, menuitem):
		global card_payouts_window
		if card_payouts_window == None or card_payouts_window.exists == False:
			import card_payouts
			card_payouts_window = card_payouts.CardPayoutsGUI()
		else:
			card_payouts_window.window.present()

	def admin_login_clicked (self, menuitem):
		admin_utils.toggle_admin()

	def blank_clicked (self, button):
		pass

	def shipping_history_activated (self, menuitem):
		from reports import shipping_history
		shipping_history.ShippingHistoryGUI()

	def deposits_report (self, menuitem):
		from reports import deposits
		deposits.DepositsGUI()

	def fiscal_year_activated (self, menuitem):
		import fiscal_years
		fiscal_years.FiscalYearGUI()

	def resource_search_activated (self, menuitem):
		from resources import resource_search
		resource_search.ResourceSearchGUI()

	def incoming_invoice_report_activated(self, menuitem):
		from reports import incoming_invoices
		incoming_invoices.IncomingInvoiceGUI()

	def mailing_list_printing_activated (self, menuitem):
		import mailing_list_printing
		mailing_list_printing.MailingListPrintingGUI()

	def duplicate_contact_finder_activated (self, menuitem):
		from admin import duplicate_contact
		duplicate_contact.DuplicateContactGUI()

	def product_name_cleanup_activated (self, menuitem):
		from admin import product_name_cleanup
		product_name_cleanup.ProductNameCleanupGUI()

	def credit_card_statements_report_clicked (self, menuitem):
		from reports import credit_card_statement_history
		credit_card_statement_history.CreditCardHistoryGUI()

	def resource_diary_activated (self, menuitem):
		from resources import resource_diary
		resource_diary.ResourceDiaryGUI ()

	def miscellaneous_revenue_activated (self, button):
		import miscellaneous_revenue
		miscellaneous_revenue.MiscellaneousRevenueGUI ()

	def shipping_info_activated (self, menuitem):
		import shipping_info 
		shipping_info.ShippingInfoGUI()

	def module_help_activated (self, menuitem):
		user_manual.show("modules", self.window)

	def contact_history (self, menuitem):
		from reports import contact_history
		contact_history.ContactHistoryGUI()

	def start_mail_watcher (self):
		'''Read the mail server in the background, on the workstations that
		can. Everything about whether this workstation is one of them is
		decided inside imap_sync, quietly: no account, no IMAP server, or no
		password in this computer's keyring and nothing starts.'''
		try:
			import imap_sync
			imap_sync.start_mail_watcher()
		except Exception:
			# a mail server is not a reason for the program not to open
			log.exception("mail is not read")

	def correspondence_activated (self, menuitem):
		import correspondence_window
		correspondence_window.CorrespondenceGUI()

	def send_fax_activated (self, menuitem):
		import fax_window
		fax_window.FaxGUI()

	def serial_numbers_activated (self, menuitem):
		import product_serial_numbers
		product_serial_numbers.ProductSerialNumbersGUI()

	def catalog_creator_activated (self, menuitem):
		import catalog_creator
		catalog_creator.CatalogCreatorGUI()

	def employee_info_activated (self, menuitem):
		from payroll import employee_info
		employee_info.EmployeeInfoGUI()

	def resource_categories_activated (self, widget):
		from resources import resource_categories
		resource_categories.ResourceCategoriesGUI ()

	def resource_type_activated (self, menuitem):
		from resources import resource_types
		resource_types.ResourceTypesGUI ()

	def customer_terms_clicked (self, menuitem):
		import customer_terms
		customer_terms.CustomerTermsGUI()

	def markup_rate_activated (self, widget):
		from reports import product_markup
		product_markup.ProductMarkupGUI()

	def products_to_reorder_activated (self, widget):
		from reports import products_to_reorder
		products_to_reorder.ProductsToReorderGUI()

	def document_history_window (self, widget):
		from reports import document_history
		document_history.DocumentHistoryGUI()

	def mailing_list_activated (self, widget):
		import mailing_lists
		mailing_lists.MailingListsGUI()

	def credit_memo_activated (self, menutiem):
		import credit_memo
		credit_memo.CreditMemoGUI()

	def resource_management (self, widget):
		from resources import resource_management
		resource_management.ResourceManagementGUI()

	def invoice_history (self, widget):
		from reports import invoice_history
		invoice_history.InvoiceHistoryGUI()

	def statements_clicked (self, widget):
		from reports import customer_statements
		customer_statements.StatementsGUI ()

	def documents_to_invoice_clicked (self, button):
		import documents_to_invoice
		documents_to_invoice.DocumentsToInvoiceGUI()

	def incoming_invoices_activated (self, menuitem):
		import incoming_invoice
		incoming_invoice.IncomingInvoiceGUI()

	def loan_payment_clicked (self, widget):
		import loan_payment
		loan_payment.LoanPaymentGUI()

	def loans_activated (self, widget):
		import loans
		loans.LoanGUI()

	def view_log_clicked (self, menuitem):
		import view_log
		view_log.ViewLogGUI()

	def payment_receipt_activated (self, menuitem):
		import payment_receipt
		payment_receipt.PaymentReceiptGUI()

	def inventory_count_activated (self, menuitem):
		from inventory import inventory_count
		inventory_count.InventoryCountGUI()

	def inventory_compare_activated (self, menuitem):
		from inventory import inventory_compare
		inventory_compare.InventoryCompareGUI()

	def inventory_transfer_activated (self, menuitem):
		from inventory import inventory_transfer
		inventory_transfer.InventoryTransferGUI()

	def user_manual_help (self, widget):
		user_manual.show("index", self.window)

	def create_document_clicked (self, widget):
		import documents_window
		documents_window.DocumentGUI()

	def assembled_products_clicked (self, button):
		from manufacturing import assembled_products
		assembled_products.AssembledProductsGUI()

	def invoice_amounts_activated (self, menuitem):
		from reports import invoice_amounts
		invoice_amounts.InvoiceAmountsGUI()

	def vendor_history_activated (self, menuitem):
		from reports import vendor_history
		vendor_history.VendorHistoryGUI()

	def manufacturing_window (self, widget):
		from manufacturing import projects
		projects.ManufacturingProjectsGUI()

	def accounts_overview_activated (self, menuitem):
		import accounts_overview
		accounts_overview.AccountsOverviewGUI()

	def product_location (self, widget = None):
		if not self.prod_loc_class:
			import product_location
			self.prod_loc_class = product_location.ProductLocationGUI()
		else:
			self.prod_loc_class.present()

	def sales_tax_report(self, widget):
		from reports import sales_tax_report
		sales_tax_report.SalesTaxReportGUI()
				
	def statements_to_print_window(self, widget):
		import statements_to_print
		statements_to_print.GUI()

	def draft_job_sheets_clicked (self, button):
		import draft_job_sheets
		draft_job_sheets.DraftJobSheetsGUI()

	def charts_activated (self, menuitem):
		from reports import charts
		charts.ChartsGUI()

	def double_entry_transaction_clicked (self, menuitem):
		import double_entry_transaction
		double_entry_transaction.DoubleEntryTransactionGUI()

	def time_clock_tool (self, widget):
		from admin import time_clock_tool
		time_clock_tool.TimeClockToolGUI()

	def credit_card_statement(self, widget):
		import credit_card_statements
		credit_card_statements.CreditCardStatementGUI()

	def product_search (self, widget):
		import product_search
		product_search.ProductSearchGUI()
		
	def job_sheet (self, widget):
		import job_sheet
		job_sheet.JobSheetGUI()

	def vendor_payment(self, widget):
		import vendor_payment
		vendor_payment.GUI()

	def resource_calendar (self, button):
		from resources import resource_calendar
		resource_calendar.ResourceCalendarGUI ()

	def draft_invoices (self, widget):
		if self.draft_invoices_window == None:
			import draft_invoices
			self.draft_invoices_window = draft_invoices.DraftInvoicesGUI()
		else:
			self.draft_invoices_window.present()

	def account_transaction_window(self, widget):
		import account_transactions
		account_transactions.GUI()

	def settings_window(self, widget):
		import settings
		settings.GUI()

	def customer_markup_percent_activated (self, menuitem):
		import customer_markup_percent
		customer_markup_percent.CustomerMarkupPercentGUI()

	def shipping_carriers_activated (self, menuitem):
		import shipping_carriers
		shipping_carriers.ShippingCarriersGUI()

	def units_activated (self, menuitem):
		import units
		units.UnitsGUI()

	def process_po(self, widget):
		import unprocessed_po
		unprocessed_po.GUI()

	def receive_orders_clicked (self, button):
		import receive_orders
		receive_orders.ReceiveOrdersGUI()

	def pay_stub_clicked (self, button):
		from payroll import pay_stub
		pay_stub.PayStubGUI()

	def pay_stub_history (self, widget):
		from reports import pay_stub_history
		pay_stub_history.PayStubHistoryGUI()

	def backup_window (self, n):
		# the server this window is connected to, with the password it connected
		# with - not the default connection's, which is another server when this
		# was opened as 'database N', and whose password is in the keyring now
		params = DB._params
		from db import database_backup
		database_backup.BackupGUI(params['host'], params['port'], params['user'],
									params['password'], params['dbname'],
									automatic = True)

	def to_do_row_activated (self, treeview, path, column):
		selection = treeview.get_selection()
		model, path = selection.get_selected_rows()
		id_ = model[path][1]
		function = model[path][2]
		function(id_)

	def loan_payment (self, id_):
		import loan_payment
		loan_payment.LoanPaymentGUI (id_)

	def populate_to_do_treeview (self):
		store = self.builder.get_object('to_do_store')
		store.clear()
		self.refresh_date_reminders()
		self.refresh_loan_reminders()
		self.refresh_resource_reminders()

	def remove_to_do_rows (self, callbacks):
		store = self.builder.get_object('to_do_store')
		it = store.get_iter_first()
		while it is not None:
			if store.get_value(it, 2) in callbacks:
				if not store.remove(it):
					it = None
			else:
				it = store.iter_next(it)

	def query_date_reminders (self):
		c = DB.cursor()
		c.execute("SELECT "
					"CURRENT_DATE >= date_trunc('month', statement_finish_date "
						"+ INTERVAL '1 month') "
						"+ (statement_day_of_month * INTERVAL '1 day') "
						"- INTERVAL '1 day', "
					"date_trunc('day', last_backup) <= "
						"date_trunc('day', "
							"CURRENT_DATE - (backup_frequency_days * INTERVAL '1 day')) "
					"FROM settings")
		statement_due, backup_due = c.fetchone()
		c.close()
		return statement_due, backup_due

	def apply_date_reminders (self, statement_due, backup_due):
		DB.rollback()
		store = self.builder.get_object('to_do_store')
		self.remove_to_do_rows((self.statement_window, self.backup_window))
		if statement_due == True:
			store.append(["Print statements", 0, self.statement_window, Gdk.RGBA(1, 0.5, 0, 1)])
		if backup_due == True:
			store.append(['Backup database', 0, self.backup_window, Gdk.RGBA(1, 0, 0, 1)])

	def refresh_date_reminders (self):
		self.apply_date_reminders(*self.query_date_reminders())

	def check_date_reminders_timer (self):
		# deliberately not threaded: it is a single row from settings, and running
		# it off the main thread put the whole DB reconnect path - GTK dialog, main
		# loop pumping, io watch re-registration - on a worker thread
		if not self.window.is_active():
			try:
				statement_due, backup_due = self.query_date_reminders()
			except psycopg2.Error:
				log.exception("the date reminders were not read")
				DB.rollback()
			else:
				self.apply_date_reminders(statement_due, backup_due)
		return True # keep the timer repeating

	def refresh_loan_reminders (self):
		c = DB.cursor()
		c.execute("SELECT l.id, c.name || ' loan payment' "
					"FROM loans AS l "
					"JOIN contacts AS c ON l.contact_id = c.id "
					"WHERE date_trunc"
					"(l.period, l.last_payment_date) <= "
					"date_trunc(l.period, "
						"CURRENT_DATE - "
							"(l.period_amount||' '||l.period)::interval "
					") AND finished = False")
		rows = c.fetchall()
		c.close()
		store = self.builder.get_object('to_do_store')
		self.remove_to_do_rows((self.loan_payment,))
		brown = Gdk.RGBA(0.5, 0.3, 0.1, 1)
		for row in rows:
			loan_id = row[0]
			reminder = row[1]
			store.append([reminder, loan_id, self.loan_payment, brown])

	def refresh_resource_reminders (self):
		c = DB.cursor()
		c.execute("SELECT "
					"rm.id, "
					"rm.subject, "
					"COALESCE(rt.red, 1.0), "
					"COALESCE(rt.green, 1.0), "
					"COALESCE(rt.blue, 1.0), "
					"COALESCE(rt.alpha, 1.0) "
					"FROM resources AS rm "
					"LEFT JOIN resource_ids_tag_ids AS riti "
						"ON riti.resource_id = rm.id "
					"LEFT JOIN resource_tags AS rt "
						"ON rt.id = riti.resource_tag_id "
					"WHERE posted != True "
					"AND to_do = True")
		rows = c.fetchall()
		c.close()
		store = self.builder.get_object('to_do_store')
		self.remove_to_do_rows((self.resource_window,))
		for row in rows:
			id_ = row[0]
			subject = row[1]
			rgba = Gdk.RGBA(1, 1, 1, 1)
			rgba.red = row[2]
			rgba.green = row[3]
			rgba.blue = row[4]
			rgba.alpha = row[5]
			store.append([subject, id_, self.resource_window, rgba])

	def resource_window (self, id_):
		from resources import resource_management
		resource_management.ResourceManagementGUI(id_)

	def initial_load (self, widget = None, d = None):
		try:
			self.populate_to_do_treeview()
			self.load_statistics()
		except psycopg2.Error:
			log.exception("the main window was not loaded")
		DB.rollback()

	def invoices_changed (self, broadcaster, invoice_id, is_remote):
		try:
			self.load_invoice_statistics()
		except psycopg2.Error:
			log.exception("the main window was not refreshed")
		DB.rollback()

	def purchase_orders_changed (self, broadcaster, po_id):
		try:
			self.load_purchase_order_statistics()
		except psycopg2.Error:
			log.exception("the main window was not refreshed")
		DB.rollback()

	def job_sheets_changed (self, broadcaster, job_sheet_id, is_remote):
		try:
			self.load_job_sheet_statistics()
		except psycopg2.Error:
			log.exception("the main window was not refreshed")
		DB.rollback()

	def documents_changed (self, broadcaster, document_id, is_remote):
		try:
			self.load_document_statistics()
		except psycopg2.Error:
			log.exception("the main window was not refreshed")
		DB.rollback()

	def loans_changed (self, broadcaster, loan_id, is_remote):
		try:
			self.refresh_loan_reminders()
		except psycopg2.Error:
			log.exception("the main window was not refreshed")
		DB.rollback()

	def resources_changed (self, broadcaster, resource_id, is_remote):
		try:
			self.refresh_resource_reminders()
		except psycopg2.Error:
			log.exception("the main window was not refreshed")
		DB.rollback()

	def load_statistics (self):
		self.load_invoice_statistics()
		self.load_purchase_order_statistics()
		self.load_job_sheet_statistics()
		self.load_document_statistics()

	def load_job_sheet_statistics (self):
		c = DB.cursor()
		c.execute("SELECT COUNT(id) FROM job_sheets "
					"WHERE (invoiced, completed) = (False, False)")
		jobs = 0
		for row in c.fetchall():
			jobs = "Draft Job Sheets\n           (%s)" % row[0]
		self.builder.get_object('button10').set_label(jobs)
		c.close()

	def load_document_statistics (self):
		c = DB.cursor()
		c.execute("SELECT COUNT(id) FROM documents "
					"WHERE (canceled, invoiced, pending_invoice) = "
					"(False, False, True)")
		documents = 0
		for row in c.fetchall():
			documents = "Documents To Invoice\n                 (%s)" % row[0]
		self.builder.get_object('button14').set_label(documents)
		c.close()

	def load_invoice_statistics (self):
		c = DB.cursor()
		c.execute("SELECT "
					"COUNT(*) FILTER (WHERE (canceled, paid, posted) = "
						"(False, False, True)), "
					"COUNT(*) FILTER (WHERE (canceled, posted, active) = "
						"(False, False, True) "
						"AND EXISTS (SELECT 1 FROM invoice_items "
							"WHERE invoice_items.invoice_id = invoices.id)) "
					"FROM invoices")
		unpaid_count, draft_count = c.fetchone()
		self.builder.get_object('button2').set_label(
			"Unpaid Invoices\n          (%s)" % unpaid_count)
		self.builder.get_object('button17').set_label(
			"Draft invoices\n         (%s)" % draft_count)
		c.close()

	def load_purchase_order_statistics (self):
		c = DB.cursor()
		c.execute("SELECT "
					"COUNT(*) FILTER (WHERE (canceled, invoiced, closed) = "
						"(False, False, True)), "
					"COUNT(*) FILTER (WHERE (canceled, invoiced, received) = "
						"(False, True, False)), "
					"COUNT(*) FILTER (WHERE (canceled, closed) = (False, False) "
						"AND EXISTS (SELECT 1 FROM purchase_order_items "
							"WHERE purchase_order_items.purchase_order_id = "
							"purchase_orders.id)) "
					"FROM purchase_orders")
		unpaid_count, unreceived_count, draft_count = c.fetchone()
		self.builder.get_object('button5').set_label(
			"Unprocessed Orders\n               (%s)" % unpaid_count)
		self.builder.get_object('button12').set_label(
			"Receive Orders\n          (%s)" % unreceived_count)
		self.builder.get_object('button13').set_label(
			"Draft POs\n         (%s)" % draft_count)
		c.close()

	def inventory_history_report (self, widget):
		from inventory import inventory_history
		inventory_history.InventoryHistoryGUI()

	def time_clock(self, widget = None):
		if self.time_clock_object == None:
			import time_clock
			self.time_clock_object = time_clock.TimeClockGUI()
		else:
			self.time_clock_object.window.present()
			self.time_clock_object.populate_employees ()
			self.time_clock_object.populate_job_store ()

	def data_import_activated (self, widget):
		from admin import data_import
		data_import.DataImportUI()

	def mail_archive_import_activated (self, widget):
		import mbox_import_window
		mbox_import_window.MboxImportGUI()

	def data_export_activated (self, widget):
		from admin import data_export
		data_export.DataExportUI()
		
	def write_check(self, widget):
		import write_check
		write_check.GUI()

	def draft_pos_clicked (self, button):
		if not self.draft_po:
			import draft_purchase_orders
			self.draft_po = draft_purchase_orders.DraftPurchaseOrderGUI()
		self.draft_po.window.present()

	def about_window(self, widget):
		import about_window
		about_window.AboutWindowGUI(self.window)

	def main_reports_window (self, menuitem):
		from reports import main_reports_window
		main_reports_window.MainReportsGUI()

	def unpaid_invoices(self, widget):
		if self.unpaid_invoices_window == None:
			import unpaid_invoices
			self.unpaid_invoices_window = unpaid_invoices.GUI()
		else:
			self.unpaid_invoices_window.present()

	def destroy(self, widget):
		try: # in case DB is closed from previous error
			c = DB.cursor()
			c.execute("UNLISTEN products")
			c.execute("UNLISTEN contacts")
			c.close()
			broadcaster.emit("shutdown")
			DB.close ()
		except Exception as e:
			log.warning("while closing: %s", e)
		Gtk.main_quit()

	def statement_window(self, widget = None):
		import customer_statement
		customer_statement.GUI()

	def accounts_configuration(self, widget):
		import accounts_configuration
		accounts_configuration.GUI()

	def edit_tax_rate(self, widget):
		import tax_rates
		tax_rates.TaxRateGUI()

	def payment_window(self, widget):
		import customer_payment
		customer_payment.GUI()

	def products_window(self, widget):
		import products_overview
		products_overview.ProductsOverviewGUI()

	def deposit_window(self, widget):
		import deposits
		deposits.GUI()

	def bank_statement(self, widget):
		import bank_statement
		bank_statement.GUI()

	def budget_activated (self, widget):
		import budget
		budget.BudgetGUI()

	def contacts_window(self, widget):
		import contacts_overview
		contacts_overview.ContactsOverviewGUI()

	def database_tools_activated(self, widget):
		from db import database_tools
		database_tools.GUI(False)

	def new_purchase_order(self, widget = None):
		import purchase_order_window
		purchase_order_window.PurchaseOrderGUI()

	def new_invoice(self, widget = None):
		global invoice_window
		if invoice_window == None:
			import invoice_window
		invoice_window.InvoiceGUI ()

	##################   reports

	def customer_statements (self, menuitem):
		from reports import customer_statements
		customer_statements.StatementsGUI ()

	def bank_statements (self, button):
		from reports import bank_statements
		bank_statements.BankStatementsGUI()

	def manufacturing_history (self, button):
		from reports import manufacturing_history
		manufacturing_history.ManufacturingHistoryGUI()

	def product_account_relationship (self, button):
		from reports import product_account_relationship
		product_account_relationship.ProductAccountRelationshipGUI()

	def contact_history (self, button):
		from reports import contact_history
		contact_history.ContactHistoryGUI()

	def loan_payments_clicked (self, button):
		from reports import loan_payments
		loan_payments.LoanPaymentsGUI()

	def invoice_to_payment_matching (self, button):
		from reports import invoice_to_payment_matching
		invoice_to_payment_matching.GUI()

	def pay_stub_history (self, button):
		from reports import pay_stub_history
		pay_stub_history.PayStubHistoryGUI()

	def time_clock_projects (self, button):
		from reports import time_clock_project
		time_clock_project.GUI()

	def payments_received (self, button):
		from reports import payments_received
		payments_received.PaymentsReceivedGUI()
	
	def time_clock_history (self, button):
		from reports import time_clock_history
		time_clock_history.TimeClockHistoryGUI ()

	def pay_stub_history (self, button):
		from reports import pay_stub_history
		pay_stub_history.PayStubHistoryGUI()

	def job_sheet_history (self, button):
		from reports import job_sheet_history
		job_sheet_history.JobSheetHistoryGUI()

	def product_history (self, button):
		from reports import product_history
		product_history.ProductHistoryGUI()

	def profit_loss (self, button):
		from reports import profit_loss_report
		profit_loss_report.ProfitLossReportGUI()

	def net_worth (self, button):
		from reports import net_worth
		net_worth.NetWorthGUI()

	def trial_balance (self, button):
		from reports import trial_balance
		trial_balance.TrialBalanceGUI()

	def unbalanced_transactions (self, button):
		from reports import unbalanced_transactions
		unbalanced_transactions.UnbalancedTransactionsGUI()


