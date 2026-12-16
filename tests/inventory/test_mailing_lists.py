# test_mailing_lists.py
#
# The mailing lists window. Deactivate took the contacts off a list and left
# the list active, by a rule of the database that did one INSTEAD of the other,
# until 0.7.48. Add rolled the new list back before it was saved.

import os, sys, unittest
from unittest import mock

# the harness is a directory up, beside the other test folders; its
# own directory is here as well, for the fixtures a folder shares
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

from harness import DBTestCase, minor_update_block
from gi.repository import Gtk
import mailing_lists, mailing_list_printing


class MailingListsTest (DBTestCase):

	def setUp (self):
		super().setUp()
		self.addCleanup(mock.patch.stopall)
		self.cursor.execute(minor_update_block('0.7.48'))
		self.lists = [self.one("INSERT INTO mailing_lists (name, active) "
								"VALUES (%s, True) RETURNING id", (name,))
						for name in ('Test list A', 'Test list B')]
		contact = self.one("SELECT min(id) FROM contacts")
		for list_id in self.lists:
			self.cursor.execute("INSERT INTO mailing_list_register "
								"(contact_id, mailing_list_id) "
								"VALUES (%s, %s)", (contact, list_id))
		self.DB.commit()
		self.gui = mailing_lists.MailingListsGUI()
		self.store = self.gui.get_object('liststore1')
		self.selection = self.gui.get_object('treeview-selection1')

	def deactivate (self, answer):
		mock.patch.object(Gtk.Dialog, 'run', return_value = answer).start()
		for row in self.store:
			if row[0] == self.lists[0]:
				self.selection.select_path(row.path)
		self.gui.deactivate_clicked(None)
		self.DB.rollback()

	def state (self):
		"for each of the two lists: active, and how many contacts are on it"
		return [(self.one("SELECT active FROM mailing_lists WHERE id = %s",
							(list_id,)),
				self.one("SELECT count(*) FROM mailing_list_register "
							"WHERE active AND mailing_list_id = %s",
							(list_id,))) for list_id in self.lists]

	def test_deactivate_takes_the_list_and_its_contacts (self):
		self.deactivate(Gtk.ResponseType.ACCEPT)
		self.assertEqual(self.state(), [(False, 0), (True, 1)])
		self.assertNotIn(self.lists[0], [row[0] for row in self.store])
		self.assertIn(self.lists[1], [row[0] for row in self.store])
		printing = mailing_list_printing.MailingListPrintingGUI()
		listed = [row[0] for row in printing.get_object('mailing_list_store')]
		self.assertNotIn(str(self.lists[0]), listed)
		self.assertIn(str(self.lists[1]), listed)

	def test_it_asks_first (self):
		self.deactivate(Gtk.ResponseType.CANCEL)
		self.assertEqual(self.state(), [(True, 1), (True, 1)])
		self.assertIn(self.lists[0], [row[0] for row in self.store])

	def test_another_change_leaves_the_contacts_alone (self):
		for row in self.store:
			if row[0] == self.lists[0]:
				self.gui.name_edited(None, row.path, 'Renamed')
				self.gui.auto_add_toggled(None, row.path)
		self.assertEqual(self.state(), [(True, 1), (True, 1)])

	def test_a_list_that_is_added_is_saved (self):
		self.gui.add_clicked(None)
		self.DB.rollback()
		model, path = self.selection.get_selected_rows()
		self.assertEqual(self.one("SELECT name FROM mailing_lists "
							"WHERE id = %s", (model[path][0],)),
							'New mailing list')


if __name__ == '__main__':
	unittest.main()
