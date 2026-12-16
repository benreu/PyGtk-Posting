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

import datetime, faulthandler, logging, os, signal, subprocess, sys, \
		threading, traceback

LOG_DIR = os.path.join(os.path.expanduser('~'), '.config', 'posting', 'logs')
SRC = os.path.dirname(os.path.abspath(__file__))
LINE_FORMAT = '%(asctime)s %(levelname)s %(name)s: %(message)s'
# they report every font table and style sheet they read
CHATTY = ('weasyprint', 'fontTools', 'matplotlib', 'PIL')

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

def place (tb):
	'''(file name, line) of the innermost line of Posting's own in a
	traceback, or of the innermost line of all.'''
	frames = traceback.extract_tb(tb)
	if not frames:
		return ('?', 0)
	own = [f for f in frames if f.filename.startswith(SRC + os.sep)]
	frame = (own or frames)[-1]
	return (os.path.basename(frame.filename), frame.lineno)
