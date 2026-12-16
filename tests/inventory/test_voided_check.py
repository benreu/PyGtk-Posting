# test_voided_check.py
#
# Voided check, in the bank statement's window menu. It posted the check and
# never committed it, so the next thing that rolled back took it out again, and
# so did closing Posting.

import os, sys
import unittest
from datetime import date
from unittest import mock

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase
from gi.repository import Gtk

BANK, CHECK_NUMBER = 19901, 5150


class VoidedCheckTest (DBTestCase):

	def setUp (self):
		super().setUp()
		self.cursor.execute("INSERT INTO gl_accounts (number, name, type, "
							"bank_account, check_writing) "
							"VALUES (%s, 'Test bank', 1, True, True)", (BANK,))
		self.DB.commit()
		import bank_statement
		self.gui = bank_statement.GUI()
		self.addCleanup(self.gui.window.destroy)
		self.get = self.gui.get_object

	def void (self, response = Gtk.ResponseType.ACCEPT):
		self.get('combobox3').set_active_id(str(BANK))
		self.get('entry3').set_text(str(CHECK_NUMBER))
		self.gui.voided_cheque_calendar.set_date(date.today())
		self.assertTrue(self.get('button6').get_sensitive(),
							self.get('button6').get_label())
		dialog = self.get('check_dialog')
		with mock.patch.object(type(dialog), 'run', lambda self: response):
			self.gui.voided_cheque_activated(None)

	def saved (self):
		"the voided checks still there once something rolls back"
		self.DB.rollback()
		self.cursor.execute("SELECT debit_account, credit_account, amount, "
								"date_inserted, source_type FROM gl_entries "
							"WHERE check_number = %s AND credit_account = %s",
							(CHECK_NUMBER, BANK))
		return self.cursor.fetchall()

	def test_it_is_saved (self):
		self.void()
		self.assertEqual(self.saved(),
							[(BANK, BANK, 0, date.today(), 'voided_check')])

	def test_it_is_listed_with_the_account_chosen (self):
		self.get('combobox1').set_active_id(str(BANK))
		self.assertEqual(self.gui.account_number, str(BANK))
		self.void()
		# on both sides of the account, and the list has a row for each side
		self.assertCountEqual([(row[1], row[7], row[9])
							for row in self.gui.bank_transaction_store],
							[(str(CHECK_NUMBER), '', '0.00'),
							(str(CHECK_NUMBER), '0.00', '')])
		self.assertEqual(len(self.saved()), 1)

	def test_cancel_posts_nothing (self):
		self.void(Gtk.ResponseType.CANCEL)
		self.assertEqual(self.saved(), [])


if __name__ == '__main__':
	unittest.main()
