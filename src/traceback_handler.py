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

'''The window that says something went wrong, and sends the report of it.

It opens for an error nothing else handled, on top of whatever the user was
doing, possibly with the database gone or the program not yet started. So it
takes nothing for granted: psycopg2 and the mail modules are only imported
once they are needed, and the .ui file is found without set_directories().'''

from gi.repository import Gtk, GLib, Gdk
import datetime, logging, os, sys, time
import constants, error_log
from gui_utils import message, UserError
import user_manual

log = logging.getLogger(__name__)

UNDO_WAIT = 300 # milliseconds between looks for a moment to roll back
# closing the window gives the one below it the focus, and an error in that
# one's focus handler would open this again before it could be used
REOPEN_WAIT = 3 # seconds

window = None
_undo_waiting = False
_telling = set() # the messages now on the screen


def ui_file ():
	if error_log.SRC.startswith('/usr/'):
		return '/usr/share/pygtk_posting/ui/traceback_handler.ui'
	return os.path.join(error_log.SRC, 'traceback_handler.ui')

def install ():
	error_log.add_listener(on_error)

def on_error (problem, error):
	"any thread; a window may only be touched by the main one"
	db = sys.modules.get('db_connection')
	if db is not None and db.DB is not None and db.connection_was_lost(error):
		# nothing is wrong with Posting, and there is a message for this
		db.report_connection_error()
		return
	if isinstance(error, UserError): # says all there is to say
		GLib.idle_add(tell, str(error), priority = GLib.PRIORITY_HIGH)
		return
	# ahead of the events already waiting, so the next click does not start on
	# a connection whose transaction is aborted
	GLib.idle_add(show, problem, priority = GLib.PRIORITY_HIGH)

def show (problem):
	get_window().add(problem)
	undo_soon()
	return False # once

def tell (text):
	undo_soon() # first, or its locks are held for as long as this is read
	if text in _telling: # fifty labels that did not print are one message
		return False
	parent = None
	for toplevel in Gtk.Window.list_toplevels():
		if toplevel.is_active():
			parent = toplevel
	_telling.add(text)
	try:
		message(parent, Gtk.MessageType.ERROR, text)
	finally:
		_telling.discard(text)
	return False # once

def get_window ():
	global window
	if window is None:
		window = ErrorWindow()
	return window

def undo_soon ():
	global _undo_waiting
	if not _undo_waiting and not undo():
		_undo_waiting = True
		GLib.timeout_add(UNDO_WAIT, undo_later)

def undo_later ():
	global _undo_waiting
	_undo_waiting = not undo()
	return _undo_waiting

def undo ():
	"whether that is dealt with; not while a handler is still running"
	db = sys.modules.get('db_connection')
	undone = False if db is None else db.undo_unfinished()
	if undone:
		log.warning("rolled back what the error left unfinished")
		if window is not None:
			window.say_undone()
	return undone is not None

def show_until_closed ():
	"for an error that kept Gtk.main() from being reached"
	while GLib.MainContext.default().iteration(False):
		pass
	if window is not None and window.window.get_visible():
		window.window.connect('hide', Gtk.main_quit)
		Gtk.main()

def show_last_crash ():
	'''A crash outside of Python takes the program with it, so the session
	after it is the first that can say anything.'''
	log_path = error_log.last_crash()
	if log_path is not None:
		get_window().add(error_log.crash_problem(log_path), log_path)
	return False # idle_add: once

######################## what can be done with a report; view_log uses these

def copy (text):
	clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
	clipboard.set_text(text, -1)
	clipboard.store() # still there after Posting is closed

def save (parent, name, text):
	dialog = Gtk.FileChooserDialog(title = "Save", transient_for = parent,
									action = Gtk.FileChooserAction.SAVE)
	dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL,
						"Save", Gtk.ResponseType.ACCEPT)
	dialog.set_default_response(Gtk.ResponseType.ACCEPT)
	dialog.set_do_overwrite_confirmation(True)
	dialog.set_current_name(name)
	result = dialog.run()
	file_name = dialog.get_filename()
	dialog.destroy()
	if result != Gtk.ResponseType.ACCEPT:
		return
	try:
		with open(file_name, 'w') as f:
			f.write(text)
	except OSError as e:
		message(parent, Gtk.MessageType.ERROR, "It was not saved:\n%s" % e)

def email (parent, subject, body, name, text):
	'''Open a message with text attached as the file name. Nothing goes until
	Send is pressed in it. Returns whether it opened; when it did not, the
	reason has been shown.'''
	if GLib.main_depth() > 1:
		# a dialog is open, which would block the message window, and reading
		# the mail account ends in a rollback of whatever waits for the dialog
		message(parent, Gtk.MessageType.INFO,
					"Close the other dialog first, then press Email again.")
		return False
	try:
		import db_connection
		if db_connection.DB is None:
			raise RuntimeError("Posting is not connected to a database, where "
								"the mail account is kept.")
		import emailing, email_window
		if emailing.account() is None:
			raise emailing.MailError("No mail account is set up.")
		email_window.EmailGUI(to = constants.SUPPORT_ADDRESS,
								subject = subject, body = body,
								attachments = [(name, text.encode())])
	except Exception as e:
		log.warning("no message to mail a report with: %s", e)
		message(parent, Gtk.MessageType.ERROR,
					"It can not be emailed from here:\n%s\n\nSave it instead, "
					"and send the file to %s from another mail program."
					% (str(e).strip(), constants.SUPPORT_ADDRESS))
		return False
	return True


class ErrorWindow (Gtk.Builder):

	def __init__ (self):
		Gtk.Builder.__init__(self)
		self.add_from_file(ui_file())
		self.connect_signals(self)
		self.window = self.get_object('window')
		user_manual.bind_f1(self.window, "error_window")
		# a modal dialog takes the input of every window in its own group; one
		# left open by the error would make this impossible to close
		self.group = Gtk.WindowGroup()
		self.group.add_window(self.window)
		self.problem = None # the one the window is showing
		self.log_path = None # of the session it is about, if not this one
		self.active = '' # title of the window in use when it happened
		self.hushed = set() # keys the user wants to hear no more about
		self.closed_at = {} # key: when its window was closed
		self.following = []

	def add (self, problem, log_path = None):
		if problem.key in self.hushed:
			return
		if self.window.get_visible():
			# the first is most likely the cause of the rest, so it stays. No
			# present(): an error on every keystroke would take the focus away
			# from what is being typed
			if problem is not self.problem and problem not in self.following:
				self.following.append(problem)
			self.update_count()
			return
		if time.monotonic() - self.closed_at.get(problem.key, -REOPEN_WAIT) \
																< REOPEN_WAIT:
			self.closed_at[problem.key] = time.monotonic()
			return
		self.problem = problem
		self.log_path = log_path
		self.following = []
		self.active = self.active_title()
		self.get_object('explanation_label').set_text(problem.explanation)
		self.get_object('outcome_label').set_text(
				"" if log_path else "What you were doing was not finished.")
		self.get_object('note_buffer').set_text('')
		self.get_object('hush_checkbutton').set_active(False)
		self.get_object('report_expander').set_expanded(False)
		self.get_object('outcome_label').set_visible(log_path is None)
		self.get_object('hush_checkbutton').set_visible(log_path is None)
		self.update_count()
		self.window.show()
		self.window.present()

	def active_title (self):
		for toplevel in Gtk.Window.list_toplevels():
			if toplevel.is_active() and toplevel is not self.window:
				return toplevel.get_title() or ''
		return ''

	def say_undone (self):
		"called once the rollback is done, which may be after the window opened"
		self.get_object('outcome_label').set_text(
				"What you were doing was not finished, and what it had not "
				"saved yet was undone.")

	def update_count (self):
		parts = []
		if self.problem.count > 1:
			parts.append("This has happened %s times." % self.problem.count)
		if self.following:
			parts.append("%s other %s followed, also in the report."
						% (len(self.following),
							"error" if len(self.following) == 1 else "errors"))
		label = self.get_object('count_label')
		label.set_text(' '.join(parts))
		label.set_visible(parts != [])
		if self.get_object('report_expander').get_expanded():
			self.show_report()

	def note (self):
		note_buffer = self.get_object('note_buffer')
		return note_buffer.get_text(note_buffer.get_start_iter(),
									note_buffer.get_end_iter(), False)

	def report (self):
		return error_log.report(self.problem, self.note(), self.active,
									self.log_path)

	def show_report (self):
		self.get_object('report_buffer').set_text(self.report())

	def report_expanded (self, expander, param):
		scrolled = self.get_object('report_scrolledwindow')
		scrolled.set_visible(expander.get_expanded())
		if expander.get_expanded():
			self.show_report()
			self.window.resize(720, 640)
		else:
			self.window.resize(520, 1)

	def file_name (self):
		return datetime.datetime.now().strftime(
									'posting-report-%Y-%m-%d_%H-%M.txt')

	def copy_clicked (self, button):
		copy(self.report())

	def save_clicked (self, button):
		save(self.window, self.file_name(), self.report())

	def email_clicked (self, button):
		file_name, line = self.problem.key[1:3]
		subject = "Posting error: %s in %s" % (self.problem.kind, file_name)
		body = "%s\n\n%s\n\nThe report is attached.\n" % (
							self.note().strip() or "(nothing was filled in "
							"about what was being done)",
							self.problem.explanation)
		if email(self.window, subject, body, self.file_name(), self.report()):
			self.close()

	def close_clicked (self, button):
		self.close()

	def window_delete_event (self, window, event):
		self.close()
		return True # it is used again

	def close (self):
		if self.get_object('hush_checkbutton').get_active():
			self.hushed.add(self.problem.key)
		for problem in [self.problem] + self.following:
			self.closed_at[problem.key] = time.monotonic()
		self.window.hide()
