# test_fiscal_years.py
#
# The fiscal years window: the year it suggests, and what it will not create.
# The years here are in the 2040s, after any real one.

import os, sys, unittest
from datetime import date
from unittest import mock

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase
from gi.repository import Gtk
from fiscal_years import FiscalYearGUI


class FiscalYearsTest (DBTestCase):

	def add_year (self, name, start, end):
		self.cursor.execute("INSERT INTO fiscal_years "
								"(name, start_date, end_date, active) "
								"VALUES (%s, %s, %s, True)", (name, start, end))
		self.DB.commit()

	def open (self):
		self.gui = FiscalYearGUI()
		self.get = self.gui.builder.get_object
		self.button = self.get('button1')
		self.dialog = mock.patch.object(Gtk.Dialog, 'run',
								return_value = Gtk.ResponseType.ACCEPT).start()
		self.addCleanup(mock.patch.stopall)

	def type (self, id_, text):
		self.get(id_).set_text(text)
		self.get(id_).emit('activate')

	def suggestion (self):
		return (self.get('entry1').get_text(), self.gui.start_calendar.get_date(),
				self.gui.end_calendar.get_date())

	def refused (self, reason):
		self.assertEqual(self.button.get_label(), reason)
		self.assertFalse(self.button.get_sensitive())

	def accepted (self):
		self.assertEqual(self.button.get_label(), 'Create new fiscal year')
		self.assertTrue(self.button.get_sensitive())

	def test_the_next_year_is_suggested_and_created (self):
		self.add_year('2045', '2045-01-01', '2045-12-31')
		self.open()
		self.assertEqual(self.suggestion(),
							('2046', date(2046, 1, 1), date(2046, 12, 31)))
		self.accepted()
		self.gui.create_fiscal_year_clicked(self.button)
		self.assertIn('2046', self.get('label4').get_text())
		self.cursor.execute("SELECT name, start_date, end_date, active "
							"FROM fiscal_years ORDER BY end_date DESC LIMIT 1")
		self.assertEqual(self.cursor.fetchone(),
							('2046', date(2046, 1, 1), date(2046, 12, 31), True))
		# and then the one after that
		self.assertEqual(self.suggestion(),
							('2047', date(2047, 1, 1), date(2047, 12, 31)))

	def test_a_year_that_does_not_start_in_january (self):
		self.add_year('FY 2045-2046', '2045-07-01', '2046-06-30')
		self.open()
		self.assertEqual(self.suggestion(),
					('FY 2046-2047', date(2046, 7, 1), date(2047, 6, 30)))

	def test_the_end_of_a_february (self):
		self.add_year('Third', '2046-03-01', '2047-02-28')
		self.open()
		self.assertEqual(self.suggestion(),
							('2048', date(2047, 3, 1), date(2048, 2, 29)))

	def test_the_first_year (self):
		with mock.patch('fiscal_years.DB') as db:
			db.cursor.return_value.fetchone.return_value = None
			db.cursor.return_value.fetchall.return_value = []
			self.open()
		year = date.today().year
		self.assertEqual(self.suggestion(),
							(str(year), date(year, 1, 1), date(year, 12, 31)))

	def test_an_end_before_its_start (self):
		self.add_year('2045', '2045-01-01', '2045-12-31')
		self.open()
		self.type('entry3', '12/31/2044')
		self.refused('The end date is before the start date')
		self.type('entry3', '12/31/2046')
		self.accepted()

	def test_a_day_in_two_years (self):
		self.add_year('2045', '2045-01-01', '2045-12-31')
		self.open()
		self.type('entry2', '12/31/2045') # the last day of it
		self.refused('Overlaps fiscal year 2045')
		self.type('entry2', '1/1/2046')
		self.accepted()
		self.type('entry2', '6/1/2044')
		self.refused('Overlaps fiscal year 2045') # all of it
		self.type('entry3', '12/31/2044')
		self.accepted()

	def test_what_is_missing (self):
		self.add_year('2045', '2045-01-01', '2045-12-31')
		self.open()
		self.get('entry1').set_text(' ')
		self.refused('No name')
		self.get('entry1').set_text('2046')
		self.type('entry2', '')
		self.refused('No start date')
		self.type('entry2', 'garbage')
		self.refused("'garbage' is not a date")
		self.type('entry2', '1/1/2046')
		self.type('entry3', '')
		self.refused('No end date')

	def test_a_date_still_being_typed_is_checked_before_it_is_created (self):
		self.add_year('2045', '2045-01-01', '2045-12-31')
		self.open()
		self.get('entry2').set_text('6/1/2045')
		self.gui.create_fiscal_year_clicked(self.button)
		self.dialog.assert_not_called()
		self.refused('Overlaps fiscal year 2045')
		self.assertEqual(self.one("SELECT count(*) FROM fiscal_years "
									"WHERE end_date > '2045-12-31'"), 0)


if __name__ == '__main__':
	unittest.main()
