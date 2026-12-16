# fiscal_years.py
#
# Copyright (C) 2018 - reuben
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
from dateutils import DateTimeCalendar, format_day
from datetime import date
from db_connection import DB
from constants import ui_directory
import re
import user_manual

UI_FILE = ui_directory + "/fiscal_years.ui"

class FiscalYearGUI:
	def __init__(self):

		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)

		self.start_calendar = DateTimeCalendar(True)
		self.start_calendar.connect('day-selected', self.day_selected)
		self.start_calendar.attach (self.builder.get_object('entry2'))

		self.end_calendar = DateTimeCalendar(True)
		self.end_calendar.connect('day-selected', self.day_selected)
		self.end_calendar.attach (self.builder.get_object('entry3'))

		self.fiscal_year_store = self.builder.get_object('fiscal_year_store')
		self.window = self.builder.get_object('window')
		user_manual.bind_f1(self.window, "fiscal_years")
		self.window.show_all()
		self.populate_fiscal_years()
		self.suggest_next_year()

	def destroy (self, widget):
		pass

	def populate_fiscal_years (self):
		self.fiscal_year_store.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT "
								"id, "
								"name, "
								"start_date::text, "
								"format_date(start_date), "
								"end_date::text, "
								"format_date(end_date), "
								"active "
							"FROM fiscal_years ORDER BY start_date")
		for row in cursor.fetchall():
			self.fiscal_year_store.append(row)
		cursor.close()
		DB.rollback()

	def active_toggled (self, toggle_renderer, path):
		active = not toggle_renderer.get_active()
		id_ = self.fiscal_year_store[path][0]
		cursor = DB.cursor()
		cursor.execute("UPDATE fiscal_years SET active = %s "
							"WHERE id = %s", (active, id_))
		cursor.close()
		DB.commit()
		self.populate_fiscal_years ()

	def fiscal_years_name_edited (self, textrenderer, path, text):
		id_ = self.fiscal_year_store[path][0]
		cursor = DB.cursor()
		cursor.execute("UPDATE fiscal_years SET name = %s "
							"WHERE id = %s", (text, id_))
		cursor.close()
		DB.commit()
		self.populate_fiscal_years ()

	def suggest_next_year (self):
		'''the year after the last one, starting the day after it ends and a year
		long. Its name is the last one's with the year in it moved on, 2027 after
		2026 and 2027-2028 after 2026-2027'''
		cursor = DB.cursor()
		cursor.execute("SELECT name, end_date + 1, "
							"(end_date + 1 + interval '1 year')::date - 1 "
							"FROM fiscal_years ORDER BY end_date DESC LIMIT 1")
		row = cursor.fetchone()
		cursor.close()
		DB.rollback()
		if row == None: # the first one
			year = date.today().year
			name, start, end = '', date(year, 1, 1), date(year, 12, 31)
		else:
			name, start, end = row
		name, years = re.subn(r'\b(?:19|20)\d\d\b',
								lambda year: str(int(year[0]) + 1), name)
		self.start_calendar.set_date(start)
		self.end_calendar.set_date(end)
		self.builder.get_object('entry1').set_text(name if years
														else str(end.year))

	def create_fiscal_year_clicked (self, button):
		# an entry the shortcut key was pressed in has not been left yet
		self.start_calendar.accept_typed()
		self.end_calendar.accept_typed()
		if not self.check_new_year():
			return
		fiscal_name = self.builder.get_object('entry1').get_text()
		start, end = self.start_calendar.get_date(), self.end_calendar.get_date()
		self.builder.get_object('label4').set_text(
				"Are you sure you want to create fiscal year %s, from %s to %s?\n"
				"Fiscal years are not cancelable or editable." %
				(fiscal_name, format_day(start), format_day(end)))
		dialog = self.builder.get_object('dialog1')
		response = dialog.run()
		dialog.hide()
		if response == Gtk.ResponseType.ACCEPT:
			cursor = DB.cursor()
			cursor.execute("INSERT INTO fiscal_years "
								"(name, start_date, end_date, active) "
								"VALUES (%s, %s, %s, True)",
								(fiscal_name, start, end))
			cursor.close()
			DB.commit()
			self.populate_fiscal_years()
			self.suggest_next_year()

	def day_selected (self, calendar):
		self.check_new_year()

	def fiscal_year_name_entry_changed (self, entry):
		self.check_new_year()

	def check_new_year (self):
		'''whether the new year can be created; the button says why it can not.
		A day in two years would be counted in both, and a report of the one
		would not agree with the other'''
		problem = self.new_year_problem()
		button = self.builder.get_object('button1')
		button.set_label(problem or "Create new fiscal year")
		button.set_sensitive(not problem)
		return not problem

	def new_year_problem (self):
		if self.builder.get_object('entry1').get_text().strip() == '':
			return "No name"
		start, end = self.start_calendar.get_date(), self.end_calendar.get_date()
		if start == None:
			return self.start_calendar.problem or "No start date"
		if end == None:
			return self.end_calendar.problem or "No end date"
		if end < start:
			return "The end date is before the start date"
		cursor = DB.cursor()
		cursor.execute("SELECT name FROM fiscal_years "
							"WHERE start_date <= %s AND end_date >= %s "
							"ORDER BY start_date LIMIT 1", (end, start))
		row = cursor.fetchone()
		cursor.close()
		DB.rollback()
		if row != None:
			return "Overlaps fiscal year %s" % row[0]
		return ''
