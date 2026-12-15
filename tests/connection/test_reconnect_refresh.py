# test_reconnect_refresh.py
#
# Windows reload when the server notifies them, so a notification that never
# arrives leaves them wrong and looking right. Two ways that happened: the ones
# sent while the connection was down, and the ones sent while a read was open
# that then ended in a rollback. No server here; a stand-in connection says what
# state it is in.

import os, sys, unittest
from unittest import mock

# the harness is a directory up, beside the other test folders
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
				os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..')]

import harness
import psycopg2
from psycopg2.extensions import (TRANSACTION_STATUS_IDLE as IDLE,
								TRANSACTION_STATUS_INTRANS as OPEN,
								TRANSACTION_STATUS_UNKNOWN as DEAD)
import db_connection

SIGNALS = ['products_changed', 'contacts_changed', 'clock_entries_changed',
			'mail_messages_changed', 'reconnected']


def connection (status = IDLE, notifies = ()):
	"a DBConnection that has connected, to nothing"
	db = db_connection.DBConnection.__new__(db_connection.DBConnection)
	db._real = mock.Mock(notifies = list(notifies), closed = 0)
	db._real.get_transaction_status.return_value = status
	db._reconnecting = False
	db._collect_queued = False
	return db


class CatchUpTest (unittest.TestCase):

	def setUp (self):
		self.db = connection()
		self.accounts = mock.Mock()
		self.glib = mock.Mock()
		self.glib.timeout_add.return_value = 77
		for name, value in (('DB', self.db), ('ACCOUNTS', self.accounts),
							('GLib', self.glib)):
			patch = mock.patch.object(db_connection, name, value)
			patch.start()
			self.addCleanup(patch.stop)
		self.broadcast = db_connection.Broadcast.__new__(db_connection.Broadcast)
		db_connection.GObject.GObject.__init__(self.broadcast)
		self.broadcast.io_watch_id = None
		self.broadcast.catch_up_id = None
		self.seen = []
		for signal in SIGNALS:
			self.broadcast.connect(signal,
								lambda b, signal = signal: self.seen.append(signal))

	def reconnect (self):
		with mock.patch.object(self.broadcast, '_listen'), \
				mock.patch.object(self.broadcast, '_add_io_watch'):
			self.broadcast._on_reconnect('reconnected')

	def test_a_reconnect_reloads_later_not_at_once (self):
		self.reconnect()
		self.assertEqual(self.seen, [])
		self.assertEqual(self.glib.timeout_add.call_args[0][1],
							self.broadcast._catch_up)

	def test_everything_that_waits_to_be_told_is_told (self):
		self.reconnect()
		self.assertFalse(self.broadcast._catch_up()) # once
		self.assertEqual(self.seen, SIGNALS)
		self.assertTrue(self.accounts.populate_accounts.called)
		self.assertIsNone(self.broadcast.catch_up_id)

	def test_it_waits_while_somebody_is_editing (self):
		self.reconnect()
		self.db._real.get_transaction_status.return_value = OPEN
		self.assertTrue(self.broadcast._catch_up())
		self.assertEqual(self.seen, [])
		self.db._real.get_transaction_status.return_value = IDLE
		self.assertFalse(self.broadcast._catch_up())
		self.assertEqual(self.seen, SIGNALS)

	def test_a_connection_lost_again_calls_it_off (self):
		self.reconnect()
		self.broadcast._on_reconnect('disconnected')
		self.glib.source_remove.assert_called_once_with(77)
		self.assertIsNone(self.broadcast.catch_up_id)

	def test_dying_while_it_reloads_is_not_an_error (self):
		self.reconnect()
		self.accounts.populate_accounts.side_effect = (
										psycopg2.OperationalError('gone'))
		self.assertFalse(self.broadcast._catch_up())
		self.assertEqual(self.seen, [])

	def test_a_connection_that_never_dropped_reloads_nothing (self):
		with mock.patch.object(self.broadcast, '_add_io_watch'):
			self.broadcast._on_reconnect('connection_verified')
		self.assertFalse(self.glib.timeout_add.called)


class RollbackTest (unittest.TestCase):
	'''The server sends a notification that came during a transaction with the
	reply that ends it, so nothing is left on the socket to wake anybody.'''

	def setUp (self):
		self.glib = mock.Mock()
		self.broadcaster = mock.Mock()
		for name, value in (('GLib', self.glib),
							('broadcaster', self.broadcaster)):
			patch = mock.patch.object(db_connection, name, value)
			patch.start()
			self.addCleanup(patch.stop)

	def test_one_that_came_with_the_reply_is_collected (self):
		db = connection(notifies = ['one'])
		db.rollback()
		self.assertFalse(self.broadcaster.process_notifies.called) # not inside
		self.glib.idle_add.assert_called_once_with(db._collect_notifies)
		self.assertFalse(db._collect_notifies()) # once
		self.assertTrue(self.broadcaster.process_notifies.called)

	def test_nothing_waiting_queues_nothing (self):
		connection().rollback()
		self.assertFalse(self.glib.idle_add.called)

	def test_many_rollbacks_queue_it_once (self):
		db = connection(notifies = ['one'])
		for i in range(5):
			db.rollback()
		self.assertEqual(self.glib.idle_add.call_count, 1)

	def test_a_row_being_edited_by_then_is_left_locked (self):
		for status in (OPEN, DEAD):
			db = connection(status, ['one'])
			db.rollback()
			self.assertFalse(db._collect_notifies())
			self.assertFalse(self.broadcaster.process_notifies.called)
			# and the rollback that ends the edit asks again
			db.rollback()
			self.assertTrue(db._collect_queued)


if __name__ == '__main__':
	unittest.main()
