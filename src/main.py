#!/usr/bin/python3 -Wd
#
# main.py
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

import sys

import error_log


def parse_args (args):
	'''How the program was started, as (log file, connection, dev mode).

	"database 3" opens that row of db_connections, which is how another company
	is opened. A path is the log file, from a launcher that still names one;
	error_log names it otherwise. The launchers pass --normal, because no
	arguments at all is main.py run from an editor, which is dev mode: that
	skips the admin password, so it must never be what a launcher gets.'''
	log_file = None
	database = None
	for arg in args:
		if arg.startswith('database '):
			database = arg[len('database '):]
		elif arg.startswith('/'):
			log_file = arg
	return log_file, database, args == []

def main_app (log_file, database, dev_mode):
	# in here rather than at the top of the file, so that a library which is
	# missing or broken is in the log and on the screen too
	import gi
	gi.require_version('Gtk', '3.0')
	from gi.repository import Gtk, GLib
	import traceback_handler, gui_utils
	traceback_handler.install()
	gui_utils.install_readable_messages()
	gui_utils.install_readable_tooltips()
	import constants
	import db_connection
	constants.log_file = log_file
	constants.dev_mode = dev_mode
	db_connection.install_safe_signal_connect()
	db_connection.install_deferred_window_show()
	constants.set_directories()
	if db_connection.connect(database):
		import main_window
		app = main_window.MainGUI()
	else:
		from db import database_tools
		database_tools.GUI(True)
	GLib.idle_add(traceback_handler.show_last_crash)
	Gtk.main()

def startup_failed ():
	"show the error main_app could not start because of, if Gtk itself works"
	try:
		import traceback_handler
		traceback_handler.show_until_closed()
	except Exception:
		error_log.capture(*sys.exc_info())

def main ():
	log_file, database, dev_mode = parse_args(sys.argv[1:])
	log_file = error_log.start(log_file)
	try:
		main_app(log_file, database, dev_mode)
	except Exception:
		# launched from the menu there is no terminal to see a traceback on, so
		# the program would simply not open
		error_log.capture(*sys.exc_info())
		startup_failed()
		return 1


if __name__ == "__main__":
	sys.exit(main())
