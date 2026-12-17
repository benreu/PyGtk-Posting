# test_date_entry.py
#
# Dates typed into an entry: dateutils.parse_date, which reads them, the fiscal
# check, the calendar that owns the entry, and each window that has one. The
# fiscal years it checks against are its own, in the 1990s, where no real ones
# are: 1991 is open, 1992 is closed and nothing covers 1993.

import importlib, os, sys, unittest
from datetime import date, datetime
from unittest import mock

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

import harness
from gi.repository import Gtk
import dateutils, gui_utils

TODAY = date(2026, 12, 15)
OPEN, CLOSED, NO_YEAR = date(1991, 3, 4), date(1992, 3, 4), date(1993, 3, 4)


class ParseDateTest (unittest.TestCase):

	def read (self, text, day_first = False, today = TODAY):
		return dateutils.parse_date(text, today, day_first)

	def refuse (self, text, day_first = False):
		with self.assertRaises(ValueError) as caught:
			self.read(text, day_first)
		self.assertIn('is not a date', str(caught.exception))

	def test_the_ways_a_date_is_written (self):
		for text in ('12/15/26', '12/15/2026', '12-15-26', '12.15.26', '121526',
						'12152026', '2026-12-15', '20261215', 'Dec 15 2026',
						'dec 15, 26', '15 December 2026', '2026 Dec 15',
						'Tue Dec 15th 2026', ' 12/15/26 '):
			self.assertEqual(self.read(text), date(2026, 12, 15), text)

	def test_without_a_year_it_is_the_nearest_one (self):
		self.assertEqual(self.read('12/1'), date(2026, 12, 1))
		self.assertEqual(self.read('1/5'), date(2027, 1, 5))
		self.assertEqual(self.read('12/28', today = date(2027, 1, 3)),
							date(2026, 12, 28))
		self.assertEqual(self.read('2/29', today = date(2028, 1, 3)),
							date(2028, 2, 29))
		self.refuse('2/29')

	def test_two_digit_years_reach_back_to_somebody_born_in_65 (self):
		self.assertEqual(self.read('3/4/65'), date(1965, 3, 4))
		self.assertEqual(self.read('3/4/30'), date(2030, 3, 4))

	def test_the_day_first_where_the_company_writes_it_so (self):
		self.assertEqual(self.read('5/1/26', True), date(2026, 1, 5))
		self.assertEqual(self.read('15122026', True), date(2026, 12, 15))
		self.assertEqual(self.read('2026-12-15', True), date(2026, 12, 15))
		self.refuse('12/15/26', True)

	def test_a_year_no_calendar_gets_to (self):
		'the ledger has a line dated in the year 20223, which Postgres takes'
		self.refuse('5/9/20223')
		self.refuse('May 9 20223')
		self.refuse('20223-05-09')
		self.refuse('1/1/1899')

	def test_what_is_not_a_date (self):
		for text in ('', 'garbage', '12', 'Dec', '13/1/26', '2/30/26', '12:15',
						'1/2/3/4', 'Dec Jan 5', '12/15/26 or so', '12/15/6'):
			self.refuse(text)


class DateTestCase (harness.DBTestCase):

	def setUp (self):
		super().setUp()
		self.cursor.execute("INSERT INTO fiscal_years "
								"(name, start_date, end_date, active) VALUES "
								"('Open', '1991-01-01', '1991-12-31', True), "
								"('Closed', '1992-01-01', '1992-12-31', False)")
		self.DB.commit()
		self.errors = []
		show_error = mock.patch.object(gui_utils, 'show_error',
								lambda parent, text: self.errors.append(str(text)))
		show_error.start()
		self.addCleanup(show_error.stop)

	def type (self, entry, text):
		entry.set_text(text)
		entry.emit('activate')

	def format (self, day):
		return self.one("SELECT format_date(%s)", (day,))


class FiscalCheckTest (DateTestCase):

	def test_open_closed_and_missing (self):
		self.assertEqual(dateutils.fiscal_check(date.today()), ('', ''))
		self.assertEqual(dateutils.fiscal_check(OPEN),
							('', 'Fiscal year Open, not the current one.'))
		self.assertEqual(dateutils.fiscal_check(CLOSED),
							('Fiscal year Closed is closed.', ''))
		problem, note = dateutils.fiscal_check(NO_YEAR)
		self.assertIn('No fiscal year covers %s.' % self.format(NO_YEAR), problem)
		self.assertEqual(note, '')

	def test_the_last_day_of_a_year_is_in_it (self):
		self.assertEqual(dateutils.fiscal_check(date(1991, 12, 31))[0], '')

	def test_nothing_is_wrong_with_a_date_that_can_not_be_checked (self):
		with mock.patch.object(dateutils, '_read_row', return_value = None):
			self.assertEqual(dateutils.fiscal_check(NO_YEAR), ('', ''))
			self.assertNotEqual(dateutils.format_day(OPEN), '')

	def test_the_day_comes_first_when_the_settings_say_so (self):
		for pattern, expected in (('FMMon DD YYYY', False), ('MM/DD/YY', False),
									('DD/MM/YYYY', True), ('Dy DD Month YYYY', True)):
			self.cursor.execute("UPDATE settings SET date_format = %s", (pattern,))
			self.assertEqual(dateutils.company_day_first(), expected, pattern)

	def test_an_open_transaction_is_left_open (self):
		'employee info holds its row locked in one while it is edited'
		with mock.patch.object(type(self.DB), 'in_transaction',
								return_value = True), \
				mock.patch.object(type(self.DB), 'rollback') as rollback:
			dateutils.fiscal_check(OPEN)
		rollback.assert_not_called()

	def test_a_date_for_the_books_typed_in_a_list (self):
		self.assertEqual(dateutils.typed_posting_date('3/4/1991'), OPEN)
		for text in ('3/4/1992', '3/4/1993', 'garbage'):
			with self.assertRaises(ValueError):
				dateutils.typed_posting_date(text)


class CalendarTest (DateTestCase):

	def setUp (self):
		super().setUp()
		self.start(False)

	def start (self, override):
		self.selected = []
		self.calendar = dateutils.DateTimeCalendar(override)
		self.calendar.connect('day-selected',
						lambda calendar: self.selected.append(calendar.get_date()))
		self.entry = Gtk.Entry()
		self.window = Gtk.Window() # never shown
		self.window.add(self.entry)
		self.calendar.attach(self.entry)

	def has_class (self, name):
		return self.entry.get_style_context().has_class(name)

	def icon (self, position = Gtk.EntryIconPosition.SECONDARY):
		return self.entry.get_icon_name(position)

	def test_the_entry_is_typed_in_and_has_a_calendar_on_it (self):
		self.assertTrue(self.entry.get_editable())
		self.assertEqual(self.icon(Gtk.EntryIconPosition.PRIMARY),
							'x-office-calendar-symbolic')

	def test_a_good_date_is_rewritten_the_way_the_company_writes_it (self):
		self.calendar.set_today()
		self.assertEqual(self.entry.get_text(), self.format(date.today()))
		self.assertFalse(self.has_class('error') or self.has_class('warning'))
		self.assertIsNone(self.icon())

	def test_leaving_the_entry_reads_it (self):
		self.entry.set_text('3/4/1991')
		self.assertEqual(self.selected, [])
		self.calendar._entry_left(self.entry, None)
		self.assertEqual(self.selected, [OPEN])

	def test_another_open_year_is_taken_with_a_warning (self):
		self.type(self.entry, '3/4/1991')
		self.assertEqual(self.calendar.get_date(), OPEN)
		self.assertTrue(self.has_class('warning'))
		self.assertEqual(self.icon(), 'dialog-warning-symbolic')
		self.assertIn('not the current one', self.entry.get_tooltip_text())

	def test_a_refused_date_stays_to_be_corrected (self):
		self.calendar.set_today()
		for text, shown in (('3/4/1992', self.format(CLOSED)),
							('3/4/1993', self.format(NO_YEAR)),
							('garbage', 'garbage')):
			self.type(self.entry, text)
			self.assertEqual(self.entry.get_text(), shown)
			self.assertIsNone(self.calendar.get_date())
			self.assertIsNone(self.calendar.get_datetime())
			self.assertEqual(self.calendar.get_text(), '')
			self.assertIsNone(self.selected[-1], 'the window was not told')
			self.assertTrue(self.has_class('error'))
			self.assertEqual(self.entry.get_tooltip_text(), self.calendar.problem)
		self.type(self.entry, '3/4/1991')
		self.assertFalse(self.has_class('error'))
		self.assertEqual(self.calendar.problem, '')

	def test_emptied_is_no_date_and_not_an_error (self):
		self.calendar.set_today()
		self.type(self.entry, '')
		self.assertIsNone(self.selected[-1])
		self.assertFalse(self.has_class('error'))
		self.assertEqual(self.calendar.why_not(), 'No date selected')

	def test_the_reason_fits_on_a_button (self):
		self.type(self.entry, '3/4/1993')
		self.assertEqual(self.calendar.why_not(),
							'No fiscal year covers %s' % self.format(NO_YEAR))

	def test_the_same_date_again_tells_the_window_nothing (self):
		self.calendar.set_today()
		del self.selected[:]
		self.calendar._entry_left(self.entry, None)
		self.type(self.entry, date.today().isoformat())
		self.assertEqual(self.selected, [])
		self.assertEqual(self.entry.get_text(), self.format(date.today()))

	def test_enter_asks_again_once_the_year_is_opened (self):
		self.type(self.entry, '3/4/1992')
		self.cursor.execute("UPDATE fiscal_years SET active = True "
							"WHERE name = 'Closed'")
		self.DB.commit()
		self.calendar._entry_left(self.entry, None)
		self.assertIsNone(self.calendar.get_date())
		self.entry.emit('activate')
		self.assertEqual(self.calendar.get_date(), CLOSED)

	def test_any_date_where_nothing_is_posted (self):
		self.start(True)
		for day in (OPEN, CLOSED, NO_YEAR, date(1965, 3, 4)):
			self.type(self.entry, day.isoformat())
			self.assertEqual(self.calendar.get_date(), day)
			self.assertFalse(self.has_class('warning'))
		self.assertEqual(self.calendar.get_datetime(), datetime(1965, 3, 4))

	def test_what_was_typed_is_taken_without_leaving_the_entry (self):
		self.entry.set_text('3/4/1991')
		self.calendar.accept_typed()
		self.assertEqual(self.selected, [OPEN])
		self.calendar.accept_typed()
		self.assertEqual(self.selected, [OPEN])

	def test_showing_a_date_does_not_tell_the_window (self):
		self.calendar.show_date('1991-03-04')
		self.assertEqual(self.selected, [])
		self.assertEqual(self.calendar.get_date(), OPEN)
		self.assertEqual(self.entry.get_text(), self.format(OPEN))

	def test_a_window_can_refuse_a_date_itself (self):
		self.calendar.connect('day-selected',
								lambda calendar: calendar.refuse('Used already'))
		self.type(self.entry, '3/4/1991')
		self.assertIsNone(self.calendar.get_date())
		self.assertEqual(self.entry.get_text(), self.format(OPEN))
		self.assertEqual(self.entry.get_tooltip_text(), 'Used already')

	def test_picking_a_day_and_only_looking_at_months (self):
		self.calendar.set_date(OPEN)
		del self.selected[:]
		gtk_calendar = self.calendar.calendar
		# what the arrows do: month-changed, then the day selected over there
		gtk_calendar.select_month(6, 1991)
		gtk_calendar.select_day(4)
		self.assertEqual(self.selected, [])
		self.assertEqual(self.calendar.get_date(), OPEN)
		gtk_calendar.select_day(9)
		self.assertEqual(self.selected, [date(1991, 7, 9)])
		self.assertEqual(self.entry.get_text(), self.format(date(1991, 7, 9)))

	def test_the_first_day_picked_with_the_keyboard_counts (self):
		'opening the calendar moves it to the date, which is not browsing'
		self.calendar.set_date(OPEN)
		del self.selected[:]
		self.calendar.calendar.select_day(9) # no button pressed before it
		self.assertEqual(self.selected, [date(1991, 3, 9)])

	def test_the_calendar_stays_open_on_a_day_it_refuses (self):
		self.calendar.set_date(OPEN)
		self.calendar.calendar.select_day(9)
		self.assertIsNotNone(self.calendar.close_timeout)
		self.calendar.set_date(CLOSED)
		self.calendar.calendar.select_day(9)
		self.assertIsNone(self.calendar.close_timeout)
		self.assertIn('is closed', self.calendar.label.get_text())


# module, class, its date entries, and whether they take any date. Write check
# has one as well, but imports functions that are gone, and nothing opens it
POSTS, ANY = False, True
WINDOWS = (
	('invoice_window', 'InvoiceGUI', {'date_entry': POSTS}),
	('purchase_order_window', 'PurchaseOrderGUI', {'order_date_entry': POSTS}),
	('credit_memo', 'CreditMemoGUI', {'entry1': POSTS}),
	('customer_payment', 'GUI', {'entry1': POSTS}),
	('vendor_payment', 'GUI', {'entry1': POSTS}),
	('deposits', 'GUI', {'entry3': POSTS}),
	('miscellaneous_revenue', 'MiscellaneousRevenueGUI', {'entry4': POSTS}),
	('loans', 'LoanGUI', {'finish_date_entry': POSTS}),
	('loan_edit', 'LoanEditGUI', {'entry1': POSTS, 'next_entry': ANY}),
	('loan_payment', 'LoanPaymentGUI', {'entry1': POSTS}),
	('double_entry_transaction', 'DoubleEntryTransactionGUI', {'entry1': POSTS}),
	('card_payouts', 'CardPayoutsGUI', {'entry1': POSTS}),
	('apply_credits', 'ApplyCreditsGUI', {'entry1': POSTS}),
	('credit_card_statements', 'CreditCardStatementGUI', {'entry4': POSTS}),
	('bank_statement', 'GUI', {'entry1': POSTS, 'entry5': POSTS, 'entry6': ANY}),
	('incoming_invoice', 'IncomingInvoiceGUI', {'entry2': POSTS}),
	('shipping_info', 'ShippingInfoGUI', {'entry2': POSTS}),
	('payroll.pay_stub', 'PayStubGUI', {'entry2': POSTS}),
	('payroll.employee_info', 'EmployeeInfoGUI', {'entry1': ANY, 'entry3': ANY}),
	('documents_window', 'DocumentGUI', {'entry1': ANY}),
	('product_serial_numbers', 'ProductSerialNumbersGUI',
											{'entry3': ANY, 'entry4': ANY}),
	('customer_statement', 'GUI', {'entry1': ANY}),
	('correspondence_window', 'CorrespondenceGUI',
											{'start_entry': ANY, 'end_entry': ANY}),
	('fiscal_years', 'FiscalYearGUI', {'entry2': ANY, 'entry3': ANY}),
	('reports.sales_tax_report', 'SalesTaxReportGUI',
											{'entry1': ANY, 'entry2': ANY}),
	('reports.trial_balance', 'TrialBalanceGUI',
								{'start_date_entry': ANY, 'end_date_entry': ANY}),
	('resources.resource_diary', 'ResourceDiaryGUI', {'entry1': ANY}),
	('resources.resource_management', 'ResourceManagementGUI', {'entry1': ANY}),
)

class WindowsTest (DateTestCase):

	def open (self, module, name, *args, **kwargs):
		module = importlib.import_module(module)
		if hasattr(module, 'Process'): # employee info looks for scanners
			patch = mock.patch.object(module, 'Process')
			patch.start()
			self.addCleanup(patch.stop)
		gui = getattr(module, name)(*args, **kwargs)
		self.get = gui.get_object if isinstance(gui, Gtk.Builder) \
									else gui.builder.get_object
		return gui

	def test_every_window_takes_typed_dates_and_checks_what_it_posts (self):
		for module, name, entries in WINDOWS:
			with self.subTest(module = module):
				self.open(module, name)
				for id_, any_date in entries.items():
					entry = self.get(id_)
					self.assertEqual(
						entry.get_icon_name(Gtk.EntryIconPosition.PRIMARY),
						'x-office-calendar-symbolic', id_)
					style = entry.get_style_context()
					self.type(entry, '3/4/1991')
					self.assertEqual(entry.get_text(), self.format(OPEN), id_)
					self.assertFalse(style.has_class('error'), id_)
					self.type(entry, '3/4/1992')
					self.assertEqual(entry.get_text(), self.format(CLOSED), id_)
					self.assertEqual(style.has_class('error'), not any_date, id_)
					self.type(entry, 'garbage')
					self.assertEqual(entry.get_text(), 'garbage', id_)
					self.assertTrue(style.has_class('error'), id_)
					self.type(entry, '')
					self.assertEqual(entry.get_text(), '', id_)

	def test_no_window_has_a_magnifier_on_a_date (self):
		for folder, _, files in os.walk(harness.SRC):
			for name in files:
				if name.endswith('.ui') and 'linuxzpl' not in folder:
					with open(os.path.join(folder, name)) as ui:
						self.assertNotIn('gtk-find', ui.read(), name)

	def customer (self):
		return self.one("SELECT c.id FROM contacts AS c "
						"JOIN customer_markup_percent AS m "
							"ON m.id = c.markup_percent_id "
						"WHERE (c.deleted, c.customer) = (False, True) "
						"AND NOT EXISTS (SELECT 1 FROM credit_memos "
							"WHERE (customer_id, posted) = (c.id, False)) "
						"ORDER BY c.id LIMIT 1")

	def test_opening_a_credit_memo_of_a_closed_year_keeps_its_date (self):
		customer_id = self.customer()
		memo_id = self.one("INSERT INTO credit_memos (customer_id, date_created, "
							"dated_for) VALUES (%s, CURRENT_DATE, %s) RETURNING id",
							(customer_id, CLOSED))
		self.DB.commit()
		gui = self.open('credit_memo', 'CreditMemoGUI')
		gui.select_customer(customer_id)
		self.assertEqual(self.get('entry1').get_text(), self.format(CLOSED))
		dated_for = "SELECT dated_for FROM credit_memos WHERE id = %s"
		self.assertEqual(self.one(dated_for, (memo_id,)), CLOSED)
		self.type(self.get('entry1'), 'garbage')
		self.assertEqual(self.one(dated_for, (memo_id,)), CLOSED)
		with mock.patch.object(gui, 'show_message') as message:
			gui.post_credit_memo_clicked(self.get('button1'))
			gui.view_document_activated(None)
		self.assertEqual(message.call_count, 2)
		self.assertFalse(self.one("SELECT posted FROM credit_memos WHERE id = %s",
									(memo_id,)))
		self.type(self.get('entry1'), '3/5/1991')
		self.assertEqual(self.one(dated_for, (memo_id,)), date(1991, 3, 5))

	def test_an_invoice_is_not_posted_without_a_date (self):
		invoice_id = self.one("INSERT INTO invoices (customer_id) VALUES (%s) "
								"RETURNING id", (self.customer(),))
		self.DB.commit()
		gui = self.open('invoice_window', 'InvoiceGUI', invoice_id)
		# typed, and then the View menu, which the entry never hears of
		self.get('date_entry').set_text('3/4/1992')
		with mock.patch.object(gui, 'invoice_has_items', return_value = True), \
				mock.patch.object(gui, 'create_invoice_document') as document, \
				mock.patch.object(gui, 'show_error_dialog') as error:
			gui.view_invoice(None)
			gui.packing_list_activated(None)
			gui.post_invoice(None)
		document.assert_not_called()
		self.assertEqual(error.call_args_list,
							[mock.call('Fiscal year Closed is closed.')] * 3)

	def test_an_old_invoice_keeps_the_date_that_is_not_editable (self):
		invoice_id = self.one("INSERT INTO invoices (customer_id, dated_for) "
								"VALUES (%s, %s) RETURNING id",
								(self.customer(), CLOSED))
		self.DB.commit()
		gui = self.open('invoice_window', 'InvoiceGUI', invoice_id,
						date_editable = False)
		entry = self.get('date_entry')
		self.assertEqual(entry.get_text(), self.format(CLOSED))
		self.assertFalse(entry.get_editable())
		self.assertIsNone(entry.get_icon_name(Gtk.EntryIconPosition.PRIMARY))
		self.assertTrue(gui.invoice_has_date())

	def test_a_purchase_order_is_not_posted_without_a_date (self):
		gui = self.open('purchase_order_window', 'PurchaseOrderGUI')
		self.get('order_date_entry').set_text('garbage')
		with mock.patch.object(gui, 'show_message') as message:
			gui.post_purchase_order()
			gui.view_purchase_order(None)
		self.assertEqual(message.call_args_list,
							[mock.call("'garbage' is not a date")] * 2)

	def test_a_loan_is_not_created_without_a_date (self):
		gui = self.open('loan_edit', 'LoanEditGUI')
		self.get('combobox1').set_active(0)
		self.get('entry2').set_text('Test loan')
		self.type(self.get('entry1'), '3/4/1992')
		with mock.patch('db.transactor.create_loan') as create_loan:
			gui.save_clicked(None)
		create_loan.assert_not_called()
		self.assertEqual(self.errors, ['Fiscal year Closed is closed'])

	def test_a_resource_can_wait_for_a_year_that_is_not_open_yet (self):
		id_ = self.one("INSERT INTO resources (subject, dated_for) "
						"VALUES ('Test resource', %s) RETURNING id", (OPEN,))
		self.DB.commit()
		gui = self.open('resources.resource_management', 'ResourceManagementGUI')
		for row in gui.resource_store:
			if row[0] == id_:
				self.get('treeview-selection1').select_path(row.path)
		dated_for = "SELECT dated_for FROM resources WHERE id = %s"
		gui.dated_for_calendar.show_date(OPEN) # as the list does to open it
		self.assertEqual(self.one(dated_for, (id_,)), OPEN)
		gui.dated_for_calendar.set_date(NO_YEAR)
		self.assertEqual(self.one(dated_for, (id_,)), NO_YEAR)

	def test_the_diary_goes_on_past_the_last_fiscal_year (self):
		gui = self.open('resources.resource_diary', 'ResourceDiaryGUI')
		gui.calendar.set_date(date(1992, 12, 31))
		gui.next_day_clicked(None)
		gui.next_day_clicked(None)
		self.assertEqual(gui.day, date(1993, 1, 2))
		self.type(self.get('entry1'), 'garbage')
		self.assertEqual(gui.day, date(1993, 1, 2))

	def test_the_sales_tax_report_shows_no_totals_without_both_dates (self):
		self.open('reports.sales_tax_report', 'SalesTaxReportGUI')
		self.assertNotEqual(self.get('label4').get_label(), '')
		self.type(self.get('entry1'), 'garbage')
		self.assertEqual(self.get('label4').get_label(), '')

	def test_a_date_already_reconciled_is_refused (self):
		self.cursor.execute("UPDATE gl_entries SET date_reconciled = %s WHERE id = "
							"(SELECT max(id) FROM gl_entries)", (CLOSED,))
		self.DB.commit()
		gui = self.open('bank_statement', 'GUI')
		self.type(self.get('entry6'), '3/4/1992')
		self.assertIsNone(gui.reconcile_date)
		self.assertEqual(self.get('entry6').get_tooltip_text(),
							'Date already used !')
		self.type(self.get('entry6'), '3/5/1992')
		self.assertEqual(gui.reconcile_date, date(1992, 3, 5))

	def test_a_shipment_needs_its_date_before_it_is_paid (self):
		gui = self.open('shipping_info', 'ShippingInfoGUI')
		with mock.patch.object(gui, 'show_message') as message:
			gui.incoming_invoice_clicked(None)
		message.assert_called_once_with('No date selected')
		self.assertIsNone(gui.incoming_invoice)


class ListsTest (DateTestCase):
	'''a date corrected in a row of a list. Postgres reads dates as well, and
	takes the year 20223'''

	def setUp (self):
		super().setUp()
		self.entry_id = self.one(
							"SELECT id FROM gl_entries "
							"WHERE NOT EXISTS (SELECT 1 FROM incoming_invoices AS i "
								"WHERE i.gl_transaction_id = "
									"gl_entries.gl_transaction_id) "
							"AND gl_transaction_id IS NOT NULL "
							"ORDER BY id DESC LIMIT 1")
		self.cursor.execute("UPDATE gl_entries SET date_inserted = %s "
							"WHERE id = %s", (OPEN, self.entry_id))
		self.DB.commit()

	def row (self, sql):
		self.cursor.execute(sql)
		return self.cursor.fetchone()

	def check (self, edit, saved):
		'''edit (text) types a date in the row, and saved () is the one the row
		has after it'''
		self.assertEqual(saved(), OPEN)
		for text, reason in (('5/9/20223', 'is not a date'),
							('garbage', 'is not a date'),
							('3/4/1992', 'Fiscal year Closed is closed.'),
							('3/4/1993', 'No fiscal year covers')):
			edit(text)
			self.assertEqual(saved(), OPEN, text)
			self.assertEqual(len(self.errors), 1, text)
			self.assertIn(reason, self.errors.pop())
		edit('')
		self.assertEqual(saved(), OPEN)
		edit('3/5/1991')
		self.assertEqual(saved(), date(1991, 3, 5))
		self.assertEqual(self.errors, [])
		# a row that is already in a closed year may be opened and left
		self.cursor.execute("UPDATE fiscal_years SET active = False "
							"WHERE name = 'Open'")
		self.DB.commit()
		edit('3/5/1991')
		self.assertEqual(self.errors, [])
		edit('3/6/1991')
		self.assertEqual(saved(), date(1991, 3, 5))
		self.assertEqual(len(self.errors), 1)

	def entry_date (self):
		return self.one("SELECT date_inserted FROM gl_entries WHERE id = %s",
							(self.entry_id,))

	def add_row (self, store, **columns):
		iter_ = store.append(None) if isinstance(store, Gtk.TreeStore) \
								else store.append()
		for column, value in columns.items():
			store[iter_][int(column[1:])] = value
		return store.get_path(iter_)

	def test_bank_statement (self):
		gui = importlib.import_module('bank_statement').GUI()
		def edit (text):
			# the window lists only the account chosen, so put the row back
			gui.bank_transaction_store.clear()
			path = self.add_row(gui.bank_transaction_store, _0 = self.entry_id,
								_2 = self.entry_date().isoformat())
			gui.date_renderer_edited(None, path, text)
		with mock.patch.object(gui, 'populate_treeview'):
			self.check(edit, self.entry_date)

	def test_credit_card_statement (self):
		module = importlib.import_module('credit_card_statements')
		gui = module.CreditCardStatementGUI()
		path = self.add_row(gui.transactions_store, _0 = self.entry_id,
							_1 = OPEN.isoformat())
		self.check(lambda text: gui.date_renderer_edited(None, path, text),
					self.entry_date)
		# what the cell starts from the next time it is clicked
		self.assertEqual(gui.transactions_store[path][1], '1991-03-05')
		self.assertEqual(gui.transactions_store[path][2],
							self.format(date(1991, 3, 5)))

	def edit_mode (self, gui):
		with mock.patch('admin_utils.check_admin', return_value = True):
			gui.get_object('edit_mode_checkbutton').set_active(True)

	def test_credit_card_statement_history (self):
		module = importlib.import_module('reports.credit_card_statement_history')
		gui = module.CreditCardHistoryGUI()
		self.edit_mode(gui)
		path = self.add_row(gui.statement_store, _0 = self.entry_id,
							_1 = OPEN.isoformat())
		self.check(lambda text: gui.date_renderer_edited(None, path, text),
					self.entry_date)

	def test_payments_received (self):
		module = importlib.import_module('reports.payments_received')
		gui = module.PaymentsReceivedGUI()
		self.edit_mode(gui.builder)
		payment_id = self.one("SELECT max(id) FROM payments_incoming")
		self.cursor.execute("UPDATE payments_incoming SET date_inserted = %s "
							"WHERE id = %s", (OPEN, payment_id))
		self.DB.commit()
		path = self.add_row(gui.payment_store, _0 = payment_id,
							_2 = self.format(OPEN), _10 = True)
		saved = lambda: self.one("SELECT date_inserted FROM payments_incoming "
									"WHERE id = %s", (payment_id,))
		def edit (text):
			if text == '3/5/1991' and saved() == date(1991, 3, 5):
				text = self.format(date(1991, 3, 5)) # as the cell has it
			gui.date_edited(None, path, text)
		self.check(edit, saved)
		gui.payment_store[path][10] = False
		with mock.patch.object(gui, 'show_error_dialog') as error:
			gui.date_edited(None, path, '3/7/1991')
		error.assert_called_once_with('Fiscal year is already closed!')

	def test_incoming_invoices (self):
		module = importlib.import_module('reports.incoming_invoices')
		gui = module.IncomingInvoiceGUI()
		self.edit_mode(gui)
		invoice_id, transaction_id = self.row(
							"SELECT id, gl_transaction_id FROM incoming_invoices "
							"WHERE gl_transaction_id IS NOT NULL "
							"ORDER BY id DESC LIMIT 1")
		self.cursor.execute("UPDATE incoming_invoices SET date_created = %s "
							"WHERE id = %s", (OPEN, invoice_id))
		self.DB.commit()
		saved = lambda: self.one("SELECT date_created FROM incoming_invoices "
									"WHERE id = %s", (invoice_id,))
		def edit (text):
			gui.incoming_invoice_store.clear()
			self.add_row(gui.incoming_invoice_store, _0 = invoice_id,
							_3 = saved().isoformat())
			selection = gui.get_object('incoming_invoices_tree_selection')
			selection.select_path(0)
			self.assertEqual(len(selection.get_selected_rows()[1]), 1)
			gui.date_edited(None, 0, text)
		with mock.patch.object(gui, 'populate_incoming_invoice_store'):
			self.check(edit, saved)
		self.cursor.execute("SELECT DISTINCT date_inserted FROM gl_entries "
							"WHERE gl_transaction_id = %s", (transaction_id,))
		self.assertEqual(self.cursor.fetchall(), [(date(1991, 3, 5),)])

	def test_edit_gl_entry (self):
		module = importlib.import_module('admin.edit_gl_entry')
		gui = module.EditGlEntryGUI(self.entry_id)
		store = gui.get_object('gl_entry_store')
		path, = [row.path for row in store if row[0] == self.entry_id]
		saved = lambda: date.fromisoformat(store[path][3])
		self.check(lambda text: gui.date_edited(None, path, text), saved)
		self.assertEqual(store[path][4], self.format(date(1991, 3, 5)))

	def test_the_reconcile_date_of_a_gl_entry_is_the_banks (self):
		module = importlib.import_module('admin.edit_gl_entry')
		gui = module.EditGlEntryGUI(self.entry_id)
		row = gui.get_object('gl_entry_store')[0]
		gui.reconcile_date_edited(None, 0, '3/4/1993') # no fiscal year
		self.assertEqual((row[12], row[13], row[14]),
							(True, '1993-03-04', self.format(NO_YEAR)))
		gui.reconcile_date_edited(None, 0, '3/4/20223')
		self.assertEqual(row[13], '1993-03-04')
		self.assertIn('is not a date', self.errors.pop())
		gui.reconcile_date_edited(None, 0, '')
		self.assertEqual((row[12], row[13], row[14]), (False, '', ''))


if __name__ == '__main__':
	unittest.main()
