import unittest
from datetime import date
from unittest import mock
import os, sys
# the harness is a directory up, beside the other test folders
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..'))

from harness import DBTestCase

DAY = date(2026, 6, 15)

class IncomingInvoiceAttachmentTest (DBTestCase):
	'''A PDF goes with the bill it was attached to. Only paying by check let go
	of it, so after any other payment the next bill entered in the window got it
	too: 52 PDFs were on 186 bills'''

	def setUp (self):
		super().setUp()
		self.cash = self.new_account('Attachment cash', 1, 'cash_account')
		self.card = self.new_account('Attachment card', 5,
										'credit_card_account')
		self.bank = self.new_account('Attachment bank', 1, 'check_writing')
		self.expense = self.new_account('Attachment expense', 3,
										'expense_account')
		self.provider = self.one("UPDATE contacts SET service_provider = True "
							"WHERE id = (SELECT min(id) FROM contacts "
								"WHERE NOT deleted) RETURNING id")
		self.DB.commit()

	def new_account (self, name, type_, flag):
		number = self.one("SELECT COALESCE(MAX(number), %s) + 1 "
							"FROM gl_accounts WHERE number BETWEEN %s AND %s",
							(type_ * 1000, type_ * 1000, type_ * 1000 + 999))
		return self.one("INSERT INTO gl_accounts (name, type, number, "
						"parent_number, %s) VALUES (%%s, %%s, %%s, %%s, True) "
						"RETURNING number" % flag,
						(name, type_, number, type_ * 1000))

	def window (self):
		from incoming_invoice import IncomingInvoiceGUI
		gui = IncomingInvoiceGUI()
		self.addCleanup(gui.window.destroy)
		for combo, choice in (('combobox1', self.provider),
								('combobox2', self.bank),
								('combobox3', self.cash),
								('combobox4', self.card)):
			gui.get_object(combo).set_active_id(str(choice))
		gui.calendar.set_date(DAY)
		gui.expense_percentage_store[0][2] = self.expense
		return gui

	def attach_window (self, gui):
		"opens it, and returns what its Attach button does"
		with mock.patch('pdf_attachment.PdfAttachmentWindow') as opened:
			gui.attach_button_clicked(None)
		signal, callback, *args = opened.return_value.connect.call_args[0]
		self.assertEqual(signal, 'pdf_optimized')
		def attach (pdf):
			callback(mock.Mock(get_pdf = lambda: pdf), *args)
		return attach

	def pay (self, gui, how, amount):
		"a bill of amount, and what is attached to it"
		gui.get_object('spinbutton1').set_value(amount)
		gui.expense_amount_edited(None, '0', str(amount))
		self.assertTrue(gui.get_object('button5').get_sensitive())
		getattr(gui, how)(None)
		return gui.invoice_id

	def attached (self, invoice_id):
		pdf = self.one("SELECT attached_pdf FROM incoming_invoices "
						"WHERE id = %s", (invoice_id,))
		return pdf if pdf == None else bytes(pdf)

	def test_the_next_bill_does_not_get_it (self):
		for how in ('cash_payment_clicked', 'credit_card_payment_clicked',
					'transfer_clicked', 'post_only_clicked'):
			with self.subTest(how):
				gui = self.window()
				self.attach_window(gui)(b'%PDF first')
				first = self.pay(gui, how, 10)
				second = self.pay(gui, how, 20)
				self.assertNotEqual(first, second)
				self.assertEqual(self.attached(first), b'%PDF first')
				self.assertIsNone(self.attached(second))
				self.attach_window(gui)(b'%PDF third')
				third = self.pay(gui, how, 30)
				self.assertEqual(self.attached(third), b'%PDF third')

	def test_attached_after_the_bill_was_paid (self):
		'''the window to attach it was left open meanwhile. It is for the bill
		that was there when it was opened'''
		gui = self.window()
		attach = self.attach_window(gui)
		first = self.pay(gui, 'cash_payment_clicked', 10)
		attach(b'%PDF first')
		self.DB.rollback() # what another window does: it has to be saved
		second = self.pay(gui, 'cash_payment_clicked', 20)
		self.assertEqual(self.attached(first), b'%PDF first')
		self.assertIsNone(self.attached(second))

	def test_a_payment_that_fails_keeps_it (self):
		"nothing was saved, so it is still there when the bill is paid after all"
		gui = self.window()
		self.attach_window(gui)(b'%PDF first')
		with mock.patch('db.transactor.ServiceProviderPayment.cash_payment',
						side_effect = RuntimeError):
			with self.assertRaises(RuntimeError):
				self.pay(gui, 'cash_payment_clicked', 10)
		self.DB.rollback()
		paid = self.pay(gui, 'cash_payment_clicked', 10)
		self.assertEqual(self.attached(paid), b'%PDF first')


if __name__ == '__main__':
	unittest.main()
