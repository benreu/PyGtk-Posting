# test_error_window.py
#
# The error window, and what is rolled back behind it. Needs a display but no
# database: a stand-in connection says what state it is in.

import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')]

import harness
import psycopg2
from psycopg2.extensions import (TRANSACTION_STATUS_IDLE as IDLE,
								TRANSACTION_STATUS_INTRANS as OPEN,
								TRANSACTION_STATUS_INERROR as ABORTED)
from gi.repository import Gtk, GLib
import db_connection, error_log, traceback_handler
from gui_utils import UserError


class LockHeld (psycopg2.OperationalError):
	pgcode = '55P03'

class ServerGoing (psycopg2.OperationalError):
	pgcode = '57P01'


def connection (status):
	"a DBConnection that has connected, to nothing"
	db = db_connection.DBConnection.__new__(db_connection.DBConnection)
	db._real = mock.Mock(notifies = [], closed = 0)
	db._real.get_transaction_status.return_value = status
	db._real.cursor.return_value.fetchone.return_value = (True, )
	def rollback ():
		db._real.get_transaction_status.return_value = IDLE
	db._real.rollback.side_effect = rollback
	db._reconnecting = False
	db._collect_queued = False
	return db

def in_main_loop (function):
	'''function's result, called by the main loop of a running Posting; and
	whatever that raises'''
	result = []
	def call ():
		try:
			result.append(function())
		except Exception as e:
			result.append(e)
		Gtk.main_quit()
		return False
	GLib.idle_add(call)
	Gtk.main()
	if isinstance(result[0], Exception):
		raise result[0]
	return result[0]

def problem (name, count = 1, key = None):
	made = error_log.Problem.__new__(error_log.Problem)
	made.key = key or (name, 'units.py', 1)
	made.kind, made.message, made.text = name, '', 'Traceback: %s' % name
	made.explanation, made.details, made.where = "It was %s." % name, '', ''
	made.count, made.first, made.last = count, None, None
	return made


class WhatWasLost (unittest.TestCase):

	def test_a_refusal_is_not_a_lost_connection (self):
		lost = db_connection.connection_was_lost
		self.assertFalse(lost(LockHeld('could not obtain lock')))
		self.assertFalse(lost(psycopg2.InterfaceError('cursor already closed')))
		self.assertFalse(lost(psycopg2.DataError('bad date')))
		self.assertFalse(lost(ZeroDivisionError()))
		self.assertTrue(lost(ServerGoing('terminating connection')))
		self.assertTrue(lost(psycopg2.InterfaceError('connection already closed')))
		# what DBConnection.cursor() raises itself
		self.assertTrue(lost(psycopg2.OperationalError('no database connection')))

	def test_a_handler_passes_a_refusal_on (self):
		class Window:
			def clicked (self):
				raise self.error
		window = Window()
		handler = db_connection._SafeSignalProxy(window).clicked
		with mock.patch.object(db_connection, 'report_connection_error') as told, \
				mock.patch.object(db_connection.log, 'exception') as logged:
			window.error = LockHeld('could not obtain lock')
			with self.assertRaises(LockHeld):
				handler()
			told.assert_not_called()
			window.error = psycopg2.OperationalError('server closed the connection')
			handler()
			told.assert_called_once()
			logged.assert_called_once()


class Undo (unittest.TestCase):

	def use (self, status):
		self.db = connection(status)
		patch = mock.patch.object(db_connection, 'DB', self.db)
		patch.start()
		self.addCleanup(patch.stop)

	def test_an_aborted_transaction_is_ended (self):
		self.use(ABORTED)
		self.assertIs(in_main_loop(db_connection.undo_unfinished), True)
		self.db._real.rollback.assert_called_once()

	def test_half_done_work_is_undone (self):
		self.use(OPEN)
		self.assertIs(in_main_loop(db_connection.undo_unfinished), True)
		self.db._real.rollback.assert_called_once()

	def test_a_read_left_open_is_ended_but_lost_nothing (self):
		self.use(OPEN)
		self.db._real.cursor.return_value.fetchone.return_value = (False, )
		self.assertIs(in_main_loop(db_connection.undo_unfinished), False)
		self.db._real.rollback.assert_called_once()

	def test_what_was_committed_is_left_alone (self):
		self.use(IDLE)
		self.assertIs(in_main_loop(db_connection.undo_unfinished), False)
		self.db._real.rollback.assert_not_called()

	def test_never_under_a_handler_still_running (self):
		'''an invoice being posted, with a dialog or a progress bar up: the
		second half would be committed without the first'''
		self.use(OPEN)
		def handler ():
			inner = []
			GLib.idle_add(lambda: inner.append(
									db_connection.undo_unfinished()))
			while inner == []:
				Gtk.main_iteration()
			return inner[0]
		self.assertIsNone(in_main_loop(handler))
		self.db._real.rollback.assert_not_called()

	def test_never_while_starting (self):
		"a database upgrade runs then, and keeps its own main loop turning"
		self.use(OPEN)
		result = []
		GLib.idle_add(lambda: result.append(db_connection.undo_unfinished()))
		while result == []:
			Gtk.main_iteration()
		self.assertEqual(result, [None])
		self.db._real.rollback.assert_not_called()

	def test_it_is_done_once_the_handler_is (self):
		self.use(OPEN)
		self.addCleanup(setattr, traceback_handler, '_undo_waiting', False)
		window = mock.Mock()
		rolled_back = self.db._real.rollback
		with mock.patch.object(traceback_handler, 'window', window), \
				mock.patch.object(traceback_handler, 'UNDO_WAIT', 10), \
				mock.patch.object(traceback_handler.log, 'warning'):
			def handler ():
				done = []
				GLib.idle_add(lambda: done.append(
									traceback_handler.undo_soon()))
				GLib.timeout_add(60, lambda: done.append(2))
				while len(done) < 2:
					Gtk.main_iteration()
				return rolled_back.called
			self.assertFalse(in_main_loop(handler))
			GLib.timeout_add(60, Gtk.main_quit)
			Gtk.main()
		rolled_back.assert_called_once()
		window.say_undone.assert_called_once()


class Window (unittest.TestCase):

	def setUp (self):
		self.gui = traceback_handler.ErrorWindow()
		self.addCleanup(self.gui.window.destroy)
		self.present = mock.patch.object(self.gui.window, 'present').start()
		self.addCleanup(mock.patch.stopall)

	def text (self, label):
		return self.gui.get_object(label).get_text()

	def test_it_says_what_happened_and_keeps_the_first (self):
		cause, result = problem('the cause'), problem('the result')
		self.gui.add(cause)
		self.gui.add(result)
		self.assertEqual(self.text('explanation_label'), "It was the cause.")
		self.assertIn("1 other error followed", self.text('count_label'))
		self.present.assert_called_once()

	def test_a_repeat_is_counted_without_taking_the_focus (self):
		failing = problem('one')
		self.gui.add(failing)
		self.assertFalse(self.gui.get_object('count_label').get_visible())
		failing.count = 7
		self.gui.add(failing)
		self.assertIn("7 times", self.text('count_label'))
		self.present.assert_called_once()

	def test_closing_it_does_not_bring_it_straight_back (self):
		'''closing gives the window below the focus, and reading the database
		in a focus handler is the commonest thing to fail'''
		failing = problem('one')
		self.gui.add(failing)
		self.gui.close_clicked(None)
		self.gui.add(failing)
		self.assertFalse(self.gui.window.get_visible())
		self.gui.add(problem('another'))
		self.assertTrue(self.gui.window.get_visible())
		self.gui.close_clicked(None)
		self.gui.closed_at[failing.key] -= traceback_handler.REOPEN_WAIT
		self.gui.add(failing)
		self.assertTrue(self.gui.window.get_visible())

	def test_hushed_until_restarted (self):
		failing = problem('one')
		self.gui.add(failing)
		self.gui.get_object('hush_checkbutton').set_active(True)
		self.gui.close_clicked(None)
		self.gui.closed_at.clear()
		self.gui.add(failing)
		self.assertFalse(self.gui.window.get_visible())
		self.gui.add(problem('another'))
		self.assertTrue(self.gui.window.get_visible())
		self.assertFalse(
					self.gui.get_object('hush_checkbutton').get_active())

	def test_a_dialog_can_not_block_it (self):
		self.gui.add(problem('one'))
		dialog = Gtk.MessageDialog(text = 'busy', modal = True)
		self.addCleanup(dialog.destroy)
		self.assertIsNot(self.gui.window.get_group(), dialog.get_group())

	def test_the_note_is_in_the_report (self):
		self.gui.add(problem('one'))
		self.gui.get_object('note_buffer').set_text('weighing a pallet')
		self.assertIn('weighing a pallet', self.gui.report())

	def test_with_no_mail_account_it_says_to_save (self):
		self.gui.add(problem('one'))
		with mock.patch('emailing.account', return_value = None), \
				mock.patch.object(db_connection, 'DB', mock.Mock()), \
				mock.patch.object(traceback_handler.log, 'warning'), \
				mock.patch.object(traceback_handler, 'message') as message:
			self.gui.email_clicked(None)
		self.assertIn('Save it instead', message.call_args[0][2])
		self.assertTrue(self.gui.window.get_visible())

	def test_mail_opens_a_message_and_sends_nothing (self):
		self.gui.add(problem('one'))
		with mock.patch('emailing.account', return_value = object()), \
				mock.patch.object(db_connection, 'DB', mock.Mock()), \
				mock.patch('emailing.send_and_report') as send, \
				mock.patch('email_window.EmailGUI') as compose:
			self.gui.email_clicked(None)
		send.assert_not_called()
		name, data = compose.call_args[1]['attachments'][0]
		self.assertTrue(name.endswith('.txt'))
		self.assertIn(b'It was one.', data)
		self.assertFalse(self.gui.window.get_visible())


class Routed (unittest.TestCase):

	def test_what_the_user_is_to_know_is_only_told (self):
		"a missing program is no fault of Posting's to report"
		with mock.patch.object(db_connection, 'DB', mock.Mock()), \
				mock.patch.object(db_connection, 'connection_was_lost',
									return_value = False), \
				mock.patch.object(traceback_handler.GLib, 'idle_add') as queued:
			traceback_handler.on_error(None, UserError('unoconv is missing'))
		tell, text = queued.call_args[0]
		self.assertEqual(text, 'unoconv is missing')
		with mock.patch.object(traceback_handler, 'message') as message, \
				mock.patch.object(traceback_handler, 'undo_soon') as undo, \
				mock.patch.object(traceback_handler, 'get_window') as window:
			# another of the same while the first is being read
			message.side_effect = lambda parent, kind, said: \
											said == text and tell(text)
			self.assertFalse(tell(text))
			tell('something else')
		self.assertEqual([call[0][2] for call in message.call_args_list],
							[text, 'something else'])
		self.assertEqual(undo.call_count, 3)
		window.assert_not_called()

	def test_an_undo_needs_no_window (self):
		with mock.patch.object(db_connection, 'undo_unfinished',
									return_value = True), \
				mock.patch.object(db_connection, 'DB', mock.Mock()), \
				mock.patch.object(traceback_handler, 'window', None), \
				mock.patch.object(traceback_handler.log, 'warning'):
			self.assertTrue(traceback_handler.undo())

	def test_a_lost_connection_has_its_own_message (self):
		with mock.patch.object(db_connection, 'DB', mock.Mock()), \
				mock.patch.object(db_connection, 'report_connection_error') as told, \
				mock.patch.object(traceback_handler.GLib, 'idle_add') as queued:
			traceback_handler.on_error(None, psycopg2.OperationalError('gone'))
			told.assert_called_once()
			queued.assert_not_called()
			traceback_handler.on_error(None, LockHeld('locked'))
			told.assert_called_once()
			queued.assert_called_once()


if __name__ == '__main__':
	unittest.main()
