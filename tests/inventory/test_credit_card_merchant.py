# test_credit_card_merchant.py
#
# The credit card merchant window: what it posts, what it will not, and that
# the headings name the accounts it would post to.

import os, sys
import unittest
from datetime import date
from decimal import Decimal

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase
from credit_card_merchant import (CreditCardMerchantGUI, DEBIT_TITLE,
									CREDIT_TITLE)

DEBIT, CREDIT = 'treeview2', 'treeview1'
FEES, RETURNS, BANK, OTHER_BANK = 39901, 49901, 19901, 19902


class CreditCardMerchantTest (DBTestCase):

	def setUp (self):
		super().setUp()
		for number, name, type_, bank in (
							(399, 'Test expenses', 3, False),
							(FEES, 'Test card fees', 3, False),
							(499, 'Test revenue', 4, False),
							(RETURNS, 'Test card returns', 4, False),
							(BANK, 'Test bank', 1, True),
							(OTHER_BANK, 'Test other bank', 1, True)):
			self.cursor.execute("INSERT INTO gl_accounts "
							"(number, name, type, parent_number, bank_account) "
							"VALUES (%s, %s, %s, %s, %s)", (number, name, type_,
							{FEES: 399, RETURNS: 499}.get(number), bank))
		self.DB.commit()
		self.gui = CreditCardMerchantGUI()
		self.get = self.gui.builder.get_object
		self.button = self.get('button2')
		self.last = self.one("SELECT COALESCE(max(id), 0) FROM gl_transactions")

	def choose (self, treeview, number):
		"as a click does, and an arrow key: the selection is all that moves"
		treeview = self.get(treeview)
		found = []
		treeview.get_model().foreach(lambda model, path, iter_:
					found.append(path.copy()) if model[iter_][0] == number else None)
		self.assertEqual(len(found), 1, number)
		treeview.expand_to_path(found[0])
		treeview.get_selection().select_path(found[0])

	def refused (self, reason):
		self.assertEqual(self.button.get_label(), reason)
		self.assertFalse(self.button.get_sensitive())

	def posted (self):
		self.cursor.execute("SELECT debit_account, credit_account, amount, "
								"ge.date_inserted, gt.date_inserted, "
								"transaction_description, source_type "
								"FROM gl_entries AS ge JOIN gl_transactions AS gt "
								"ON gt.id = ge.gl_transaction_id "
								"WHERE gt.id > %s ORDER BY ge.id", (self.last,))
		return self.cursor.fetchall()

	def test_a_fee_is_posted (self):
		self.get('spinbutton1').set_value(12.35)
		self.choose(DEBIT, FEES)
		self.choose(CREDIT, BANK)
		self.get('entry1').set_text(date.today().isoformat())
		self.assertEqual(self.button.get_label(), 'Post transaction')
		self.assertTrue(self.button.get_sensitive())
		self.button.clicked()
		day, amount = date.today(), Decimal('12.35')
		rest = (amount, day, day, 'Credit card merchant', 'journal_entry')
		self.assertEqual(self.posted(),
							[(FEES, None) + rest, (None, BANK) + rest])
		self.assertEqual(self.one("SELECT count(*) FROM gl_transactions "
									"WHERE id > %s", (self.last,)), 1)
		self.assertFalse(self.gui.exists) # so the menu opens a new one

	def test_the_headings_follow_the_selection (self):
		debit, credit = self.get('treeviewcolumn1'), self.get('treeviewcolumn2')
		self.assertEqual((debit.get_title(), credit.get_title()),
							(DEBIT_TITLE, CREDIT_TITLE))
		self.choose(DEBIT, BANK)
		self.choose(CREDIT, RETURNS)
		self.assertEqual((debit.get_title(), credit.get_title()),
							('Test bank+', 'Test card returns+'))
		self.choose(DEBIT, FEES)
		self.choose(CREDIT, OTHER_BANK)
		self.assertEqual((debit.get_title(), credit.get_title()),
							('Test card fees+', 'Test other bank-'))
		self.get('button3').clicked() # refresh accounts
		self.assertEqual((debit.get_title(), credit.get_title()),
							(DEBIT_TITLE, CREDIT_TITLE))

	def test_what_is_missing (self):
		self.refused('Amount is $0.00')
		self.get('spinbutton1').set_value(5)
		self.refused('No credit account selected')
		self.choose(CREDIT, 499)
		self.refused('Credit parent account selected')
		self.choose(CREDIT, BANK)
		self.refused('No debit account selected')
		self.choose(DEBIT, 399)
		self.refused('Debit parent account selected')
		self.choose(DEBIT, BANK)
		self.refused('Debit and credit are the same account')
		self.choose(DEBIT, FEES)
		self.assertTrue(self.button.get_sensitive())
		# moved on to the parent again, after it could have been posted
		self.choose(DEBIT, 399)
		self.refused('Debit parent account selected')
		self.choose(DEBIT, FEES)
		self.get('entry1').set_text('garbage')
		self.get('entry1').emit('activate')
		self.refused("'garbage' is not a date")
		self.button.clicked()
		self.assertEqual(self.posted(), [])

	def test_a_date_still_being_typed_is_the_one_that_counts (self):
		self.get('spinbutton1').set_value(5)
		self.choose(DEBIT, FEES)
		self.choose(CREDIT, BANK)
		self.get('entry1').set_text('garbage')
		self.button.clicked()
		self.refused("'garbage' is not a date")
		self.assertEqual(self.posted(), [])

	def test_refresh_lets_go_of_the_accounts (self):
		self.get('spinbutton1').set_value(5)
		self.choose(DEBIT, FEES)
		self.choose(CREDIT, BANK)
		self.get('button3').clicked()
		self.refused('No credit account selected')


if __name__ == '__main__':
	unittest.main()
