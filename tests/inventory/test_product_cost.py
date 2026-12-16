# test_product_cost.py
#
# A product's cost keeps as many decimals as Settings gives purchase order
# prices. It kept whole cents, so a resistor bought at 0.02456 was carried at
# 0.02, and its price on the next bill was taken for a rise every time.

import os, sys
import unittest
from decimal import Decimal
from unittest import mock

# the harness is a directory up, beside the other test folders
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..'))

from harness import DBTestCase, minor_update_block
from gi.repository import Gtk
import pricing

RESISTOR = Decimal('0.02456') # 300 for 7.37, as on a real bill
COLUMNS = (('log', 'products'), ('public', 'manufacturing_items'),
			('public', 'products'))


class CostTextTest (unittest.TestCase):

	def test_every_decimal_there_is_and_always_the_cents (self):
		for cost, text in ((RESISTOR, '0.02456'), (0.02456, '0.02456'),
							(Decimal('1234.50000'), '1,234.50'), (3, '3.00'),
							(Decimal('0.1250'), '0.125'), (0, '0.00')):
			self.assertEqual(pricing.cost_text(cost), text)

	def test_a_price_is_the_next_cent_up_from_a_finer_cost (self):
		for cost, price in ((0.02456, 0.03), (0.02, 0.02), (22.74, 22.74),
							(22.740000000000002, 22.74), (0.0, 0.0),
							(1234.00001, 1234.01)):
			self.assertEqual(pricing.lowest_price(cost), price)


class ProductCostCase (DBTestCase):

	def setUp (self):
		super().setUp()
		self.decimals(5)
		self.cursor.execute(minor_update_block('0.7.49'))
		self.product_id = self.product()
		self.markup_id = self.one("SELECT id FROM customer_markup_percent "
									"WHERE standard")
		self.DB.commit()

	def decimals (self, price_prec):
		self.cursor.execute("UPDATE settings.purchase_order "
							"SET price_prec = %s", (price_prec,))

	def product (self, cost = '0.02', name = 'Cost test resistor'):
		product_id = self.one("INSERT INTO products (name, unit, cost, "
							"tax_rate_id, revenue_account, "
							"default_expense_account) SELECT %s, unit, %s, "
							"tax_rate_id, revenue_account, "
							"default_expense_account FROM products "
							"WHERE NOT expense ORDER BY id LIMIT 1 "
							"RETURNING id", (name, cost))
		# only the insert of a product that leaves it out gets the default
		self.cursor.execute("UPDATE products SET barcode = id::text "
							"WHERE id = %s", (product_id,))
		return product_id

	def cost (self):
		return self.one("SELECT cost FROM products WHERE id = %s",
							(self.product_id,))

	def scales (self):
		self.cursor.execute("SELECT table_schema, table_name, numeric_precision, "
							"numeric_scale FROM information_schema.columns "
							"WHERE column_name = 'cost' "
							"AND (table_schema, table_name) IN %s "
							"ORDER BY 1, 2", (COLUMNS,))
		return self.cursor.fetchall()

	def all_at (self, scale):
		return [table + (16, scale) for table in COLUMNS]


class UpgradeTest (ProductCostCase):

	def test_the_columns_are_as_fine_as_the_setting (self):
		self.assertEqual(self.scales(), self.all_at(5))

	def test_running_it_again_never_takes_decimals_away (self):
		self.cursor.execute("UPDATE products SET cost = %s WHERE id = %s",
							(RESISTOR, self.product_id))
		self.decimals(2)
		self.cursor.execute(minor_update_block('0.7.49'))
		self.assertEqual(self.scales(), self.all_at(5))
		self.assertEqual(self.cost(), RESISTOR)

	def test_a_setting_of_no_decimals_still_leaves_the_cents (self):
		self.cursor.execute("ALTER TABLE products ALTER COLUMN cost "
							"TYPE numeric(12, 2)")
		self.decimals(0)
		self.cursor.execute(minor_update_block('0.7.49'))
		self.assertEqual(self.scales()[2], ('public', 'products', 16, 2))
		self.assertEqual(pricing.cost_digits(), 2)

	def test_the_log_has_the_same_cost (self):
		self.cursor.execute("UPDATE products SET cost = %s WHERE id = %s",
							(RESISTOR, self.product_id))
		self.assertEqual(self.one("SELECT cost FROM log.products WHERE id = %s "
								"AND cost = %s", (self.product_id, RESISTOR)),
							RESISTOR)

	def test_prices_are_worked_out_from_the_whole_cost (self):
		self.cursor.execute("UPDATE products SET cost = %s WHERE id = %s",
							(RESISTOR, self.product_id))
		self.cursor.execute("UPDATE customer_markup_percent "
							"SET markup_percent = 100 WHERE id = %s",
							(self.markup_id,))
		customer = self.one("UPDATE contacts SET markup_percent_id = %s "
							"WHERE id = (SELECT min(id) FROM contacts) "
							"RETURNING id", (self.markup_id,))
		self.assertEqual(self.one("SELECT product_retail_price(%s)",
								(self.product_id,)), RESISTOR * 2)
		self.assertEqual(self.one("SELECT customer_product_price(%s, %s)",
								(customer, self.product_id)), RESISTOR * 2)


class SettingsTest (ProductCostCase):

	def setUp (self):
		super().setUp()
		import settings
		self.gui = settings.GUI()
		self.dialog = self.gui.builder.get_object('precision_dialog')

	def save (self, price_prec, button):
		self.gui.builder.get_object('spinbutton3').set_value(price_prec)
		response = self.dialog.get_response_for_widget(
										self.gui.builder.get_object(button))
		with mock.patch.object(Gtk.Dialog, 'run', return_value = response):
			self.gui.precision_save_clicked(None)

	def test_costs_follow_the_setting (self):
		self.save(6, 'button9')
		self.assertEqual(self.scales(), self.all_at(6))
		self.assertEqual(pricing.cost_digits(), 6)

	def test_cancel_changes_nothing (self):
		self.save(6, 'button10')
		self.assertEqual(self.scales(), self.all_at(5))
		self.assertEqual(self.one("SELECT price_prec "
								"FROM settings.purchase_order"), 5)


class ProductWindowTest (ProductCostCase):

	def window (self):
		import product_edit_main
		gui = product_edit_main.ProductEditMainGUI()
		self.assertNotEqual(gui.select_product(self.product_id), False)
		return gui

	def test_a_typed_cost_is_saved_as_it_was_typed (self):
		gui = self.window()
		spin = gui.get_object('spinbutton1')
		self.assertEqual(spin.get_digits(), 5)
		spin.set_text('0.02456')
		with mock.patch.object(gui, 'show_message') as message, \
				mock.patch.object(gui.window, 'destroy'):
			gui.save_clicked()
		message.assert_not_called()
		self.assertEqual(self.cost(), RESISTOR)

	def test_a_price_below_the_cost_is_a_cent_up (self):
		gui = self.window()
		gui.get_object('spinbutton1').set_value(float(RESISTOR))
		for markup_id, default, markup, sell in gui.markup_prices.rows:
			sell.set_value(0.02)
			self.assertEqual(sell.get_value(), 0.03)


class CostUpdateTest (ProductCostCase):

	def setUp (self):
		super().setUp()
		import unprocessed_po
		vendor_id = self.one("SELECT id FROM contacts WHERE vendor "
							"ORDER BY id LIMIT 1")
		po_id = self.one("INSERT INTO purchase_orders (vendor_id, closed) "
							"VALUES (%s, True) RETURNING id", (vendor_id,))
		self.cursor.execute("INSERT INTO purchase_order_items "
							"(purchase_order_id, qty, product_id, remark, price, "
							"ext_price, canceled, expense_account, order_number) "
							"SELECT %s, 300, id, '', 0.02, 6, False, "
							"default_expense_account, '' FROM products "
							"WHERE id = %s", (po_id, self.product_id))
		self.DB.commit()
		self.gui = unprocessed_po.GUI(po_id)
		self.dialog = mock.Mock()
		self.dialog.run.return_value = Gtk.ResponseType.ACCEPT
		get_object = self.gui.get_object
		patch = mock.patch.object(self.gui, 'get_object', side_effect =
				lambda name: self.dialog if name == 'cost_update_dialog'
							else get_object(name))
		patch.start()
		self.addCleanup(patch.stop)

	def test_the_same_price_is_offered_once (self):
		self.gui.price_edited(None, 0, '0.02456')
		self.dialog.run.assert_called_once_with()
		self.assertEqual(self.gui.get_object('label13').get_label(), '$0.02')
		self.assertEqual(self.cost(), RESISTOR)
		self.gui.price_edited(None, 0, '0.02456')
		self.dialog.run.assert_called_once_with()
		self.assertEqual(self.gui.get_object('label13').get_label(), '$0.02456')

	def test_spread_expenses_are_offered_once_as_well (self):
		expense = self.one("SELECT id FROM products WHERE expense "
							"AND NOT deleted ORDER BY id LIMIT 1")
		self.cursor.execute("INSERT INTO purchase_order_items "
							"(purchase_order_id, qty, product_id, remark, price, "
							"ext_price, canceled, order_number) "
							"VALUES (%s, 1, %s, '', 10, 10, False, '')",
							(self.gui.purchase_order_id, expense))
		self.DB.commit()
		# 10.00 over 300 is 0.0333..., which no cost can hold
		self.gui.calculate_cost_clicked(None)
		self.gui.calculate_cost_clicked(None)
		self.dialog.run.assert_called_once_with()
		self.assertEqual(self.cost(), Decimal('0.05333'))


class ListTest (ProductCostCase):
	'''A list that holds a cost as a gfloat makes 1234.56006 of 1234.56. The
	cents in the database used to put that right when it was saved.'''

	def test_an_expense_product_keeps_its_price (self):
		import expense_products
		self.cursor.execute("UPDATE products SET (expense, cost) = "
							"(True, 1234.56) WHERE id = %s", (self.product_id,))
		self.DB.commit()
		gui = expense_products.GUI()
		for row in gui.expense_products_store:
			if row[0] == self.product_id:
				gui.product_expense_name_renderer_edited(None, row.path, 'Freight X')
		self.assertEqual(self.one("SELECT name FROM products WHERE id = %s",
								(self.product_id,)), 'Freight X')
		self.assertEqual(self.cost(), Decimal('1234.56'))

	def test_an_imported_product_keeps_its_cost (self):
		from admin import product_import
		gui = product_import.ProductsImportGUI()
		gui.get_object('product_import_store').append(['Cost import test', '', '',
							'', 1234.56, 0, 0, True, True, False, False, True])
		# the import lets other windows react between its insert and its commit,
		# and one left over from another test can roll it back
		with mock.patch.object(product_import, 'Gtk') as gtk:
			gtk.events_pending.return_value = False
			gui.import_with_generated_barcodes()
		self.assertEqual(self.one("SELECT cost FROM products "
								"WHERE name = 'Cost import test'"),
							Decimal('1234.56'))

	def test_an_exported_product_keeps_its_cost (self):
		from admin import data_export
		self.cursor.execute("UPDATE products SET cost = 1234.56 WHERE id = %s",
							(self.product_id,))
		self.DB.commit()
		gui = data_export.DataExportUI()
		gui.populate_products()
		self.assertEqual([row[4] for row in
							gui.builder.get_object('product_export_store')
							if row[0] == 'Cost test resistor'], [1234.56])


class AssemblyTest (ProductCostCase):

	def setUp (self):
		super().setUp()
		self.cursor.execute("UPDATE products SET cost = %s WHERE id = %s",
							(RESISTOR, self.product_id))
		self.built_id = self.product('1.00', 'Cost test board')
		self.cursor.execute("UPDATE products SET manufactured = True "
							"WHERE id = %s", (self.built_id,))
		self.version_id = self.one("INSERT INTO product_assembly_versions "
							"(product_id, version_name, active) "
							"VALUES (%s, 'A', True) RETURNING id",
							(self.built_id,))
		self.cursor.execute("INSERT INTO product_assembly_items "
							"(manufactured_product_id, qty, assembly_product_id, "
							"version_id) VALUES (%s, 30, %s, %s)",
							(self.built_id, self.product_id, self.version_id))
		self.DB.commit()

	def test_the_product_is_made_up_of_the_whole_cost_of_its_parts (self):
		from manufacturing import assembled_products
		gui = assembled_products.AssembledProductsGUI()
		gui.manufactured_product_id = self.built_id
		gui.version_id = self.version_id
		gui.populate_product_assembly_store()
		column = gui.builder.get_object('treeviewcolumn5')
		row = gui.assembly_store[0]
		column.cell_set_cell_data(gui.assembly_store, row.iter, False, False)
		self.assertEqual(column.get_cells()[0].get_property('text'), '0.02456')
		gui.calculate_row_total(row.iter)
		self.assertAlmostEqual(row[6], 0.7368)
		row[5] = 25.64
		column.cell_set_cell_data(gui.assembly_store, row.iter, False, False)
		self.assertEqual(column.get_cells()[0].get_property('text'), '25.64')
		with mock.patch.object(Gtk.Dialog, 'run',
								return_value = Gtk.ResponseType.ACCEPT):
			gui.update_prices_clicked(None)
		self.assertEqual(self.one("SELECT cost FROM products WHERE id = %s",
								(self.built_id,)), Decimal('0.73680'))
		self.assertEqual(gui.builder.get_object('product_cost_label')
							.get_label(), '$0.7368')

	def test_a_project_takes_the_whole_cost (self):
		from manufacturing import project_edit_main
		project_id = self.one("INSERT INTO manufacturing_projects (product_id, "
							"version_id, name, qty, active) "
							"VALUES (%s, %s, 'Cost test', 10, True) "
							"RETURNING id", (self.built_id, self.version_id))
		project_edit_main.ProjectEditGUI.sync_manufacturing_items(
								mock.Mock(), project_id, self.version_id, 10)
		self.cursor.execute("SELECT qty, cost, ext_cost FROM manufacturing_items "
							"WHERE manufacturing_project_id = %s", (project_id,))
		self.assertEqual(self.cursor.fetchall(),
							[(300, RESISTOR, Decimal('7.37'))])


if __name__ == '__main__':
	unittest.main()
