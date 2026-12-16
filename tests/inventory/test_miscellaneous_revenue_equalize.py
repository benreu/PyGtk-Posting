import unittest
from datetime import date
from decimal import Decimal
import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase

DAY = date(2026, 6, 15)


class MiscellaneousRevenueEqualizeTest(DBTestCase):
	'''Equalize in the miscellaneous revenue window splits the amount into
	whole cents that add up to it. It used to round every share alike: 10.00
	over three rows was 3.33 each, 9.99 in all, and the window then refused to
	post until somebody put the cent back by hand'''

	def setUp(self):
		super().setUp()
		self.accounts = [self.new_account('Equalize revenue %d' % n)
							for n in range(3)]
		contact = self.one("SELECT id::text FROM contacts "
							"WHERE deleted = False ORDER BY id LIMIT 1")
		self.DB.commit()
		from miscellaneous_revenue import MiscellaneousRevenueGUI
		self.gui = MiscellaneousRevenueGUI()
		self.addCleanup(self.gui.window.destroy)
		self.store = self.gui.builder.get_object('revenue_store')
		self.gui.contact_id = contact
		self.gui.calendar.set_date(DAY)
		self.gui.payment_method.check_entry.set_text('1001')

	def new_account(self, name):
		number = self.one("SELECT COALESCE(MAX(number), 4000) + 1 "
							"FROM gl_accounts WHERE number BETWEEN 4000 AND 4999")
		return self.one("INSERT INTO gl_accounts (name, type, number, "
						"parent_number, revenue_account) "
						"VALUES (%s, 4, %s, 4000, True) RETURNING number",
						(name, number))

	def equalize(self, count, total):
		"the amounts Equalize gives count rows of a payment of total"
		for account in self.accounts[:count]:
			self.gui.add_row_clicked(None)
			self.store[-1][0] = account
		self.gui.builder.get_object('spinbutton1').set_value(total)
		self.gui.equalize_clicked(None)
		return [row[3] for row in self.store]

	def can_post(self):
		return self.gui.builder.get_object('box_post_buttons').get_visible()

	def test_a_cent_too_few_goes_to_the_top_row(self):
		self.assertEqual(self.equalize(3, 10.00), ['3.34', '3.33', '3.33'])
		self.assertTrue(self.can_post())

	def test_a_cent_too_many_is_not_added(self):
		# 3.67 each would be 11.01
		self.assertEqual(self.equalize(3, 11.00), ['3.67', '3.67', '3.66'])
		self.assertTrue(self.can_post())

	def test_an_odd_cent_split_in_two(self):
		self.assertEqual(self.equalize(2, 98.69), ['49.35', '49.34'])
		self.assertTrue(self.can_post())

	def test_an_even_split_stays_even(self):
		self.assertEqual(self.equalize(2, 10.00), ['5.00', '5.00'])
		self.assertTrue(self.can_post())

	def test_without_rows_nothing_happens(self):
		self.assertEqual(self.equalize(0, 10.00), [])
		self.assertFalse(self.can_post())

	def test_what_is_posted_balances(self):
		self.equalize(3, 10.00)
		before = self.one("SELECT COALESCE(MAX(id), 0) FROM gl_entries")
		self.gui.post_and_clear_clicked(None)
		self.cursor.execute("SELECT debit_account IS NOT NULL, amount "
							"FROM gl_entries WHERE id > %s ORDER BY id",
							(before,))
		self.assertEqual(self.cursor.fetchall(),
						[(True, Decimal('10.00')), (False, Decimal('3.34')),
						(False, Decimal('3.33')), (False, Decimal('3.33'))])


if __name__ == '__main__':
	unittest.main()
