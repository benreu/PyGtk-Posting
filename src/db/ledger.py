# ledger.py
#
# Copyright (C) 2026 - Reuben Rissler
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

'''read side queries over the general ledger.

account_balances () is the one balance query: trial_balance.py reports it as it
comes, and account_transactions.py, net_worth.py and profit_loss_report.py take
it through balance_tree (). Those three used to carry a near duplicate each, with
an abs () on every account, so one that stood below zero was added to its parent
instead of taken off it. Keep it to the one query, or the windows drift apart
again'''

from collections import namedtuple
from decimal import Decimal
from db_connection import DB

# gl_accounts.type: 1 assets, 2 equities, 3 expenses, 4 revenue, 5 liabilities.
# These grow with a credit, the others with a debit
CREDIT_TYPES = (2, 4, 5)
# and these go on from one year into the next, where revenue and expenses start
# over
CARRIED_TYPES = (1, 2, 5)
# a start and an end date that leave nothing out, not even a line whose date is in
# no fiscal year
ALWAYS = ('-infinity', 'infinity')

Account = namedtuple('Account', 'number name type is_parent amount own children')


def account_balances (start_date, end_date):
	'''every gl_account with its opening balance, its debits and its credits for
	the period, as (number, name, type, is_parent, opening, debits, credits).
	Opening is signed - debits less credits - so a credit balance account comes
	back negative. The closing balance is deliberately not returned: the caller
	derives it as opening + debits - credits, so the figure a reader checks by
	hand always reconciles with the figure printed.

	Three things here are decisions rather than accidents.

	The LATERAL (VALUES ...) is how an entry is split into sides. gl_entries
	holds an amount and two nullable account columns, so the side is which
	column is set, not a sign, and a row may be two sided - a whole balanced
	entry on one row - or one of a pair of siblings under the same
	gl_transaction_id. Emitting one row per non null side counts a two sided row
	on both sides and a one sided row once, in a single scan of the table.

	The amount is only expected positive, not guaranteed: nothing constrains it
	but credit_or_debit_is_not_null, and a real ledger here holds negative and
	zero amounts both. Subtracting credits from debits is right either way, a
	negative debit being a credit, which is why this returns a signed figure and
	leaves the presentation to the caller.

	The date filtered on is the entry's own date_inserted, not the parent
	transaction's. The entry date is what the entry is filed under, it is what
	profit_loss_report already reports by, and the two can differ: using the
	transaction date would re-date individual halves of a document whose halves
	were written with dates of their own.

	There is no is_parent filter. A parent account can hold postings of its own -
	insert_basic.sql hangs Credit Memos off Accounts Payable, which makes 5100 a
	parent, and gl_account_flow sends every purchase order to 5100 - so filtering
	parents out would drop accounts payable from the ledger entirely. Nothing is
	double counted by including them, because this returns each account's own
	balance and rolls nothing up.

	No rollback: this has to stay safe to call from inside a write transaction.
	The caller rolls back, which is also what every read path in the app does'''
	cursor = DB.cursor()
	cursor.execute("WITH ledger AS "
						"(SELECT side.account, e.date_inserted, "
								"side.debit, side.credit "
							"FROM gl_entries AS e "
							"CROSS JOIN LATERAL (VALUES "
									"(e.debit_account, e.amount, 0.00::numeric), "
									"(e.credit_account, 0.00::numeric, e.amount)) "
								"AS side (account, debit, credit) "
							"WHERE side.account IS NOT NULL "
								"AND e.date_inserted <= %(end_date)s ) "
					"SELECT a.number, "
						"a.name, "
						"a.type, "
						"a.is_parent, "
						"COALESCE(SUM(l.debit - l.credit) "
							"FILTER (WHERE l.date_inserted < %(start_date)s), "
							"0.00) AS opening, "
						"COALESCE(SUM(l.debit) "
							"FILTER (WHERE l.date_inserted >= %(start_date)s), "
							"0.00) AS period_debits, "
						"COALESCE(SUM(l.credit) "
							"FILTER (WHERE l.date_inserted >= %(start_date)s), "
							"0.00) AS period_credits "
					"FROM gl_accounts AS a "
					"LEFT JOIN ledger AS l ON l.account = a.number "
					# number is the primary key, so grouping by it alone is
					# enough for the other gl_accounts columns
					"GROUP BY a.number "
					"ORDER BY a.number",
					{'start_date': start_date, 'end_date': end_date})
	rows = cursor.fetchall()
	cursor.close()
	return rows


def balance_tree (start_date, end_date):
	'''the accounts without a parent, each with its children in it, and theirs, as
	(number, name, type, is_parent, amount, own, children).

	The amount is signed the way the account is read: what it grows by is
	positive, see CREDIT_TYPES, so an account below zero - a card paid off too
	much, a drawer that gave out more than it took in - comes back negative and
	takes off from its parent. For the accounts in CARRIED_TYPES it is the balance
	at the end date, for the others what the period itself did.

	The amount of a parent is its children's and its own. own is not None for a
	parent that has entries posted to itself: a caller that lists the children
	lists that as well, or the list does not add up to the parent'''
	cursor = DB.cursor()
	cursor.execute("SELECT number, parent_number FROM gl_accounts")
	parents = dict(cursor.fetchall())
	cursor.close()
	children = {}
	for row in account_balances(start_date, end_date):
		children.setdefault(parents[row[0]], []).append(row)

	def accounts (parent_number):
		found = []
		for number, name, type_, is_parent, opening, debits, credits in \
												children.get(parent_number, []):
			if type_ not in CARRIED_TYPES:
				opening = Decimal('0.00')
			amount = opening + debits - credits
			if type_ in CREDIT_TYPES:
				amount = Decimal('0.00') - amount # unlike -amount, never -0.00
			below = accounts(number)
			own = None
			if is_parent and (opening or debits or credits):
				own = amount
			amount += sum(account.amount for account in below)
			found.append(Account(number, name, type_, is_parent, amount, own,
									below))
		return found

	return accounts(None)


def account_opening (number, start_date):
	'''(sign, opening) of one account: what a debit less credit is multiplied by
	to read the way balance_tree () gives it, and the balance it goes into the
	period with, read that way too. None instead of an opening for an account that
	starts every year at zero'''
	cursor = DB.cursor()
	cursor.execute("SELECT a.type, "
						"COALESCE(SUM(e.amount) FILTER "
							"(WHERE e.debit_account = a.number), 0.00) "
						"- COALESCE(SUM(e.amount) FILTER "
							"(WHERE e.credit_account = a.number), 0.00) "
					"FROM gl_accounts AS a "
					"LEFT JOIN gl_entries AS e "
						"ON a.number IN (e.debit_account, e.credit_account) "
						"AND e.date_inserted < %s "
					"WHERE a.number = %s GROUP BY a.type", (start_date, number))
	type_, opening = cursor.fetchone()
	cursor.close()
	sign = -1 if type_ in CREDIT_TYPES else 1
	if type_ not in CARRIED_TYPES:
		return sign, None
	return sign, sign * opening


def account_lines (number, start_date, end_date):
	'''the entries of one account, as (transaction id, date, formatted date,
	amount, debit account, its name, credit account, its name, entry id, debit less
	credit). The last is the entry's effect on this account, which is nothing for
	an entry that has it on both sides.

	By the entry's date, for the reasons account_balances () gives. The document
	an entry belongs to may well be dated in another year: an invoice posted in
	December and paid in January has its income in January'''
	cursor = DB.cursor()
	cursor.execute("SELECT ge.gl_transaction_id, ge.date_inserted::text, "
						"format_date(ge.date_inserted), ge.amount, "
						"ge.debit_account, debits.name, "
						"ge.credit_account, credits.name, ge.id, "
						"CASE WHEN ge.debit_account = %(number)s "
							"THEN ge.amount ELSE 0.00 END "
						"- CASE WHEN ge.credit_account = %(number)s "
							"THEN ge.amount ELSE 0.00 END "
					"FROM gl_entries AS ge "
					"LEFT JOIN gl_accounts AS debits "
						"ON ge.debit_account = debits.number "
					"LEFT JOIN gl_accounts AS credits "
						"ON ge.credit_account = credits.number "
					"WHERE %(number)s IN (ge.debit_account, ge.credit_account) "
						"AND ge.date_inserted BETWEEN %(start)s AND %(end)s "
					"ORDER BY ge.date_inserted, ge.id",
					{'number': number, 'start': start_date, 'end': end_date})
	rows = cursor.fetchall()
	cursor.close()
	return rows


def account_periods (number, start_date, end_date, period):
	'''the same entries added up by 'day' or by 'month', as (date, formatted date,
	debits less credits), a month being dated its first day'''
	cursor = DB.cursor()
	cursor.execute("SELECT period::text, format_date(period), SUM(effect) FROM "
						"(SELECT date_trunc(%(period)s, "
								"date_inserted::timestamp)::date AS period, "
							"CASE WHEN debit_account = %(number)s "
								"THEN amount ELSE 0.00 END "
							"- CASE WHEN credit_account = %(number)s "
								"THEN amount ELSE 0.00 END AS effect "
						"FROM gl_entries "
						"WHERE %(number)s IN (debit_account, credit_account) "
							"AND date_inserted BETWEEN %(start)s AND %(end)s "
						") AS entries "
					"GROUP BY period ORDER BY period",
					{'number': number, 'start': start_date, 'end': end_date,
					'period': period})
	rows = cursor.fetchall()
	cursor.close()
	return rows


def unbalanced_transactions ():
	'''every gl_transaction whose debits and credits do not agree, as
	(id, date, lines, debits, credits, first_line_date, last_line_date,
	reconciled_lines, attached_lines, header_claimed).

	Which of them can safely be touched is the point of this, not the list. A
	line referenced by a posted invoice or purchase order is that document's
	half of the story, and writing the missing side by hand changes the
	document's ledger footprint behind its back - the app's own way of
	correcting posted entries is to re-derive them from the document, the way
	transactor.resync_invoice_accounts does. So attached_lines and
	header_claimed come back with the totals and the caller labels the row
	rather than discovering it per transaction.

	loans.gl_entries_id is deliberately not one of those claims, although it is
	a document link like any other. A loan records only its liability account,
	so the debit that create_loan left out until 0.7.34 cannot be re-derived
	from the loan the way an invoice's entries can be re-derived from the
	invoice: the ledger is the only place that half can exist, which makes this
	report the place it gets repaired rather than somewhere to be sent away
	from. transaction_entries still names the line as the loan's.

	Driven from gl_transactions outward, not from gl_entries inward, so that a
	header carrying no lines at all comes back in the same pass. Those are
	invisible to a GROUP BY over gl_entries - they fall out of the grouping -
	and they are a defect of their own, an empty journal entry nothing
	references.

	The sides are summed with CASE WHEN rather than the LATERAL account_balances
	uses: grouping by transaction needs no row splitting, and a two sided row
	adding its amount to both sums is already what double entry means here.
	count(*) then stays the true line count.

	No rollback, as account_balances'''
	cursor = DB.cursor()
	cursor.execute("WITH attached AS "
							# every column in the schema that claims an entry as
							# a document's own. Four of them match nothing in
							# the ledger this was written against; they stay
							# because the next defect may land there
						"(SELECT gl_entries_id AS entry_id FROM invoice_items "
							"WHERE gl_entries_id IS NOT NULL "
						"UNION SELECT gl_entries_id FROM invoices "
							"WHERE gl_entries_id IS NOT NULL "
						"UNION SELECT gl_entries_tax_id FROM invoices "
							"WHERE gl_entries_tax_id IS NOT NULL "
						"UNION SELECT gl_entries_id FROM purchase_order_items "
							"WHERE gl_entries_id IS NOT NULL "
						"UNION SELECT gl_entries_id FROM purchase_orders "
							"WHERE gl_entries_id IS NOT NULL "
						"UNION SELECT gl_entry_id FROM incoming_invoices "
							"WHERE gl_entry_id IS NOT NULL "
						"UNION SELECT gl_entry_expense_id "
							"FROM incoming_invoices_gl_entry_expenses_ids "
						"UNION SELECT gl_entries_id FROM payments_incoming "
							"WHERE gl_entries_id IS NOT NULL "
						"UNION SELECT gl_entries_deposit_id FROM payments_incoming "
							"WHERE gl_entries_deposit_id IS NOT NULL "
						"UNION SELECT gl_entries_discount_cash_back_id "
							"FROM payments_incoming "
							"WHERE gl_entries_discount_cash_back_id IS NOT NULL "
						"UNION SELECT gl_entries_id FROM credit_memos "
							"WHERE gl_entries_id IS NOT NULL "
						"UNION SELECT gl_entries_tax_id FROM credit_memos "
							"WHERE gl_entries_tax_id IS NOT NULL "
						"UNION SELECT gl_entry_id FROM credit_memo_items "
							"WHERE gl_entry_id IS NOT NULL "
						"UNION SELECT gl_entries_id FROM inventory_transactions "
							"WHERE gl_entries_id IS NOT NULL "
							# loans.gl_entries_id is left out on purpose, see
							# above. loan_payments is not: a repayment is three
							# lines that can be posted again from the payment
						"UNION SELECT gl_entries_total_id FROM loan_payments "
							"WHERE gl_entries_total_id IS NOT NULL "
						"UNION SELECT gl_entries_principal_id FROM loan_payments "
							"WHERE gl_entries_principal_id IS NOT NULL "
						"UNION SELECT gl_entries_interest_id FROM loan_payments "
							"WHERE gl_entries_interest_id IS NOT NULL), "
						# and the columns that claim a whole transaction rather
						# than one of its lines
						"claimed AS "
						"(SELECT gl_transaction_id AS transaction_id "
							"FROM incoming_invoices "
							"WHERE gl_transaction_id IS NOT NULL "
						"UNION SELECT gl_transaction_payment_id "
							"FROM purchase_orders "
							"WHERE gl_transaction_payment_id IS NOT NULL "
						"UNION SELECT account_transaction_id "
							"FROM payroll.emp_payments "
							"WHERE account_transaction_id IS NOT NULL) "
					"SELECT t.id, "
						"t.date_inserted, "
						"count(e.id) AS lines, "
						"COALESCE(SUM(CASE WHEN e.debit_account IS NOT NULL "
							"THEN e.amount ELSE 0 END), 0.00) AS debits, "
						"COALESCE(SUM(CASE WHEN e.credit_account IS NOT NULL "
							"THEN e.amount ELSE 0 END), 0.00) AS credits, "
						"min(e.date_inserted) AS first_line_date, "
						"max(e.date_inserted) AS last_line_date, "
						"count(*) FILTER (WHERE e.reconciled) AS reconciled_lines, "
						"count(a.entry_id) AS attached_lines, "
						"(t.id IN (SELECT transaction_id FROM claimed)) "
							"AS header_claimed "
					"FROM gl_transactions AS t "
					"LEFT JOIN gl_entries AS e ON e.gl_transaction_id = t.id "
					"LEFT JOIN attached AS a ON a.entry_id = e.id "
					"GROUP BY t.id "
					"HAVING count(e.id) = 0 "
						"OR COALESCE(SUM(CASE WHEN e.debit_account IS NOT NULL "
							"THEN e.amount ELSE 0 END), 0.00) "
						"<> COALESCE(SUM(CASE WHEN e.credit_account IS NOT NULL "
							"THEN e.amount ELSE 0 END), 0.00) "
					"ORDER BY t.date_inserted, t.id")
	rows = cursor.fetchall()
	cursor.close()
	return rows


def transaction_entries (transaction_ids):
	'''the lines of the given transactions, as (id, transaction_id, date,
	amount, debit_account, debit_name, credit_account, credit_name, reconciled,
	check_number, description, documents). An account number comes back 0 and a
	name '' on the side an entry does not have.

	documents names whichever source documents claim the line, comma separated,
	or '' for a line nothing references. Every column in the schema that points
	at gl_entries.id gets a branch, each selecting the entry id so a document
	can be traced back to the line that produced it - which is what stops this
	being gl_entry_lookup, whose deduplicating UNION leaves the entry id out
	and so cannot say which of several entries a document belongs to. UNION ALL
	and string_agg rather than picking one: an entry really can be claimed
	twice, and hiding that would hide the reason it cannot be repaired.

	Restricting each branch to the lines in scope is what makes this quick. The
	same query resolving through a correlated subquery per row took ninety times
	as long on the same data'''
	cursor = DB.cursor()
	cursor.execute("WITH scope AS "
						"(SELECT id FROM gl_entries "
							"WHERE gl_transaction_id = ANY (%(ids)s)), "
					"docs AS "
						"(SELECT gl_entries_id AS entry_id, "
								"'Invoice ' || invoice_id::text AS document "
							"FROM invoice_items "
							"WHERE gl_entries_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_id, 'Invoice ' || id::text "
							"FROM invoices "
							"WHERE gl_entries_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_tax_id, "
								"'Invoice ' || id::text || ' tax' "
							"FROM invoices "
							"WHERE gl_entries_tax_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_id, "
								"'Purchase order ' || purchase_order_id::text "
							"FROM purchase_order_items "
							"WHERE gl_entries_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_id, "
								"'Purchase order ' || id::text "
							"FROM purchase_orders "
							"WHERE gl_entries_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entry_id, "
								"'Incoming invoice ' || id::text "
							"FROM incoming_invoices "
							"WHERE gl_entry_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entry_expense_id, "
								"'Incoming invoice ' "
								"|| incoming_invoices_id::text || ' expense' "
							"FROM incoming_invoices_gl_entry_expenses_ids "
							"WHERE gl_entry_expense_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_id, 'Payment ' || id::text "
							"FROM payments_incoming "
							"WHERE gl_entries_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_deposit_id, "
								"'Deposit of payment ' || id::text "
							"FROM payments_incoming "
							"WHERE gl_entries_deposit_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_discount_cash_back_id, "
								"'Payment ' || id::text || ' discount / cashback' "
							"FROM payments_incoming "
							"WHERE gl_entries_discount_cash_back_id "
								"IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_id, "
								"'Credit memo ' || id::text "
							"FROM credit_memos "
							"WHERE gl_entries_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_tax_id, "
								"'Credit memo ' || id::text || ' tax' "
							"FROM credit_memos "
							"WHERE gl_entries_tax_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entry_id, "
								"'Credit memo ' || credit_memo_id::text "
							"FROM credit_memo_items "
							"WHERE gl_entry_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_id, "
								"'Inventory movement ' || id::text "
							"FROM inventory_transactions "
							"WHERE gl_entries_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_id, 'Loan ' || id::text "
							"FROM loans "
							"WHERE gl_entries_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_total_id, "
								"'Loan payment ' || id::text "
							"FROM loan_payments "
							"WHERE gl_entries_total_id IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_principal_id, "
								"'Loan payment ' || id::text || ' principal' "
							"FROM loan_payments "
							"WHERE gl_entries_principal_id "
								"IN (SELECT id FROM scope) "
						"UNION ALL SELECT gl_entries_interest_id, "
								"'Loan payment ' || id::text || ' interest' "
							"FROM loan_payments "
							"WHERE gl_entries_interest_id "
								"IN (SELECT id FROM scope)) "
					"SELECT e.id, "
						"e.gl_transaction_id, "
						"e.date_inserted, "
						"e.amount, "
						"COALESCE(e.debit_account, 0), "
						"COALESCE(da.name, ''), "
						"COALESCE(e.credit_account, 0), "
						"COALESCE(ca.name, ''), "
						"e.reconciled, "
						"COALESCE(e.check_number, 0), "
						"COALESCE(e.transaction_description, ''), "
						"COALESCE(string_agg(DISTINCT d.document, ', '), '') "
					"FROM gl_entries AS e "
					"LEFT JOIN gl_accounts AS da ON da.number = e.debit_account "
					"LEFT JOIN gl_accounts AS ca ON ca.number = e.credit_account "
					"LEFT JOIN docs AS d ON d.entry_id = e.id "
					"WHERE e.gl_transaction_id = ANY (%(ids)s) "
					"GROUP BY e.id, da.name, ca.name "
					"ORDER BY e.gl_transaction_id, e.id",
					{'ids': list(transaction_ids)})
	rows = cursor.fetchall()
	cursor.close()
	return rows
