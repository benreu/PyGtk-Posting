import unittest
from datetime import date
from decimal import Decimal
from unittest import mock
import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase

DAY = date(2026, 6, 15)


class IncomingInvoiceEqualizeTest(DBTestCase):
	'''Equalize in the incoming invoice window splits the amount into whole
	cents. It used to keep each share unrounded: two halves of 98.69 were
	49.345, which the check accepted because they add up to 98.69, and the
	database then stored each as 49.35 - 98.70 of expense against a 98.69
	payment, a cent out on every odd-cent bill split in two'''

	def setUp(self):
		super().setUp()
		self.cash = self.new_account('Equalize cash', 'cash_account')
		self.expenses = [self.new_account('Equalize expense %d' % n,
							'expense_account', 3) for n in range(3)]
		self.cursor.execute("SELECT id FROM contacts "
							"WHERE service_provider = True ORDER BY id LIMIT 1")
		row = self.cursor.fetchone()
		if row is None:
			row = (self.one("UPDATE contacts SET service_provider = True "
							"WHERE id = (SELECT id FROM contacts ORDER BY id "
							"LIMIT 1) RETURNING id"),)
		self.DB.commit()
		from incoming_invoice import IncomingInvoiceGUI
		self.gui = IncomingInvoiceGUI()
		self.store = self.gui.expense_percentage_store
		self.gui.get_object('combobox1').set_active_id(str(row[0]))
		self.gui.calendar.set_date(DAY)
		self.gui.get_object('combobox3').set_active_id(str(self.cash))

	def new_account(self, name, flag, type_ = 1):
		number = self.one("SELECT COALESCE(MAX(number), %s) + 1 "
							"FROM gl_accounts WHERE number BETWEEN %s AND %s",
							(type_ * 1000, type_ * 1000, type_ * 1000 + 999))
		return self.one("INSERT INTO gl_accounts (name, type, number, "
						"parent_number, %s) VALUES (%%s, %%s, %%s, %%s, True) "
						"RETURNING number" % flag,
						(name, type_, number, type_ * 1000))

	def rows(self, count, total):
		"count expense rows, each on its own account, for an invoice of total"
		while len(self.store) < count:
			self.gui.add_percentage_row_clicked(None)
		for row, account in zip(self.store, self.expenses):
			row[2] = account
		self.gui.get_object('spinbutton1').set_value(total)

	def amounts(self):
		return [row[1] for row in self.store]

	def cash_button(self):
		return self.gui.get_object('button5')

	def posted(self):
		'''(payment, expense amounts in row order, debits, credits) of the
		invoice the window just saved'''
		invoice_id = self.gui.invoice_id
		payment = self.one("SELECT pe.amount FROM incoming_invoices ii "
							"JOIN gl_entries pe ON pe.id = ii.gl_entry_id "
							"WHERE ii.id = %s", (invoice_id,))
		self.cursor.execute("SELECT ge.amount FROM "
							"incoming_invoices_gl_entry_expenses_ids AS x "
							"JOIN gl_entries ge ON ge.id = x.gl_entry_expense_id "
							"WHERE x.incoming_invoices_id = %s ORDER BY ge.id",
							(invoice_id,))
		expenses = [r[0] for r in self.cursor.fetchall()]
		self.cursor.execute("SELECT "
				"SUM(amount) FILTER (WHERE debit_account IS NOT NULL), "
				"SUM(amount) FILTER (WHERE credit_account IS NOT NULL) "
				"FROM gl_entries WHERE gl_transaction_id = "
				"(SELECT gl_transaction_id FROM incoming_invoices WHERE id = %s)",
				(invoice_id,))
		return (payment, expenses) + self.cursor.fetchone()

	def test_an_odd_cent_split_in_two_posts_what_was_paid(self):
		self.rows(2, 98.69)
		self.gui.equalize_amounts_clicked(None)
		self.assertEqual(self.amounts(), [Decimal('49.35'), Decimal('49.34')])
		self.assertTrue(self.cash_button().get_sensitive())
		self.gui.cash_payment_clicked(None)
		self.assertEqual(self.posted(), (Decimal('98.69'),
						[Decimal('49.35'), Decimal('49.34')],
						Decimal('98.69'), Decimal('98.69')))

	def test_a_three_way_split_posts_what_was_paid(self):
		self.rows(3, 10.00)
		self.gui.equalize_amounts_clicked(None)
		self.assertEqual(self.amounts(),
						[Decimal('3.34'), Decimal('3.33'), Decimal('3.33')])
		self.gui.cash_payment_clicked(None)
		payment, expenses, debits, credits = self.posted()
		self.assertEqual((payment, sum(expenses), debits, credits),
						(Decimal('10.00'),) * 4)

	def test_a_row_finer_than_a_cent_cannot_be_paid(self):
		self.rows(2, 98.69)
		for row in self.store:
			row[1] = Decimal('49.345') # what equalize used to leave
		self.gui.add_expense_totals()
		self.assertFalse(self.cash_button().get_sensitive())
		self.assertEqual(self.cash_button().get_label(),
						'Expense amounts must be whole cents')

	def test_a_typed_percent_is_rounded_to_the_cent(self):
		self.rows(2, 98.69)
		self.gui.percent_render_edited(None, '0', '50')
		self.assertEqual(self.store[0][1], Decimal('49.35'))
		self.store[1][1] = Decimal('49.34')
		self.gui.add_expense_totals()
		self.assertTrue(self.cash_button().get_sensitive())

	def test_what_is_not_a_number_leaves_the_row_as_it_was(self):
		self.rows(1, 10.00)
		self.gui.expense_amount_edited(None, '0', '10')
		for edited in (self.gui.expense_amount_edited,
						self.gui.percent_render_edited):
			with mock.patch('gui_utils.message') as message:
				edited(None, '0', 'half')
			message.assert_called_once()
		self.assertEqual(self.amounts(), [Decimal('10.00')])
		self.assertTrue(self.cash_button().get_sensitive())

	def test_an_emptied_invoice_amount_can_not_be_paid(self):
		self.rows(1, 10.00)
		self.gui.expense_amount_edited(None, '0', '10')
		self.gui.get_object('spinbutton1').set_text('')
		self.gui.add_expense_totals()
		self.assertFalse(self.cash_button().get_sensitive())
		self.gui.equalize_amounts_clicked(None)
		self.assertEqual(self.amounts(), [Decimal('0.00')])

if __name__ == '__main__':
	unittest.main()
