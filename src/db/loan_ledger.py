# loan_ledger.py
#
# Copyright (C) 2026 - reuben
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

'''What is owed on the loans, for every window that shows or uses it. What is
posted about a loan is in transactor.

A loan is its amount, less the principal of its payments. A loan that paid off
another one, and what was let go of a loan, are payments too, with one ledger
entry for the principal and the total. So what is owed here and what the ledger
has on the loans' accounts are the same, and account_checks () says where they
are not.

Nothing here rolls back, so all of it can be called while posting.'''

from calendar import monthrange
from collections import namedtuple
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from db_connection import DB

CENT = Decimal('0.01')
NOTHING = Decimal('0.00')

Loan = namedtuple('Loan', 'id contact_id lender description date_received '
							'amount owed liability_account interest_account '
							'interest_rate payment_amount period_amount period '
							'next_payment_date finished gl_entries_id estimates')

Payment = namedtuple('Payment', 'id date total principal interest estimated '
							'balance paid_from lender reconciled whole')

AccountCheck = namedtuple('AccountCheck', 'number name owed ledger')

def _loans (condition = '', args = None):
	cursor = DB.cursor()
	cursor.execute("SELECT l.id, l.contact_id, c.name, l.description, "
						"l.date_received, l.amount, "
						"l.amount - COALESCE(paid.principal, 0.00), "
						"l.liability_account, l.interest_account, "
						"l.interest_rate, l.payment_amount, l.period_amount, "
						"l.period, l.next_payment_date, l.finished, "
						"l.gl_entries_id, COALESCE(paid.estimates, 0) "
					"FROM loans AS l "
					"JOIN contacts AS c ON c.id = l.contact_id "
					"LEFT JOIN (SELECT lp.loan_id, SUM(ge.amount) AS principal, "
									"count(*) FILTER (WHERE lp.estimated) "
										"AS estimates "
								"FROM loan_payments AS lp "
								"JOIN gl_entries AS ge "
									"ON ge.id = lp.gl_entries_principal_id "
								"GROUP BY lp.loan_id) AS paid "
						"ON paid.loan_id = l.id "
					+ condition + " ORDER BY l.finished, l.date_received, l.id",
					args)
	found = [Loan(*row) for row in cursor.fetchall()]
	cursor.close()
	return found

def loans (finished = False):
	"the loans still being paid, or all of them"
	return _loans('' if finished else "WHERE NOT l.finished")

def loan (loan_id):
	"one Loan, or None when there is none of that number"
	found = _loans("WHERE l.id = %s", (loan_id,))
	return found[0] if found else None

def payments (loan_id):
	'''what was paid on a loan, the oldest first, with what was still owed
	after each. paid_from is the account it came from: for a loan paid off by
	another that is the other loan's account. whole says that principal and
	total are one entry, so there is no interest in it to change'''
	cursor = DB.cursor()
	cursor.execute("SELECT lp.id, "
						"total.date_inserted, "
						"total.amount, "
						"principal.amount, "
						"COALESCE(interest.amount, 0.00), "
						"lp.estimated, "
						"l.amount - SUM(principal.amount) OVER "
							"(ORDER BY total.date_inserted, lp.id), "
						"COALESCE(ga.name, ''), "
						"c.name, "
						"total.reconciled, "
						"total.id = principal.id "
					"FROM loan_payments AS lp "
					"JOIN loans AS l ON l.id = lp.loan_id "
					"JOIN contacts AS c ON c.id = lp.contact_id "
					"JOIN gl_entries AS total "
						"ON total.id = lp.gl_entries_total_id "
					"JOIN gl_entries AS principal "
						"ON principal.id = lp.gl_entries_principal_id "
					"LEFT JOIN gl_entries AS interest "
						"ON interest.id = lp.gl_entries_interest_id "
					# a payment whose links are mixed up has no account here,
					# and is a payment all the same
					"LEFT JOIN gl_accounts AS ga "
						"ON ga.number = total.credit_account "
					"WHERE lp.loan_id = %s "
					"ORDER BY total.date_inserted, lp.id", (loan_id,))
	found = [Payment(*row) for row in cursor.fetchall()]
	cursor.close()
	return found

def interest_for (owed, rate, days):
	'''what owed costs in that many days at rate per cent a year, to the cent.
	Lenders count days: a payment that comes a week late has a week more'''
	interest = owed * rate * days / (100 * 365)
	return max(interest, NOTHING).quantize(CENT, ROUND_HALF_UP)

def suggested_interest (loan_id, day):
	'''the interest there should be in a payment on that day, for the days since
	the one before it or since the loan began. None when nobody said what the
	rate is'''
	about = loan(loan_id)
	if about == None or about.interest_rate == None:
		return None
	since, owed = about.date_received, about.amount
	for payment in payments(loan_id):
		if payment.date > day:
			break
		since, owed = payment.date, payment.balance
	return interest_for(owed, about.interest_rate, max((day - since).days, 0))

def add_periods (day, count, period):
	'''day and count days, weeks, months or years. A month that is too short
	gives its last day'''
	if period == 'day':
		return day + timedelta(days = count)
	if period == 'week':
		return day + timedelta(weeks = count)
	months = day.year * 12 + day.month - 1
	months += count * 12 if period == 'year' else count
	year, month = months // 12, months % 12 + 1
	return date(year, month, min(day.day, monthrange(year, month)[1]))

def next_payment (due, count, period, paid):
	'''when the next payment is due, after one on paid, where due is when it was.

	A payment that comes before it was due is that payment when it is not more
	than half a period early. Earlier than that it is something extra, and the
	one that was due still is. A late one pays everything that was due by then:
	the reminder is for the next payment, not for what was missed.'''
	if due == None or period == None:
		return None
	count = max(count, 1)
	if due > paid:
		following = add_periods(due, count, period)
		return following if (due - paid) * 2 <= following - due else due
	periods = 1
	while add_periods(due, periods * count, period) <= paid:
		periods += 1
	return add_periods(due, periods * count, period)

def account_checks ():
	'''for every account loans are owed on, what is owed by the loans and by the
	ledger. They differ when something was posted to the account that is no part
	of a loan, or was posted twice; loose_entries () finds it'''
	cursor = DB.cursor()
	cursor.execute("WITH by_loan AS "
						"(SELECT l.liability_account AS number, "
							"l.amount - COALESCE((SELECT SUM(ge.amount) "
								"FROM loan_payments AS lp "
								"JOIN gl_entries AS ge "
									"ON ge.id = lp.gl_entries_principal_id "
								"WHERE lp.loan_id = l.id), 0.00) AS owed "
							"FROM loans AS l "
							"WHERE l.liability_account IS NOT NULL) "
					"SELECT a.number, a.name, SUM(b.owed), "
						"(SELECT COALESCE(SUM("
								"CASE WHEN ge.credit_account = a.number "
									"THEN ge.amount ELSE 0.00 END - "
								"CASE WHEN ge.debit_account = a.number "
									"THEN ge.amount ELSE 0.00 END), 0.00) "
							"FROM gl_entries AS ge "
							"WHERE a.number IN "
								"(ge.credit_account, ge.debit_account)) "
					"FROM by_loan AS b "
					"JOIN gl_accounts AS a ON a.number = b.number "
					"GROUP BY a.number, a.name ORDER BY a.number")
	found = [AccountCheck(*row) for row in cursor.fetchall()]
	cursor.close()
	return found

def loose_entries (account):
	'''what was posted to a loan account without being a loan or the principal of
	a payment on one, as (entry id, transaction id, date, description, amount).
	The amount is what it adds to what is owed'''
	cursor = DB.cursor()
	cursor.execute("SELECT ge.id, ge.gl_transaction_id, ge.date_inserted, "
						"COALESCE(NULLIF(ge.transaction_description, ''), "
							# the words are often on the other line
							"(SELECT other.transaction_description "
								"FROM gl_entries AS other "
								"WHERE other.gl_transaction_id = "
										"ge.gl_transaction_id "
									"AND other.transaction_description <> '' "
								"ORDER BY other.id LIMIT 1), ''), "
						"side.amount "
					"FROM gl_entries AS ge "
					"CROSS JOIN LATERAL (VALUES "
							"(ge.credit_account, ge.amount, True), "
							"(ge.debit_account, 0.00 - ge.amount, False)) "
						"AS side (account, amount, borrowed) "
					"WHERE side.account = %s AND ge.amount <> 0.00 "
						"AND NOT (side.borrowed AND EXISTS "
							"(SELECT 1 FROM loans AS l "
								"WHERE (l.gl_entries_id, l.liability_account) = "
									"(ge.id, side.account))) "
						"AND NOT (NOT side.borrowed AND EXISTS "
							"(SELECT 1 FROM loan_payments AS lp "
								"JOIN loans AS l ON l.id = lp.loan_id "
								"WHERE (lp.gl_entries_principal_id, "
										"l.liability_account) = "
									"(ge.id, side.account))) "
					"ORDER BY ge.date_inserted, ge.id", (account,))
	found = cursor.fetchall()
	cursor.close()
	return found

def entry_already_posted (account, amount, day):
	'''the entry that borrowed this amount on this account within a month of day
	and is no loan's yet, the nearest one, as (entry id, date, description). It
	comes of entering the deposit first, in a bank statement or by hand, and the
	loan after it, which would have it in the books twice'''
	month = timedelta(days = 31)
	near = [(abs(entry[2] - day), entry) for entry in loose_entries(account)
			if entry[4] == amount and abs(entry[2] - day) <= month]
	if not near:
		return None
	entry = min(near)[1]
	return entry[0], entry[2], entry[3]
