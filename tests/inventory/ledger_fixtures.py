'''accounts and entries made for one test, for the tests of the windows that add
up the ledger. Not a test module itself'''
from harness import DBTestCase


class LedgerTestCase(DBTestCase):
	def new_account(self, name, type_, parent = None):
		'''a leaf hung off the type's root, or off another account, numbered above
		everything else in that type's band so no other account's postings land in
		it. An account refuses a child once it has entries, so a parent gets its
		children first'''
		number = self.one("SELECT COALESCE(MAX(number), %s) + 1 "
							"FROM gl_accounts WHERE number BETWEEN %s AND %s",
							(type_ * 1000, type_ * 1000, type_ * 1000 + 999))
		return self.one("INSERT INTO gl_accounts (name, type, number, "
						"parent_number) VALUES (%s, %s, %s, %s) "
						"RETURNING number", (name, type_, number,
						parent or type_ * 1000))

	def new_transaction(self, day):
		return self.one("INSERT INTO gl_transactions (date_inserted) "
						"VALUES (%s) RETURNING id", (day,))

	def entry(self, day, amount, debit = None, credit = None,
				transaction_id = None):
		if transaction_id is None:
			transaction_id = self.new_transaction(day)
		return self.one("INSERT INTO gl_entries (date_inserted, amount, "
						"debit_account, credit_account, gl_transaction_id) "
						"VALUES (%s, %s, %s, %s, %s) RETURNING id",
						(day, amount, debit, credit, transaction_id))
