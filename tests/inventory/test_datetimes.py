# test_datetimes.py
#
# When something was made, edited or printed is kept as a moment since 0.7.47,
# and was a day before. The upgrade may not move anything to another day,
# whatever zone the database is put in afterward, and every window that shows
# one of these columns has to ask for its day: format_date () takes nothing
# else, so a window that was missed fails as soon as its list is filled.

import os, sys, unittest
from datetime import date, datetime, timezone
from unittest import mock

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import minor_update_block
from ledger_fixtures import LedgerTestCase
from gi.repository import Gtk

# the evening of December 31 in New York, and the morning after in UTC
MOMENT = datetime(2025, 1, 1, 2, 36, tzinfo = timezone.utc)
BOOKS = ('gl_transactions', 'gl_entries', 'payments_incoming', 'invoices',
			'purchase_orders', 'incoming_invoices')


class UpgradeTest (LedgerTestCase):

	def zone (self, name):
		self.cursor.execute("SELECT set_config('TimeZone', %s, False)", (name,))

	def upgrade (self):
		self.cursor.execute(minor_update_block('0.7.47'))

	def back_to_days (self, table, column):
		"as it was before the upgrade, in a database that has had it"
		self.cursor.execute("ALTER TABLE %s ALTER COLUMN %s TYPE date" %
							(table, column))

	def unit (self, made):
		return self.one("INSERT INTO units (name, date_created) "
						"VALUES ('datetime test', %s) RETURNING id", (made,))

	def made (self, unit):
		return self.one("SELECT date_created FROM units WHERE id = %s",
						(unit,))

	def test_an_old_day_is_the_same_day_in_either_zone (self):
		self.zone('Etc/UTC')
		self.back_to_days('units', 'date_created')
		unit = self.unit('2024-12-31')
		self.upgrade()
		self.assertEqual(self.made(unit), datetime(2024, 12, 31, 12,
													tzinfo = timezone.utc))
		for zone in ('Etc/UTC', 'America/New_York', 'America/Los_Angeles'):
			self.zone(zone)
			self.assertEqual(self.made(unit).date(), date(2024, 12, 31), zone)

	def test_what_was_made_today_is_not_put_later_than_now (self):
		"""or a count begun in the next hours would come before it, and
		Compare inventory would take the wrong one for the previous"""
		self.zone('Etc/UTC')
		self.back_to_days('units', 'date_created')
		unit = self.unit(self.one("SELECT CURRENT_DATE"))
		self.upgrade()
		self.assertTrue(self.one("SELECT date_created <= now() AND "
								"date_created::date = CURRENT_DATE "
								"FROM units WHERE id = %s", (unit,)))

	def test_again_changes_nothing (self):
		self.upgrade()
		unit = self.unit(MOMENT)
		self.zone('America/New_York')
		self.upgrade()
		self.assertEqual(self.made(unit), MOMENT)

	def test_a_new_row_has_the_time (self):
		self.back_to_days('units', 'date_created')
		self.upgrade()
		unit = self.one("INSERT INTO units (name) VALUES ('datetime test') "
						"RETURNING id")
		self.assertEqual(self.made(unit), self.one("SELECT now()"))

	def test_every_column_is_converted (self):
		self.upgrade()
		self.cursor.execute("SELECT table_schema || '.' || table_name || '.' "
								"|| column_name "
							"FROM information_schema.columns "
							"WHERE data_type = 'date' AND (column_name IN "
								"('date_printed', 'print_date', 'last_backup', "
								"'date_edited', 'last_updated', 'date_called') "
							"OR (table_schema, column_name) IN "
								"(('settings', 'date_created'), "
								"('sql', 'date_inserted'), "
								"('payroll', 'date_created')))")
		self.assertEqual(self.cursor.fetchall(), [])

	def test_the_days_of_the_books_stay_days (self):
		self.upgrade()
		for table, column in (('gl_entries', 'date_inserted'),
								('gl_transactions', 'date_inserted'),
								('payments_incoming', 'date_inserted'),
								('invoices', 'date_created'),
								('invoices', 'dated_for'),
								('purchase_orders', 'date_created'),
								('incoming_invoices', 'date_created')):
			self.assertEqual(self.one("SELECT data_type "
								"FROM information_schema.columns "
								"WHERE (table_schema, table_name, column_name) "
								"= ('public', %s, %s)", (table, column)),
								'date', table)

	def test_when_it_went_into_the_books (self):
		'''empty for what was there before, which nobody knows any more, and
		the moment for what comes after'''
		account = self.new_account('Entered test', 1)
		for table in BOOKS:
			self.cursor.execute("ALTER TABLE %s DROP COLUMN IF EXISTS "
								"entered_at" % table)
		before = self.entry('2024-12-31', 10, debit = account)
		self.upgrade()
		after = self.entry('2024-12-31', 10, debit = account)
		entered = "SELECT entered_at FROM gl_entries WHERE id = %s"
		self.assertIsNone(self.one(entered, (before,)))
		self.assertEqual(self.one(entered, (after,)), self.one("SELECT now()"))
		self.upgrade()
		self.assertIsNone(self.one(entered, (before,)))
		for table in BOOKS:
			self.assertEqual(self.one("SELECT column_default "
								"FROM information_schema.columns WHERE "
								"(table_schema, table_name, column_name) = "
								"('public', %s, 'entered_at')", (table,)),
								'now()', table)


class WindowsTest (LedgerTestCase):
	'''every window that shows one of the columns, on a row whose moment is
	in another year by UTC than it is in New York'''

	def setUp (self):
		super().setUp()
		self.cursor.execute(minor_update_block('0.7.47'))
		self.cursor.execute("SELECT set_config('TimeZone', "
								"'America/New_York', False)")
		self.DB.commit()
		self.day = self.one("SELECT format_date('2024-12-31')")
		self.moment = self.one("SELECT format_timestamp(%s)", (MOMENT,))

	def stamp (self, table, column, where = ""):
		"give one row that is there the moment, and return its id"
		row = self.one("SELECT max(id) FROM %s WHERE True %s" % (table, where))
		self.assertIsNotNone(row, 'no row in %s to show' % table)
		self.cursor.execute("UPDATE %s SET %s = %%s WHERE id = %%s" %
							(table, column), (MOMENT, row))
		self.DB.commit()
		return row

	def shown (self, store, row_id):
		for row in store:
			if str(row[0]) == str(row_id):
				return list(row)
		self.fail('%s is not listed' % row_id)

	def of (self, table, column, row_id):
		return self.one("SELECT %s FROM %s WHERE id = %%s" % (column, table),
						(row_id,))

	def test_invoice_history (self):
		from reports import invoice_history
		invoice = self.stamp('invoices', 'date_printed', "AND NOT canceled "
								"AND customer_id IN (SELECT id FROM contacts "
								"WHERE customer AND NOT deleted)")
		gui = invoice_history.InvoiceHistoryGUI()
		gui.customer_id = self.of('invoices', 'customer_id', invoice)
		for everybody in (False, True):
			gui.get_object('checkbutton3').set_active(everybody)
			gui.load_customer_invoices()
			self.assertIn(self.day, self.shown(gui.invoice_store, invoice))

	def test_invoice_hub (self):
		import invoice_hub
		invoice = self.stamp('invoices', 'date_printed')
		gui = invoice_hub.InvoiceHubGUI(invoice)
		entry = gui.get_object('date_printed_entry')
		self.assertEqual(entry.get_text(), self.day)
		self.assertEqual(entry.get_tooltip_text().strip(), self.moment.strip())
		self.cursor.execute("UPDATE invoices SET date_paid = '2025-01-03' "
							"WHERE id = %s", (invoice,))
		gui.get_object('primary_date_combo').set_active_id('date_printed')
		gui.get_object('secondary_date_combo').set_active_id('date_paid')
		gui.date_difference_calculate_clicked(None)
		self.assertEqual(gui.get_object('difference_between_store')[0][4], 3)

	def test_purchase_order_hub (self):
		import purchase_order_hub
		order = self.stamp('purchase_orders', 'date_printed')
		gui = purchase_order_hub.PurchaseOrderHubGUI(order)
		entry = gui.get_object('date_printed_entry')
		self.assertEqual(entry.get_text(), self.day)
		self.assertEqual(entry.get_tooltip_text().strip(), self.moment.strip())
		self.cursor.execute("UPDATE purchase_orders SET date_paid = "
							"'2025-01-03' WHERE id = %s", (order,))
		gui.get_object('primary_date_combo').set_active_id('date_printed')
		gui.get_object('secondary_date_combo').set_active_id('date_paid')
		gui.date_difference_calculate_clicked(None)
		self.assertEqual(gui.get_object('difference_between_store')[0][4], 3)

	def test_document_history (self):
		from reports import document_history
		document = self.stamp('documents', 'date_printed', "AND NOT canceled")
		gui = document_history.DocumentHistoryGUI()
		gui.contact_id = self.of('documents', 'contact_id', document)
		for everybody in (False, True):
			gui.get_object('all_customer_checkbutton').set_active(everybody)
			gui.load_customer_documents()
			self.assertIn(self.day, self.shown(gui.document_store, document))

	def test_documents_to_invoice (self):
		import documents_to_invoice
		self.cursor.execute("UPDATE documents SET (canceled, invoiced, "
							"pending_invoice) = (False, False, True)")
		document = self.stamp('documents', 'date_created')
		gui = documents_to_invoice.DocumentsToInvoiceGUI()
		self.assertIn(self.day, self.shown(gui.documents_store, document))

	def test_contact_history (self):
		from reports import contact_history
		statement = self.stamp('statements', 'print_date')
		customer = self.of('statements', 'customer_id', statement)
		invoice = self.stamp('invoices', 'date_printed',
								"AND NOT canceled AND customer_id = "
								"(SELECT customer_id FROM statements "
								"WHERE id = %d)" % statement)
		gui = contact_history.ContactHistoryGUI()
		gui.contact_id = str(customer) # text, as the combo box has it
		gui.populate_contact_stores()
		self.assertIn(self.day, self.shown(gui.get_object('statements_store'),
											statement))
		self.assertIn(self.day, self.shown(gui.get_object('invoice_store'),
											invoice))

	def test_manufacturing (self):
		from reports import manufacturing_history, product_history
		project = self.stamp('manufacturing_projects', 'date_created',
								"AND time_clock_projects_id IN (SELECT "
								"project_id FROM time_clock_entries "
								"WHERE stop_time IS NOT NULL)")
		gui = manufacturing_history.ManufacturingHistoryGUI()
		self.assertIn(self.day, self.shown(gui.manufacturing_store, project))
		gui = product_history.ProductHistoryGUI()
		gui.product_id = str(self.of('manufacturing_projects', 'product_id',
									project)) # text, as the combo box has it
		gui.populate_product_stores()
		self.assertIn(self.day, self.shown(
								gui.get_object('manufacturing_store'), project))

	def test_assembly_versions (self):
		from manufacturing import assembly_versions
		version = self.stamp('product_assembly_versions', 'date_created')
		gui = assembly_versions.AssembledVersionsGUI()
		gui.product_id = self.of('product_assembly_versions', 'product_id',
									version)
		gui.populate_versions()
		self.assertIn(self.day, self.shown(gui.version_store, version))

	def test_serial_numbers (self):
		import product_serial_numbers
		order_item = self.one("SELECT min(id) FROM purchase_order_items")
		order = self.of('purchase_order_items', 'purchase_order_id',
						order_item)
		self.cursor.execute("UPDATE purchase_orders SET date_printed = %s "
							"WHERE id = %s", (MOMENT, order))
		serial = self.one("INSERT INTO serial_numbers (product_id, "
								"serial_number, date_inserted, "
								"purchase_order_item_id) "
							"SELECT product_id, 'datetime test', CURRENT_DATE, "
								"id FROM purchase_order_items WHERE id = %s "
							"RETURNING id", (order_item,))
		self.DB.commit()
		gui = product_serial_numbers.ProductSerialNumbersGUI()
		self.assertIn(self.day, self.shown(
						gui.get_object('serial_number_treeview_store'), serial))

	def test_contact_files (self):
		import contact_edit_files
		file_id = self.stamp('files', 'date_inserted')
		gui = contact_edit_files.ContactEditFilesGUI(None,
								self.of('files', 'contact_id', file_id))
		self.assertIn(self.day, self.shown(gui.get_object('files_store'),
											file_id))
		gui.window.destroy()

	def test_employee_info (self):
		from payroll import employee_info
		employee = self.one("SELECT min(employee_id) "
							"FROM payroll.employee_info WHERE active")
		self.cursor.execute("UPDATE payroll.employee_info "
								"SET last_updated = %s", (MOMENT,))
		for column in ('s_s_medicare_exemption_pdf', 'state_withholding_pdf',
						'fed_withholding_pdf'):
			self.cursor.execute("INSERT INTO payroll.emp_pdf_archive "
									"(employee_id, date_inserted, " + column +
									") VALUES (%s, %s, 'pdf')",
									(employee, MOMENT))
		self.DB.commit()
		with mock.patch.object(employee_info, 'Process'), \
				mock.patch.object(employee_info.GLib, 'timeout_add'):
			gui = employee_info.EmployeeInfoGUI()
		gui.employee_id = employee
		gui.select_employee()
		for store in (gui.s_s_medicare_store, gui.state_withholding_store,
						gui.federal_withholding_store):
			self.assertIn(self.day, [row[1] for row in store])

	def test_backup_reminder (self):
		"it is due so many days after the last, whatever the hour was"
		import main_window
		self.cursor.execute("UPDATE settings SET backup_frequency_days = 7")
		reminders = main_window.MainGUI.query_date_reminders
		for ago, due in ((6, False), (7, True)):
			self.cursor.execute("UPDATE settings SET last_backup = "
								"(CURRENT_DATE - %s + time '23:59')"
								"::timestamptz", (ago,))
			self.assertEqual(reminders(None)[1], due, ago)

	def test_gl_entry_lookup (self):
		from reports import gl_entry_lookup
		account = self.new_account('Entered test', 1)
		new, old = [self.entry('2025-01-01', amount, debit = account)
					for amount in (10, 20)]
		self.cursor.execute("UPDATE gl_entries SET entered_at = NULL "
							"WHERE id = %s", (old,))
		self.cursor.execute("UPDATE gl_entries SET entered_at = %s "
							"WHERE id = %s", (MOMENT, new))
		self.DB.commit()
		gui = gl_entry_lookup.GlEntryLookupGUI([new, old])
		rows = {row[9]: list(row) for row in
								gui.builder.get_object('lookup_store')}
		self.assertEqual(rows[new][12], self.moment)
		self.assertIsNone(rows[old][12])


class PrintedTest (LedgerTestCase):

	def setUp (self):
		super().setUp()
		self.cursor.execute(minor_update_block('0.7.47'))
		self.DB.commit()

	def printed (self, module, class_, table, id_attribute, pdf_attribute):
		row = self.one("SELECT max(id) FROM %s" % table)
		document = class_.__new__(class_) # the rest of it makes the PDF
		setattr(document, id_attribute, row)
		setattr(document, pdf_attribute, '/nowhere.pdf')
		for method in ('print_dialog', 'print_directly'):
			self.cursor.execute("UPDATE %s SET date_printed = NULL" % table)
			with mock.patch.object(module.printing, 'Operation') as operation:
				getattr(operation.return_value, method).return_value = \
											Gtk.PrintOperationResult.APPLY
				getattr(document, method)(None)
			self.assertTrue(self.one("SELECT date_printed = now() FROM %s "
									"WHERE id = %%s" % table, (row,)), method)

	def test_an_invoice (self):
		from invoice import invoice_create
		self.printed(invoice_create, invoice_create.Setup, 'invoices',
						'invoice_id', 'invoice_pdf')

	def test_a_purchase_order (self):
		import purchase_ordering
		self.printed(purchase_ordering, purchase_ordering.Setup,
						'purchase_orders', 'purchase_order_id',
						'purchase_order_pdf')


if __name__ == '__main__':
	unittest.main()
