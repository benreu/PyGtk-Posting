# gui_utils.py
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

'''Small things every window needs around messages, and two faults of Gtk's that
would otherwise have to be remembered at every place a name is shown.

A message dialog and the tooltip of a list take markup, where & and < mean
something. Gtk shows nothing at all for text that is not valid markup, so
"Smith & Sons is already there" was an empty dialog, and an account called
Construction & maintenance had no tooltip. Rather than trust a hundred callers
to escape what they were given, text that is not markup is taken for what it
is: text.'''

from gi.repository import Gtk, GLib, Pango


class UserError (Exception):
	'''Stops what is being done, with what to tell the user about it.

	For what can go wrong without anything being wrong with Posting, found out
	where there is no window to say it on: the program that makes a PDF is not
	installed, deep inside the posting of a check. A handler that does not catch
	it ends there, as with any error, so nothing after it is posted and what was
	not saved is rolled back. traceback_handler shows the text on its own, not
	as a fault to report.'''


def message (parent, message_type, text):
	"a dialog with text in it, as it is"
	dialog = Gtk.MessageDialog(transient_for = parent, modal = True,
								message_type = message_type,
								buttons = Gtk.ButtonsType.CLOSE,
								text = str(text))
	dialog.run()
	dialog.destroy()

def show_error (parent, text):
	message(parent, Gtk.MessageType.ERROR, text)

def typed (parent, read, text):
	'''read(text) for what was typed into a cell, where read raises ValueError
	for what it can not use. None when there is nothing to save: the cell was
	emptied, which leaves it as it was, or the message has been shown.'''
	if text.strip() == '':
		return None
	try:
		return read(text)
	except ValueError as e:
		show_error(parent, e)
		return None

def entry_gone (completion):
	'''For a match-selected handler of a completion in a table cell to return.
	Saving the choice redraws the row, which ends the editing and can take the
	entry with it. Gtk then goes on to fill in an entry that is not there, with
	two warnings in the log each time; True keeps it from that.'''
	return completion.get_entry() is None

def as_markup (text):
	'''text as markup that Gtk will show: itself when it is markup, escaped
	when it is not'''
	text = str(text) # an exception, often
	try:
		Pango.parse_markup(text, -1, '\0')
	except GLib.Error:
		return GLib.markup_escape_text(text)
	return text

def install_readable_messages ():
	for name in ('set_markup', 'format_secondary_markup'):
		setattr(Gtk.MessageDialog, name,
						_escaping(getattr(Gtk.MessageDialog, name)))

def _escaping (original):
	def set_text (self, text):
		original(self, as_markup(text))
	return set_text

def install_readable_tooltips ():
	"for the lists whose .ui file names a tooltip column"
	original = Gtk.Builder.add_from_file
	def add_from_file (self, *args, **kwargs):
		result = original(self, *args, **kwargs)
		for obj in self.get_objects():
			if isinstance(obj, Gtk.TreeView) and obj.get_tooltip_column() != -1:
				set_tooltip_column(obj, obj.get_tooltip_column())
		return result
	Gtk.Builder.add_from_file = add_from_file

def set_tooltip_column (treeview, column):
	"TreeView.set_tooltip_column, that also shows what is not markup"
	treeview.set_tooltip_column(-1) # takes Gtk's own handler off
	treeview.set_has_tooltip(True)
	treeview.connect('query-tooltip', _query_tooltip, column)

def _query_tooltip (treeview, x, y, keyboard, tooltip, column):
	on_row, x, y, model, path, iter_ = \
							treeview.get_tooltip_context(x, y, keyboard)
	if not on_row:
		return False
	text = model[iter_][column]
	if text in (None, ''):
		return False
	tooltip.set_markup(as_markup(text))
	treeview.set_tooltip_row(tooltip, path)
	return True
