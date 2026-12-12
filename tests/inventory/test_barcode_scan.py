import os, unittest
from decimal import Decimal
from unittest import mock
import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase, minor_update_block
from gi.repository import Gtk, Gdk

class BarcodeScanTest(DBTestCase):
	'''a deleted invoice line is only flagged canceled and the window does not
	show it, so a scan must not quietly add a quantity to it'''
	def setUp(self):
		super().setUp()
		self.cursor.execute(minor_update_block('0.7.44'))
		self.product_id = 19
		self.barcode = 'TESTBARCODE19'
		self.cursor.execute("UPDATE products SET (barcode, deleted) = (%s, False) "
							"WHERE id = %s", (self.barcode, self.product_id))
		customer_id = self.one("SELECT id FROM contacts LIMIT 1")
		self.invoice_id = self.one("INSERT INTO invoices (customer_id) "
									"VALUES (%s) RETURNING id", (customer_id,))

	def scan(self):
		return self.one("SELECT process_invoice_barcode(%s, %s)",
						(self.barcode, self.invoice_id))

	def lines(self):
		self.cursor.execute("SELECT id, qty, canceled FROM invoice_items "
							"WHERE invoice_id = %s ORDER BY id",
							(self.invoice_id,))
		return self.cursor.fetchall()

	def second_line(self):
		'''the window can put the same product on a second line'''
		return self.one("INSERT INTO invoice_items (invoice_id, qty, product_id, "
						"tax_rate_id) VALUES (%s, 1, %s, "
						"(SELECT id FROM tax_rates LIMIT 1)) RETURNING id",
						(self.invoice_id, self.product_id))

	def cancel(self, line_id):
		self.cursor.execute("UPDATE invoice_items SET (qty, price, ext_price, "
							"tax, canceled) = (0, 0, 0, 0, True) WHERE id = %s",
							(line_id,))

	def test_a_first_scan_starts_a_line(self):
		line_id = self.scan()
		self.assertEqual(self.lines(),
						[(line_id, Decimal('1.00'), False)])

	def test_a_second_scan_adds_to_the_same_line(self):
		line_id = self.scan()
		self.assertEqual(self.scan(), line_id)
		self.assertEqual(self.lines(), [(line_id, Decimal('2.00'), False)])

	def test_a_scan_brings_a_deleted_line_back(self):
		line_id = self.scan()
		self.cancel(line_id)
		# the line returns where it was, no second one appears below it
		self.assertEqual(self.scan(), line_id)
		self.assertEqual(self.lines(), [(line_id, Decimal('1.00'), False)])

	def test_a_line_brought_back_then_counts_up_again(self):
		line_id = self.scan()
		self.cancel(line_id)
		self.scan()
		self.assertEqual(self.scan(), line_id)
		self.assertEqual(self.lines(), [(line_id, Decimal('1.00') + 1, False)])

	def test_a_deleted_line_comes_back_with_one_not_its_old_quantity(self):
		line_id = self.scan()
		self.scan()
		self.scan() # three on the line
		self.cancel(line_id)
		self.scan()
		# a delete means gone, so the scan is one item and not the old three
		self.assertEqual(self.lines(), [(line_id, Decimal('1.00'), False)])

	def test_a_live_line_is_preferred_over_a_canceled_one(self):
		canceled_id = self.scan()
		live_id = self.second_line()
		self.cancel(canceled_id)
		self.assertEqual(self.scan(), live_id)
		self.assertEqual(self.lines(), [(canceled_id, Decimal('0.00'), True),
										(live_id, Decimal('2.00'), False)])

	def test_the_first_of_several_canceled_lines_comes_back(self):
		first_id = self.scan()
		second_id = self.second_line()
		self.cancel(first_id)
		self.cancel(second_id)
		self.assertEqual(self.scan(), first_id)
		self.assertEqual(self.lines(), [(first_id, Decimal('1.00'), False),
										(second_id, Decimal('0.00'), True)])

	def test_an_unknown_barcode_returns_zero(self):
		self.assertEqual(self.one("SELECT process_invoice_barcode(%s, %s)",
									('NOSUCHBARCODE', self.invoice_id)), 0)
		self.assertEqual(self.lines(), [])

	def test_a_product_is_added_by_its_id(self):
		'''what an order number scan uses, so a product needs no barcode'''
		self.cursor.execute("UPDATE products SET barcode = '' WHERE id = %s",
							(self.product_id,))
		line_id = self.one("SELECT process_invoice_product(%s, %s)",
							(self.product_id, self.invoice_id))
		self.assertEqual(self.lines(), [(line_id, Decimal('1.00'), False)])
		self.assertEqual(self.one("SELECT process_invoice_product(%s, %s)",
							(self.product_id, self.invoice_id)), line_id)
		self.assertEqual(self.lines(), [(line_id, Decimal('2.00'), False)])
		# the line takes the product's own tax rate, as a barcode scan's does
		self.assertEqual(self.one("SELECT tax_rate_id FROM invoice_items "
									"WHERE id = %s", (line_id,)),
						self.one("SELECT tax_rate_id FROM products "
									"WHERE id = %s", (self.product_id,)))


class BarcodeScanWindowTest(DBTestCase):
	'''the window hides a canceled line, so the scan has to come back visible'''
	def setUp(self):
		super().setUp()
		self.cursor.execute(minor_update_block('0.7.44'))
		self.barcode = 'TESTBARCODE19'
		self.cursor.execute("UPDATE products SET (barcode, deleted) = (%s, False) "
							"WHERE id = 19", (self.barcode,))
		# only contacts flagged as customers reach the window's customer combo
		customer_id = self.one("SELECT id FROM contacts WHERE "
								"(deleted, customer) = (False, True) "
								"ORDER BY id LIMIT 1")
		self.invoice_id = self.one("INSERT INTO invoices (customer_id) "
									"VALUES (%s) RETURNING id", (customer_id,))
		self.DB.commit()
		import invoice_window
		self.gui = invoice_window.InvoiceGUI(self.invoice_id)
		self.assertIsNotNone(self.gui.customer_id)
		self.entry = self.gui.builder.get_object('barcode_entry')

	def scan(self):
		self.entry.set_text(self.barcode)
		self.gui.barcode_entry_activate (self.entry)

	def shown(self):
		'''id, qty and price of each line the user can see'''
		return [(row[0], row[1], row[6]) for row in self.gui.invoice_store]

	def delete_first_line(self):
		self.gui.builder.get_object('invoice_selection').select_path('0')
		self.gui.delete_line_item_activated (None)

	def test_a_deleted_line_is_scanned_back_into_view(self):
		self.scan()
		self.scan()
		line_id, price = self.shown()[0][0], self.shown()[0][2]
		self.assertEqual(self.shown(), [(line_id, '2.00', price)])
		self.delete_first_line()
		self.assertEqual(self.shown(), [])
		self.scan()
		# the same line, visible again, with the price the scan sets
		self.assertEqual(self.shown(), [(line_id, '1.00', price)])


class OrderNumberScanTest(DBTestCase):
	"""a vendor's order number or vendor barcode in the scan box adds its
	product; one on several products asks which, and scanning goes on in the
	question's own scan box meanwhile"""
	def setUp(self):
		super().setUp()
		self.cursor.execute(minor_update_block('0.7.44'))
		# not one taking serial numbers, whose quantities show as whole numbers
		self.cursor.execute("SELECT id FROM products WHERE "
							"(deleted, invoice_serial_numbers) = (False, False) "
							"AND id != 19 ORDER BY id LIMIT 1")
		self.product_a = 19
		self.product_b = self.cursor.fetchone()[0]
		for product_id in (self.product_a, self.product_b):
			# barcodes nothing else here scans, so only order numbers match
			self.cursor.execute("UPDATE products SET (barcode, deleted) = "
								"(%s, False) WHERE id = %s",
								('ZZTEST-OWN-%s' % product_id, product_id))
		self.vendor_id = self.one("SELECT id FROM contacts WHERE "
									"(vendor, deleted) = (True, False) "
									"ORDER BY id LIMIT 1")
		self.vendor_name = self.one("SELECT name FROM contacts WHERE id = %s",
									(self.vendor_id,))
		customer_id = self.one("SELECT id FROM contacts WHERE "
								"(deleted, customer) = (False, True) "
								"ORDER BY id LIMIT 1")
		self.invoice_id = self.one("INSERT INTO invoices (customer_id) "
									"VALUES (%s) RETURNING id", (customer_id,))
		self.DB.commit()
		import invoice_window
		self.gui = invoice_window.InvoiceGUI(self.invoice_id)
		self.assertIsNotNone(self.gui.customer_id)
		self.entry = self.gui.builder.get_object('barcode_entry')
		self.choice_entry = self.gui.builder.get_object('scan_choice_entry')
		self.choice_dialog = self.gui.builder.get_object('scan_choice_dialog')

	def order_number(self, product_id, sku = '', vendor_barcode = '',
						deleted = False):
		"""the vendor can have one order number row per product"""
		self.cursor.execute("INSERT INTO vendor_product_numbers "
							"(vendor_id, product_id, vendor_sku, vendor_barcode, "
							"deleted) VALUES (%s, %s, %s, %s, %s) "
							"ON CONFLICT (vendor_id, product_id) DO UPDATE SET "
							"(vendor_sku, vendor_barcode, deleted) = "
							"(EXCLUDED.vendor_sku, EXCLUDED.vendor_barcode, "
							"EXCLUDED.deleted)",
							(self.vendor_id, product_id, sku, vendor_barcode,
							deleted))
		self.DB.commit()

	def scan(self, code, entry = None):
		entry = entry or self.entry
		entry.set_text(code)
		self.gui.barcode_entry_activate (entry)

	def key_event(self, keyval, modifier = Gdk.ModifierType(0)):
		"""a key press as a handler gets it. The Gdk.Event is kept, because its
		key member is only a view into it and is freed along with it"""
		self.event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
		key = self.event.key
		key.keyval = keyval
		key.state = modifier
		return key

	def press(self, code, modifier):
		"""Enter with shift or ctrl held, after typing the code"""
		self.entry.set_text(code)
		self.gui.barcode_entry_key_pressed (self.entry,
								self.key_event(Gdk.KEY_Return, modifier))

	def shown(self):
		"""product id and qty of each line the user can see"""
		return [(row[2], row[1]) for row in self.gui.invoice_store]

	def not_found(self):
		return [(row[1], row[2]) for row in self.gui.barcodes_not_found_store]

	def choose(self, product_id):
		"""a stand-in for the user picking a product in the question"""
		selection = self.gui.builder.get_object('scan_choice_selection')
		for row in self.gui.builder.get_object('scan_choice_store'):
			if row[0] == product_id:
				selection.select_iter(row.iter)
		return Gtk.ResponseType.OK

	def asked(self):
		"""(product id, name, ext_name, vendors) the question offers"""
		return [tuple(row) for row in
				self.gui.builder.get_object('scan_choice_store')]

	def no_question(self):
		"""the question must not open; Dialog.run would map it"""
		return mock.patch.object(self.choice_dialog, 'run',
							side_effect = AssertionError('the question opened'))

	def test_an_order_number_adds_its_product(self):
		self.order_number(self.product_a, sku = 'ZZTEST-ORDER-A')
		with self.no_question():
			self.scan('ZZTEST-ORDER-A')
		self.assertEqual(self.shown(), [(self.product_a, '1.00')])
		price = self.gui.invoice_store[0][6]
		self.assertNotEqual(price, '') # the customer's price, as a barcode gets

	def test_a_second_scan_adds_to_the_same_line(self):
		self.order_number(self.product_a, sku = 'ZZTEST-ORDER-A')
		self.scan('ZZTEST-ORDER-A')
		self.scan('ZZTEST-ORDER-A')
		self.assertEqual(self.shown(), [(self.product_a, '2.00')])

	def test_capitals_and_spaces_around_it_do_not_count(self):
		self.order_number(self.product_a, sku = 'ZZTEST-ORDER-A')
		self.scan('  zztest-order-a ')
		self.assertEqual(self.shown(), [(self.product_a, '1.00')])

	def test_a_vendor_barcode_adds_its_product(self):
		self.order_number(self.product_a, vendor_barcode = 'ZZTEST-VENDOR-BC')
		self.scan('ZZTEST-VENDOR-BC')
		self.assertEqual(self.shown(), [(self.product_a, '1.00')])

	def test_the_product_barcode_comes_before_an_order_number(self):
		# another product carries this product's barcode as an order number
		self.order_number(self.product_b, sku = 'ZZTEST-OWN-19')
		with self.no_question():
			self.scan('ZZTEST-OWN-19')
		self.assertEqual(self.shown(), [(self.product_a, '1.00')])

	def test_a_deleted_order_number_is_not_found(self):
		self.order_number(self.product_a, sku = 'ZZTEST-ORDER-A', deleted = True)
		with mock.patch.object(Gtk.Dialog, 'run') as run:
			self.scan('ZZTEST-ORDER-A')
		run.assert_called_once()
		self.assertEqual(self.not_found(), [(1, 'ZZTEST-ORDER-A')])
		self.assertEqual(self.shown(), [])

	def test_a_deleted_product_is_not_found(self):
		self.order_number(self.product_a, sku = 'ZZTEST-ORDER-A')
		self.cursor.execute("UPDATE products SET deleted = True WHERE id = %s",
							(self.product_a,))
		self.DB.commit()
		with mock.patch.object(Gtk.Dialog, 'run'):
			self.scan('ZZTEST-ORDER-A')
		self.assertEqual(self.not_found(), [(1, 'ZZTEST-ORDER-A')])

	def test_blank_order_numbers_match_nothing(self):
		"""the real data has order numbers that are only spaces"""
		self.order_number(self.product_a, sku = '   ')
		self.order_number(self.product_b, sku = '   ')
		with mock.patch.object(Gtk.Dialog, 'run'):
			self.scan('   ')
		self.assertEqual(self.not_found(), [(1, '   ')])
		self.assertEqual(self.shown(), [])

	def test_an_order_number_on_two_products_asks_which(self):
		self.order_number(self.product_a, sku = 'ZZTEST-TWO')
		self.order_number(self.product_b, sku = 'ZZTEST-TWO')
		def answer():
			self.assertEqual(sorted(row[0] for row in self.asked()),
								sorted([self.product_a, self.product_b]))
			self.assertEqual({row[3] for row in self.asked()},
								{self.vendor_name})
			self.assertIn('ZZTEST-TWO', self.gui.builder.get_object(
											'scan_choice_label').get_text())
			return self.choose(self.product_b)
		with mock.patch.object(self.choice_dialog, 'run', side_effect = answer):
			self.scan('ZZTEST-TWO')
		self.assertEqual(self.shown(), [(self.product_b, '1.00')])

	def test_cancelling_the_question_adds_nothing(self):
		self.order_number(self.product_a, sku = 'ZZTEST-TWO')
		self.order_number(self.product_b, sku = 'ZZTEST-TWO')
		for response in (Gtk.ResponseType.CANCEL, Gtk.ResponseType.DELETE_EVENT):
			with mock.patch.object(self.choice_dialog, 'run',
									return_value = response):
				self.scan('ZZTEST-TWO')
		self.assertEqual(self.shown(), [])

	def test_scans_in_the_question_go_on_the_invoice(self):
		self.order_number(self.product_a, sku = 'ZZTEST-TWO',
							vendor_barcode = 'ZZTEST-ONLY-A')
		self.order_number(self.product_b, sku = 'ZZTEST-TWO')
		def answer():
			# the focus widget of the question; has_focus () needs it on screen
			self.assertTrue(self.choice_entry.is_focus())
			self.scan('ZZTEST-ONLY-A', self.choice_entry)
			self.scan('ZZTEST-OWN-19', self.choice_entry) # a product barcode
			# on the invoice already, while the question is still open
			self.assertEqual(self.shown(), [(self.product_a, '2.00')])
			return self.choose(self.product_b)
		with mock.patch.object(self.choice_dialog, 'run', side_effect = answer):
			self.scan('ZZTEST-TWO')
		self.assertEqual(sorted(self.shown()), sorted(
							[(self.product_a, '2.00'), (self.product_b, '1.00')]))

	def test_a_code_needing_a_question_waits_for_the_open_one(self):
		# the same two products under a second code, the vendor barcode
		self.order_number(self.product_a, sku = 'ZZTEST-TWO',
							vendor_barcode = 'ZZTEST-TWO-AGAIN')
		self.order_number(self.product_b, sku = 'ZZTEST-TWO',
							vendor_barcode = 'ZZTEST-TWO-AGAIN')
		label = self.gui.builder.get_object('scan_choice_label')
		questions = []
		def answer():
			questions.append(label.get_text().split()[0])
			if len(questions) == 1:
				self.scan('ZZTEST-TWO-AGAIN', self.choice_entry)
				self.assertEqual(len(questions), 1) # not asked inside this one
				return self.choose(self.product_a)
			return self.choose(self.product_b)
		with mock.patch.object(self.choice_dialog, 'run', side_effect = answer):
			self.scan('ZZTEST-TWO')
		self.assertEqual(questions, ['ZZTEST-TWO', 'ZZTEST-TWO-AGAIN'])
		self.assertEqual(sorted(self.shown()), sorted(
							[(self.product_a, '1.00'), (self.product_b, '1.00')]))
		self.assertFalse(self.gui.choosing_scan)
		self.assertEqual(self.gui.scan_choices, [])

	def test_typing_in_the_list_starts_a_scan_in_the_scan_box(self):
		"""a scan in the list would end on Enter and pick the highlighted row"""
		treeview = self.gui.builder.get_object('scan_choice_treeview')
		def key(keyval):
			return self.gui.scan_choice_treeview_key_pressed (treeview,
														self.key_event(keyval))
		self.choice_entry.set_text('LAST SCAN')
		self.assertTrue(key(Gdk.KEY_Z))
		self.assertEqual(self.choice_entry.get_text(), 'Z')
		self.assertFalse(key(Gdk.KEY_Return)) # still picks in the list
		self.assertFalse(key(Gdk.KEY_Down))
		self.assertEqual(self.choice_entry.get_text(), 'Z')

	def test_shift_enter_takes_one_off_by_order_number(self):
		self.order_number(self.product_a, sku = 'ZZTEST-ORDER-A')
		self.scan('ZZTEST-ORDER-A')
		self.scan('ZZTEST-ORDER-A')
		self.press('ZZTEST-ORDER-A', Gdk.ModifierType.SHIFT_MASK)
		self.assertEqual(self.shown(), [(self.product_a, '1.00')])

	def test_ctrl_enter_changes_the_selected_line_by_order_number(self):
		self.order_number(self.product_b, sku = 'ZZTEST-ORDER-B')
		self.scan('ZZTEST-OWN-19')
		self.gui.builder.get_object('invoice_selection').select_path('0')
		line_id = self.gui.invoice_store[0][0]
		self.press('ZZTEST-ORDER-B', Gdk.ModifierType.CONTROL_MASK)
		self.assertEqual(self.gui.invoice_store[0][0], line_id)
		self.assertEqual(self.shown(), [(self.product_b, '1.00')])

	def test_ctrl_enter_asks_only_when_a_line_is_selected(self):
		self.order_number(self.product_a, sku = 'ZZTEST-TWO')
		self.order_number(self.product_b, sku = 'ZZTEST-TWO')
		self.gui.builder.get_object('invoice_selection').unselect_all()
		with self.no_question():
			self.press('ZZTEST-TWO', Gdk.ModifierType.CONTROL_MASK)


if __name__ == '__main__':
	unittest.main()
