# database_backup.py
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

import gi
gi.require_version('Vte', '2.91')
from gi.repository import Gtk, GLib, Vte
import time, os, signal, psycopg2
from db_connection import DEFAULT_CONNECT_TIMEOUT
from constants import ui_directory
from sqlite_utils import get_apsw_connection
import logging

log = logging.getLogger(__name__)

UI_FILE = ui_directory + "/db/database_backup.ui"

def connection_url (user, host, port, db_name):
	'''for pg_dump, psql and pg_restore, and without the password: a command
	line is readable by every account on the machine, through ps'''
	return "postgresql://%s@%s:%s/%s" % (user, host, port, db_name)

def password_environment (password):
	'''this process's environment with the password in it for libpq. Unlike a
	command line, a process's environment is readable by its own user only'''
	if not password:
		return ["%s=%s" % item for item in os.environ.items()]
	envv = ["%s=%s" % (name, value) for name, value in os.environ.items()
				if name != 'PGPASSWORD']
	envv.append("PGPASSWORD=%s" % password)
	return envv

def get_postgres_bin_path ():
	sqlite = get_apsw_connection()
	cursor = sqlite.cursor()
	cursor.execute("SELECT value FROM settings "
					"WHERE setting = 'postgres_bin_path'")
	bin_path = cursor.fetchone()[0]
	sqlite.close()
	return bin_path


class BackupGUI(Gtk.Builder):
	def __init__(self, server, port, user, password, db_name, automatic = False):
		
		Gtk.Builder.__init__(self)
		self.add_from_file(UI_FILE)
		self.connect_signals(self)
		self.bin_path = get_postgres_bin_path ()
		self.terminal = Vte.Terminal()
		self.terminal.set_scroll_on_output(True)
		self.terminal.set_scrollback_lines(-1)
		self.terminal.connect("button-press-event", self.on_button_press)
		self.server, self.port, self.user, self.password, self.db_name = server, port, user, password, db_name
		self.automatic = automatic
		self.get_object('backup_scrolled_window').add(self.terminal)
		self.child_pid = None
		day = time.strftime("%Y-%m-%d-%H:%M")
		name = self.db_name + "_" + day +".pbk"
		dialog = self.get_object('backup_dialog')
		dialog.set_current_name(name)
		sqlite = get_apsw_connection()
		cursor = sqlite.cursor()
		cursor.execute("SELECT value FROM settings "
						"WHERE setting = 'backup_path'")
		for row in cursor.fetchall():
			backup_path = row[0]
			if os.path.exists(backup_path):
				dialog.set_current_folder(backup_path)
			else:
				dialog.set_current_folder(os.path.expanduser('~'))
		sqlite.close()
		if automatic and os.path.exists(backup_path):
			full_filepath = backup_path + "/" + name
			self.get_object('status_label').set_label(full_filepath)
			self.backup_database(full_filepath)
		else:
			result = dialog.run()
			if result == Gtk.ResponseType.APPLY:
				filename = dialog.get_filename()
				dialog.hide()
				if " " in filename:
					self.show_error_dialog("Spaces are not allowed in folder names")
					return
				self.backup_database(filename)
		dialog.destroy()

	def on_button_press(self, widget, event):
		if event.button == 3 and self.terminal.get_has_selection():
			menu = Gtk.Menu()
			copy_item = Gtk.MenuItem(label="Copy")
			copy_item.connect("activate", self.on_copy)
			menu.append(copy_item)
			menu.show_all()
			menu.popup_at_pointer(event)
			return True

	def on_copy(self, widget):
		self.terminal.copy_clipboard_format(Vte.Format.TEXT)
	
	def backup_file_selection_changed (self, filechooser):
		name = filechooser.get_current_name()
		if name[-4:] != '.pbk':
			name = name + '.pbk'
		filechooser.set_current_name(name)
		self.get_object('status_label').set_label(filechooser.get_filename() or "N/A")

	def backup_close_clicked (self, button):
		self.cancel_backup()

	def destroy (self, window):
		self.cancel_backup()

	def cancel_backup(self):
		# If a backup child process is running, terminate it; then close the window
		if self.child_pid:
			try:
				os.kill(self.child_pid, signal.SIGTERM)
			except Exception as e:
				log.warning("pg_dump was not stopped: %s", e)
			self.child_pid = None
		self.get_object('backup_window').destroy()

	def backup_database (self, filename):
		self.window = self.get_object('backup_window')
		self.window.show_all()
		pty = Vte.Pty.new_sync(Vte.PtyFlags.DEFAULT)
		self.terminal.set_pty(pty)
		backup_command = ["%s/pg_dump" % self.bin_path, 
							"-Cwv", "-F", "c",
							"--dbname=%s" % connection_url(self.user, self.server,
															self.port, self.db_name),
							"-f", filename]
		pty.spawn_async(None,
						backup_command,
						password_environment(self.password),
						GLib.SpawnFlags.DEFAULT,
						None,
						None,
						-1,
						None,
						self.spawn_finished_callback,
						)

	def spawn_finished_callback (self, pty, task):
		try:
			validity, self.child_pid = pty.spawn_finish(task)
		except Exception as e:
			log.exception("pg_dump did not start")
			self.show_error_dialog(str(e))
			return
		self.get_object('button1').set_label('Cancel')
		self.terminal.watch_child(self.child_pid)
		self.terminal.connect("child-exited", self.backup_finished_callback)

	def backup_finished_callback (self, terminal, error):
		self.get_object('button1').set_sensitive(True)
		# restore original label once backup finishes
		self.get_object('button1').set_label('Close')
		self.child_pid = None
		if error != 0:
			self.get_object('status_label').set_label('Backup failed!')
		else:
			button = self.get_object('button2')
			button.set_visible(True)
			button.set_sensitive(True)
			if self.automatic:
				self.save_backup_date()
			
	def save_backup_date_clicked (self, button):
		self.save_backup_date()

	def save_backup_date(self):
		'''In the database that was backed up, which need not be the one
		Posting is open on - and when it could not connect, there is none.
		The lock timeout is for when it is the same one: a change to settings
		not yet committed there would otherwise hold this up for good.'''
		try:
			db = psycopg2.connect(database = self.db_name,
									host = self.server,
									port = self.port,
									user = self.user,
									password = self.password,
									connect_timeout = DEFAULT_CONNECT_TIMEOUT)
			try:
				c = db.cursor()
				c.execute("SET lock_timeout = '5s'")
				c.execute("UPDATE settings SET last_backup = CURRENT_DATE")
				db.commit()
			finally:
				db.close()
		except psycopg2.Error as e:
			log.warning("the backup date was not saved: %s", e)
			self.show_error_dialog("The backup is finished, but its date could "
									"not be saved:\n%s" % e)
			return
		self.get_object('backup_window').destroy()

	def show_error_dialog (self, error):
		dialog = Gtk.MessageDialog(	transient_for = self.get_object('backup_window'),
									message_type = Gtk.MessageType.ERROR,
									buttons = Gtk.ButtonsType.CLOSE,
									text = error)
		dialog.run()
		dialog.destroy()


