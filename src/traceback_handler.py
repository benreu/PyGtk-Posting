# traceback_handler.py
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

from gi.repository import Gtk, GLib
import os
import error_log

# not constants.ui_directory: this has to work before set_directories() has
# run, and when it is what failed
def ui_file ():
	here = os.path.dirname(os.path.abspath(__file__))
	if here.startswith('/usr/'):
		return '/usr/share/pygtk_posting/ui/traceback_handler.ui'
	return os.path.join(here, 'traceback_handler.ui')

window = None

def install ():
	error_log.add_listener(on_error)

def on_error (problem, error):
	"any thread; a window may only be touched by the main one"
	GLib.idle_add(show, problem)

def show (problem):
	global window
	if window is None:
		window = ErrorWindow()
	window.add(problem)
	return False # once

def show_until_closed ():
	"for an error that kept Gtk.main() from being reached"
	while GLib.MainContext.default().iteration(False):
		pass
	if window is not None and window.window.get_visible():
		window.window.connect('hide', Gtk.main_quit)
		Gtk.main()


class ErrorWindow :
	def __init__(self):
		self.builder = Gtk.Builder()
		self.builder.add_from_file(ui_file())
		self.builder.connect_signals(self)
		self.window = self.builder.get_object('traceback_window')

	def add (self, problem):
		buf = self.builder.get_object('traceback_buffer')
		buf.insert(buf.get_end_iter(), problem.text)
		self.window.show_all()
		self.window.present()

	def clear_and_close_clicked (self, window):
		"the window object is passed from the button clicked event"
		self.builder.get_object('traceback_buffer').set_text('')
		window.hide()

	def close_clicked (self, window):
		"the window object is passed from the button clicked event"
		window.hide()

	def window_delete_event (self, window, event):
		window.hide()
		return True
