#
#
# Copyright (C) 2016 reuben 
# 
# database_tools is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
# 
# database_tools is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
# See the GNU General Public License for more details.
# 
# You should have received a copy of the GNU General Public License along
# with this program.  If not, see <http://www.gnu.org/licenses/>.

import gi
gi.require_version('Vte', '2.91')
from gi.repository import Gtk, GLib, Vte
import subprocess, psycopg2, re, os, threading
from subprocess import Popen, PIPE
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
import db_connection
from db_connection import DB
from constants import ui_directory, sql_dir
import user_manual
from constants import log_file as LOG_FILE
from sqlite_utils import get_apsw_connection
import credentials

UI_FILE = ui_directory + "/db/database_tools.ui"


class GUI:
	def __init__(self, error = False):

		self.error = error
		self.builder = Gtk.Builder()
		self.builder.add_from_file(UI_FILE)
		self.builder.connect_signals(self)
		self.statusbar = self.builder.get_object("statusbar2")
		self.progressbar = self.builder.get_object("progressbar1")
		if error == False:
			self.db = DB
		else:#if error is true we have problems connecting so we have to force the user to reconnect
			self.statusbar.push(1,"Please select a valid database connection")
		
		self.get_postgre_settings (None)
		self.populate_databases()
	
		self.window = self.builder.get_object('window')
		user_manual.bind_f1(self.window, "database_tools")
		self.window.show_all()

	def status_update (self, message):
		self.statusbar.pop(1)
		self.statusbar.push(1, message)

	def destroy(self, window):
		if self.error != False:
			Gtk.main_quit() #quit the whole app if we can't connect to a db
		else:
			return True

	def backup_database_changed (self, combobox):
		iter_ = combobox.get_active_iter()
		if iter_ == None:
			self.builder.get_object('backup_database_button').set_sensitive(False)
		else:
			self.builder.get_object('backup_database_button').set_sensitive(True)

	def backup_database_clicked(self, widget):
		host = self.builder.get_object('server_entry').get_text()
		port = self.builder.get_object('port_entry').get_text()
		user = self.builder.get_object('username_entry').get_text()
		password = self.builder.get_object('password_entry').get_text()
		db_name = self.builder.get_object('backup_database_entry').get_text()
		from db.database_backup import BackupGUI
		b = BackupGUI( host, port, user, password, db_name )

	def restore_database_clicked(self, widget):
		host = self.builder.get_object('server_entry').get_text()
		port = self.builder.get_object('port_entry').get_text()
		db_name = self.builder.get_object('entry6').get_text()
		if db_name == "":
			self.status_update("Database name is blank!")
			return
		from db.database_restore import RestoreGUI, ask_restore_login
		# asked for, not taken from the form above: that is the login Posting
		# runs as, and it may not create the database a restore needs
		login = ask_restore_login(self.window, host, port, db_name)
		if login == None:
			return
		user, password = login
		RestoreGUI(host, port, user, password, db_name)
			
	def restore_name_changed(self, widget):
		restore_database_name = widget.get_text()
		if " " in restore_database_name:
			self.builder.get_object('button8').set_sensitive(False)
			self.status_update("Database name cannot contain spaces! "
								"Try underscore _ instead.")
		else:
			self.builder.get_object('button8').set_sensitive(True)
			self.status_update("Ready to restore database")

	def populate_databases(self):
		sqlite = get_apsw_connection()
		store = self.builder.get_object('connection_store')
		store.clear()
		for row in sqlite.cursor().execute("SELECT "
											"id, name, server, port, user, "
											"db_name, mobile "
											"FROM db_connections"):
			row_list = list(row)
			row_list[6] = row[6] == 'True' 
			store.append(row_list)
	
	def retrieve_dbs(self):
		db_name_store = self.builder.get_object('db_name_store')
		db_name_store.clear()
		sql_host = self.builder.get_object('server_entry').get_text()
		sql_port = self.builder.get_object('port_entry').get_text()
		sql_user = self.builder.get_object('username_entry').get_text()
		sql_password = self.builder.get_object('password_entry').get_text()
		cursor = self.db.cursor()
		cursor.execute("SELECT b.datname FROM pg_catalog.pg_database b ORDER BY 1;")
		for db_tuple in cursor.fetchall():
			try:
				db_name = db_tuple[0]
				db = psycopg2.connect(  database = db_name,
										host = sql_host,
										port = sql_port,
										user = sql_user,
										password = sql_password )
				cursor = db.cursor()
				cursor.execute("SELECT version FROM settings") # valid pygtk posting database
				version = cursor.fetchone()[0]
				db_name_store.append([version, db_name])
				db.close()
			except Exception as e:
				pass
		cursor.close()

	def db_combo_changed (self, combo):
		model = combo.get_model()
		iter_ = combo.get_active_iter()
		if iter_ == None:
			return

	def connection_name_edited (self, cellrenderertext, path, text):
		model, row = self.builder.get_object('database_selection').get_selected()
		row_id = model[row][0]
		sqlite = get_apsw_connection()
		sqlite.cursor().execute("UPDATE db_connections SET name = ? WHERE id = ?", (text, row_id) )
		sqlite.close()
		model[path][1] = text

	def set_default_clicked (self, button):
		model, row = self.builder.get_object('database_selection').get_selected()
		if row == None:
			return
		row_id = model[row][0]
		sqlite = get_apsw_connection()
		cursor = sqlite.cursor()
		cursor.execute("UPDATE postgres_conn SET (host, port, user, password, db_name, mobile) = "
						"(SELECT server, port, user, password, db_name, mobile FROM db_connections WHERE id = ?)", (row_id,))
		sqlite.close()

	def open_connection_clicked (self, button):
		model, row = self.builder.get_object('database_selection').get_selected()
		if row == None:
			return
		row_id = model[row][0]
		subprocess.Popen(["./src/main.py", 
							"database %s" % row_id, str(LOG_FILE)])

	def connections_button_release_event (self, treeview, event):
		if event.button != 3:
			return
		row = treeview.get_path_at_pos(int(event.x), int(event.y))
		if row == None:
			return # below the last connection
		self.builder.get_object('database_selection').select_path(row[0])
		self.builder.get_object('connection_menu').popup_at_pointer()

	def backup_connection_clicked (self, widget):
		"the Backup button and the right click menu's Backup"
		model, row = self.builder.get_object('database_selection').get_selected()
		if row == None:
			return
		row_id, name, host, port, user, db_name = model[row][0:6]
		if db_connection.unconfigured(db_name):
			self.status_update("That connection has no database to back up")
			return
		self.allow_connection_backup(False)
		self.status_update("Connecting to %s on %s..." % (db_name, host))
		self.connect_for_backup(row_id)

	def allow_connection_backup (self, allow):
		"one at a time: off while a connection is being tried"
		for name in ('backup_connection_button', 'backup_connection_menuitem'):
			self.builder.get_object(name).set_sensitive(allow)

	def connect_for_backup (self, row_id, typed = None):
		'''Try the saved connection before asking where to save the backup:
		pg_dump is told never to ask for a password, so a missing or old one
		has to be asked for here. On a worker thread, because the keyring and
		the server can each take a while to answer.'''
		def work ():
			try:
				params, mobile, missing = (
							db_connection.saved_connection_params(row_id))
				if typed:
					params['password'] = typed
					missing = None
				psycopg2.connect(**params).close()
			except psycopg2.OperationalError as e:
				print(e)
				if db_connection.password_refused(e):
					GLib.idle_add(self.ask_backup_password, row_id, params,
									missing or str(e))
				else:
					GLib.idle_add(self.backup_not_started, str(e))
				return
			except Exception as e:
				# whatever it was, the button must come back
				print(e)
				GLib.idle_add(self.backup_not_started, str(e))
				return
			if typed:
				try:
					credentials.store_password('postgres',
								credentials.postgres_host(params['host'],
															params['port']),
								params['user'], typed)
				except credentials.CredentialError as e:
					print(e) # asked for again next time
			GLib.idle_add(self.start_connection_backup, params)
		threading.Thread(target = work, daemon = True).start()

	def ask_backup_password (self, row_id, params, reason):
		if not self.window.get_visible():
			return # closed while it was connecting
		typed = db_connection.ask_password(params, reason)
		if typed is None:
			self.backup_not_started("no password was given for %s"
									% params['dbname'])
			return
		self.connect_for_backup(row_id, typed)

	def backup_not_started (self, reason):
		self.allow_connection_backup(True)
		# the status bar has one short line. libpq's first is 'connection to
		# server at ... failed: why', then come hints; the row shows the server
		first_line = reason.strip().partition('\n')[0]
		self.status_update("No backup: %s" % first_line.split(' failed: ', 1)[-1])

	def start_connection_backup (self, params):
		if not self.window.get_visible():
			return # closed while it was connecting
		self.allow_connection_backup(True)
		self.status_update("Connected to %s" % params['dbname'])
		from db.database_backup import BackupGUI
		BackupGUI(params['host'], params['port'], params['user'],
					params['password'], params['dbname'])

	def save_connection_clicked (self, button):
		host = self.builder.get_object('server_entry').get_text()
		port = self.builder.get_object('port_entry').get_text()
		user = self.builder.get_object('username_entry').get_text()
		password = self.builder.get_object('password_entry').get_text()
		db_name = self.builder.get_object('database_combo_entry').get_text()
		mobile = self.builder.get_object('mobile_checkbutton').get_active()
		sqlite = get_apsw_connection()
		sqlite.cursor().execute("INSERT INTO db_connections "
								"(server, port, user, password, db_name, standard, mobile) "
								"VALUES (?, ?, ?, '', ?, 'False', ?) ",
								(host, port, user, db_name, mobile))
		self.keep_password(host, port, user, password)
		self.populate_databases()
		self.builder.get_object('notebook1').set_current_page(0)

	def keep_password (self, host, port, user, password):
		'''Into the login keyring, never into local_settings. On a worker
		thread, because a locked keyring holds the call until its prompt has
		been answered (see credentials.py).'''
		if password == '':
			return
		def work ():
			try:
				credentials.store_password('postgres',
								credentials.postgres_host(host, port), user,
								password)
				message = ("Connection saved. Its password is in this "
							"computer's login keyring.")
			except credentials.CredentialError as e:
				print(e)
				message = ("Connection saved. The login keyring would not take "
							"the password, so Posting will ask for it when it "
							"connects.")
			GLib.idle_add(self.status_update, message)
		threading.Thread(target = work, daemon = True).start()

	def delete_connection_clicked (self, button):
		model, row = self.builder.get_object('database_selection').get_selected()
		if row == None:
			return
		row_id = model[row][0]
		sqlite = get_apsw_connection()
		cursor = sqlite.cursor()
		deleted = cursor.execute("SELECT server, port, user FROM db_connections "
									"WHERE id = ?", (row_id,)).fetchall()
		cursor.execute("DELETE FROM db_connections WHERE id = ? ", (row_id,))
		for host, port, user in deleted:
			# the keyring item is per server and user, so it stays while any
			# other connection - the default one included - still logs in with it
			still_used = cursor.execute("SELECT "
							"(SELECT COUNT(*) FROM db_connections "
								"WHERE server = ? AND port = ? AND user = ?) + "
							"(SELECT COUNT(*) FROM postgres_conn "
								"WHERE host = ? AND port = ? AND user = ?)",
							(host, port, user) * 2).fetchone()[0]
			if still_used == 0:
				self.forget_password(host, port, user)
		sqlite.close()
		self.populate_databases()

	def forget_password (self, host, port, user):
		"worker thread, for the same reason as keep_password"
		def work ():
			try:
				credentials.clear_password('postgres',
								credentials.postgres_host(host, port), user)
			except credentials.CredentialError as e:
				print(e)
		threading.Thread(target = work, daemon = True).start()

	def create_new_database_clicked (self, button):
		self.status_update("Creating database...")
		GLib.idle_add (self.create_db)

	def add_db_entry_changed (self, entry):
		add_database_name = entry.get_text()
		if " " in add_database_name:
			self.builder.get_object('button2').set_sensitive(False)
			self.status_update("Name cannot contain spaces! "
								"Try underscore instead.")
		else:
			self.builder.get_object('button2').set_sensitive(True)
			self.status_update("Ready to restore database")

	def create_db (self):
		host = self.builder.get_object('server_entry').get_text()
		port = self.builder.get_object('port_entry').get_text()
		user = self.builder.get_object('username_entry').get_text()
		password = self.builder.get_object('password_entry').get_text()
		db_name = self.builder.get_object("new_database_entry").get_text()
		mobile = self.builder.get_object('mobile_checkbutton').get_active()
		if db_name == "":
			print ("No database name!")
			self.status_update("No database name!")
			return
		pysql = psycopg2.connect(   database= "postgres",
									host = host,
									user = user,
									password = password, 
									port = port)
		self.cursor = pysql.cursor()
		pysql.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
		try:
			self.cursor.execute("""CREATE DATABASE "%s";""" % db_name)
		except Exception as e:
			print (e)
			if (e.pgcode == "42P04"):
				self.status_update("Database already exists!")
			return
		while Gtk.events_pending():
			Gtk.main_iteration()
		self.db = psycopg2.connect( database = db_name,
									host = host,
									user = user,
									password = password, 
									port = port)
		if not self.create_tables ():
			self.close_db (db_name)
			return
		if not self.add_primary_data ():
			self.close_db (db_name)
			return
		if not self.update_tables_major ():
			self.close_db (db_name)
			return
		if not self.update_tables_minor ():
			self.close_db (db_name)
			return
		self.db.commit()
		sqlite = get_apsw_connection()
		sqlite.cursor().execute("INSERT INTO db_connections "
								"(server, port, user, password, db_name, standard, mobile) "
								"VALUES (?, ?, ?, '', ?, 'False', ?)",
								(host, port, user, db_name, mobile))
		self.keep_password(host, port, user, password)
		self.populate_databases()
		self.builder.get_object('notebook1').set_current_page(0)

	def close_db (self, db_name):
		self.db.close()
		self.cursor.execute('DROP DATABASE ' + db_name)

	def execute_file (self, sql_file):
		contents = sql_file.read()
		commands = contents.split("--")
		length = len(commands) - 1
		if length == 0:
			return
		lines = 0
		cursor = self.db.cursor()
		for index, command in enumerate(commands):
			lines += command.count('\n')
			if index == 0 : 
				continue # first command is blank
			self.progressbar.set_fraction(float(index) / float(length))
			description = command[0:command.index("\n")]
			self.progressbar.set_text(description)
			while Gtk.events_pending():
				Gtk.main_iteration()
			try:
				cursor.execute("--" + command)
			except Exception as e:
				sql_buffer = self.builder.get_object('sql_command_buffer')
				error = 'Line number %d in %s:' % (lines + 1, sql_file.name)
				sql_buffer.set_text(error)
				end_iter = sql_buffer.get_end_iter()
				sql_buffer.insert(end_iter, command)
				self.builder.get_object('error_label').set_label(str(e))
				dialog = self.builder.get_object('sql_error_dialog')
				dialog.run()
				dialog.hide()
				cursor.close()
				return False
		cursor.close()
		return True

	def create_tables (self):
		sql_file = os.path.join(sql_dir, 'create_db.sql')
		with open(sql_file, 'r') as sql:
			return self.execute_file(sql)

	def update_tables_major (self):
		self.status_update("Updating tables (major) ...")
		sql_file = os.path.join(sql_dir, 'update_db_major.sql')
		with open(sql_file, 'r') as sql:
			return self.execute_file(sql)

	def update_tables_minor (self):
		self.status_update("Updating tables (minor) ...")
		sql_file = os.path.join(sql_dir, 'update_db_minor.sql')
		with open(sql_file, 'r') as sql:
			return self.execute_file(sql)

	def add_primary_data (self):
		self.status_update("Creating basic information...")
		sql_file = os.path.join(sql_dir, 'insert_basic.sql')
		with open(sql_file, 'r') as sql:
			return self.execute_file(sql)
		
	def close_warning_dialog(self, widget):
		self.warning_dialog.hide()

	def get_postgre_settings(self, widget):
		sqlite = get_apsw_connection()
		cursor = sqlite.cursor()
		cursor.execute("SELECT value FROM settings "
						"WHERE setting = 'postgres_bin_path'")
		self.bin_path = cursor.fetchone()[0]
		chooser = self.builder.get_object('bin_path_chooser')
		if os.path.exists(self.bin_path):
			chooser.set_current_folder(self.bin_path)
			chooser.set_tooltip_text(self.bin_path)
		else:
			chooser.set_tooltip_text(self.bin_path + ' does not exist')
		cursor.execute("SELECT value FROM settings "
						"WHERE setting = 'backup_path'")
		path = cursor.fetchone()[0]
		chooser = self.builder.get_object('backup_folder_chooser')
		if os.path.exists(path):
			chooser.set_current_folder(path)
			chooser.set_tooltip_text(path)
		else:
			chooser.set_tooltip_text(path + ' does not exist')
		sqlite.close()

	def test_connection_clicked (self, widget):
		test_host = self.builder.get_object("server_entry").get_text()
		test_port = self.builder.get_object("port_entry").get_text()
		test_user = self.builder.get_object("username_entry").get_text()
		test_password = self.builder.get_object("password_entry").get_text()
		test_db_name = self.builder.get_object('entry6').get_text()
		try:
			# named, because left out libpq picks the database named after the
			# login, which exists for postgres and for no other login
			self.db = psycopg2.connect( database = "postgres",
										host = test_host,
										user = test_user,
										password = test_password, 
										port = test_port)
		except Exception as e:
			print (e)
			self.message_error()
			self.builder.get_object("textbuffer1").set_text(str(e))
			self.builder.get_object("grid2").set_sensitive(False)
			self.builder.get_object("database_grid").set_sensitive(False)
			self.builder.get_object("backup_restore_box").set_sensitive(False)
			return
		self.message_success()
		self.retrieve_dbs()
		self.builder.get_object("textbuffer1").set_text('')
		self.builder.get_object("grid2").set_sensitive(True)
		self.builder.get_object("database_grid").set_sensitive(True)
		self.builder.get_object("backup_restore_box").set_sensitive(True)
		self.builder.get_object("backup_restore_server").set_text(test_host)
		self.builder.get_object("backup_restore_port").set_text(test_port)
		self.builder.get_object("backup_restore_user").set_text(test_user)
		
	def message_success(self):
		self.status_update("Success!")

	def message_error(self):
		self.status_update("Your criteria did not match!")
		GLib.timeout_add(3000, self.status_update, "Please check the entries and try again")

	def postgres_bin_folder_set (self, filechooser):
		path = filechooser.get_filename()
		filechooser.set_tooltip_text(path)
		buf = self.builder.get_object('postgres_bin_path_buffer')
		sql_host = self.builder.get_object("server_entry").get_text()
		sql_port = self.builder.get_object("port_entry").get_text()
		command = ["%s/pg_isready" % path,
					"-h", sql_host,
					"-p", sql_port
					]
		try:
			p = Popen(command, stdout=PIPE, stderr=PIPE)
			stdout, stderr = p.communicate()
			buf.set_text(stdout.decode('utf-8') + stderr.decode('utf-8'))
		except Exception as e:
			buf.set_text(str(e))
			filechooser.set_filename(self.bin_path)
			return
		sqlite = get_apsw_connection()
		sqlite.cursor().execute("UPDATE settings SET value = ? "
								"WHERE setting = 'postgres_bin_path'", (path,))
		sqlite.close()

	def backup_folder_path_set (self, filechooserbutton):
		path = filechooserbutton.get_filename()
		filechooserbutton.set_tooltip_text(path)
		sqlite = get_apsw_connection()
		sqlite.cursor().execute("UPDATE settings SET value = ? "
								"WHERE setting = 'backup_path'", (path,))
		sqlite.close()





