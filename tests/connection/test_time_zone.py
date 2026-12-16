# test_time_zone.py
#
# The warning that the database and this computer are in different time zones.
# Nothing may change unless the user says so, and what the user said has to
# last until one of the two zones changes. Every test sets both zones itself,
# so that it does not matter where it is run.

import os, sys, tempfile, time, unittest
from datetime import date, datetime, timezone
from unittest import mock

# the harness is a directory up, beside the other test folders
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

import apsw
from harness import DBTestCase, minor_update_block
from gi.repository import Gtk
from db import time_zone
import admin_utils, gui_utils, settings

LEAVE = Gtk.ResponseType.REJECT
CHANGE = Gtk.ResponseType.ACCEPT
CLOSED = Gtk.ResponseType.DELETE_EVENT


class TimeZoneCase (DBTestCase):

	def setUp (self):
		super().setUp()
		self.addCleanup(mock.patch.stopall)
		self.preferences = os.path.join(tempfile.mkdtemp(), 'local_settings')
		sqlite = apsw.Connection(self.preferences)
		sqlite.cursor().execute("CREATE TABLE settings "
								"(setting TEXT UNIQUE NOT NULL, value TEXT)")
		sqlite.close()
		mock.patch.object(time_zone, 'get_apsw_connection',
							lambda: apsw.Connection(self.preferences)).start()
		self.errors = mock.patch.object(gui_utils, 'show_error').start()
		mock.patch.object(admin_utils, 'is_admin', True).start()
		self.answer(CLOSED)
		self.computer('America/New_York')
		self.database('Etc/UTC')

	def computer (self, zone):
		before = os.environ.get('TZ')
		def back ():
			os.environ.pop('TZ', None)
			if before != None:
				os.environ['TZ'] = before
			time.tzset()
		self.addCleanup(back)
		os.environ['TZ'] = zone
		time.tzset()

	def database (self, zone):
		self.cursor.execute("SELECT set_config('TimeZone', %s, False)", (zone,))
		self.DB.commit()

	def answer (self, response):
		'''what the user will press. The dialog's words are kept as it runs,
		since it is destroyed afterward'''
		self.asked = []
		def run (dialog):
			self.asked.append((dialog.get_property('text'),
							[button.get_label() for button in
								dialog.get_action_area().get_children()]))
			return response
		mock.patch.object(Gtk.Dialog, 'run', run).start()

	def zone (self):
		return self.one("SELECT current_setting('TimeZone')")

	def kept_zone (self):
		"what the next connection will get"
		return self.one("SELECT (SELECT split_part(s, '=', 2) "
							"FROM pg_db_role_setting, unnest(setconfig) AS s "
							"WHERE setrole = 0 AND lower(s) LIKE 'timezone=%' "
							"AND setdatabase = (SELECT oid FROM pg_database "
								"WHERE datname = current_database()))")


class WarningTest (TimeZoneCase):

	def test_two_names_for_the_same_time_are_no_difference (self):
		# not US/Eastern: a server without the old names does not know it
		self.database('America/Detroit')
		self.assertTrue(time_zone.Clocks().agree())
		self.computer('Etc/UTC')
		self.database('Etc/GMT')
		self.assertFalse(time_zone.check(None))
		self.assertEqual(self.asked, [])

	def test_it_names_both_and_says_what_it_does (self):
		time_zone.check(None)
		(text, buttons), = self.asked
		self.assertIn('keeps its time in Etc/UTC', text)
		self.assertIn('is in America/New_York', text)
		# seven in winter and eight in summer
		self.assertRegex(text, 'Work done here after [78]:00 PM is dated '
								'tomorrow')
		self.assertIn('_Change the database to America/New__York', buttons)

	def test_the_times_are_the_ones_on_both_clocks (self):
		clocks = time_zone.Clocks()
		now = datetime.now(timezone.utc)
		self.assertLess(abs((clocks.database_time -
							now.replace(tzinfo = None)).total_seconds()), 60)
		self.assertLess(abs((clocks.computer_time - now).total_seconds()), 60)

	def test_a_database_that_is_behind (self):
		self.database('America/New_York')
		self.computer('America/Chicago')
		self.assertEqual(time_zone.Clocks().consequence(),
							'Work done here after 11:00 PM is dated tomorrow.')
		self.computer('Etc/UTC')
		self.assertRegex(time_zone.Clocks().consequence(),
					'Work done here before [45]:00 AM is dated yesterday.')

	def test_a_difference_for_half_the_year (self):
		"Arizona has no summer time, so it is Denver's hour only in winter"
		self.database('America/Denver')
		self.computer('America/Phoenix')
		clocks = time_zone.Clocks()
		self.assertFalse(clocks.agree())
		self.assertEqual(sorted(clocks.ahead[1:]), [0, 3600])
		clocks.ahead = [0, 0, 3600]
		self.assertEqual(clocks.consequence(), 'For part of the year, work '
							'done here after 11:00 PM is dated tomorrow.')


class AnswerTest (TimeZoneCase):

	def test_leave_changes_nothing_and_is_not_asked_again (self):
		self.answer(LEAVE)
		self.assertFalse(time_zone.check(None))
		self.assertEqual(self.zone(), 'Etc/UTC')
		self.assertIsNone(self.kept_zone())
		self.assertFalse(time_zone.check(None))
		self.assertEqual(len(self.asked), 1)

	def test_left_until_either_zone_changes (self):
		self.answer(LEAVE)
		time_zone.check(None)
		self.computer('America/Chicago')
		time_zone.check(None)
		self.database('Europe/Berlin')
		time_zone.check(None)
		time_zone.check(None)
		self.assertEqual(len(self.asked), 3)

	def test_closing_it_is_no_answer (self):
		self.assertFalse(time_zone.check(None))
		self.assertFalse(time_zone.check(None))
		self.assertEqual(len(self.asked), 2)
		self.assertEqual(self.zone(), 'Etc/UTC')

	def test_change_is_for_the_database_and_this_connection (self):
		self.answer(CHANGE)
		self.assertTrue(time_zone.check(None))
		self.DB.rollback()
		self.assertEqual(self.zone(), 'America/New_York')
		self.assertEqual(self.kept_zone(), 'America/New_York')
		self.assertFalse(time_zone.check(None))
		self.assertEqual(len(self.asked), 1)

	def test_the_evening_belongs_to_its_own_day_afterward (self):
		late = datetime(2025, 1, 1, 2, 36, tzinfo = timezone.utc)
		day = "SELECT %s::timestamptz::date"
		self.assertEqual(self.one(day, (late,)), date(2025, 1, 1))
		self.answer(CHANGE)
		time_zone.check(None)
		self.assertEqual(self.one(day, (late,)), date(2024, 12, 31))

	def test_change_asks_for_the_admin_login (self):
		mock.patch.object(admin_utils, 'is_admin', False).start()
		login = mock.patch.object(admin_utils, 'AdminDialogGUI').start()
		self.answer(CHANGE)
		self.assertFalse(time_zone.check(None))
		login.assert_called_once()
		self.assertEqual(self.zone(), 'Etc/UTC')
		self.assertIsNone(self.kept_zone())

	def test_a_zone_the_server_does_not_know (self):
		clocks = time_zone.Clocks()
		clocks.computer_zone = 'Mars/Olympus_Mons'
		self.answer(CHANGE)
		self.assertFalse(time_zone.ask(None, clocks))
		self.assertIn('does not know the time zone Mars/Olympus_Mons',
						self.errors.call_args[0][1])
		self.assertEqual(self.zone(), 'Etc/UTC')


class SettingsTest (TimeZoneCase):

	def open (self):
		self.gui = settings.GUI()
		self.addCleanup(self.gui.window.destroy)
		self.label = self.gui.builder.get_object('time_zone_label')
		self.button = self.gui.builder.get_object('time_zone_button')

	def test_the_choice_can_be_made_later (self):
		self.answer(LEAVE)
		time_zone.check(None)
		self.open()
		self.assertEqual(self.label.get_text(), 'Etc/UTC, but this computer '
												'is in America/New_York')
		self.answer(CHANGE)
		self.button.clicked()
		self.assertEqual(self.label.get_text(), 'America/New_York')
		self.assertFalse(self.button.get_sensitive())
		self.assertEqual(self.kept_zone(), 'America/New_York')

	def test_nothing_to_choose_when_they_agree (self):
		self.database('America/New_York')
		self.open()
		self.assertEqual(self.label.get_text(), 'America/New_York')
		self.assertFalse(self.button.get_sensitive())


class LogTablesTest (TimeZoneCase):

	def test_the_old_times_are_read_in_the_zone_they_were_written_in (self):
		self.cursor.execute("ALTER TABLE log.products "
							"ALTER COLUMN date_edited TYPE timestamp")
		product = self.one("SELECT min(id) FROM log.products")
		self.cursor.execute("UPDATE log.products SET date_edited = "
							"'2025-01-01 02:36' WHERE id = %s", (product,))
		for again in range(2):
			self.cursor.execute(minor_update_block('0.7.46'))
			self.assertEqual(self.one("SELECT max(date_edited) "
									"FROM log.products WHERE id = %s",
									(product,)),
							datetime(2025, 1, 1, 2, 36, tzinfo = timezone.utc))
			self.database('America/New_York')


if __name__ == '__main__':
	unittest.main()
