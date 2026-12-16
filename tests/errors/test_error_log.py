# test_error_log.py
#
# error_log.start() takes over the stdout and stderr of the process it runs in,
# so each of these runs a small program of its own and reads the log it left.
# No database and no display.

import os, re, subprocess, sys, tempfile, textwrap, unittest

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
sys.path.insert(0, SRC)


class LogCase (unittest.TestCase):

	def setUp (self):
		self.home = tempfile.TemporaryDirectory()
		self.addCleanup(self.home.cleanup)

	def run_program (self, body, log_path = None, **popen):
		'''body is run after error_log.start(); returns what it left in its
		log, and the finished process'''
		program = ("import sys\nsys.path.insert(0, %r)\nimport error_log\n"
					"path = error_log.start(%r)\n" % (SRC, log_path)
					+ textwrap.dedent(body))
		done = subprocess.run([sys.executable, '-c', program],
						capture_output = True, text = True, timeout = 30,
						env = dict(os.environ, HOME = self.home.name), **popen)
		folder = os.path.join(self.home.name, '.config', 'posting', 'logs')
		names = os.listdir(folder) if os.path.exists(folder) else []
		self.paths = [os.path.join(folder, name) for name in names]
		if log_path is None and len(names) == 1:
			log_path = self.paths[0]
		text = ''
		if log_path and os.path.exists(log_path):
			with open(log_path) as f:
				text = f.read()
		return text, done


class OneLog (LogCase):

	def test_everything_lands_in_one_file_in_order (self):
		text, done = self.run_program('''
			import logging, os, warnings
			print('first, a print')
			logging.getLogger('invoice_window').warning('second, logged')
			os.write(2, b'third, from C code\\n')
			print('fourth', file = sys.stderr)
			warnings.warn('fifth')
			os.system('echo sixth, another program')
			''')
		places = [text.find(word) for word in ('first, a print',
					'second, logged', 'third, from C', 'fourth', 'fifth',
					'sixth, another')]
		self.assertNotIn(-1, places, text)
		self.assertEqual(places, sorted(places), text)
		self.assertRegex(text, r'\d\d:\d\d:\d\d,\d+ WARNING invoice_window: second')
		self.assertEqual((done.stdout, done.stderr), ('', ''))

	def test_the_log_is_the_users_alone_and_named_for_any_system (self):
		self.run_program('print(1)')
		self.assertEqual(os.stat(self.paths[0]).st_mode & 0o777, 0o600)
		self.assertRegex(os.path.basename(self.paths[0]),
							r'^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.log$')

	def test_a_log_named_by_an_older_launcher_is_added_to (self):
		path = os.path.join(self.home.name, '2026-12-15:10:00:00')
		with open(path, 'w') as f:
			f.write('made by the launcher\n')
		text, done = self.run_program("print('added')", log_path = path)
		self.assertEqual(text, 'made by the launcher\nadded\n')
		self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

	def test_no_log_is_no_reason_not_to_run (self):
		with open(os.path.join(self.home.name, '.config'), 'w'):
			pass # where a folder has to go
		text, done = self.run_program("print('running', path)")
		self.assertEqual(done.returncode, 0)
		self.assertEqual(done.stdout, 'running None\n')

	def test_a_terminal_still_shows_it (self):
		import pty
		ours, theirs = pty.openpty()
		self.addCleanup(os.close, ours)
		program = ("import sys\nsys.path.insert(0, %r)\nimport error_log\n"
					"error_log.start()\nprint('seen twice')\n" % SRC)
		subprocess.run([sys.executable, '-c', program], stdin = theirs,
						stdout = theirs, stderr = theirs, timeout = 30,
						env = dict(os.environ, HOME = self.home.name))
		# tee ends when its pipe does, which is just after the program
		shown = b''
		while b'seen twice' not in shown:
			shown += os.read(ours, 1000)
		os.close(theirs)
		folder = os.path.join(self.home.name, '.config', 'posting', 'logs')
		with open(os.path.join(folder, os.listdir(folder)[0])) as f:
			self.assertEqual(f.read(), 'seen twice\n')

	def test_a_hard_crash_leaves_its_stack (self):
		text, done = self.run_program('''
			import os, signal
			os.kill(os.getpid(), signal.SIGSEGV)
			''')
		self.assertIn('Fatal Python error: Segmentation fault', text)

	def test_usr1_still_dumps_the_threads (self):
		text, done = self.run_program('''
			import os, signal
			os.kill(os.getpid(), signal.SIGUSR1)
			print('still running')
			''')
		self.assertRegex(text, r'(?s)Current thread.*still running')


class Captured (LogCase):

	def test_an_error_in_a_thread_is_logged_and_told (self):
		text, done = self.run_program('''
			import threading
			told = []
			error_log.add_listener(lambda problem, error: told.append(problem))
			def work ():
				return [][1]
			thread = threading.Thread(target = work, name = 'the worker')
			thread.start()
			thread.join()
			print('told', [(p.kind, p.where) for p in told])
			''')
		self.assertIn('ERROR error_log: in the worker\nTraceback', text)
		self.assertIn('IndexError: list index out of range', text)
		self.assertIn("told [('IndexError', 'the worker')]", text)

	def test_the_same_error_is_counted_not_repeated (self):
		text, done = self.run_program('''
			def fail ():
				1 / 0
			for number in range(250):
				try:
					fail()
				except ZeroDivisionError:
					error_log.capture(*sys.exc_info())
			print('kinds', len(error_log.problems), error_log.problems[0].count)
			''')
		self.assertEqual(text.count('Traceback'), 1)
		self.assertIn('kinds 1 250', text)
		self.assertIn('100 times now', text)
		self.assertLess(len(text.splitlines()), 25)

	def test_different_errors_are_kept_apart (self):
		text, done = self.run_program('''
			for bad in ('x', None):
				try:
					int(bad)
				except (ValueError, TypeError):
					error_log.capture(*sys.exc_info())
			print('kinds', [p.kind for p in error_log.problems])
			''')
		self.assertIn("kinds ['ValueError', 'TypeError']", text)

	def test_a_listener_that_fails_loses_nothing (self):
		text, done = self.run_program('''
			def broken (problem, error):
				raise RuntimeError('the window would not open')
			error_log.add_listener(broken)
			sys.excepthook(ValueError, ValueError('the real error'), None)
			print('still running')
			''')
		self.assertIn('the real error', text)
		self.assertIn('the window would not open', text)
		self.assertIn('still running', text)

	def test_nothing_of_the_error_is_kept_alive (self):
		'''a traceback holds every local variable on the way, which is every
		window; a problem is kept for the whole session'''
		text, done = self.run_program('''
			import gc, weakref
			class Window:
				pass
			def fail ():
				window = Window()
				refs.append(weakref.ref(window))
				raise ValueError
			refs = []
			try:
				fail()
			except ValueError:
				error_log.capture(*sys.exc_info())
			gc.collect()
			print('gone', refs[0]() is None)
			''')
		self.assertIn('gone True', text)


class Arguments (unittest.TestCase):
	'''dev mode skips the admin password, so only main.py run with nothing at
	all may be in it'''

	def setUp (self):
		import main
		self.parse = main.parse_args

	def test_only_no_arguments_is_dev_mode (self):
		self.assertEqual(self.parse([]), (None, None, True))
		for args in (['--normal'], ['/home/a/logs/2026-12-14:10:21:41'],
						['database 3'], ['database 3', 'None'], ['']):
			self.assertFalse(self.parse(args)[2], args)

	def test_another_company_is_not_a_log_file (self):
		self.assertEqual(self.parse(['database 12']), (None, '12', False))
		self.assertEqual(self.parse(['database 12', '/logs/a']),
							('/logs/a', '12', False))
		self.assertEqual(self.parse(['database 12', 'None']),
							(None, '12', False))

	def test_the_launchers_are_not_dev_mode (self):
		root = os.path.dirname(SRC)
		for launcher in ('run.sh', 'pygtk-posting'):
			with open(os.path.join(root, launcher)) as f:
				command = re.search(r'main\.py(.*)$', f.read(), re.M)
			self.assertFalse(self.parse(command.group(1).split())[2], launcher)


if __name__ == '__main__':
	unittest.main()
