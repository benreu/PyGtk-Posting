import unittest
from unittest import mock
from datetime import date
from decimal import Decimal
import os, sys
# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase
from gi.repository import Gtk

DAY = date(2026, 6, 15)


class EditIncomingInvoiceTestCase(DBTestCase):
	'''Edit Incoming Invoice saves every change to the expense rows: a row
	added in the window is posted, a deleted row stays in the ledger at 0.00,
	and the whole invoice can be zeroed once the user accepts the warning.
	Whatever is saved, the invoice's transaction still balances'''

	def setUp(self):
		super().setUp()
		from db import transactor
		self.bank = self.new_account('Edit bank', 'check_writing')
		self.rent = self.new_account('Edit rent', 'expense_account', 3)
		self.power = self.new_account('Edit power', 'expense_account', 3)
		self.fuel = self.new_account('Edit fuel', 'expense_account', 3)
		# the window's provider combo lists service providers only
		self.cursor.execute("SELECT id FROM contacts "
							"WHERE service_provider = True ORDER BY id LIMIT 1")
		row = self.cursor.fetchone()
		if row is None:
			row = (self.one("UPDATE contacts SET service_provider = True "
							"WHERE id = (SELECT id FROM contacts ORDER BY id "
							"LIMIT 1) RETURNING id"),)
		contact_id = row[0]
		# what incoming_invoice.save_incoming_invoice and its cheque button do
		payment = transactor.ServiceProviderPayment(DAY, Decimal('30.00'))
		self.transaction_id = payment.transaction_id
		self.invoice_id = self.one("INSERT INTO incoming_invoices (contact_id, "
							"date_created, amount, description, "
							"gl_transaction_id) VALUES (%s, %s, 30.00, "
							"'edit rows', %s) RETURNING id",
							(contact_id, DAY, self.transaction_id))
		payment.incoming_invoice_id = self.invoice_id
		payment.expense(Decimal('20.00'), self.rent, 'rent')
		payment.expense(Decimal('10.00'), self.power, 'power')
		payment.check_payment(Decimal('30.00'), 2411, self.bank, 'cheque')
		self.rent_entry = self.expense_entry(self.rent)
		self.power_entry = self.expense_entry(self.power)
		self.DB.commit()
		from incoming_invoice_edit import EditIncomingInvoiceGUI
		self.gui = EditIncomingInvoiceGUI(self.invoice_id)
		self.store = self.gui.expense_percentage_store

	def new_account(self, name, flag, type_ = 1):
		number = self.one("SELECT COALESCE(MAX(number), %s) + 1 "
							"FROM gl_accounts WHERE number BETWEEN %s AND %s",
							(type_ * 1000, type_ * 1000, type_ * 1000 + 999))
		return self.one("INSERT INTO gl_accounts (name, type, number, "
						"parent_number, %s) VALUES (%%s, %%s, %%s, %%s, True) "
						"RETURNING number" % flag,
						(name, type_, number, type_ * 1000))

	def expense_entry(self, account):
		return self.one("SELECT ge.id FROM gl_entries AS ge "
						"JOIN incoming_invoices_gl_entry_expenses_ids AS l "
						"ON l.gl_entry_expense_id = ge.id "
						"WHERE l.incoming_invoices_id = %s "
						"AND ge.debit_account = %s", (self.invoice_id, account))

	def amount(self, entry_id):
		return self.one("SELECT amount FROM gl_entries WHERE id = %s",
						(entry_id,))

	def expenses(self):
		"debit account: (amount, remark) for every row linked to the invoice"
		self.cursor.execute("SELECT ge.debit_account, ge.amount, l.remark "
							"FROM gl_entries AS ge "
							"JOIN incoming_invoices_gl_entry_expenses_ids AS l "
							"ON l.gl_entry_expense_id = ge.id "
							"WHERE l.incoming_invoices_id = %s "
							"AND ge.gl_transaction_id = %s",
							(self.invoice_id, self.transaction_id))
		return {r[0]: (r[1], r[2]) for r in self.cursor.fetchall()}

	def sides(self):
		"(debits, credits) of the invoice's transaction"
		self.cursor.execute("SELECT "
				"SUM(amount) FILTER (WHERE debit_account IS NOT NULL), "
				"SUM(amount) FILTER (WHERE credit_account IS NOT NULL) "
				"FROM gl_entries WHERE gl_transaction_id = %s",
				(self.transaction_id,))
		return self.cursor.fetchone()

	def path_of(self, entry_id):
		for row in self.store:
			if row[0] == entry_id:
				return str(row.path)

	def delete_row(self, path):
		selection = self.gui.get_object('treeview-selection1')
		selection.unselect_all()
		selection.select_path(path)
		self.gui.delete_percentage_row_clicked(None)

	def set_total(self, amount):
		self.gui.get_object('spinbutton1').set_value(amount)

	def save(self, response = Gtk.ResponseType.ACCEPT):
		button = self.gui.get_object('button7')
		with mock.patch.object(Gtk.MessageDialog, 'run',
								return_value = response) as alert:
			self.gui.save_edits_clicked(button)
		return alert


class EditIncomingInvoiceRowsTest(EditIncomingInvoiceTestCase):
	def test_the_window_opens_with_both_rows_and_can_save(self):
		self.assertEqual({row[0] for row in self.store},
						{self.rent_entry, self.power_entry})
		self.assertEqual(self.gui.get_object('button7').get_label(),
						'Save edits')

	def test_a_deleted_row_stays_in_the_ledger_at_zero(self):
		self.delete_row(self.path_of(self.power_entry))
		self.gui.expense_amount_edited(None, self.path_of(self.rent_entry),
										'30.00')
		self.assertTrue(self.gui.get_object('button7').get_sensitive())
		alert = self.save()
		alert.assert_not_called() # 30.00 is no zero amount
		self.assertEqual(self.expenses(), {
			self.rent: (Decimal('30.00'), 'rent'),
			self.power: (Decimal('0.00'), 'power')})
		self.assertEqual(self.sides(), (Decimal('30.00'), Decimal('30.00')))

	def test_a_deleted_row_is_zeroed_when_the_total_changes(self):
		self.delete_row(self.path_of(self.power_entry))
		self.set_total(20)
		self.save()
		self.assertEqual(self.amount(self.power_entry), Decimal('0.00'))
		self.assertEqual(self.amount(self.rent_entry), Decimal('20.00'))
		self.assertEqual(self.one("SELECT amount FROM incoming_invoices "
								"WHERE id = %s", (self.invoice_id,)),
						Decimal('20.00'))
		self.assertEqual(self.sides(), (Decimal('20.00'), Decimal('20.00')))

	def test_an_added_row_is_posted_and_linked(self):
		self.gui.add_percentage_row_clicked(None)
		path = str(len(self.store) - 1)
		self.store[path][4] = self.fuel
		self.store[path][7] = 'fuel'
		self.gui.expense_amount_edited(None, path, '5.00')
		self.set_total(35)
		self.assertTrue(self.gui.get_object('button7').get_sensitive())
		self.save()
		self.assertEqual(self.expenses(), {
			self.rent: (Decimal('20.00'), 'rent'),
			self.power: (Decimal('10.00'), 'power'),
			self.fuel: (Decimal('5.00'), 'fuel')})
		self.assertEqual(self.one("SELECT date_inserted FROM gl_entries "
								"WHERE id = %s", (self.expense_entry(self.fuel),)),
						DAY)
		self.assertEqual(self.sides(), (Decimal('35.00'), Decimal('35.00')))

	def test_a_row_added_and_deleted_again_posts_nothing(self):
		self.gui.add_percentage_row_clicked(None)
		self.delete_row(str(len(self.store) - 1))
		self.assertEqual(self.gui.deleted_row_ids, [])
		self.save()
		self.assertEqual(set(self.expenses()), {self.rent, self.power})
		self.assertEqual(self.sides(), (Decimal('30.00'), Decimal('30.00')))

	def test_zeroing_the_invoice_asks_first(self):
		self.set_total(0)
		self.delete_row(self.path_of(self.power_entry))
		self.gui.expense_amount_edited(None, self.path_of(self.rent_entry),
										'0')
		self.assertTrue(self.gui.get_object('button7').get_sensitive())
		alert = self.save(Gtk.ResponseType.CANCEL)
		alert.assert_called_once()
		self.assertEqual(self.amount(self.power_entry), Decimal('10.00'))
		self.assertEqual(self.sides(), (Decimal('30.00'), Decimal('30.00')))
		self.save(Gtk.ResponseType.ACCEPT)
		self.assertEqual(self.one("SELECT amount FROM incoming_invoices "
								"WHERE id = %s", (self.invoice_id,)),
						Decimal('0.00'))
		self.assertEqual(self.expenses(), {
			self.rent: (Decimal('0.00'), 'rent'),
			self.power: (Decimal('0.00'), 'power')})
		self.assertEqual(self.sides(), (Decimal('0.00'), Decimal('0.00')))

	def test_equalize_saves_whole_cents_that_add_up(self):
		self.set_total(98.69)
		self.gui.equalize_amounts_clicked(None)
		self.assertEqual([row[3] for row in self.store], ['49.35', '49.34'])
		self.assertTrue(self.gui.get_object('button7').get_sensitive())
		self.save()
		self.assertEqual(sorted(a for a, r in self.expenses().values()),
						[Decimal('49.34'), Decimal('49.35')])
		self.assertEqual(self.sides(), (Decimal('98.69'), Decimal('98.69')))

	def test_equalize_over_zero_shows_zeros(self):
		self.set_total(0)
		self.gui.add_percentage_row_clicked(None)
		self.gui.equalize_amounts_clicked(None)
		self.assertEqual([row[3] for row in self.store],
						['0.00', '0.00', '0.00'])

	def test_a_row_finer_than_a_cent_cannot_be_saved(self):
		# what equalize used to leave: adds up to 30.00 exactly, yet the
		# database would store 15.01 and 15.00
		self.store[0][3] = '15.005'
		self.store[1][3] = '14.995'
		self.gui.check_if_all_entries_valid()
		button = self.gui.get_object('button7')
		self.assertFalse(button.get_sensitive())
		self.assertEqual(button.get_label(), 'Expense amounts must be whole cents')

	def test_a_typed_percent_is_rounded_to_the_cent(self):
		self.set_total(98.69)
		self.gui.percent_render_edited(None, '0', '50')
		self.assertEqual(self.store[0][3], '49.35')

class NotLinkedTest(EditIncomingInvoiceTestCase):
	'''a bill from before payments were linked to their bills. The window can
	not tell which entries are its own, so it leaves the ledger alone'''

	def setUp(self):
		super().setUp()
		self.cursor.execute("DELETE FROM incoming_invoices_gl_entry_expenses_ids "
							"WHERE incoming_invoices_id = %s", (self.invoice_id,))
		self.cursor.execute("UPDATE incoming_invoices SET gl_entry_id = NULL "
							"WHERE id = %s", (self.invoice_id,))
		self.DB.commit()
		self.posted = self.ledger()
		from incoming_invoice_edit import EditIncomingInvoiceGUI
		self.linked_gui = self.gui
		self.gui = EditIncomingInvoiceGUI(self.invoice_id)

	def ledger(self):
		self.cursor.execute("SELECT id, date_inserted, amount, debit_account, "
							"credit_account, transaction_description, check_number "
							"FROM gl_entries WHERE gl_transaction_id = %s "
							"ORDER BY id", (self.transaction_id,))
		return self.cursor.fetchall()

	def test_what_is_posted_is_locked_and_the_window_says_why(self):
		for name in ('entry2', 'spinbutton1', 'box5', 'payment_grid'):
			self.assertFalse(self.gui.get_object(name).get_sensitive(), name)
			self.assertTrue(self.linked_gui.get_object(name).get_sensitive())
		self.assertTrue(self.gui.get_object('not_linked_label').get_visible())
		self.assertFalse(
				self.linked_gui.get_object('not_linked_label').get_visible())

	def test_the_description_and_attachment_are_saved_and_nothing_else(self):
		self.assertEqual(self.gui.get_object('button7').get_label(),
							'Save edits')
		self.assertTrue(self.gui.get_object('button7').get_sensitive())
		self.gui.get_object('entry1').set_text('what it was for')
		self.gui.file_data = b'%PDF the bill'
		self.save().assert_not_called()
		self.cursor.execute("SELECT description, attached_pdf, amount, "
							"date_created, gl_entry_id FROM incoming_invoices "
							"WHERE id = %s", (self.invoice_id,))
		row = self.cursor.fetchone()
		self.assertEqual((row[0], bytes(row[1])) + row[2:],
							('what it was for', b'%PDF the bill',
							Decimal('30.00'), DAY, None))
		self.assertEqual(self.ledger(), self.posted)

	def test_a_bill_without_a_transaction_can_be_saved(self):
		self.cursor.execute("UPDATE incoming_invoices SET gl_transaction_id = "
							"NULL WHERE id = %s", (self.invoice_id,))
		self.DB.commit()
		self.gui.get_object('entry1').set_text('never posted')
		self.save()
		self.assertEqual(self.one("SELECT description FROM incoming_invoices "
							"WHERE id = %s", (self.invoice_id,)), 'never posted')

	def test_a_bill_of_a_closed_year_can_still_be_described(self):
		self.gui.date = None # what the calendar gives for a date it refuses
		self.gui.check_if_all_entries_valid()
		self.assertTrue(self.gui.get_object('button7').get_sensitive())

	def test_the_reason_is_above_everything_else(self):
		box = self.gui.get_object('box1')
		self.assertIs(box.get_children()[0],
						self.gui.get_object('not_linked_label'))

	def test_it_still_needs_a_service_provider(self):
		self.gui.get_object('contact_combobox').set_active(-1)
		self.gui.check_if_all_entries_valid()
		self.assertFalse(self.gui.get_object('button7').get_sensitive())


if __name__ == '__main__':
	unittest.main()
