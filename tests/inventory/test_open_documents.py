# test_open_documents.py
#
# Windows that open, make or read a file, where doing it failed or could never
# have worked. The programs themselves are stood in for.

import os, sys, tempfile, unittest
from unittest import mock
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase
from gi.repository import Gtk
from gui_utils import UserError


class DocumentHistoryTest (DBTestCase):
	"it read the PDF out of a row that only had the name in it"

	def test_a_document_opens (self):
		document_id = self.one("INSERT INTO documents (contact_id, closed, "
							"invoiced, canceled, date_created, dated_for, "
							"document_type_id, pending_invoice, name, pdf_data) "
							"SELECT c.id, True, False, False, now(), now(), "
							"t.id, False, 'Quo_A/C', %s "
							"FROM (SELECT id FROM contacts ORDER BY id LIMIT 1) "
							"AS c, (SELECT id FROM document_types ORDER BY id "
							"LIMIT 1) AS t RETURNING id", (b'%PDF-1.4', ))
		self.DB.commit()
		from reports import document_history
		gui = document_history.DocumentHistoryGUI()
		gui.document_store.clear()
		row = [None] * gui.document_store.get_n_columns()
		gui.document_store.append(row)
		gui.document_store[0][0] = document_id
		with mock.patch('open_file.view_file') as view:
			gui.row_activated(None, 0, None)
		path = view.call_args[0][1]
		self.assertTrue(path.endswith('/Quo_A_C.pdf'))
		with open(path, 'rb') as f:
			self.assertEqual(f.read(), b'%PDF-1.4')


class ExportTest (DBTestCase):

	def setUp (self):
		super().setUp()
		from admin import data_export
		self.gui = data_export.DataExportUI()
		self.chooser = mock.Mock()
		get_object = self.gui.builder.get_object
		self.gui.builder = mock.Mock(get_object = lambda name: self.chooser
						if name == 'export_file_chooser' else get_object(name))
		patch = mock.patch('open_file.edit_document')
		self.opened = patch.start()
		self.addCleanup(patch.stop)

	def test_canceling_opens_nothing (self):
		"it went on to open a file nobody had named"
		self.chooser.run.return_value = Gtk.ResponseType.CANCEL
		self.gui.export_products_clicked(None)
		self.gui.export_contacts_clicked(None)
		self.opened.assert_not_called()

	def test_the_file_is_written_and_opened (self):
		self.chooser.run.return_value = Gtk.ResponseType.ACCEPT
		with tempfile.TemporaryDirectory() as folder:
			name = os.path.join(folder, 'products')
			self.chooser.get_filename.return_value = name
			self.gui.export_products_clicked(None)
			self.assertGreater(os.path.getsize(name + '.xls'), 0)
		self.assertEqual(self.opened.call_args[0][1], name + '.xls')

	def test_a_folder_that_is_not_there_is_told (self):
		self.chooser.run.return_value = Gtk.ResponseType.ACCEPT
		self.chooser.get_filename.return_value = '/no/such/folder/x'
		with self.assertRaises(UserError):
			self.gui.export_products_clicked(None)
		self.opened.assert_not_called()


class PurchaseOrderImportTest (DBTestCase):

	def setUp (self):
		super().setUp()
		self.cursor.execute("SELECT purchase_order_id::text, COUNT(*) "
							"FROM purchase_order_items GROUP BY 1 "
							"HAVING COUNT(*) BETWEEN 2 AND 9 ORDER BY 1 LIMIT 1")
		po_id, self.lines = self.cursor.fetchone()
		import purchase_order_import
		self.gui = purchase_order_import.PurchaseOrderImportGUI(po_id)
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.folder = folder.name

	def choose (self, name, data = b''):
		path = os.path.join(self.folder, name)
		with open(path, 'wb') as f:
			f.write(data)
		self.gui.import_file_selected(mock.Mock(**{
										'get_filename.return_value': path}))

	def rows (self):
		return [tuple(row) for row in self.gui.liststore]

	def test_a_spreadsheet_with_numbers_in_it (self):
		"the list holds text, and Gtk refused every number"
		cells = [['Qty', 'Price', 2026.0], [12.0, 3.25, 'AB-1'], [1.0, '', 5.0]]
		sheet = mock.Mock(ncols = 3, nrows = 3)
		sheet.cell_value = lambda row, column: cells[row][column]
		with mock.patch('xlrd.open_workbook') as book:
			book.return_value.sheet_by_index.return_value = sheet
			self.choose('order.xls')
		self.assertEqual(self.rows(), [('12', '3.25', 'AB-1'), ('1', '', '5')])

	def test_rows_of_uneven_length (self):
		self.choose('order.csv', b'a,b,c\n1,2\n1,2,3,4\n')
		self.assertEqual(self.rows(), [('1', '2', ''), ('1', '2', '3')])

	def test_files_that_are_not_what_they_should_be (self):
		for name, data in (('empty.csv', b''), ('latin.csv', b'a,b\n\xff\xfe,1'),
							('text.xls', b'not a spreadsheet')):
			with self.assertRaises(UserError, msg = name) as caught:
				self.choose(name, data)
			self.assertIn(name, str(caught.exception))

	def test_more_rows_than_lines_is_refused (self):
		self.choose('order.csv', b'qty,number,price\n'
									+ b'7,none such,1\n' * (self.lines + 1))
		for number, name in enumerate(('qty', 'order_number', 'price')):
			self.gui.get_object(name + '_combo').set_active_id(str(number))
		store = self.gui.get_object('purchase_order_items_store')
		before = [row[1] for row in store]
		with mock.patch('gui_utils.message') as message:
			self.gui.import_to_po_clicked(None)
		message.assert_called_once()
		self.assertEqual([row[1] for row in store], before) # none of it


class PaymentReceiptTest (DBTestCase):
	"posting one used a print dialog that does not exist any more"

	def post (self, result):
		payment_id = self.one("SELECT id FROM payments_incoming "
								"WHERE payment_receipt_pdf IS NULL "
								"ORDER BY id LIMIT 1")
		import payment_receipt
		gui = payment_receipt.PaymentReceiptGUI()
		gui.builder.get_object('treeview-selection1').unselect_all()
		with tempfile.NamedTemporaryFile() as pdf, \
				mock.patch.object(gui, 'create_payment_receipt') as create, \
				mock.patch('open_file.convert_to_pdf',
									return_value = pdf.name), \
				mock.patch('printing.Operation') as Operation, \
				mock.patch.object(gui, 'builder') as builder:
			pdf.write(b'%PDF-1.4')
			pdf.flush()
			gui.receipt_file = ''
			gui.payment_id = payment_id
			builder.get_object.return_value.get_selected_rows.return_value = \
																({0: [0]}, 0)
			Operation.return_value.print_dialog.return_value = result
			gui.post_payment_receipt_clicked(None)
			Operation.return_value.set_file_to_print.assert_called_once_with(
																	pdf.name)
		return self.one("SELECT payment_receipt_pdf FROM payments_incoming "
						"WHERE id = %s", (payment_id, ))

	def test_it_is_printed_and_kept (self):
		self.assertEqual(bytes(self.post(Gtk.PrintOperationResult.APPLY)),
															b'%PDF-1.4')

	def test_it_can_be_called_off (self):
		self.assertIsNone(self.post("user canceled"))


if __name__ == '__main__':
	unittest.main()
