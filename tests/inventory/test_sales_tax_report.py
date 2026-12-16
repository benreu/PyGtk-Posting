# test_sales_tax_report.py
#
# Sales tax is reported by the date on the invoice. The report went by the day
# the invoice was made, so one made in a tax year already filed and posted after
# it was on no return.

import os, sys
import unittest
from datetime import date
from decimal import Decimal

# the harness is a directory up, beside the other test folders
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..'))

from harness import DBTestCase
from reports.sales_tax_report import SalesTaxReportGUI

# long before any real invoice, so nothing else is in the totals
FEBRUARY, MARCH = date(1991, 2, 20), date(1991, 3, 12)
FIRST, LAST = date(1991, 3, 1), date(1992, 2, 29)
TAX, SALES = Decimal('8.00'), Decimal('100.00')


class SalesTaxReportTest (DBTestCase):

	def setUp (self):
		super().setUp()
		self.customer_id = self.one("SELECT id FROM contacts ORDER BY id LIMIT 1")
		self.product_id = self.one("SELECT id FROM products ORDER BY id LIMIT 1")
		self.tax_rate_id = self.one("INSERT INTO tax_rates (name, rate, standard, "
									"tax_letter, tax_received_account) "
									"VALUES ('Test tax', 8, False, 'T', "
									"(SELECT min(number) FROM gl_accounts)) "
									"RETURNING id")
		self.DB.commit()

	def invoice (self, made, dated, posted = True, canceled = False):
		invoice_id = self.one("INSERT INTO invoices (customer_id, date_created, "
								"dated_for, posted, canceled) "
								"VALUES (%s, %s, %s, %s, %s) RETURNING id",
								(self.customer_id, made, dated, posted, canceled))
		self.cursor.execute("INSERT INTO invoice_items (invoice_id, qty, "
							"product_id, tax_rate_id, price, tax, ext_price) "
							"VALUES (%s, 1, %s, %s, %s, %s, %s)",
							(invoice_id, self.product_id, self.tax_rate_id,
							SALES, TAX, SALES))
		self.DB.commit()

	def assert_report (self, start, end, invoices):
		gui = SalesTaxReportGUI()
		gui.start_calendar.set_date(start)
		gui.end_calendar.set_date(end)
		tax = self.one("SELECT (%s * %s)::money", (TAX, invoices))
		sales = self.one("SELECT (%s * %s)::money", (SALES, invoices))
		self.assertEqual([tuple(row) for row in gui.tax_store],
							[('Test tax', tax, sales)] if invoices else [])
		self.assertEqual(gui.builder.get_object('label4').get_label(), tax)
		self.assertEqual(gui.builder.get_object('label6').get_label(), sales)

	def test_an_invoice_is_in_the_year_it_is_dated_for (self):
		self.invoice(FEBRUARY, MARCH)
		self.assert_report(FIRST, LAST, 1)
		self.assert_report(date(1990, 3, 1), date(1991, 2, 28), 0)

	def test_one_dated_back_is_in_the_earlier_year (self):
		self.invoice(MARCH, FEBRUARY)
		self.assert_report(FIRST, LAST, 0)
		self.assert_report(date(1990, 3, 1), date(1991, 2, 28), 1)

	def test_the_first_and_the_last_day_count (self):
		self.invoice(FEBRUARY, FIRST)
		self.invoice(FEBRUARY, LAST)
		self.assert_report(FIRST, LAST, 2)

	def test_one_without_an_invoice_date_is_not_lost (self):
		self.invoice(MARCH, None)
		self.assert_report(FIRST, LAST, 1)

	def test_only_posted_invoices_count (self):
		self.invoice(MARCH, MARCH, posted = False)
		self.invoice(MARCH, MARCH, canceled = True)
		self.assert_report(FIRST, LAST, 0)


if __name__ == '__main__':
	unittest.main()
