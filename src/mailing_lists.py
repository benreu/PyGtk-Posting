# mailing_lists.py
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
from db_connection import DB
from constants import ui_directory
import user_manual

UI_FILE = ui_directory + "/mailing_lists.ui"


class MailingListsGUI(Gtk.Builder):
	def __init__(self):
		
		Gtk.Builder.__init__(self)
		self.add_from_file(UI_FILE)
		self.connect_signals(self)

		self.window = self.get_object('window1')
		user_manual.bind_f1(self.window, "mailing_lists")
		self.window.show_all()
		self.populate_mailing_store ()

	def destroy (self, widget):
		pass

	def populate_mailing_store (self):
		model = self.get_object('liststore1')
		model.clear()
		cursor = DB.cursor()
		cursor.execute("SELECT "
								"id, "
								"name, "
								"active, "
								"auto_add "
							"FROM mailing_lists WHERE active ORDER BY name")
		for row in cursor.fetchall():
			model.append(row)
		cursor.close()
		DB.rollback()

	def name_edited (self, renderer, path, text):
		model = self.get_object('liststore1')
		row_id = model[path][0]
		cursor = DB.cursor()
		cursor.execute("UPDATE mailing_lists SET name = %s WHERE id = %s",
							(text, row_id))
		cursor.close()
		DB.commit()
		model[path][1] = text

	def add_clicked (self, button):
		model = self.get_object('liststore1')
		cursor = DB.cursor()
		cursor.execute("INSERT INTO mailing_lists "
							"(name, active, date_inserted) "
							"VALUES ('New mailing list', True, now()) "
							"RETURNING id")
		row_id = cursor.fetchone()[0]
		cursor.close()
		DB.commit() # before the list is filled, which ends in a rollback
		self.populate_mailing_store ()
		for row in model:
			if row[0] == row_id:
				self.get_object('treeview-selection1').select_path(row.path)

	def deactivate_clicked (self, button):
		selection = self.get_object('treeview-selection1')
		model, path = selection.get_selected_rows()
		if path == []:
			return
		row_id = model[path][0]
		cursor = DB.cursor()
		cursor.execute("SELECT count(*) FROM mailing_list_register "
							"WHERE (mailing_list_id, active) = (%s, True)",
							(row_id,))
		contacts = cursor.fetchone()[0]
		DB.rollback()
		# nothing here brings a list back, nor the contacts that were on it
		dialog = Gtk.MessageDialog(transient_for = self.window, modal = True,
							message_type = Gtk.MessageType.QUESTION,
							text = "Deactivate %s?" % model[path][1],
							secondary_text = "Its %s contacts are taken off "
									"it, and it is not listed any more. "
									"This cannot be undone." % contacts)
		dialog.add_button("_Cancel", Gtk.ResponseType.CANCEL)
		dialog.add_button("_Deactivate", Gtk.ResponseType.ACCEPT)
		response = dialog.run()
		dialog.destroy()
		if response != Gtk.ResponseType.ACCEPT:
			cursor.close()
			return
		# the contacts follow by a trigger of the database
		cursor.execute("UPDATE mailing_lists SET "
							"active = False WHERE id = %s",
							(row_id,))
		cursor.close()
		DB.commit()
		self.populate_mailing_store ()

	def auto_add_toggled (self, cellrenderertoggle, path):
		model = self.get_object('liststore1')
		row_id = model[path][0]
		cursor = DB.cursor()
		cursor.execute("UPDATE mailing_lists "
							"SET auto_add = NOT auto_add "
							"WHERE id = %s;"
							"SELECT auto_add "
							"FROM mailing_lists "
							"WHERE id = %s",
							(row_id, row_id))
		model[path][3] = cursor.fetchone()[0]
		cursor.close()
		DB.commit()




