# test_focus_reload.py
#
# A window gets focus back after every dialog, menu and click elsewhere. Three
# of them used to fetch every product or every contact each time, 80 to 130 KB
# a click, which is what a laptop on a phone's hotspot pays for. Products and
# contacts are notified about, so they are fetched again only after a change.

import os, sys, unittest
from unittest import mock

# the harness is a directory up, beside the other test folders
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase
import db_connection
import psycopg2.extensions

ALL_PRODUCTS = 'FROM products WHERE'
ALL_CONTACTS = 'FROM contacts WHERE deleted'
ORDER_NUMBERS = 'SELECT product_id, vendor_sku'


class FocusTestCase (DBTestCase):

	def setUp (self):
		super().setUp()
		# the windows other tests leave open would answer a signal as well, and
		# their queries be counted with the ones of the window tested here
		patch = mock.patch.dict(db_connection.broadcaster.handlers, clear = True)
		patch.start()
		self.addCleanup(patch.stop)

	def queries (self, do, *args):
		"what the window asks the server while it does this"
		asked = []
		class Recorder (psycopg2.extensions.cursor):
			def execute (self, query, args = None):
				asked.append(' '.join(query.split()))
				return psycopg2.extensions.cursor.execute(self, query, args)
		real = self.DB.cursor
		with mock.patch.object(self.DB, 'cursor',
								lambda: real(cursor_factory = Recorder)):
			do(*args)
		return asked

	def count (self, asked, text):
		return sum(text in query for query in asked)

	def emit (self, signal):
		db_connection.broadcaster.emit(signal)


class AssembledProductsFocusTest (FocusTestCase):

	def setUp (self):
		super().setUp()
		from manufacturing import assembled_products
		self.gui = assembled_products.AssembledProductsGUI()
		self.addCleanup(self.gui.destroy, None)

	def focus (self):
		return self.count(self.queries(self.gui.focus, None, None),
							ALL_PRODUCTS)

	def test_focus_alone_fetches_no_products (self):
		self.assertGreater(len(self.gui.product_store), 0)
		self.assertEqual(self.focus(), 0)

	def test_a_changed_product_is_fetched_on_the_next_focus_only (self):
		self.emit('products_changed')
		self.assertEqual(self.focus(), 2) # products, and the manufactured ones
		self.assertEqual(self.focus(), 0)

	def test_a_renamed_product_is_seen (self):
		product_id = self.gui.product_store[0][0]
		self.cursor.execute("UPDATE products SET name = 'AAA renamed' "
							"WHERE id = %s", (product_id,))
		self.DB.commit()
		self.emit('products_changed')
		self.gui.focus(None, None)
		self.assertIn('AAA renamed', [row[1] for row in self.gui.product_store])

	def test_the_prices_are_still_looked_at_every_time (self):
		self.gui.manufactured_product_id = self.gui.product_store[0][0]
		asked = self.queries(self.gui.focus, None, None)
		self.assertEqual(self.count(asked, 'product_retail_price'), 1)


class ResourceManagementFocusTest (FocusTestCase):

	def setUp (self):
		super().setUp()
		from resources import resource_management
		self.gui = resource_management.ResourceManagementGUI()
		self.addCleanup(self.gui.destroy, None)

	def focus (self):
		return self.count(self.queries(self.gui.focus_in_event, None, None),
							ALL_CONTACTS)

	def test_focus_alone_fetches_no_contacts (self):
		self.assertGreater(len(self.gui.contact_store), 0)
		self.assertEqual(self.focus(), 0)
		self.assertGreater(len(self.gui.contact_store), 0)

	def test_a_changed_contact_is_fetched_on_the_next_focus_only (self):
		self.emit('contacts_changed')
		self.assertEqual(self.focus(), 1)
		self.assertEqual(self.focus(), 0)

	def test_the_tags_are_still_fetched_every_time (self):
		asked = self.queries(self.gui.focus_in_event, None, None)
		self.assertEqual(self.count(asked, 'FROM resource_tags'), 1)


class PurchaseOrderFocusTest (FocusTestCase):

	def setUp (self):
		super().setUp()
		import purchase_order_window
		self.product_ids = [row[0] for row in self.rows(
							"SELECT id FROM products WHERE deleted = False "
							"ORDER BY id LIMIT 2")]
		self.vendor_id = self.new_vendor('first')
		self.other_vendor_id = self.new_vendor('second')
		self.number(self.vendor_id, self.product_ids[0], 'TEST-1')
		self.gui = purchase_order_window.PurchaseOrderGUI()
		self.gui.select_vendor(str(self.vendor_id))

	def tearDown (self):
		try:
			super().tearDown()
		finally:
			# advisory locks belong to the session and outlive the rollback
			self.DB.execute("SELECT pg_advisory_unlock_all()")

	def rows (self, sql, args = None):
		self.cursor.execute(sql, args)
		return self.cursor.fetchall()

	def new_vendor (self, name):
		return self.one("INSERT INTO contacts (name, vendor, "
							"markup_percent_id, terms_and_discounts_id) "
						"SELECT %s, True, "
							"(SELECT min(id) FROM customer_markup_percent), "
							"(SELECT min(id) FROM terms_and_discounts) "
						"RETURNING id", (name,))

	def number (self, vendor_id, product_id, sku):
		self.cursor.execute("INSERT INTO vendor_product_numbers "
							"(vendor_id, product_id, vendor_sku) "
							"VALUES (%s, %s, %s)", (vendor_id, product_id, sku))
		self.DB.commit()

	def numbers (self):
		return sorted(row[1] for row in self.gui.order_number_store)

	def test_choosing_a_vendor_loads_its_order_numbers (self):
		self.assertEqual(self.numbers(), ['TEST-1'])
		self.gui.select_vendor(str(self.other_vendor_id))
		self.assertEqual(self.numbers(), [])
		self.gui.select_vendor(str(self.vendor_id))
		self.assertEqual(self.numbers(), ['TEST-1'])

	def test_focus_alone_fetches_neither_products_nor_order_numbers (self):
		asked = self.queries(self.gui.focus, None, None)
		self.assertEqual(self.count(asked, ALL_PRODUCTS), 0)
		self.assertEqual(self.count(asked, ORDER_NUMBERS), 0)
		self.assertEqual(self.numbers(), ['TEST-1'])

	def test_the_vendors_are_still_fetched_every_time (self):
		# the list also says which vendors have an open order
		asked = self.queries(self.gui.focus, None, None)
		self.assertEqual(self.count(asked, 'FROM contacts AS c_outer'), 1)

	def test_an_order_number_added_elsewhere_is_there_after_focus (self):
		self.number(self.vendor_id, self.product_ids[1], 'TEST-2')
		self.gui.focus(None, None)
		self.assertEqual(self.numbers(), ['TEST-1', 'TEST-2'])

	def test_an_order_number_edited_elsewhere_is_there_after_focus (self):
		self.cursor.execute("UPDATE vendor_product_numbers "
							"SET vendor_sku = 'TEST-9' WHERE vendor_id = %s",
							(self.vendor_id,))
		self.DB.commit()
		self.gui.focus(None, None)
		self.assertEqual(self.numbers(), ['TEST-9'])

	def test_a_changed_product_is_fetched_at_once (self):
		asked = self.queries(self.emit, 'products_changed')
		self.assertEqual(self.count(asked, ALL_PRODUCTS), 1)


if __name__ == '__main__':
	unittest.main()
