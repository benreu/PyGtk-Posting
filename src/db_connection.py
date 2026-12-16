# db_connection.py
#
# Copyright (C) 2026 - Reuben Rissler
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

from gi.repository import GLib, GObject, Gtk
import contextlib, os, subprocess, sys, threading, time, traceback
import psycopg2, psycopg2.extensions
import sqlite_utils, credentials
import logging

log = logging.getLogger(__name__)

DEFAULT_CONNECT_TIMEOUT = 5
MAX_RECONNECT_ATTEMPTS = 5
RECONNECT_BACKOFF_SECONDS = 2
RECONNECT_BACKOFF_CAP = 30
MIN_DIALOG_VISIBLE_SECONDS = 0.6
# what libpq says when it is the password that is missing or wrong, rather than
# the server being out of reach - only then is asking for it again any use
PASSWORD_REFUSED = ('password authentication failed', 'no password supplied')

DB = None
DB_PROCESS_ID = 0
db_name = None
broadcaster = None
reconnect_status = None
ACCOUNTS = None


def is_connection_lost(exc, real_conn):
	# both a dropped connection and a FOR UPDATE NOWAIT lock raise OperationalError
	if isinstance(exc, psycopg2.InterfaceError):
		return True
	if isinstance(exc, psycopg2.OperationalError):
		if getattr(exc, 'pgcode', None) == '55P03':  # lock_not_available
			return False
		return real_conn is None or real_conn.closed != 0
	return False


def connection_was_lost(exc):
	'''Whether an error that reached a handler means the connection went,
	rather than the server being there and refusing something. The connection
	cannot be asked: it may have been replaced by a working one since.

	psycopg2 raises OperationalError for a lock somebody else holds, a deadlock
	and a full disk too. Those carry the server's code for it; an error from
	the connection itself has none, or one that says the server is going.'''
	if isinstance(exc, psycopg2.InterfaceError):
		return 'cursor already closed' not in str(exc) # that is our own doing
	if isinstance(exc, psycopg2.OperationalError):
		code = getattr(exc, 'pgcode', None)
		return code is None or code.startswith('08') or code.startswith('57P')
	return False


def unconfigured(database):
	"the placeholder row a new local_settings starts with, never filled in"
	return database in (None, 'None')


def _fetch_params(sqlite, row_id):
	'''The connection settings, and why there is no password when there is
	none - which is said to the user when they are asked for it.

	The password comes from the login keyring. A plain text one still in
	local_settings is one move_passwords_to_keyring could not move yet, and is
	used as it always was. This blocks on a locked keyring: see credentials.py'''
	cursor = sqlite.cursor()
	if row_id == None:
		rows = cursor.execute("SELECT host, port, user, password, db_name "
								"FROM postgres_conn")
	else:
		rows = cursor.execute("SELECT server, port, user, password, db_name "
								"FROM db_connections WHERE id = ?", (row_id,))
	host = port = user = password = database = None
	for row in rows:
		host, port, user, password, database = row
	cursor.close()
	missing = None
	if password in ('', 'None'):
		password = None
		if not unconfigured(database):
			try:
				password = credentials.password('postgres',
								credentials.postgres_host(host, port), user)
			except credentials.CredentialError as e:
				missing = str(e)
	params = {
		'dbname': database,
		'host': host,
		'user': user,
		'password': password,
		'port': port,
		'connect_timeout': DEFAULT_CONNECT_TIMEOUT,
		# an idle connection dropped by a firewall/NAT is otherwise only noticed
		# when a query stalls on TCP retransmits - keepalives surface it in ~90s
		'keepalives': 1,
		'keepalives_idle': 60,
		'keepalives_interval': 10,
		'keepalives_count': 3,
	}
	return params, missing


def get_db_params(row_id):
	import constants
	if getattr(constants, 'sqlite_connection', None) == None:
		sqlite = sqlite_utils.get_apsw_connection()
		cursor = sqlite.cursor()
		sqlite_utils.create_apsw_tables(cursor)
		sqlite_utils.update_apsw_tables(cursor)
		sqlite_utils.move_passwords_to_keyring(cursor)
		sqlite.close()  # unlock file after updating
		sqlite = sqlite_utils.get_apsw_connection()
		constants.sqlite_connection = sqlite
	return _fetch_params(constants.sqlite_connection, row_id)


def open_another(row_id):
	'''Open a row of db_connections in a Posting of its own, with a log of its
	own. main.py is beside this file in a checkout and in an installed .deb
	alike, which ./src/main.py was not.'''
	import constants
	main = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'main.py')
	subprocess.Popen([sys.executable, main, "database %s" % row_id],
						cwd = constants.cur_dir)


def saved_connection_params(row_id):
	'''_fetch_params for a row of db_connections, from a worker thread: it can
	wait on a keyring prompt, and it opens local_settings for itself rather
	than sharing the main loop's connection to it'''
	sqlite = sqlite_utils.get_apsw_connection()
	try:
		return _fetch_params(sqlite, row_id)
	finally:
		sqlite.close()


def password_refused(exc):
	message = str(exc)
	return any(text in message for text in PASSWORD_REFUSED)


def ask_password(params, reason):
	'''The password typed for this connection, or None when the user canceled.
	dialog.run() is a main loop of its own, so this works at startup, before
	Gtk.main() has been called.'''
	dialog = Gtk.Dialog(title = "Database password", modal = True)
	dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
	dialog.add_button("Connect", Gtk.ResponseType.OK)
	dialog.set_default_response(Gtk.ResponseType.OK)
	grid = Gtk.Grid(row_spacing = 6, column_spacing = 12, border_width = 10)
	dialog.get_content_area().pack_start(grid, True, True, 0)
	grid.attach(Gtk.Label(label = reason.strip(), xalign = 0, wrap = True,
							max_width_chars = 50), 0, 0, 2, 1)
	rows = [("Database", params['dbname']),
			("Server", credentials.postgres_host(params['host'], params['port'])),
			("User", params['user'])]
	for row, (caption, value) in enumerate(rows, 1):
		grid.attach(Gtk.Label(label = caption, xalign = 1), 0, row, 1, 1)
		grid.attach(Gtk.Label(label = value, xalign = 0), 1, row, 1, 1)
	entry = Gtk.Entry(activates_default = True, visibility = False,
						width_chars = 28)
	grid.attach(Gtk.Label(label = "Password", xalign = 1), 0, len(rows) + 1, 1, 1)
	grid.attach(entry, 1, len(rows) + 1, 1, 1)
	note = Gtk.Label(label = "Kept in this computer's login keyring once the "
							"server accepts it, never in a file.", xalign = 0)
	note.get_style_context().add_class('dim-label')
	grid.attach(note, 0, len(rows) + 2, 2, 1)
	dialog.show_all()
	response = dialog.run()
	password = entry.get_text()
	dialog.destroy()
	return password if response == Gtk.ResponseType.OK else None


def _active_toplevel():
	# a modal dialog with no transient parent is not really enforced by GTK, so
	# input still reaches the window underneath - which is how a click during a
	# reconnect got dispatched and built a window against a refusing connection
	try:
		for window in Gtk.Window.list_toplevels():
			if window.is_active() and window.get_visible():
				return window
	except Exception:
		pass
	return None


_off_thread_warned = set()


def _warn_off_main_thread(what):
	# DB belongs to the main loop, which polls it for LISTEN notifications. A
	# worker thread sharing it can be inside libpq's error path at the same
	# moment as that poller and double-free the PGconn, which segfaults the app.
	worker = threading.current_thread().name
	frame = traceback.extract_stack()[-3]
	site = "%s:%s" % (frame.filename, frame.lineno)
	if site in _off_thread_warned:
		return  # one line per offending call site, not per call
	_off_thread_warned.add(site)
	log.warning("DB.%s() called from thread '%s' at %s; use "
				"background_connection() for worker-thread queries",
				what, worker, site)


class DBCursor:
	# created fresh on every DB.cursor() call, never cached - nothing here goes stale on reconnect

	def __init__(self, parent, real_cursor):
		self._parent = parent
		self._real = real_cursor

	def _transaction_idle(self):
		# True when this statement would open its own transaction. Only such a
		# statement can be replayed after a reconnect: mid-transaction the server
		# has already discarded everything, so re-running one statement of it
		# would post a fragment of a transaction that never completed.
		conn = self._parent._real
		if conn is None or conn.closed != 0:
			return False
		try:
			status = conn.get_transaction_status()
		except Exception:
			return False
		return status == psycopg2.extensions.TRANSACTION_STATUS_IDLE

	def _run(self, method, args, kwargs):
		# a connection idle long enough to be dropped looks alive to libpq until
		# something is sent on it, so the statement that discovers the drop is
		# usually the first query of a window populating itself. Reconnecting but
		# re-raising left those windows built and empty, so replay it once.
		parent = self._parent
		replayable = self._transaction_idle()
		try:
			return getattr(self._real, method)(*args, **kwargs)
		except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
			if not is_connection_lost(e, parent._real):
				raise
			reconnected = parent.reconnect()
			if not (reconnected and replayable):
				raise
			# the old cursor belongs to the connection that just died. Every
			# DB.cursor() call in the app is argument-free, so a plain cursor on
			# the new connection is an exact replacement
			self._real = parent._real.cursor()
			return getattr(self._real, method)(*args, **kwargs)

	def execute(self, *args, **kwargs):
		return self._run('execute', args, kwargs)

	def executemany(self, *args, **kwargs):
		return self._run('executemany', args, kwargs)

	def __getattr__(self, name):
		return getattr(self._real, name)


class DBConnection:
	# assigned once to the module-level DB global and never reassigned - identity
	# stays stable so every `from db_connection import DB` site keeps working
	# across a reconnect()

	def __init__(self, row_id):
		self._row_id = row_id
		self._real = None
		self._listeners = []
		self._reconnecting = False
		self._in_reconnect_call = False
		self._collect_queued = False
		# only ever held across the guard check-and-set in reconnect(), never across
		# _pump(), which would deadlock as soon as the main loop re-enters reconnect()
		self._lock = threading.Lock()
		self._params = None
		self.db_name = None
		self._connect()

	def _connect(self):
		if self._params is None:
			self._first_connect()
		else:
			# a reconnect, on the main loop: the settings and the password are
			# the ones the first connect used, so nothing here can wait on a
			# keyring prompt
			self._real = psycopg2.connect(**self._params)

	def _first_connect(self):
		# no password given - none stored, or the keyring would not give it up -
		# or a wrong one is asked for. psycopg2 leaves out a password of None, so
		# a server that needs none, or a ~/.pgpass, is tried before asking
		params, missing = get_db_params(self._row_id)
		typed = None
		while True:
			try:
				self._real = psycopg2.connect(**params)
				break
			except psycopg2.OperationalError as e:
				if unconfigured(params['dbname']) or not password_refused(e):
					raise
				typed = ask_password(params, missing or str(e))
				missing = None
				if typed is None:
					raise psycopg2.OperationalError("no password was given for %s"
													% params['dbname'])
				params['password'] = typed
		if typed:
			try:
				credentials.store_password('postgres',
						credentials.postgres_host(params['host'], params['port']),
						params['user'], typed)
			except credentials.CredentialError as e:
				log.warning("%s\nThe password is kept for this session only, "
							"and asked for again next time.", e)
		self.db_name = params['dbname']
		# kept so a reconnect, and background_connection(), dial the same server
		# without re-reading the sqlite settings file or the keyring
		self._params = params

	def _is_alive(self):
		# libpq's own view of the socket first - closed is 2 when the server dropped
		# us, 1 only after our own close()
		if self._real is None or self._real.closed != 0:
			return False
		try:
			status = self._real.get_transaction_status()
			if status == psycopg2.extensions.TRANSACTION_STATUS_UNKNOWN:
				return False
			# that status is only libpq's last-known state, and after a suspend the
			# peer is long gone while nothing has touched the socket - so it still
			# reads IDLE and the connection looks fine. poll() runs PQconsumeInput,
			# the cheapest call that actually reaches the socket: still no query, so
			# still no transaction side effects, but it is what flips closed to 2
			# when the server has gone away. Any NOTIFY it picks up lands in
			# self._real.notifies, where Broadcast.process_notifies() still drains it
			self._real.poll()
		except Exception:
			return False
		return self._real.closed == 0

	def register_reconnect_listener(self, fn):
		self._listeners.append(fn)

	def _notify(self, event, attempt=None, max_attempts=None):
		for fn in list(self._listeners):
			try:
				fn(event, attempt, max_attempts)
			except Exception:
				log.exception("a reconnect listener failed on '%s'", event)

	def _pump(self, seconds):
		# lets the main loop paint the "Reconnecting..." dialog and animate its
		# spinner during an otherwise-blocking wait. Safe to do only because
		# cursor()/commit()/rollback() refuse to touch self._real while
		# self._reconnecting is set, so anything re-entered here during the
		# pump fails cleanly instead of hitting a stale/closed connection.
		ctx = GLib.MainContext.default()
		end = time.monotonic() + seconds
		while time.monotonic() < end:
			while ctx.pending():
				ctx.iteration(False)
			time.sleep(0.05)

	def _reconnect_from_idle(self):
		# GLib reads a truthy return from an idle callback as "call me again", and
		# reconnect() returns True to report success - so handing it straight to
		# idle_add re-armed the source on every pass and spun the main loop at 100%
		# for as long as the connection stayed healthy. Always one-shot.
		self.reconnect()
		return False

	def reconnect(self):
		# the dialog, the main loop pumping and the io watch re-registration below
		# are all main-thread-only work, so a worker thread that trips over a dead
		# connection hands the repair to the main loop and lets its own query fail -
		# every threaded caller already has an error path for that
		if threading.current_thread() is not threading.main_thread():
			GLib.idle_add(self._reconnect_from_idle)
			return False
		with self._lock:
			# guards the whole call, including the 'reconnected' notify below, so a
			# listener whose own DB use fails right after reconnecting (eg. LISTEN
			# in Broadcast._listen()) can't recursively kick off a second full
			# reconnect cycle - it just fails and waits for the next real trigger
			if self._in_reconnect_call or self._reconnecting:
				return False
			# one outage queues a reconnect from several independent triggers - the
			# failing cursor, the io watch, a background timer. Whichever runs first
			# repairs the connection and the rest must not tear the fresh one back
			# down: doing so re-armed the io watch and looped forever at ~0.6s a cycle
			alive = self._is_alive()
			if not alive:
				self._in_reconnect_call = True
		if alive:
			# on_db_readable drops its source before queueing this call, so a
			# connection that turns out to be healthy still needs its watch put
			# back - otherwise LISTEN notifications stop for the rest of the
			# session. Notified outside the lock on purpose: listeners reach for
			# DB.cursor(), which can come back through reconnect() and deadlock
			# on a Lock that is not reentrant
			self._notify('connection_verified')
			return True
		try:
			self._reconnecting = True
			success = False
			try:
				log.warning("connection lost, reconnecting")
				# drop the io watch on the dead socket first, so it can't wake
				# on_db_readable mid-reconnect and queue yet another reconnect
				self._notify('disconnected')
				# the dead connection is deliberately NOT closed here. A background
				# thread can still be inside a query on it, and freeing it out from
				# under psycopg2 corrupts the heap (segfault). It is already gone
				# server-side so there is nothing to release - _connect() rebinds
				# self._real below and the socket is dropped once the last thread
				# holding a cursor on it lets go.
				delay = RECONNECT_BACKOFF_SECONDS
				for attempt in range(MAX_RECONNECT_ATTEMPTS):
					self._notify('reconnecting', attempt + 1, MAX_RECONNECT_ATTEMPTS)
					self._pump(0.05)  # force the dialog to paint/update the try count
					try:
						self._connect()
						success = True
						break
					except psycopg2.OperationalError as e:
						log.warning("reconnect attempt %d/%d failed: %s",
									attempt + 1, MAX_RECONNECT_ATTEMPTS, e)
						self._pump(delay)
						delay = min(delay * 2, RECONNECT_BACKOFF_CAP)
			finally:
				self._reconnecting = False
			# notify only after _reconnecting is back to False, so 'reconnected'
			# listeners (eg. Broadcast._on_reconnect re-issuing LISTEN) can use
			# DB.cursor() again instead of hitting the reconnecting guard
			if success:
				self._notify('reconnected')
				return True
			else:
				self._notify('reconnect_failed')
				self._show_connection_picker()
				return False
		finally:
			with self._lock:
				self._in_reconnect_call = False

	def _show_connection_picker(self):
		from db import database_tools
		database_tools.GUI(True)

	def cursor(self, *args, **kwargs):
		if threading.current_thread() is not threading.main_thread():
			_warn_off_main_thread('cursor')
		if self._reconnecting:
			raise psycopg2.OperationalError("database connection is reconnecting")
		if self._real is None or self._real.closed != 0:
			if not self.reconnect():
				# the server is down and all attempts failed. Say so plainly
				# instead of letting the closed connection raise InterfaceError
				# from somewhere callers do not expect it
				raise psycopg2.OperationalError("no database connection")
		return DBCursor(self, self._real.cursor(*args, **kwargs))

	def commit(self):
		if self._reconnecting:
			raise psycopg2.OperationalError("database connection is reconnecting")
		try:
			self._real.commit()
		except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
			if is_connection_lost(e, self._real):
				self.reconnect()
			raise
		# a trigger's pg_notify on a table we're LISTENing to gets delivered back
		# to us as part of this same commit's response, with no later socket-
		# readable event to wake Broadcast.on_db_readable - drain it now so
		# windows relying on eg. invoices_changed refresh for our own writes too
		if broadcaster is not None:
			broadcaster.process_notifies()

	def rollback(self):
		if self._reconnecting:
			return
		try:
			self._real.rollback()
			self._real.poll() # moves what came with the reply into notifies
		except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
			if is_connection_lost(e, self._real):
				self.reconnect()
				return
			raise
		# the server holds a notification back while a transaction is open and
		# sends it with the reply that ends it, so the socket has nothing left
		# to wake Broadcast.on_db_readable with. Unlike commit() this waits for
		# the main loop: nearly every read ends in a rollback, the ones in the
		# notification handlers included
		if self._real.notifies and broadcaster is not None \
									and not self._collect_queued:
			self._collect_queued = True
			GLib.idle_add(self._collect_notifies)

	def _collect_notifies(self):
		self._collect_queued = False
		# handlers roll back when they have read, which would drop the row lock
		# of a window that has started editing since. Its own commit or rollback
		# comes back here
		if self.in_transaction() == False and broadcaster is not None:
			broadcaster.process_notifies()
		return False

	def in_transaction(self):
		"or not connected, which is no better a time to read"
		return self._reconnecting or self._real.get_transaction_status() != \
								psycopg2.extensions.TRANSACTION_STATUS_IDLE

	def __getattr__(self, name):
		return getattr(self._real, name)


def undo_unfinished():
	'''Roll back what a handler that died left open on the shared connection.
	Left alone it takes every other window down with it, "current transaction
	is aborted", or is committed half done by the next one that saves.

	Returns whether there may have been something to undo, and None when this is
	not the moment. Gtk carries on after an error in a handler, and so does
	another handler that was running it: rolling back under that one would undo
	the first half of what it is writing and let it commit the second. So only
	with nothing but the main loop below us - one dispatch deep, and not while
	the program is still starting, when an upgrade may be what is running.'''
	if Gtk.main_level() != 1 or GLib.main_depth() > 1:
		return None
	if DB is None or DB._reconnecting or DB._real is None \
											or DB._real.closed != 0:
		return False
	status = DB._real.get_transaction_status()
	if status == psycopg2.extensions.TRANSACTION_STATUS_INERROR:
		undone = True
	elif status == psycopg2.extensions.TRANSACTION_STATUS_INTRANS:
		undone = _has_written()
	else:
		return False
	DB.rollback()
	return undone


def _has_written():
	"whether the open transaction changed, or locked, anything"
	try:
		cursor = DB._real.cursor()
		cursor.execute("SELECT txid_current_if_assigned() IS NOT NULL")
		written = cursor.fetchone()[0]
		cursor.close()
	except psycopg2.Error:
		return True
	return written


@contextlib.contextmanager
def background_connection():
	"""A private psycopg2 connection for queries run on a worker thread.

	Worker threads must not touch the shared DB: the main loop polls that
	connection for LISTEN notifications, and two threads landing in libpq's
	error path on one PGconn double-free it, segfaulting the app. Dialing the
	server separately keeps a worker's queries - and its failures - to itself.

	Deliberately outside the reconnect machinery: these are short lived, so a
	failure simply raises to the caller, which already has an error path.
	"""
	if DB is None or DB._params is None:
		raise psycopg2.OperationalError("no database connection to copy settings from")
	conn = psycopg2.connect(**DB._params)
	try:
		yield conn
	finally:
		try:
			conn.close()
		except Exception:
			pass


_connection_error_showing = False


def _show_connection_error():
	# a handler that died on a DB error has left its window half built - usually
	# visibly empty, sometimes not shown at all - so say so rather than leaving
	# the click looking ignored
	global _connection_error_showing
	dialog = Gtk.MessageDialog(
		transient_for = _active_toplevel(),
		modal = True,
		message_type = Gtk.MessageType.ERROR,
		buttons = Gtk.ButtonsType.CLOSE
	)
	dialog.set_title("Database connection lost")
	dialog.set_markup("Lost the connection to the database, so this window "
						"could not load its data.\n\nPlease close it and try again.")
	dialog.run()
	dialog.destroy()
	_connection_error_showing = False
	return False


def report_connection_error():
	global _connection_error_showing
	if DB is not None and DB._reconnecting:
		return  # the reconnect dialog is already up and the call will be retried
	if _connection_error_showing:
		return  # one message for a burst of failing handlers, not one each
	# claimed here rather than in _show_connection_error, so a burst arriving
	# before the idle runs queues one dialog instead of one per handler
	_connection_error_showing = True
	# deferred: this can be reached from inside _pump(), and running a dialog
	# there would nest another main loop inside the reconnect
	GLib.idle_add(_show_connection_error)


class _SafeSignalProxy:
	# wraps a signal-handler object so DB errors from a mid-reconnect call don't
	# escape through PyGObject's C signal marshaling as a printed unraisable exception
	def __init__(self, target):
		self._target = target

	def __getattr__(self, name):
		attr = getattr(self._target, name)
		if not callable(attr):
			return attr
		def wrapper(*args, **kwargs):
			try:
				return attr(*args, **kwargs)
			except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
				if not connection_was_lost(e):
					raise # the error window says what it was
				log.exception("%s.%s failed on the database connection",
								type(self._target).__name__, name)
				report_connection_error()
		return wrapper


def install_safe_signal_connect():
	original_connect_signals = Gtk.Builder.connect_signals
	def safe_connect_signals(self, obj):
		return original_connect_signals(self, _SafeSignalProxy(obj))
	Gtk.Builder.connect_signals = safe_connect_signals


def install_deferred_window_show():
	# a .ui file marking its GtkWindow visible=True puts the window on screen
	# from add_from_file(), before __init__ has loaded a single row into it. If
	# a DB call then fails, the window is left visible but half built, and its
	# own handlers keep firing against attributes __init__ never got to assign -
	# eg. purchase_order_window.focus() -> populate_product_store() ->
	# self.product_store, AttributeError, once per focus event.
	# Every window in the app calls show_all() itself once it is ready, so hold
	# them back until then: a window whose __init__ died is then simply never
	# shown, instead of sitting there empty and raising.
	original_add_from_file = Gtk.Builder.add_from_file
	def add_from_file(self, *args, **kwargs):
		result = original_add_from_file(self, *args, **kwargs)
		for obj in self.get_objects():
			if isinstance(obj, Gtk.Window) and obj.get_visible():
				obj.hide()
		return result
	Gtk.Builder.add_from_file = add_from_file


def start_broadcaster():
	global broadcaster, ACCOUNTS, reconnect_status
	import accounts as ACCOUNTS
	broadcaster = Broadcast()
	reconnect_status = ReconnectStatusDialog()
	DB.register_reconnect_listener(reconnect_status.on_reconnect_event)


class Broadcast(GObject.GObject):
	__gsignals__ = {
		'products_changed': (GObject.SignalFlags.RUN_FIRST, None, ()),
		'contacts_changed': (GObject.SignalFlags.RUN_FIRST, None, ()),
		'clock_entries_changed': (GObject.SignalFlags.RUN_FIRST, None, ()),
		'invoices_changed': (GObject.SignalFlags.RUN_FIRST, None, (int, bool)),
		'purchase_orders_changed': (GObject.SignalFlags.RUN_FIRST, None, (int,)),
		'job_sheets_changed': (GObject.SignalFlags.RUN_FIRST, None, (int, bool)),
		'documents_changed': (GObject.SignalFlags.RUN_FIRST, None, (int, bool)),
		'loans_changed': (GObject.SignalFlags.RUN_FIRST, None, (int, bool)),
		'resources_changed': (GObject.SignalFlags.RUN_FIRST, None, (int, bool)),
		'inventory_counts_changed': (GObject.SignalFlags.RUN_FIRST, None, (int,)),
		'mail_messages_changed': (GObject.SignalFlags.RUN_FIRST, None, ()),
		'admin_changed': (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
		'reconnected': (GObject.SignalFlags.RUN_FIRST, None, ()),
		'shutdown': (GObject.SignalFlags.RUN_FIRST, None, ())
	}

	def __init__(self):
		global DB_PROCESS_ID
		GObject.GObject.__init__(self)
		self.io_watch_id = None
		self.catch_up_id = None
		self._add_io_watch()
		self.connect("shutdown", self.on_shutdown)
		self._listen()
		DB_PROCESS_ID = DB.get_backend_pid()
		DB.register_reconnect_listener(self._on_reconnect)

	def _add_io_watch(self):
		# IO_NVAL is not optional: a closed fd polls back NVAL and nothing else, and
		# GLib dispatches a watch only when revents & condition is non-zero. Leaving
		# NVAL out of the mask means poll() returns instantly forever while the
		# source never fires - the main loop stops blocking and burns a whole core,
		# silently, until something else happens to tear the watch down
		self.io_watch_id = GLib.io_add_watch(
			DB.fileno(),
			GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR | GLib.IO_NVAL,
			self.on_db_readable
		)

	def _remove_io_watch(self):
		# io_watch_id is None whenever the source is already gone - either we never
		# had one, or on_db_readable removed itself by returning False
		if self.io_watch_id is not None:
			GLib.source_remove(self.io_watch_id)
			self.io_watch_id = None

	def _listen(self):
		c = DB.cursor()
		c.execute("LISTEN products;"
				  "LISTEN contacts;"
				  "LISTEN accounts;"
				  "LISTEN time_clock_entries;"
				  "LISTEN invoices;"
				  "LISTEN purchase_orders;"
				  "LISTEN job_sheets;"
				  "LISTEN documents;"
				  "LISTEN loans;"
				  "LISTEN resources;"
				  "LISTEN inventory_counts;"
				  "LISTEN mail_messages;")
		c.close()
		DB.commit()

	def _on_reconnect(self, event, attempt=None, max_attempts=None):
		global DB_PROCESS_ID
		if event == 'disconnected':
			self._remove_io_watch()
			self._cancel_catch_up()
			return
		if event == 'connection_verified':
			# the connection never actually dropped, so the server still holds our
			# LISTENs and the backend pid is unchanged - only the watch needs putting
			# back, and only if some earlier trigger already removed it
			if self.io_watch_id is None:
				self._add_io_watch()
			return
		if event != 'reconnected':
			return
		self._remove_io_watch()
		self._add_io_watch()
		self._listen()
		DB_PROCESS_ID = DB.get_backend_pid()
		# later, because this can be running inside the query of a window that
		# found the connection dead, and that window is halfway through its work
		self._cancel_catch_up()
		self.catch_up_id = GLib.timeout_add(500, self._catch_up)

	def _cancel_catch_up(self):
		if self.catch_up_id is not None:
			GLib.source_remove(self.catch_up_id)
			self.catch_up_id = None

	def _catch_up(self):
		'''What changed while the connection was down was notified to nobody, so
		everything that only reloads when told to is told to. The signals that
		carry an id are left out: there is no id to give.'''
		if DB.in_transaction():
			return True # somebody is editing a row; look again shortly
		self.catch_up_id = None
		try:
			ACCOUNTS.populate_accounts()
		except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
			log.warning("catch up: %s", e)
			return False # gone again, and the next reconnect starts this over
		for signal in ('products_changed', 'contacts_changed',
						'clock_entries_changed', 'mail_messages_changed',
						'reconnected'):
			self.emit(signal)
		return False

	def on_shutdown(self, broadcaster):
		self._remove_io_watch()
		self._cancel_catch_up()

	def on_db_readable(self, source, condition):
		# closed is 2 when the server dropped us and 1 after our own close(), and a
		# fd closed out from under the watch polls back as NVAL rather than HUP
		if condition & (GLib.IO_HUP | GLib.IO_ERR | GLib.IO_NVAL) or DB.closed != 0:
			self.io_watch_id = None  # returning False removes this source
			GLib.idle_add(DB._reconnect_from_idle)
			return False
		if not self.process_notifies():
			# the socket woke us but could not be read, so it is gone even though
			# libpq had not caught up when we checked closed above. Staying armed
			# just re-fires on the same unreadable socket, once per main loop pass
			self.io_watch_id = None
			GLib.idle_add(DB._reconnect_from_idle)
			return False
		return True

	def process_notifies(self):
		# commits on our own LISTENing connection deliver self-notifies
		# synchronously as part of the commit's response, with no later
		# socket-readable event to wake on_db_readable - so this also gets
		# called directly from DBConnection.commit() to drain those.
		try:
			DB.poll()
			while DB.notifies:
				notify = DB.notifies.pop(0)
				if notify.channel == "products":
					self.emit('products_changed')
				elif notify.channel == "contacts":
					self.emit('contacts_changed')
				elif notify.channel == "accounts":
					ACCOUNTS.populate_accounts()
				elif notify.channel == "time_clock_entries":
					self.emit('clock_entries_changed')
				elif notify.channel == "invoices":
					invoice_id = notify.payload
					self.emit("invoices_changed", int(invoice_id),
							  notify.pid != DB_PROCESS_ID)
				elif notify.channel == "purchase_orders":
					po_id = notify.payload
					if notify.pid != DB_PROCESS_ID:
						self.emit("purchase_orders_changed", int(po_id))
				elif notify.channel == "job_sheets":
					job_sheet_id = notify.payload
					self.emit("job_sheets_changed", int(job_sheet_id),
							  notify.pid != DB_PROCESS_ID)
				elif notify.channel == "documents":
					document_id = notify.payload
					self.emit("documents_changed", int(document_id),
							  notify.pid != DB_PROCESS_ID)
				elif notify.channel == "loans":
					loan_id = notify.payload
					self.emit("loans_changed", int(loan_id),
							  notify.pid != DB_PROCESS_ID)
				elif notify.channel == "resources":
					resource_id = notify.payload
					self.emit("resources_changed", int(resource_id),
							  notify.pid != DB_PROCESS_ID)
				elif notify.channel == "inventory_counts":
					# no pid filter, unlike every channel above: windows in one process
					# share one connection, so a sibling count window would be filtered
					# out of the very close it has to hear about. Whether this concerns a
					# window is decided by its own summary id, not by which backend wrote
					self.emit("inventory_counts_changed", int(notify.payload))
				elif notify.channel == "mail_messages":
					# no pid filter either, and for a sharper reason: the row is
					# written on this very connection by emailing.record, so our
					# own pid always matches and a filter would stop the window
					# refreshing after the send most worth seeing. There is no
					# payload - the channel says only that there is new mail to
					# show, and a window showing one contact works out for
					# itself whether that concerns it
					self.emit("mail_messages_changed")
		except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
			# the connection died while handling a background notification - DB has
			# already reconnected (or is reconnecting) via the cursor that hit this;
			# there's no user action to retry here, so just skip this refresh
			log.warning("notifications could not be read: %s", e)
			return False
		return True


class ReconnectStatusDialog:
	def __init__(self):
		self.dialog = None
		self.attempt_label = None
		self._shown_at = None

	def on_reconnect_event(self, event, attempt=None, max_attempts=None):
		if event == 'reconnecting':
			self._show(attempt, max_attempts)
		elif event in ('reconnected', 'reconnect_failed'):
			self._hide()

	def _show(self, attempt=None, max_attempts=None):
		if self.dialog == None:
			self.dialog = Gtk.MessageDialog(
				transient_for = _active_toplevel(),
				modal = True,
				message_type = Gtk.MessageType.INFO,
				buttons = Gtk.ButtonsType.NONE
			)
			self.dialog.set_title("Reconnecting to database...")
			self.attempt_label = Gtk.Label()
			self.dialog.get_message_area().pack_start(self.attempt_label, False, False, 0)
			spinner = Gtk.Spinner()
			spinner.set_size_request(32, 32)
			self.dialog.get_message_area().pack_start(spinner, False, False, 6)
			spinner.start()
			self.dialog.show_all()
			self._shown_at = time.monotonic()
		if attempt != None and max_attempts != None:
			self.attempt_label.set_text("Attempt %d of %d" % (attempt, max_attempts))

	def _hide(self):
		if self.dialog == None:
			return
		# a reconnect that succeeds on the first attempt can close this within
		# milliseconds of opening it, which reads as a window flashing on screen -
		# hold it open for a minimum stretch so it's actually visible
		elapsed = time.monotonic() - self._shown_at
		remaining = MIN_DIALOG_VISIBLE_SECONDS - elapsed
		if remaining > 0:
			ctx = GLib.MainContext.default()
			end = time.monotonic() + remaining
			while time.monotonic() < end:
				while ctx.pending():
					ctx.iteration(False)
				time.sleep(0.05)
		self.dialog.destroy()
		self.dialog = None
		self.attempt_label = None
		self._shown_at = None


def connect(row_id):
	global DB, db_name
	try:
		db = DBConnection(row_id)
	except psycopg2.OperationalError as e:
		log.error("no connection: %s", e)
		db_name = 'False'
		return False
	DB = db
	db_name = db.db_name
	start_broadcaster()
	import accounts
	def _populate_accounts_safely():
		try:
			accounts.populate_accounts()
		except (psycopg2.OperationalError, psycopg2.InterfaceError):
			pass  # DB dropped/reconnecting right as this ran - nothing to do
		return False
	GLib.idle_add(_populate_accounts_safely)
	return True
