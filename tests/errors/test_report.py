# test_report.py
#
# What a report says, and what it must not say. No database and no display.

import os, sys, tempfile, unittest
from unittest import mock

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
sys.path.insert(0, SRC)

import error_log


def raised (code, file_name = 'unprocessed_po.py', **names):
	'''the exception that code raises, as if code were a function in one of
	Posting's own files'''
	lines = ['def handler ():'] + ['\t' + line for line in code.split('\n')]
	compiled = compile('\n'.join(lines), os.path.join(SRC, file_name), 'exec')
	exec(compiled, names)
	try:
		names['handler']()
	except Exception as e:
		return e

class Refused (Exception):
	"a psycopg2 error: the server's code, and the cursor with the statement"
	def __init__ (self, pgcode, query = None):
		Exception.__init__(self, 'refused')
		self.pgcode = pgcode
		self.cursor = mock.Mock(query = query)


class ReportCase (unittest.TestCase):

	def setUp (self):
		for name, value in (('problems', []), ('_listeners', []),
							('path', None)):
			patch = mock.patch.object(error_log, name, value)
			patch.start()
			self.addCleanup(patch.stop)
		patch = mock.patch.object(error_log.log, 'error')
		patch.start()
		self.addCleanup(patch.stop)

	def note (self, error):
		return error_log._note(type(error), error, error.__traceback__, '')


class Details (ReportCase):

	def test_the_values_that_explain_it_are_there (self):
		problem = self.note(raised("cost = 0.0\nmargin = 12.5\nmargin / cost"))
		self.assertIn('cost = 0.0', problem.details)
		self.assertIn('margin = 12.5', problem.details)

	def test_no_password (self):
		problem = self.note(raised(
				"password = 'hunter2'\n"
				"db_passwd = 'hunter2'\n"
				"secret = b'hunter2'\n"
				"params = {'user': 'posting', 'password': 'hunter2'}\n"
				"row = {'host': 'server', 'password': 'hunter2'}\n"
				"raise ValueError"))
		text = error_log.report(problem)
		# the line that raised is quoted by the traceback, the others are not
		self.assertNotIn('hunter2', text)
		self.assertIn("'host': 'server'", text)

	def test_nothing_from_the_modules_that_handle_passwords (self):
		for file_name in error_log.PRIVATE_MODULES[1:]:
			problem = self.note(raised("x = 'hunter2'\nraise ValueError",
										file_name))
			self.assertEqual(problem.details, '', file_name)

	def test_a_pdf_is_a_size (self):
		problem = self.note(raised("pdf = b'%PDF' * 1000000\nraise ValueError"))
		self.assertIn('pdf = <4000000 bytes>', problem.details)
		self.assertLess(len(problem.details), 200)

	def test_a_value_that_can_not_be_shown_is_no_error (self):
		class Broken:
			def __repr__ (self):
				raise RuntimeError('gone')
		problem = self.note(raised("window = Broken()\nraise ValueError",
									Broken = Broken))
		self.assertIn('window = <Broken', problem.details)

	def test_the_statement_the_database_refused (self):
		def execute ():
			raise Refused('23505', b"INSERT INTO units VALUES ('each')")
		problem = self.note(raised("execute()", execute = execute))
		self.assertIn("INSERT INTO units VALUES ('each')", problem.details)


class Place (ReportCase):

	def test_two_windows_failing_in_sql_are_two_errors (self):
		'''the innermost line of ours is the cursor wrapper either way'''
		wrapper = {}
		exec(compile("def execute ():\n\traise ValueError('refused')",
					os.path.join(SRC, 'db_connection.py'), 'exec'), wrapper)
		for file_name in ('units.py', 'locations.py'):
			self.note(raised("execute()", file_name, **wrapper))
		self.assertEqual([p.key[1] for p in error_log.problems],
							['units.py', 'locations.py'])

	def test_a_library_error_belongs_to_the_line_of_ours (self):
		problem = self.note(raised("import json\n\njson.loads('{')",
									'imap.py'))
		self.assertEqual(problem.key[1:], ('imap.py', 4))


class Explained (unittest.TestCase):

	def test_the_common_ones_in_plain_words (self):
		for error, said in (
				(Refused('23505'), 'already there'),
				(Refused('55P03'), 'Somebody else'),
				(Refused('42501'), 'not allowed'),
				(OSError(28, 'No space left on device'), 'disk is full'),
				(FileNotFoundError(2, 'No such file', 'soffice'),
													'soffice was not found'),
				(ModuleNotFoundError("No module named 'apsw'"), 'apsw')):
			self.assertIn(said, error_log.explain(error))

	def test_anything_else_is_not_explained_wrongly (self):
		for error in (ValueError('x'), KeyError('x'), Refused('99999'),
						Refused(None)):
			self.assertEqual(error_log.explain(error), error_log.UNEXPECTED)


class Report (ReportCase):

	def test_this_error_first_then_the_earlier_ones (self):
		first = self.note(raised("raise KeyError('the cause')"))
		second = self.note(raised("\nraise ValueError('the result')"))
		text = error_log.report(second, note = ' posting a bill \n',
								window = 'Incoming invoice')
		order = [text.index(part) for part in ('Incoming invoice',
					'posting a bill', 'the result', 'the cause')]
		self.assertEqual(order, sorted(order))

	def test_what_can_not_be_told_does_not_stop_it (self):
		"the connection is the likeliest thing to be broken"
		broken = mock.Mock(DB = mock.Mock(spec = []))
		with mock.patch.dict(sys.modules, {'db_connection': broken}):
			text = error_log.report(self.note(raised("raise KeyError('x')")))
		self.assertIn("Database: unknown (AttributeError", text)
		self.assertIn("Python: 3.", text)
		self.assertIn("KeyError: 'x'", text)

	def test_a_long_session_is_not_all_of_it (self):
		for number in range(40):
			self.note(raised('\n' * number + "raise ValueError"))
		self.assertEqual(error_log.report(error_log.problems[0]).count(
						error_log.TRACEBACK), 1 + error_log.REPORT_PROBLEMS)

	def test_the_end_of_the_log (self):
		with tempfile.NamedTemporaryFile('w', suffix = '.log') as f:
			f.write('\n'.join('line %s.' % n for n in range(1000)))
			f.write('\0')
			f.flush()
			text = error_log.report(log_path = f.name)
		self.assertIn('line 999.', text)
		self.assertIn('line 800.', text)
		self.assertNotIn('line 799.', text)
		self.assertNotIn('\0', text)


class Logs (unittest.TestCase):

	def setUp (self):
		self.folder = tempfile.TemporaryDirectory()
		self.addCleanup(self.folder.cleanup)
		patch = mock.patch.object(error_log, 'LOG_DIR', self.folder.name)
		patch.start()
		self.addCleanup(patch.stop)
		patch = mock.patch.object(error_log, 'path', None)
		patch.start()
		self.addCleanup(patch.stop)

	def write (self, name, text = ''):
		log_path = os.path.join(self.folder.name, name)
		with open(log_path, 'w') as f:
			f.write(text)
		return log_path

	def test_old_and_new_names_sort_together (self):
		for name in ('2026-12-15_09-00-00.log', '2026-12-14:10:21:41',
						'2026-12-15:08:00:00', '2026-12-15_09-00-00-77.log'):
			self.write(name)
		self.assertEqual([error_log.session_name(p)
									for p in error_log.sessions()],
				['2026-12-15 09:00', '2026-12-15 09:00', '2026-12-15 08:00',
					'2026-12-14 10:21'])

	def test_errors_only_of_a_new_log (self):
		kept = error_log.errors_only(
			"noise\n"
			"2026-12-15 17:40:00,000 WARNING db_connection: reconnecting\n"
			"more noise\n"
			"2026-12-15 17:40:01,000 ERROR error_log: Traceback (most recent call last):\n"
			"  File \"a.py\", line 1, in b\n"
			"ValueError: two\nlines\n"
			"2026-12-15 17:40:02,000 INFO constants: copied\n"
			"still noise")
		self.assertEqual(kept.splitlines()[1:],
				['  File "a.py", line 1, in b', 'ValueError: two', 'lines'])

	def test_errors_only_of_an_old_log (self):
		kept = error_log.errors_only(
			"(main.py:1): Gtk-CRITICAL **: noise\n"
			"Traceback (most recent call last):\n"
			"  File \"a.py\", line 1, in b\n"
			"    c / d\n"
			"ZeroDivisionError: float division by zero\n"
			"(main.py:1): Gtk-CRITICAL **: noise")
		self.assertEqual(kept.splitlines()[0], error_log.TRACEBACK)
		self.assertEqual(kept.splitlines()[-1],
							'ZeroDivisionError: float division by zero')

	def test_a_crash_is_told_once (self):
		self.write('2026-12-14_10-00-00.log', 'all was well\n')
		crashed = self.write('2026-12-15_10-00-00.log', 'before\n'
				'Fatal Python error: Segmentation fault\n\nThread 0x1:\n')
		with mock.patch.object(error_log, 'path',
								self.write('2026-12-16_10-00-00.log')):
			self.assertEqual(error_log.last_crash(), crashed)
			problem = error_log.crash_problem(crashed)
			self.assertTrue(problem.text.startswith('Fatal Python error'))
			self.assertIn('2026-12-15 10:00', problem.explanation)
			self.assertIn('Segmentation',
							error_log.report(problem, log_path = crashed))
			self.assertIsNone(error_log.last_crash())

	def test_no_logs_at_all (self):
		self.assertEqual(error_log.sessions(), [])
		self.assertIsNone(error_log.last_crash())
		self.assertEqual(error_log.read(None), '')


if __name__ == '__main__':
	unittest.main()
