# test_product_import.py
#
# Importing products saves all of them or none. It ran the main loop after each
# one, and another window that answered an event with a rollback, as most do
# after they read, threw away what was not committed yet without a word.

import os, sys
import unittest
from unittest import mock

# the harness is a directory up, beside the other test folders
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..'))

from harness import DBTestCase
from gi.repository import GLib, Gtk

NAMES = ['Import test one', 'Import test three', 'Import test two']


class ProductImportTest (DBTestCase):

	def setUp (self):
		super().setUp()
		from admin import product_import
		self.gui = product_import.ProductsImportGUI()
		self.store = self.gui.get_object('product_import_store')
		for number, name in enumerate(NAMES):
			self.store.append([name, 'ext', 'description', 'IMP-%d' % number,
								1.25, 0.5, 0.25, True, False, True, False, True])
		self.message = mock.patch.object(self.gui, 'show_message').start()
		self.addCleanup(mock.patch.stopall)

	def imported (self, columns = "name"):
		self.cursor.execute("SELECT %s FROM products WHERE name LIKE "
							"'Import test %%%%' ORDER BY name" % columns, ())
		return self.cursor.fetchall()

	def another_window (self):
		"one with something waiting to run, which ends by rolling back"
		self.ran = []
		def refresh ():
			self.ran.append(True)
			self.DB.rollback()
			return len(self.ran) < 100
		source = GLib.idle_add(refresh, priority = GLib.PRIORITY_HIGH)
		self.addCleanup(lambda: GLib.source_remove(source)
								if len(self.ran) < 100 else None)

	def test_another_window_cannot_lose_products (self):
		for checked in (True, False):
			with self.subTest(generated_barcodes = checked):
				self.cursor.execute("DELETE FROM products "
									"WHERE name LIKE 'Import test %%'", ())
				self.DB.commit()
				self.another_window()
				self.gui.get_object('barcode_checkbutton').set_active(checked)
				self.gui.import_clicked(mock.Mock())
				self.DB.rollback() # what was not committed is gone
				self.assertEqual([row[0] for row in self.imported()], NAMES)
				self.message.assert_not_called()

	def test_every_column_lands_where_it_belongs (self):
		self.gui.import_with_barcodes()
		self.assertEqual(self.imported("name, ext_name, description, barcode, "
							"cost::float, weight::float, tare::float, sellable, "
							"purchasable, manufactured, job, stock")[0],
						('Import test one', 'ext', 'description', 'IMP-0', 1.25,
							0.5, 0.25, True, False, True, False, True))

	def test_generated_barcodes_are_not_the_files (self):
		self.gui.import_with_generated_barcodes()
		for id_, barcode in self.imported("id::text, barcode"):
			self.assertEqual(barcode, id_)

	def test_a_barcode_that_is_taken_imports_nothing (self):
		self.cursor.execute("UPDATE products SET barcode = 'IMP-2' WHERE id = "
							"(SELECT min(id) FROM products)")
		self.DB.commit()
		self.message.side_effect = lambda text: self.cursor.execute("SELECT 1")
		self.gui.import_with_barcodes()
		self.assertIn('IMP-2', self.message.call_args[0][0])
		self.assertEqual(self.imported(), [])

	def test_the_bar_moves_and_nothing_else_runs (self):
		self.another_window()
		shown = []
		with mock.patch.object(self.gui, 'show_progress', side_effect =
								lambda fraction: shown.append(round(fraction, 2))):
			self.gui.import_with_barcodes()
		self.assertEqual(shown, [0.0, 0.33, 0.67, 1.0])
		self.assertEqual(self.ran, [])

	def test_a_long_list_is_drawn_once_for_each_percent (self):
		for number in range(400):
			self.store.append(['Import test %d' % number, '', '', '', 1, 0, 0,
								True, True, False, False, True])
		with mock.patch.object(self.gui, 'show_progress') as show:
			self.gui.import_with_generated_barcodes()
		self.assertEqual(show.call_count, 101) # and the 0 it starts at

	def test_the_bar_goes_back_when_nothing_was_imported (self):
		self.cursor.execute("UPDATE products SET barcode = 'IMP-2' WHERE id = "
							"(SELECT min(id) FROM products)")
		self.DB.commit()
		self.gui.import_with_barcodes()
		self.assertEqual(self.gui.get_object('progressbar1').get_fraction(), 0)

	def click (self):
		button = Gtk.Button(sensitive = True)
		self.gui.import_clicked(button)
		return button.get_sensitive()

	def test_a_barcode_can_be_corrected_and_tried_again (self):
		self.cursor.execute("UPDATE products SET barcode = 'IMP-2' WHERE id = "
							"(SELECT min(id) FROM products)")
		self.DB.commit()
		self.assertTrue(self.click())
		self.store[2][3] = 'IMP-4'
		self.assertFalse(self.click()) # saved, and not to be added twice
		self.assertEqual([row[0] for row in self.imported()], NAMES)

	def test_any_other_error_leaves_the_button_as_well (self):
		button = Gtk.Button(sensitive = True)
		with mock.patch('product_name_rules.normalize',
						side_effect = ValueError), \
				self.assertRaises(ValueError):
			self.gui.import_clicked(button)
		self.assertTrue(button.get_sensitive())


if __name__ == '__main__':
	unittest.main()
