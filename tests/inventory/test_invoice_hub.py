import io, unittest
import os, sys
# the harness is a directory up, beside the other test folders
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..'))

import cairo
from harness import DBTestCase

def small_pdf ():
	contents = io.BytesIO()
	surface = cairo.PDFSurface(contents, 200, 100)
	cairo.Context(surface).show_text('Test invoice')
	surface.finish()
	return contents.getvalue()

class InvoiceHubTest (DBTestCase):
	'''Invoice history lists drafts too, and the hub did not open for one: it has
	no PDF until it is posted'''

	def hub (self, **columns):
		import invoice_hub
		invoice_id = self.one("SELECT max(id) FROM invoices WHERE posted")
		for column, value in columns.items():
			self.cursor.execute("UPDATE invoices SET %s = %%s WHERE id = %%s"
								% column, (value, invoice_id))
		self.DB.commit()
		gui = invoice_hub.InvoiceHubGUI(invoice_id)
		self.addCleanup(gui.get_object('window').destroy)
		self.assertEqual(gui.get_object('invoice_number_entry').get_text(),
							str(invoice_id))
		return gui

	def preview (self, gui):
		"(the PDF is shown, the note that there is none is)"
		return tuple(gui.get_object(name).get_visible() for name in
						('pdf_view_scrolled_window', 'no_preview_label'))

	def test_a_draft_opens_without_a_preview (self):
		gui = self.hub(pdf_data = None, posted = False, dated_for = None,
						date_printed = None, date_paid = None)
		self.assertEqual(self.preview(gui), (False, True))
		for name in ('dated_for', 'date_printed', 'date_paid'):
			self.assertEqual(gui.get_object(name + '_entry').get_text(), 'N/A')

	def test_a_posted_invoice_shows_its_pdf (self):
		gui = self.hub(pdf_data = small_pdf())
		self.assertEqual(self.preview(gui), (True, False))
		self.assertEqual(gui.model.get_document().get_n_pages(), 1)

	def test_an_invoice_without_comments_or_type (self):
		gui = self.hub(pdf_data = small_pdf(), comments = None, doc_type = None)
		self.assertEqual(gui.get_object('comments_textbuffer').props.text, '')
		self.assertEqual(gui.get_object('invoice_type_entry').get_text(), '')


if __name__ == '__main__':
	unittest.main()
