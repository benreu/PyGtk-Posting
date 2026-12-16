# sales_tax_report.py
#
# Copyright (C) 2016 - reuben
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

from gi.repository import Gtk
from datetime import datetime, timedelta
from dateutils import DateTimeCalendar
from db_connection import DB
from constants import ui_directory
import user_manual

UI_FILE = ui_directory + "/reports/sales_tax_report.ui"

class SalesTaxReportGUI:
	def __init__(self):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.tax_store = self.builder.get_object('tax_store')

		self.loading = True # until there are both dates

		start_entry = self.builder.get_object('entry1')
		end_entry = self.builder.get_object('entry2')

		# a report posts nothing, so any dates
		self.start_calendar = DateTimeCalendar(override = True)
		self.start_calendar.attach (start_entry)
		self.end_calendar = DateTimeCalendar(override = True)
		self.end_calendar.attach (end_entry)

		self.start_calendar.connect('day-selected', self.start_date_selected)
		self.end_calendar.connect('day-selected', self.end_date_selected)

		self.start_calendar.set_date(datetime.today() - timedelta(days = 365))
		self.end_calendar.set_today ()
		self.loading = False
		self.populate_tax_treeview ()
		
		self.window = self.builder.get_object('window1')
		user_manual.bind_f1(self.window, "sales_tax_report")
		self.window.show_all()

	def destroy (self, widget):
		pass

	def populate_tax_treeview(self):
		self.tax_store.clear()
		if self.start_datetime == None or self.end_datetime == None:
			# no totals at all, rather than 0.00 beside a date that is not one
			self.builder.get_object('label6').set_label('')
			self.builder.get_object('label4').set_label('')
			return
		cursor = DB.cursor()
		# the date on the invoice, not the day it was made: one made in a tax
		# year already filed and posted after it would be on no return at all
		cursor.execute("SELECT tax_rates.name, "
							"SUM(i.tax)::money, "
							"SUM(i.ext_price)::money "
							"FROM invoice_items AS i "
							"JOIN tax_rates ON i.tax_rate_id = tax_rates.id "
							"JOIN invoices ON invoices.id = i.invoice_id "
							"WHERE (invoices.canceled, invoices.posted) "
							"= (False, True) "
							"AND COALESCE(invoices.dated_for, "
								"invoices.date_created) >= %s "
							"AND COALESCE(invoices.dated_for, "
								"invoices.date_created) <= %s "
							"GROUP BY tax_rates.name",
							(self.start_datetime, self.end_datetime))
		for row in cursor.fetchall():
			self.tax_store.append(row)
		cursor.execute("SELECT "
								"COALESCE(SUM(i.ext_price), 0.00)::money, "
								"COALESCE(SUM(i.tax), 0.00)::money "
							"FROM invoice_items AS i "
							"JOIN invoices ON invoices.id = i.invoice_id "
							"WHERE (invoices.canceled, invoices.posted) "
							"= (False, True) "
							"AND COALESCE(invoices.dated_for, "
								"invoices.date_created) >= %s "
							"AND COALESCE(invoices.dated_for, "
								"invoices.date_created) <= %s",
							(self.start_datetime, self.end_datetime))
		for row in cursor.fetchall():
			self.builder.get_object('label6').set_label(row[0])
			self.builder.get_object('label4').set_label(row[1])
		cursor.close()
		DB.rollback()

	def start_date_selected(self, calendar):
		self.start_datetime = calendar.get_datetime()
		if self.loading == False:
			self.populate_tax_treeview ()

	def end_date_selected (self, calendar):
		self.end_datetime = calendar.get_datetime()
		if self.loading == False:
			self.populate_tax_treeview ()








		
