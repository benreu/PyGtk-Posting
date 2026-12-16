# view_log.py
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

from gi.repository import Gtk
import os
from constants import ui_directory
import error_log, traceback_handler
import user_manual

UI_FILE = ui_directory + "/view_log.ui"

MAILED = 2 * 1024 * 1024 # characters of a log, from its end


class ViewLogGUI (Gtk.Builder):

	def __init__ (self):
		Gtk.Builder.__init__(self)
		self.add_from_file(UI_FILE)
		self.connect_signals(self)
		self.session_store = self.get_object('session_store')
		self.log_buffer = self.get_object('log_buffer')
		self.log_path = None
		self.shown = ''
		self.window = self.get_object('window')
		user_manual.bind_f1(self.window, "view_log")
		self.populate_session_store()
		self.window.show_all()

	def populate_session_store (self):
		for log_path in error_log.sessions():
			name = error_log.session_name(log_path)
			if log_path == error_log.path:
				name += "  (this session)"
			count = error_log.error_count(error_log.read(log_path))
			self.session_store.append([log_path, name,
										str(count) if count else ''])
		if len(self.session_store) == 0:
			self.log_buffer.set_text("No log is kept: Posting could not write "
										"to %s" % error_log.LOG_DIR)
			return
		selection = self.get_object('session_selection')
		for row in self.session_store:
			if row[0] == error_log.path:
				selection.select_path(row.path)
				break
		else:
			selection.select_path(0)

	def session_selection_changed (self, selection):
		model, iter_ = selection.get_selected()
		if iter_ is None:
			return
		self.log_path = model[iter_][0]
		self.load()
		self.scroll_to(self.log_buffer.get_end_iter())

	def errors_only_toggled (self, checkbutton):
		self.load()

	def window_focus_in (self, window, event):
		"this session's log has most likely grown since"
		if self.log_path == error_log.path:
			self.load()

	def load (self):
		text = error_log.read(self.log_path)
		if self.get_object('errors_checkbutton').get_active():
			text = error_log.errors_only(text) or "There are no errors in this log."
		if text.startswith(self.shown) and self.shown != '':
			# only what is new, so that what is being read stays where it is
			self.log_buffer.insert(self.log_buffer.get_end_iter(),
									text[len(self.shown):])
		else:
			self.log_buffer.set_text(text)
		self.shown = text

	def scroll_to (self, iter_):
		# the text view lays its lines out in an idle of its own, and cannot
		# go to one that has no place yet; a mark waits for that
		self.log_buffer.place_cursor(iter_)
		self.get_object('log_textview').scroll_to_mark(
							self.log_buffer.get_insert(), 0.05, False, 0, 0)

	def search_activated (self, entry):
		"the next one after the cursor, and from the top again after the last"
		wanted = entry.get_text()
		if wanted == '':
			return
		flags = Gtk.TextSearchFlags.CASE_INSENSITIVE | Gtk.TextSearchFlags.TEXT_ONLY
		start = self.log_buffer.get_iter_at_mark(
										self.log_buffer.get_selection_bound())
		if self.log_buffer.get_has_selection():
			start = self.log_buffer.get_selection_bounds()[1]
		found = start.forward_search(wanted, flags, None) or \
				self.log_buffer.get_start_iter().forward_search(wanted, flags,
																	None)
		style = entry.get_style_context()
		if found is None:
			style.add_class('error')
			return
		style.remove_class('error')
		self.log_buffer.select_range(*found)
		self.get_object('log_textview').scroll_to_iter(found[0], 0.1, False, 0, 0)

	def search_changed (self, entry):
		entry.get_style_context().remove_class('error')

	def file_name (self):
		name = os.path.basename(self.log_path).replace(':', '-')
		return 'posting-log-%s.txt' % name.removesuffix('.log')

	def text (self):
		"what the window shows, under what it was made by"
		return error_log.log_header(self.log_path) + self.shown

	def save_clicked (self, button):
		if self.log_path is not None:
			self.load()
			traceback_handler.save(self.window, self.file_name(), self.text())

	def email_clicked (self, button):
		if self.log_path is None:
			return
		self.load()
		traceback_handler.email(self.window,
					"Posting log of %s" % error_log.session_name(self.log_path),
					"The log is attached.\n", self.file_name(),
					error_log.log_header(self.log_path) + self.shown[-MAILED:])

	def close_clicked (self, button):
		self.window.destroy()
