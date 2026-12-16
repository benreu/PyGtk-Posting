# error_log.py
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

'''The log of this session, and everything that goes wrong in it.

start() points the process's own stdout and stderr at the log file. Gtk's
warnings and a faulthandler dump are written by C code straight to those two,
so this is the only way one file can hold them, the prints and Python's
logging, in the order they happened. The launchers used to do it with a tee,
while the error window appended to the same file through a handle of its own,
and the two wrote over each other.

Every error nothing caught comes to capture(), from whichever thread. It is
written down at once, before anything is shown: a window needs the main loop,
which may be busy or on its way out.

Standard library only. A missing psycopg2 is a thing to report, so nothing
here may need it.'''

import datetime, errno, faulthandler, logging, os, platform, re, reprlib, \
		signal, subprocess, sys, threading, traceback

LOG_DIR = os.path.join(os.path.expanduser('~'), '.config', 'posting', 'logs')
SRC = os.path.dirname(os.path.abspath(__file__))
# where Posting's own code is: here, and the modules a user has added
OWN = (SRC + os.sep, os.path.join(os.path.dirname(LOG_DIR), 'modules') + os.sep)
LINE_FORMAT = '%(asctime)s %(levelname)s %(name)s: %(message)s'
# they report every font table and style sheet they read
CHATTY = ('weasyprint', 'fontTools', 'matplotlib', 'PIL')

# between the failing line of a window and psycopg2 there is always the same
# line of these, which says nothing about where an error came from
WRAPPERS = ('db_connection.py', )
# a report is read and mailed, so the variables of the modules that handle
# passwords stay out of it, and so does any variable named like one
PRIVATE_MODULES = ('db_connection.py', 'credentials.py', 'emailing.py',
				'imap_sync.py', 'sqlite_utils.py', 'settings.py',
				'database_tools.py', 'database_backup.py',
				'database_restore.py')
PRIVATE_NAME = re.compile(r'passw|pwd|secret|token|credential|params|typed',
							re.IGNORECASE)
REPORT_LOG_LINES = 200
REPORT_PROBLEMS = 10
# what an error means to whoever is using the program. The codes are the
# database's own: https://www.postgresql.org/docs/current/errcodes-appendix.html
DATABASE_ERRORS = {
	'23505': "Something with that name or number is already there.",
	'23503': "This is still used somewhere else, or belongs to something "
				"that has been deleted.",
	'23502': "Something that has to be filled in was left empty.",
	'23514': "The database does not accept one of the values.",
	'22P02': "One of the values is not a number or date that can be read.",
	'22003': "One of the numbers is too large.",
	'22007': "One of the dates can not be read.",
	'22008': "One of the dates does not exist.",
	'42501': "The database login that Posting uses is not allowed to do this.",
	'42P01': "The database is not at the version this Posting was made for.",
	'42703': "The database is not at the version this Posting was made for.",
	'55P03': "Somebody else is working on this right now. Try again when "
				"they are finished.",
	'40P01': "Two people changed the same thing at once. Try again.",
	'40001': "Two people changed the same thing at once. Try again.",
	'57014': "The database took too long, so this was stopped.",
	'53100': "The disk of the database server is full.",
	'25P02': "An error just before this one stopped this as well. Try again."}
UNEXPECTED = "Posting ran into a problem it was not ready for."
CRASH = 'Fatal Python error' # what faulthandler starts a dump with
CRASH_SEEN = 'this crash has been shown'

log = logging.getLogger(__name__)

path = None # this session's log file
problems = [] # every different error so far, in the order they first happened
_listeners = []
_lock = threading.Lock()
_tee = None


class Problem:
	'''One error, however often it happens: the same exception from the same
	line of Posting is the same error. Holds text only, because a traceback
	keeps every window it passed through alive.'''

	def __init__ (self, key, type_, value, tb, where):
		self.key = key
		self.kind = type_.__name__
		self.message = str(value).strip()
		self.text = ''.join(traceback.format_exception(type_, value, tb))
		self.explanation = explain(value)
		self.details = details(value, tb)
		self.where = where # the thread, when it is not the main one
		self.count = 0
		self.first = self.last = None


def new_path ():
	'''Named for when the session started, so the names sort by time. No
	colons: Windows refuses them in a file name, and these get emailed.'''
	name = datetime.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
	made = os.path.join(LOG_DIR, name + '.log')
	if os.path.exists(made): # two companies opened in the same second
		made = os.path.join(LOG_DIR, '%s-%s.log' % (name, os.getpid()))
	return made

def start (log_path = None):
	'''Open the log and send everything this process writes to it. Returns its
	path, or None when it could not be opened; Posting runs without one.'''
	global path
	log_path = log_path or new_path()
	try:
		os.makedirs(os.path.dirname(log_path), exist_ok = True)
		# O_APPEND, so writers never overwrite each other. Only the user's:
		# a database error quotes the row it is about
		fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
		os.fchmod(fd, 0o600) # an older launcher made the file itself
	except OSError as e:
		print("error_log: no log is kept: %s" % e, file = sys.stderr)
	else:
		_redirect(fd, log_path)
		path = log_path
	_configure_logging()
	install_hooks()
	# writes to stderr, so to the log. 'kill -USR1 <pid>' dumps every thread's
	# stack - the way to find out what a hung or spinning main loop is actually
	# doing - and enable() does the same for a hard crash, eg. the segfault from
	# freeing a connection out from under a thread still holding a cursor on it
	faulthandler.enable()
	faulthandler.register(signal.SIGUSR1)
	return path

def _redirect (fd, log_path):
	global _tee
	if os.isatty(2):
		# somebody is watching, so it has to show there as well. -i: Ctrl+C in
		# the terminal must not take the log away before Posting's last words
		try:
			_tee = subprocess.Popen(['tee', '-a', '-i', log_path],
									stdin = subprocess.PIPE)
		except OSError:
			pass # the file alone, then
		else:
			os.close(fd)
			fd = _tee.stdin.fileno()
	sys.stdout.flush()
	sys.stderr.flush()
	os.dup2(fd, 1)
	os.dup2(fd, 2)
	if _tee is not None:
		_tee.stdin.close() # 1 and 2 hold the pipe open now
	else:
		os.close(fd)
	for stream in (sys.stdout, sys.stderr):
		if hasattr(stream, 'reconfigure'): # a debugger may have replaced it
			stream.reconfigure(line_buffering = True, errors = 'backslashreplace')

def _configure_logging ():
	logging.basicConfig(level = logging.INFO, format = LINE_FORMAT,
						stream = sys.stderr)
	for name in CHATTY:
		logging.getLogger(name).setLevel(logging.WARNING)
	logging.captureWarnings(True)

def install_hooks ():
	sys.excepthook = capture
	threading.excepthook = _thread_hook
	sys.unraisablehook = _unraisable_hook

def _thread_hook (args):
	if args.exc_type is SystemExit:
		return
	name = args.thread.name if args.thread is not None else 'a thread'
	capture(args.exc_type, args.exc_value, args.exc_traceback, name)

def _unraisable_hook (args):
	"raised where Python has nobody to raise it to, such as a __del__"
	capture(args.exc_type, args.exc_value, args.exc_traceback,
			'%s %r' % (args.err_msg or 'ignored in', args.object))

def add_listener (function):
	'''function (problem, exception) is called for every error nothing caught,
	on the thread it happened on.'''
	if function not in _listeners:
		_listeners.append(function)

def capture (type_, value, tb, where = ''):
	'''sys.excepthook. Gtk calls it for an error in any signal handler, timer
	or idle callback, and then carries on.'''
	if issubclass(type_, KeyboardInterrupt):
		sys.__excepthook__(type_, value, tb)
		return
	try:
		problem = _note(type_, value, tb, where)
		for function in list(_listeners):
			function(problem, value)
	except Exception:
		# whatever happens in here, the error itself must reach the log
		sys.__excepthook__(type_, value, tb)
		traceback.print_exc()

def _note (type_, value, tb, where):
	key = (type_.__name__,) + place(tb)
	with _lock:
		for problem in problems:
			if problem.key == key:
				break
		else:
			problem = Problem(key, type_, value, tb, where)
			problems.append(problem)
		problem.count += 1
		problem.last = datetime.datetime.now()
		problem.first = problem.first or problem.last
		count = problem.count
	if count == 1:
		log.error("%s%s", 'in %s\n' % where if where else '',
					problem.text.rstrip())
	elif count <= 10 or count % 100 == 0:
		# a handler that fails on every keystroke, or a timer on every tick,
		# would otherwise bury the rest of the log
		log.error("%s in %s, line %s, again: %s times now",
					*key[:3], count)
	return problem

def own_frames (tb):
	"(frame, line number) of Posting's own code in a traceback, outermost first"
	frames = list(traceback.walk_tb(tb))
	useful = [(frame, line) for frame, line in frames if
				os.path.basename(frame.f_code.co_filename) not in WRAPPERS]
	own = [(frame, line) for frame, line in useful
				if frame.f_code.co_filename.startswith(OWN)]
	return own or useful or frames

def place (tb):
	'''(file name, line) of the innermost line of Posting's own in a
	traceback, or of the innermost line of all.'''
	frames = own_frames(tb)
	if not frames:
		return ('?', 0)
	frame, line = frames[-1]
	return (os.path.basename(frame.f_code.co_filename), line)

def explain (error):
	"one sentence about an error, for somebody who does not read tracebacks"
	code = getattr(error, 'pgcode', None)
	if code in DATABASE_ERRORS:
		return DATABASE_ERRORS[code]
	if isinstance(error, OSError) and error.errno == errno.ENOSPC:
		return "The disk is full."
	if isinstance(error, FileNotFoundError) and error.filename:
		return "%s was not found." % error.filename
	if isinstance(error, PermissionError) and error.filename:
		return "Posting is not allowed to use %s." % error.filename
	if isinstance(error, ImportError):
		return "Something Posting needs is missing: %s" % error
	return UNEXPECTED

def details (error, tb):
	'''What the traceback leaves out: the values the failing function was
	working with - which is what explains a division by zero - and the
	statement, when the database refused one. Text, never the objects.'''
	frames = own_frames(tb)
	if not frames:
		return ''
	frame = frames[-1][0]
	if os.path.basename(frame.f_code.co_filename) in PRIVATE_MODULES:
		return ''
	lines = []
	if frame.f_code.co_name != '<module>':
		lines.append("Values in %s():" % frame.f_code.co_name)
		for name, value in frame.f_locals.items():
			if PRIVATE_NAME.search(name):
				value = '(left out)'
			else:
				value = shorten(value)
			lines.append("    %s = %s" % (name, value))
	query = getattr(getattr(error, 'cursor', None), 'query', None)
	if isinstance(query, bytes):
		lines.append("The statement:")
		lines.append("    " + query.decode('utf-8', 'replace')[:2000])
	return '\n'.join(lines)

class _Repr (reprlib.Repr):
	def __init__ (self):
		super().__init__()
		self.maxstring = self.maxother = 120
		self.maxdict = self.maxlist = self.maxtuple = 8
	def repr1 (self, value, level):
		if isinstance(value, dict):
			# one level in, a password has a name just the same
			value = {key: '(left out)' if PRIVATE_NAME.search(str(key)) else
						inside for key, inside in value.items()}
		return super().repr1(value, level)

def shorten (value):
	if isinstance(value, (bytes, bytearray, memoryview)): # a whole PDF
		return "<%s bytes>" % len(value)
	try:
		return _Repr().repr(value)
	except Exception as e: # some other object's __repr__
		return "<%s that can not be shown: %s>" % (type(value).__name__, e)

######################## reports

def environment ():
	'''What this Posting is and what it runs on, as (name, value) pairs. Each
	is asked for on its own: this runs when something is already broken, and
	what can not be told must not take the rest of the report with it.'''
	facts = []
	for name, ask in (("Time", _time), ("Computer", platform.node),
						("Posting", _posting), ("Database", _database),
						("Made for database version", _database_version),
						("System", _system),
						("Python", platform.python_version),
						("Gtk", _gtk), ("psycopg2", _psycopg2)):
		try:
			facts.append((name, ask()))
		except Exception as e:
			facts.append((name, "unknown (%s: %s)" % (type(e).__name__, e)))
	return facts

def _time ():
	return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def _posting ():
	import constants
	return "%s, %s" % (constants.VERSION,
						"installed" if constants.installed else SRC)

# what is not imported yet is not what went wrong, so these only look

def _database ():
	db = getattr(sys.modules.get('db_connection'), 'DB', None)
	if db is None:
		return "not connected"
	number = db.server_version # kept by libpq; asks the server nothing
	return "%s, PostgreSQL %s.%s" % (db.db_name, number // 10000,
										number % 10000)

def _database_version ():
	version = sys.modules.get('db.version')
	if version is None:
		return "not checked yet"
	return "%s.%s" % (version.VERSION_MAJOR, version.VERSION_MINOR)

def _system ():
	try:
		name = platform.freedesktop_os_release()['PRETTY_NAME']
	except (OSError, KeyError):
		return platform.platform()
	return "%s, %s" % (name, platform.release())

def _gtk ():
	gtk = sys.modules.get('gi.repository.Gtk')
	if gtk is None:
		return "not loaded"
	return "%s.%s.%s" % (gtk.get_major_version(), gtk.get_minor_version(),
							gtk.get_micro_version())

def _psycopg2 ():
	psycopg2 = sys.modules.get('psycopg2')
	return "not loaded" if psycopg2 is None else psycopg2.__version__

def report (problem = None, note = '', window = '', log_path = None):
	'''Everything somebody needs to find the fault, as plain text: to read,
	copy, save or mail. problem comes first; whatever else went wrong in this
	session follows, as the first error is often what caused the rest.'''
	parts = ["PyGtk Posting error report", ""]
	parts += ["%s: %s" % fact for fact in environment()]
	if window:
		parts.append("Window: %s" % window)
	if note.strip():
		parts += ["", "What was being done:", note.strip()]
	if problem is not None:
		parts += ["", _ruled("The error")] + _about(problem)
	others = [other for other in problems if other is not problem]
	for other in others[-REPORT_PROBLEMS:]:
		parts += ["", _ruled("Also in this session")] + _about(other)
	lines = tail(log_path or path, REPORT_LOG_LINES)
	if lines:
		parts += ["", _ruled("The last lines of the log"), lines]
	return '\n'.join(parts) + '\n'

def _ruled (title):
	return "---- %s %s" % (title, '-' * max(0, 70 - len(title)))

def _about (problem):
	parts = [problem.explanation]
	if problem.count > 1:
		parts.append("%s times, from %s to %s" % (problem.count,
						problem.first.strftime('%H:%M:%S'),
						problem.last.strftime('%H:%M:%S')))
	elif problem.first:
		parts.append("At %s" % problem.first.strftime('%H:%M:%S'))
	if problem.where:
		parts.append("In %s" % problem.where)
	parts += ["", problem.text.rstrip()]
	if problem.details:
		parts += ["", problem.details]
	return parts

######################## reading logs

def read (log_path):
	"the text of a log; '' when there is none to read"
	try:
		with open(log_path, 'rb') as f:
			# a text view stops at a NUL
			return f.read().decode('utf-8', 'replace').replace('\0', '')
	except (OSError, TypeError): # None: no log is kept
		return ''

def log_header (log_path):
	"what goes above a log that leaves this computer"
	return "PyGtk Posting log of %s\n%s\n\n" % (session_name(log_path),
				'\n'.join("%s: %s" % fact for fact in environment()))

def tail (log_path, count):
	return '\n'.join(read(log_path).splitlines()[-count:])

def sessions ():
	"the path of every log there is, newest first"
	try:
		paths = [entry.path for entry in os.scandir(LOG_DIR) if entry.is_file()]
	except OSError:
		return []
	# by name, which is when the session started; ':' in the older names
	return sorted(paths, reverse = True, key = lambda p:
							re.sub(r'\D', '', os.path.basename(p)[:19]))

def session_name (log_path):
	"2026-12-15 17:40, out of a log's file name"
	found = re.match(r'(\d{4}-\d\d-\d\d)[_:](\d\d)[-:](\d\d)',
						os.path.basename(log_path))
	if found is None:
		return os.path.basename(log_path)
	return "%s %s:%s" % found.groups()

ENTRY = re.compile(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ ([A-Z]+) ')
TRACEBACK = 'Traceback (most recent call last):'

def errors_only (text):
	'''The errors in a log, with everything that belongs to them. An entry
	runs to the next one. The logs from before 2026-12 have no entries, only
	tracebacks, which end at the first line that is not indented.'''
	kept = []
	keeping = in_traceback = False
	for line in text.splitlines():
		entry = ENTRY.match(line)
		if entry:
			keeping = entry.group(1) in ('ERROR', 'CRITICAL')
			in_traceback = False
		elif line.startswith(CRASH):
			keeping = True
		elif line == TRACEBACK and not keeping:
			in_traceback = True
		if keeping or in_traceback:
			kept.append(line)
		if in_traceback and line != TRACEBACK and not line.startswith(' '):
			in_traceback = False
	return '\n'.join(kept)

def error_count (text):
	return text.count(TRACEBACK) + text.count(CRASH)

def last_crash ():
	'''The log of a session that ended in a hard crash - one no Python code
	could catch, which closes the program on the spot - and has not been shown
	yet. None when there is none. Only looks at the last few: a second company
	may have been opened since.'''
	for log_path in sessions()[:5]:
		if log_path == path:
			continue
		text = read(log_path)
		if CRASH in text:
			return None if CRASH_SEEN in text else log_path
	return None

def crash_problem (log_path):
	"the crash in log_path as a Problem, marked so it is shown only once"
	text = read(log_path)
	try:
		with open(log_path, 'a') as f:
			f.write("\n%s\n" % CRASH_SEEN)
	except OSError as e:
		log.warning("%s", e)
	problem = Problem.__new__(Problem)
	problem.key = ('crash', os.path.basename(log_path), 0)
	problem.kind = 'Crash'
	problem.message = ''
	problem.text = text[text.rindex(CRASH):][:8000]
	problem.explanation = ("Posting stopped by itself in the session that "
							"started at %s." % session_name(log_path))
	problem.details = problem.where = ''
	problem.count = 1
	problem.first = problem.last = None
	return problem
