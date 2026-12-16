# test_schema_rules.py
#
# What the database refuses, fills in and follows up by itself since 0.7.48.

import os, sys, unittest
import psycopg2

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from datetime import date
from decimal import Decimal
from harness import minor_update_block
from ledger_fixtures import LedgerTestCase


class SchemaRulesTest (LedgerTestCase):

	def setUp (self):
		super().setUp()
		self.upgrade()

	def upgrade (self):
		self.cursor.execute(minor_update_block('0.7.48'))
		self.DB.commit()

	def refused (self, error, sql, args = None):
		with self.assertRaises(error) as caught:
			self.cursor.execute(sql, args)
		self.DB.rollback()
		return str(caught.exception)

	def test_a_line_without_a_date_has_its_transactions (self):
		account = self.new_account('Rules test', 1)
		transaction = self.new_transaction('2024-12-31')
		day = "INSERT INTO gl_entries (amount, debit_account, " \
				"gl_transaction_id) VALUES (1, %s, %s) RETURNING date_inserted"
		self.assertEqual(self.one(day, (account, transaction)),
							date(2024, 12, 31))
		entry = self.entry('2025-01-02', 1, debit = account,
							transaction_id = transaction)
		self.assertEqual(self.one("SELECT date_inserted FROM gl_entries "
								"WHERE id = %s", (entry,)), date(2025, 1, 2))

	def test_a_transaction_without_a_date_is_refused (self):
		self.refused(psycopg2.errors.NotNullViolation,
						"INSERT INTO gl_transactions (contact_id) "
						"VALUES (NULL)")

	def test_the_year_20223_is_refused (self):
		account = self.new_account('Rules test', 1)
		entry = self.entry('2024-12-31', 1, debit = account)
		self.DB.commit()
		for column in ('date_inserted', 'date_reconciled'):
			message = self.refused(psycopg2.errors.CheckViolation,
						"UPDATE gl_entries SET %s = '20223-05-09' "
						"WHERE id = %%s" % column, (entry,))
			self.assertIn('gl_entries_%s_year' % column, message)
		self.cursor.execute("UPDATE gl_entries SET date_reconciled = NULL "
							"WHERE id = %s", (entry,))

	def test_an_old_row_does_not_stop_the_upgrade (self):
		self.cursor.execute("ALTER TABLE gl_entries "
							"DROP CONSTRAINT gl_entries_date_inserted_year")
		account = self.new_account('Rules test', 1)
		self.entry('20223-05-09', 1, debit = account,
					transaction_id = self.new_transaction('2024-12-31'))
		self.upgrade()

	def test_the_next_check_numbers_fit (self):
		account = self.new_account('Rules test', 1)
		entry = self.entry('2024-12-31', 1, credit = account)
		self.assertEqual(self.one("UPDATE gl_entries SET check_number = 32768 "
								"WHERE id = %s RETURNING check_number",
								(entry,)), 32768)

	def test_a_returned_quantity_keeps_two_decimals (self):
		self.assertEqual(self.one("UPDATE credit_memo_items SET qty = 1.25 "
								"WHERE id = (SELECT min(id) "
								"FROM credit_memo_items) RETURNING qty"),
							Decimal('1.25'))

	def test_an_account_with_a_loan_can_be_renumbered (self):
		self.cursor.execute("ALTER TABLE loans ADD CONSTRAINT strict_again "
							"FOREIGN KEY (liability_account) "
							"REFERENCES gl_accounts (number)")
		self.upgrade()
		account = self.new_account('Rules test', 5)
		loan = self.one("UPDATE loans SET liability_account = %s "
						"WHERE id = (SELECT min(id) FROM loans) RETURNING id",
						(account,))
		number = self.one("SELECT max(number) + 1 FROM gl_accounts")
		self.cursor.execute("UPDATE gl_accounts SET number = %s "
							"WHERE number = %s", (number, account))
		self.assertEqual(self.one("SELECT liability_account FROM loans "
								"WHERE id = %s", (loan,)), number)

	def test_a_lone_foreign_key_is_kept (self):
		self.cursor.execute("SELECT conname FROM pg_constraint WHERE contype = "
							"'f' AND conrelid = 'loans'::regclass AND "
							"pg_get_constraintdef(oid) LIKE "
							"'%(liability_account)%'")
		for name, in self.cursor.fetchall():
			self.cursor.execute('ALTER TABLE loans DROP CONSTRAINT "%s"' % name)
		self.cursor.execute("ALTER TABLE loans ADD CONSTRAINT only_one "
							"FOREIGN KEY (liability_account) "
							"REFERENCES gl_accounts (number)")
		self.upgrade()
		self.assertTrue(self.one("SELECT EXISTS (SELECT 1 FROM pg_constraint "
									"WHERE conname = 'only_one')"))

	def test_a_product_is_saved_after_a_column_is_added (self):
		self.cursor.execute("ALTER TABLE products ADD COLUMN new_one text")
		product = self.one("UPDATE products SET new_one = 'x', "
							"name = name || ' logged' WHERE id = "
							"(SELECT min(id) FROM products) RETURNING id")
		self.cursor.execute("SELECT l.name = p.name, l.cost = p.cost, "
								"l.date_edited = now() FROM log.products AS l "
							"JOIN products AS p ON p.id = l.id "
							"WHERE l.id = %s ORDER BY l.date_edited DESC "
							"LIMIT 1", (product,))
		self.assertEqual(self.cursor.fetchone(), (True, True, True))

	def test_a_sequence_that_fell_behind_catches_up (self):
		self.cursor.execute("CREATE TABLE behind (id serial PRIMARY KEY); "
							"INSERT INTO behind VALUES (1), (7); "
							"CREATE TABLE ahead (id serial PRIMARY KEY); "
							"INSERT INTO ahead VALUES (3); "
							"SELECT setval('ahead_id_seq', 50); "
							"CREATE TABLE unused (id serial PRIMARY KEY); "
							"CREATE SEQUENCE loose_numbers; "
							"CREATE TABLE loose (id bigint PRIMARY KEY "
								"DEFAULT nextval('loose_numbers')); "
							"INSERT INTO loose VALUES (1)")
		self.upgrade()
		for table, following in (('behind', 8), ('ahead', 51), ('unused', 1),
									('loose', 2)):
			self.assertEqual(self.one("INSERT INTO %s DEFAULT VALUES "
										"RETURNING id" % table), following)


if __name__ == '__main__':
	unittest.main()
