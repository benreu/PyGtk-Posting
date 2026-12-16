# dateutils.py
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

from gi.repository import Gtk, GObject, GLib
from datetime import datetime, date, timedelta
from db_connection import DB
import re, psycopg2

PARSE_STRING = "%b %d %Y"
USER_FORMAT_DATE_TIME = "%a %b %d %Y %I:%M:%S %p"
USER_FORMAT_DATE = "%a %b %d %Y"
DB_FORMAT_DATE = "%Y-%m-%d"
TIMECARD_TIME = "%I:%M %p"

# -- datetime utils -- #

def datetime_to_time_card_format (date_time):
	if date_time == None:
		return ''
	date_string = datetime.strftime(date_time, TIMECARD_TIME)
	return date_string

def text_to_datetime (text):
	date_time = datetime.strptime (text, PARSE_STRING)
	return date_time

def calendar_to_datetime (calendar_date):
	day = calendar_date[2]
	month = int(calendar_date[1])
	year = calendar_date[0]
	date = str(year)[2:4] + " " + str(month + 1) + " " + str(day)
	date_time = datetime.strptime(date,"%y %m %d")
	return date_time

def set_calendar_from_datetime (calendar, date_time):
	date_time = str(date_time)
	year = date_time[0:4]
	month = date_time[5:7]
	day = date_time[8:10]
	calendar.select_month(int(month) - 1, int(year))
	calendar.select_day(int(day))

#-- date (not datetime) utils --#

def calendar_to_text (calendar_date):
	date = calendar_to_date(calendar_date)
	cursor = DB.cursor()
	cursor.execute("SELECT format_date(%s)", (date,))
	day_text = cursor.fetchone()[0]
	cursor.close()
	DB.rollback()
	return day_text

def calendar_to_date (calendar_date):
	_day_ = calendar_date[2]
	_month_ = int(calendar_date[1]) + 1
	_year_ = calendar_date[0]
	_date_ = date(year = _year_, month = _month_, day = _day_)
	return _date_

def set_calendar_from_date (calendar, date):
	date = str(date)
	year = date[0:4]
	month = date[5:7]
	day = date[8:10]
	calendar.select_month(int(month) - 1, int(year))
	calendar.select_day(int(day))

#-- seconds converter --#

def seconds_to_user_format (seconds):
	if seconds == None:
		return ''
	date = datetime.fromtimestamp(seconds)
	day_formatted = datetime.strftime(date,USER_FORMAT_DATE_TIME)
	return day_formatted

def seconds_to_compact_string (start_seconds):
	if start_seconds == None:
		return "0"
	leftover_seconds = int(start_seconds) 
	hours = int(leftover_seconds / 3600)
	leftover_seconds = (leftover_seconds - (hours * 3600))
	minutes = int(leftover_seconds / 60)
	leftover_seconds = (leftover_seconds - (minutes * 60))
	seconds = int(leftover_seconds)
	if minutes < 10:
		minutes = "0" + str(minutes)
	if seconds < 10:
		seconds = "0" + str(seconds)
	time_string = str(hours) + ":" + str(minutes) + ":" + str(seconds)
	return time_string


#-- typed dates --#

MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july',
			'august', 'september', 'october', 'november', 'december')
WEEKDAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday',
			'sunday')
FIRST_YEAR, LAST_YEAR = 1900, 2100 # 20223 is a slip, and Postgres takes it

def parse_date (text, today = None, day_first = False):
	'''the date somebody typed: 12/15/26, 12-15, 121526, 2026-12-15 or
	Dec 15 2026. day_first reads 5/1 as the 5th of January. Without a year it is
	the nearest such day to today, so 12/28 typed in January is last month's.
	Raises ValueError, with what to say about it, when it is not a date.'''
	today = today or date.today()
	not_a_date = ValueError("'%s' is not a date" % text.strip()[:30])
	if re.sub(r'[A-Za-z0-9\s/.,-]', '', text) != '':
		raise not_a_date
	month, numbers = None, []
	for word in re.findall(r'[a-z]+|[0-9]+', text.lower()):
		if word.isdigit():
			numbers.append(word)
		elif word in ('st', 'nd', 'rd', 'th') and numbers:
			pass # the 15th
		elif len(word) > 2 and any(name.startswith(word) for name in WEEKDAYS):
			pass # the day of the week follows from the date
		elif len(word) > 2 and month == None:
			for number, name in enumerate(MONTHS, 1):
				if name.startswith(word):
					month = number
			if month == None:
				raise not_a_date
		else:
			raise not_a_date
	if month != None:
		if len(numbers) == 2 and len(numbers[0]) == 4:
			numbers.reverse() # 2026 Dec 15
		if len(numbers) not in (1, 2):
			raise not_a_date
		readings = [(numbers[1] if len(numbers) == 2 else None,
						month, numbers[0])]
	elif len(numbers) == 1 and len(numbers[0]) in (6, 8):
		digits = numbers[0] # 121526 or 12152026, and then 20261215
		readings = [_in_order(digits[:2], digits[2:4], digits[4:], day_first)]
		if len(digits) == 8:
			readings.append((digits[:4], digits[4:6], digits[6:]))
	elif len(numbers) == 2:
		readings = [_in_order(numbers[0], numbers[1], None, day_first)]
	elif len(numbers) == 3 and len(numbers[0]) == 4:
		readings = [tuple(numbers)]
	elif len(numbers) == 3:
		readings = [_in_order(*numbers, day_first)]
	else:
		raise not_a_date
	for reading in readings:
		try:
			return _as_date(*reading, today)
		except ValueError:
			pass
	raise not_a_date

def _in_order (first, second, year, day_first):
	return (year, second, first) if day_first else (year, first, second)

def _as_date (year, month, day, today):
	"raises ValueError when there is no such day"
	month, day = int(month), int(day)
	if year == None:
		days = []
		for near in (today.year - 1, today.year, today.year + 1):
			try:
				days.append(date(near, month, day))
			except ValueError:
				pass # February 29
		if days == []:
			raise ValueError
		return min(days, key = lambda found: abs(found - today))
	if len(year) == 2:
		year = int(year) + today.year // 100 * 100
		if year > today.year + 20:
			year -= 100 # somebody born in 65
	elif len(year) == 4:
		year = int(year)
	else:
		raise ValueError
	if not FIRST_YEAR <= year <= LAST_YEAR:
		raise ValueError
	return date(year, month, day)

def _read_row (sql, args = None):
	'''One row, leaving a transaction somebody has open as it was: employee info
	keeps its row locked in one while it is edited. None without a connection.'''
	try:
		in_transaction = DB.in_transaction()
		cursor = DB.cursor()
		cursor.execute(sql, args)
		row = cursor.fetchone()
		cursor.close()
		if not in_transaction:
			DB.rollback()
	except psycopg2.Error:
		return None
	return row

def company_day_first ():
	"whether the date format in Settings has the day before the month"
	row = _read_row("SELECT date_format FROM settings")
	pattern = row[0].upper() if row else ''
	day = re.search('DD', pattern)
	month = re.search('MM|MON', pattern)
	return day != None and month != None and day.start() < month.start()

def format_day (day):
	"the way Settings has dates shown"
	row = _read_row("SELECT format_date(%s)", (day,))
	return row[0] if row else day.strftime(USER_FORMAT_DATE)

def fiscal_check (day):
	'''(problem, note) for posting something on day. A problem is why it can not
	be: no fiscal year has the day, or the one that does is closed. A note is
	what to look at twice: the day is in a year that is open, but not in this
	one. Both are empty when there is nothing to say, and also without a
	connection, when there is nothing to check against.'''
	if day == None:
		return '', ''
	row = _read_row("SELECT count(*), "
						"(array_agg(name ORDER BY active DESC, this_year DESC))[1], "
						"COALESCE(bool_or(active), False), "
						"COALESCE(bool_or(active AND this_year), False) "
					"FROM (SELECT name, active, "
							"%s BETWEEN start_date AND end_date AS this_year "
							"FROM fiscal_years "
							"WHERE %s BETWEEN start_date AND end_date) AS years",
					(date.today(), day))
	if row == None:
		return '', ''
	years, name, active, this_year = row
	if years == 0:
		return ("No fiscal year covers %s. Add it in Administration > "
				"Fiscal years." % format_day(day)), ''
	if not active:
		return "Fiscal year %s is closed." % name, ''
	if not this_year:
		return '', "Fiscal year %s, not the current one." % name
	return '', ''

def typed_date (text):
	'''parse_date in the order the company writes dates, for gui_utils.typed'''
	return parse_date(text, day_first = company_day_first())

def typed_posting_date (text, was = ''):
	'''typed_date for something in the books, so only a day in an open fiscal
	year. was is the date it has, as the database writes it: typing that again
	moves nothing, whatever year it is in'''
	day = typed_date(text)
	if day.isoformat() == was:
		return day
	problem, _ = fiscal_check(day)
	if problem:
		raise ValueError(problem)
	return day


#### calendar class ####

class DateTimeCalendar (Gtk.Popover):
	'''A Gtk Calendar within a Gtk Popover that recognizes Python datetimes, and
	the entry it belongs to.

	attach () gives it the entry, and from then on the entry is the calendar's:
	it can be typed in, its icon opens the calendar, and it shows the date, or
	what was typed when that is not a date to use. Then it turns red, with the
	reason in its tooltip and in problem, and get_date () is None until it is
	put right. A window connects to day-selected, which comes after every
	change, whether the date can be used or not.

	A date has to be in an open fiscal year. override takes any date, for what
	is not posted to the books: a report, a birthday, something to be done.'''
	__gsignals__ = { 
					'day_selected':				(GObject.SignalFlags.RUN_FIRST, 
												GObject.TYPE_NONE, 
												())
					}
	
	__gtype_name__ = 'DateTimeCalendar'
	
	def __init__(self, override = False):
		Gtk.Popover.__init__(self)
		self.override = override
		self.problem = '' # why the date can not be used
		self.note = '' # what to look at twice about a date that can
		self.day = None
		self.text = '' # what the entries show, so typing can be told from it
		self.entries = []
		self.browsing = False
		self.close_timeout = None
		self.calendar = Gtk.Calendar()
		self.label = Gtk.Label()
		self.label.set_line_wrap(True)
		self.label.set_max_width_chars(28)
		self.label.set_no_show_all(True)
		self.box = Gtk.Box(orientation = Gtk.Orientation.VERTICAL)
		self.box.pack_start (self.calendar, False, False, 0 )
		self.box.pack_start (self.label, False, False, 0 )
		self.box.show_all()
		self.add (self.box)
		self.calendar.connect('button-press-event', self._button_pressed)
		self.calendar.connect('month-changed', self._month_changed)
		self.day_handler = self.calendar.connect('day-selected', self._day_picked)
		self.calendar.connect('day-selected-double-click', self._double_clicked)
		self.connect('destroy', self._cancel_close)

	def pack_start (self, widget):
		self.box.pack_start(widget, False, False, 0)

	def attach (self, entry):
		'''make entry the place the date is typed and shown. A calendar two
		windows share can have an entry in each'''
		self.entries.append(entry)
		self.set_relative_to(entry)
		entry.set_editable(True)
		entry.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY,
										'x-office-calendar-symbolic')
		entry.set_icon_tooltip_text(Gtk.EntryIconPosition.PRIMARY,
										"Open the calendar")
		entry.connect('icon-release', self._icon_released)
		entry.connect('activate', self._entry_activated)
		entry.connect('focus-out-event', self._entry_left)
		self._show_state ()

	#-- what a window asks and sets

	def get_date (self):
		"the date, or None while there is none that can be used"
		return self.day

	def get_datetime (self):
		"get_date as a datetime, at midnight"
		if self.day == None:
			return None
		return datetime(self.day.year, self.day.month, self.day.day)

	def get_text (self):
		return self.text if self.day != None else ''

	def why_not (self):
		"while get_date () is None: the reason, short enough for a button"
		return self.problem.split('. ')[0].rstrip('.') or 'No date selected'

	def set_date (self, day):
		'''a date, a datetime or the text of one out of the database. None
		empties the entry'''
		self.show_date (day)
		self.emit('day-selected')

	set_datetime = set_date

	def set_today (self):
		self.set_date (date.today())

	def show_date (self, day):
		'''set_date, without telling the window: for what it just loaded, which
		it would otherwise save again'''
		if isinstance(day, datetime):
			day = day.date()
		elif isinstance(day, str):
			day = date.fromisoformat(day[:10]) if day else None
		self.day, self.problem, self.note, self.text = None, '', '', ''
		if day != None:
			self.text = format_day(day)
			if not self.override:
				self.problem, self.note = fiscal_check(day)
			if not self.problem:
				self.day = day
			self._point_calendar_at (day)
		self._show_state ()

	def refuse (self, reason):
		"for what only the window knows is wrong with the date just selected"
		self.day, self.problem, self.note = None, reason, ''
		self._show_state ()

	def accept_typed (self):
		'''Take what was typed, if it is still in the entry. Leaving the entry
		does that, but choosing from a menu does not leave it, and a shortcut key
		does not either: whatever can be posted that way calls this first.'''
		for entry in self.entries:
			if entry.get_text() != self.text:
				self._read_entry (entry)
				break

	#-- the entry

	def _icon_released (self, entry, icon, event):
		if icon != Gtk.EntryIconPosition.PRIMARY:
			return
		self._read_entry (entry) # so the calendar opens at what was typed
		if self.day != None:
			self._point_calendar_at (self.day) # it may have been left browsing
		self.set_relative_to(entry)
		self.show()

	def _entry_activated (self, entry):
		# a fiscal year may have been opened since the date was refused, so
		# Enter asks again where leaving the entry does not
		if entry.get_text() != self.text or self.problem:
			self._read_entry (entry, again = True)

	def _entry_left (self, entry, event):
		if not entry.get_toplevel().in_destruction():
			self._read_entry (entry)
		return False

	def _read_entry (self, entry, again = False):
		text = entry.get_text()
		if text == self.text and not again:
			return
		if text.strip() == '':
			self.set_date (None)
			return
		try:
			day = typed_date(text)
		except ValueError as e:
			self.text = text # stays, to be corrected
			self.refuse (str(e))
			self.emit('day-selected')
			return
		if day == self.day:
			self._show_state () # the same day, written another way
		else:
			self.set_date (day)

	def _show_state (self):
		for entry in self.entries:
			if entry.get_text() != self.text:
				entry.set_text(self.text)
			style = entry.get_style_context()
			for name, reason in ((Gtk.STYLE_CLASS_ERROR, self.problem),
								(Gtk.STYLE_CLASS_WARNING, self.note)):
				if reason:
					style.add_class(name)
				else:
					style.remove_class(name)
			icon = None
			if self.problem:
				icon = 'dialog-error-symbolic'
			elif self.note:
				icon = 'dialog-warning-symbolic'
			entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, icon)
			entry.set_tooltip_text(self.problem or self.note or None)
		self.label.set_text(self.problem or self.note)
		self.label.set_visible(self.label.get_text() != '')

	#-- the calendar

	def _point_calendar_at (self, day):
		self.calendar.handler_block(self.day_handler)
		self.calendar.select_month(day.month - 1, day.year)
		self.calendar.select_day(day.day)
		self.calendar.handler_unblock(self.day_handler)
		self.browsing = False # select_month says month-changed as well

	def _button_pressed (self, calendar, event):
		self.browsing = False

	def _month_changed (self, calendar):
		# the arrows move the selected day along to the month they go to, and
		# day-selected follows. That is looking around, not choosing
		self.browsing = True

	def _day_picked (self, calendar):
		if self.browsing:
			self.browsing = False
			return
		year, month, day = calendar.get_date()
		self.set_date (date(year, month + 1, day))
		self._cancel_close ()
		if self.day != None: # when it is refused, the reason is in here
			# the second click of a double click must not land on what is
			# underneath, so stay for as long as it can take to come
			interval = self.get_settings().props.gtk_double_click_time
			self.close_timeout = GLib.timeout_add(interval, self._close)

	def _double_clicked (self, calendar):
		self._cancel_close ()
		if self.day != None:
			self.hide()

	def _close (self):
		self.close_timeout = None
		self.hide()
		return False

	def _cancel_close (self, *args):
		if self.close_timeout != None:
			GLib.source_remove(self.close_timeout)
			self.close_timeout = None

GObject.type_register(DateTimeCalendar)
