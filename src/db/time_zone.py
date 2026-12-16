# time_zone.py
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

'''Whether the database and this computer agree on what day it is.

Most dates are filled in by the database: CURRENT_DATE, a DEFAULT now(), a
timestamp shown as a day. They go by the database's time zone, and a server
installed on UTC is on tomorrow from seven in the evening in New York. The rest
come from this computer's clock, so one evening's work carries two dates.

The zone is a setting of the database, one for everybody. A client that set its
own would move the trouble rather than mend it: two computers in two zones
would date the same work differently. So Posting says when the two disagree,
and the user decides. Nothing here changes anything unasked.'''

from gi.repository import Gtk, GLib
from datetime import datetime, timedelta, timezone
from psycopg2 import sql
import psycopg2
from db_connection import DB
from sqlite_utils import get_apsw_connection
import admin_utils, gui_utils, user_manual


def _clock (moment):
	return moment.strftime('%-I:%M %p')


class Clocks (object):
	'''The database's zone and this computer's, as they are now.

	They are compared by how far they are from UTC in winter and in summer, not
	by name: Etc/UTC and Zulu are one zone, and a computer may call New York
	US/Eastern, which not every server has heard of.'''

	def __init__ (self):
		now = datetime.now(timezone.utc)
		# now comes first, so that difference is today's where there is one
		moments = [now, now.replace(month = 1, day = 15),
						now.replace(month = 7, day = 15)]
		cursor = DB.cursor()
		cursor.execute("SELECT current_setting('TimeZone'), current_database(), "
							"clock_timestamp()::timestamp, "
							"ARRAY(SELECT EXTRACT(timezone FROM moment)::integer "
								"FROM unnest(%s::timestamptz[]) "
								"WITH ORDINALITY AS m (moment, place) "
								"ORDER BY place)", (moments,))
		self.database_zone, name, self.database_time, offsets = \
															cursor.fetchone()
		server = cursor.connection.info
		self.setting = 'time_zone_left %s:%s/%s' % (server.host, server.port,
													name)
		self.database = name
		cursor.close()
		DB.rollback()
		self.computer_zone = GLib.TimeZone.new_local().get_identifier()
		self.computer_time = now.astimezone()
		# seconds the database is ahead of this computer
		self.ahead = [offset - int(moment.astimezone().utcoffset()
															.total_seconds())
						for offset, moment in zip(offsets, moments)]

	def agree (self):
		return not any(self.ahead)

	def consequence (self):
		"what the difference does to a day's work here"
		ahead = next(seconds for seconds in self.ahead if seconds)
		if ahead > 0:
			wrong = "after %s is dated tomorrow"
			turn = timedelta(days = 1, seconds = -ahead)
		else:
			wrong = "before %s is dated yesterday"
			turn = timedelta(seconds = -ahead)
		text = "ork done here " + wrong % _clock(datetime(2000, 1, 1) + turn)
		if self.ahead[0] == 0:
			return "For part of the year, w" + text + "."
		return "W" + text + "."

	def _both (self):
		return self.database_zone + ' | ' + self.computer_zone

	def left (self):
		"whether the user has seen these two zones, and left them as they are"
		sqlite = get_apsw_connection()
		rows = list(sqlite.cursor().execute("SELECT value FROM settings "
										"WHERE setting = ?", (self.setting,)))
		sqlite.close()
		return rows == [(self._both(),)]

	def leave (self):
		sqlite = get_apsw_connection()
		sqlite.cursor().execute("INSERT OR REPLACE INTO settings "
								"(setting, value) VALUES (?, ?)",
								(self.setting, self._both()))
		sqlite.close()


def check (window):
	'''At startup: warn when the two disagree, unless the user has already said
	to leave it. Returns whether the database's zone was changed.'''
	clocks = Clocks()
	if clocks.agree() or clocks.left():
		return False
	return ask(window, clocks)

def ask (window, clocks):
	"the warning, with its two answers. Returns whether the zone was changed"
	dialog = Gtk.MessageDialog(transient_for = window, modal = True,
						message_type = Gtk.MessageType.WARNING,
						text = "This database keeps its time in %s, where it "
								"is now %s.\nThis computer is in %s, where it "
								"is %s.\n\n%s" % (clocks.database_zone,
									_clock(clocks.database_time),
									clocks.computer_zone,
									_clock(clocks.computer_time),
									clocks.consequence()),
						secondary_text = "The time zone belongs to the "
								"database, so a change is for every computer "
								"that uses it. The others follow when Posting "
								"is next started on them. Dates already "
								"saved stay as they are, and saved times are "
								"shown in the new zone.")
	dialog.add_button("_Leave it as it is", Gtk.ResponseType.REJECT)
	# an underscore marks the letter for Alt, unless it is doubled
	dialog.add_button("_Change the database to %s" %
								clocks.computer_zone.replace('_', '__'),
						Gtk.ResponseType.ACCEPT)
	dialog.set_default_response(Gtk.ResponseType.REJECT)
	user_manual.bind_f1(dialog, "dates")
	response = dialog.run()
	dialog.destroy()
	if response == Gtk.ResponseType.ACCEPT:
		return change(window, clocks)
	if response == Gtk.ResponseType.REJECT:
		clocks.leave()
	return False # closed without an answer, it asks again at the next start

def change (window, clocks):
	'''Give the database this computer's zone. It is kept with the database, on
	the server, and read by each new connection; this one is told as well.'''
	if not admin_utils.check_admin(window):
		return False
	zone = clocks.computer_zone
	cursor = DB.cursor()
	try:
		cursor.execute(sql.SQL("ALTER DATABASE {} SET timezone TO {}").format(
							sql.Identifier(clocks.database), sql.Literal(zone)))
		cursor.execute("SELECT set_config('TimeZone', %s, False)", (zone,))
		cursor.close()
		DB.commit()
	except psycopg2.errors.InvalidParameterValue:
		DB.rollback()
		gui_utils.show_error(window, "The database server does not know the "
									"time zone %s. Nothing was changed." % zone)
		return False
	except psycopg2.Error as e:
		DB.rollback()
		gui_utils.show_error(window, "The time zone was not changed.\n\n%s" % e)
		return False
	return True
