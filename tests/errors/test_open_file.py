# test_open_file.py
#
# Files handed to other programs, with stand-ins for those programs: nothing is
# opened, converted or printed for real. Needs a display but no database.

import ast, os, stat, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')]

import harness
from gi.repository import GLib
import open_file
from gui_utils import UserError

ODD = "A/C & Sons; $(touch x) `id` \"é'\" %d.pdf"
PDF = b'%PDF-1.4 something'


class WithPrograms (unittest.TestCase):
	"a PATH that holds only the programs a test writes into it"

	def setUp (self):
		self.folder = tempfile.TemporaryDirectory()
		self.addCleanup(self.folder.cleanup)
		for patch in (mock.patch.dict(os.environ, PATH = self.folder.name),
						mock.patch.object(tempfile, 'tempdir',
											self.folder.name),
						mock.patch.object(open_file, 'CONVERT_PAUSE', 0),
						mock.patch.object(open_file.log, 'warning'),
						mock.patch.object(open_file.log, 'error')):
			patch.start()
			self.addCleanup(patch.stop)
		patch = mock.patch.object(open_file, 'show_error')
		self.told = patch.start()
		self.addCleanup(patch.stop)

	def program (self, name, script):
		path = os.path.join(self.folder.name, name)
		with open(path, 'w') as f:
			f.write('#!/bin/sh\necho "$@" >> %s.calls\n%s\n' % (path, script))
		os.chmod(path, 0o700)

	def calls (self, name):
		path = os.path.join(self.folder.name, name + '.calls')
		if not os.path.exists(path):
			return []
		with open(path) as f:
			return f.read().splitlines()

	def until_ended (self, start):
		"start(), and the main loop until the program it started has ended"
		loop = GLib.MainLoop()
		ended = open_file._ended
		def then_quit (*args):
			ended(*args)
			loop.quit()
		with mock.patch.object(open_file, '_ended', then_quit):
			result = start()
			GLib.timeout_add_seconds(10, loop.quit)
			loop.run()
		return result


class Names (unittest.TestCase):

	def test_a_name_is_never_a_folder (self):
		for name in ('A/C Supply.pdf', '../../etc/passwd', '/', 'a\0b\nc.pdf'):
			self.assertNotIn('/', open_file.file_name(name))
			self.assertTrue(open_file.file_name(name).isprintable())

	def test_there_is_always_a_name (self):
		for name in ('', '.', '..', '   '):
			self.assertTrue(open_file.file_name(name).startswith('document'))

	def test_a_long_name_fits_and_keeps_its_extension (self):
		name = open_file.file_name('é' * 400 + '.pdf')
		self.assertTrue(name.endswith('é.pdf'))
		self.assertLessEqual(len(name.encode()), 204)
		name = open_file.file_name('Inv. ' + 'x' * 400)
		self.assertLessEqual(len(name), 204)

	def test_the_rest_of_the_name_is_kept (self):
		self.assertEqual(open_file.file_name("Sons & Co; é's.pdf"),
												"Sons & Co; é's.pdf")

	def test_each_file_has_a_private_folder (self):
		paths = [open_file.new_path('check.odt') for x in range(2)]
		self.assertNotEqual(*paths)
		for path in paths:
			folder = os.path.dirname(path)
			self.addCleanup(os.rmdir, folder)
			self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)


class Viewing (WithPrograms):

	def test_the_file_is_handed_over_whatever_it_is_called (self):
		self.program('xdg-open', 'cat "$1" > %s/seen' % self.folder.name)
		os.environ['PATH'] += ':/bin' # for the cat
		self.assertTrue(self.until_ended(
						lambda: open_file.view_bytes(None, ODD, PDF)))
		with open(os.path.join(self.folder.name, 'seen'), 'rb') as f:
			self.assertEqual(f.read(), PDF)
		self.told.assert_not_called()

	def test_what_the_database_hands_out_will_do (self):
		with mock.patch.object(open_file, 'view_file') as view:
			open_file.view_bytes(None, 'Inv_1', memoryview(PDF))
		# an invoice is kept under its own name, which has no .pdf to it
		self.assertTrue(view.call_args[0][1].endswith('/Inv_1.pdf'))

	def test_other_files_keep_their_name (self):
		with mock.patch.object(open_file, 'view_file') as view:
			open_file.view_bytes(None, 'photo.jpg', b'\xff\xd8')
		self.assertTrue(view.call_args[0][1].endswith('/photo.jpg'))

	def test_nothing_saved_says_so (self):
		self.assertFalse(open_file.view_bytes('window', 'Inv_1', None))
		self.assertEqual(self.told.call_args[0][0], 'window')
		self.assertIn('Inv_1', self.told.call_args[0][1])

	def test_a_missing_program_is_named_with_its_package (self):
		self.assertFalse(open_file.edit_document(None, '/some/file.odt'))
		text = self.told.call_args[0][1]
		self.assertIn('install libreoffice', text)
		self.assertIn('/some/file.odt', text)

	def test_no_viewer_is_told_afterward (self):
		self.program('xdg-open', 'exit 3')
		self.until_ended(lambda: open_file.view_file(None, '/some/file.pdf'))
		self.assertIn('file.pdf', self.told.call_args[0][1])

	def test_a_viewer_that_ends_badly_is_only_logged (self):
		self.program('soffice', 'exit 1')
		self.until_ended(lambda: open_file.edit_document(None, '/a.odt'))
		self.told.assert_not_called()


class Converting (WithPrograms):

	# odt2pdf -o PDF ODT
	WORKS = 'echo "%PDF" > "$2"'

	def setUp (self):
		super().setUp()
		self.odt = open_file.new_path(ODD.replace('.pdf', '.odt'))

	def test_the_pdf_is_beside_the_document (self):
		self.program('odt2pdf', self.WORKS)
		pdf = open_file.convert_to_pdf(self.odt)
		self.assertEqual(pdf, self.odt.replace('.odt', '.pdf'))
		self.assertTrue(os.path.exists(pdf))

	def test_it_is_tried_again (self):
		self.program('odt2pdf', 'if [ -e %s/once ]; then %s; else '
						': > %s/once; exit 251; fi'
						% (self.folder.name, self.WORKS, self.folder.name))
		self.assertTrue(os.path.exists(open_file.convert_to_pdf(self.odt)))
		self.assertEqual(len(self.calls('odt2pdf')), 2)

	def test_a_failure_stops_with_what_it_said (self):
		self.program('odt2pdf', 'echo "no listener" >&2; exit 251')
		with self.assertRaises(UserError) as caught:
			open_file.convert_to_pdf(self.odt)
		self.assertIn('no listener', str(caught.exception))
		self.assertEqual(len(self.calls('odt2pdf')), open_file.CONVERT_TRIES)

	def test_an_earlier_pdf_is_never_taken_for_this_one (self):
		"a check was printed again when the conversion of the next one failed"
		with open(self.odt.replace('.odt', '.pdf'), 'w') as f:
			f.write('the previous check')
		self.program('odt2pdf', 'exit 1')
		with self.assertRaises(UserError):
			open_file.convert_to_pdf(self.odt)

	def test_saying_it_worked_is_not_enough (self):
		for script in ('exit 0', ': > "$2"'):
			self.program('odt2pdf', script)
			with self.assertRaises(UserError):
				open_file.convert_to_pdf(self.odt)

	def test_one_that_hangs_is_given_up_on_once (self):
		os.environ['PATH'] += ':/bin' # for the sleep
		self.program('odt2pdf', 'sleep 5')
		with mock.patch.object(open_file, 'CONVERT_LIMIT', .2), \
				self.assertRaises(UserError):
			open_file.convert_to_pdf(self.odt)
		self.assertEqual(len(self.calls('odt2pdf')), 1)

	def test_not_installed (self):
		with self.assertRaises(UserError) as caught:
			open_file.convert_to_pdf(self.odt)
		self.assertIn('install unoconv', str(caught.exception))

	def test_copies_are_printed (self):
		self.program('soffice', '')
		open_file.print_document('/a b.odt', 3)
		self.assertEqual(self.calls('soffice'), ['--headless -p /a b.odt'] * 3)

	def test_what_does_not_print_stops_it (self):
		self.program('soffice', 'exit 1')
		with self.assertRaises(UserError):
			open_file.print_document('/a.odt', 3)
		self.assertEqual(len(self.calls('soffice')), 1)


class Chosen (unittest.TestCase):

	def test_a_folder_that_can_not_be_written_to (self):
		with self.assertRaises(UserError) as caught:
			with open_file.chosen_file('/no/such/x'), open('/no/such/x', 'w'):
				pass
		self.assertIn('/no/such/x', str(caught.exception))
		self.assertIn('No such file', str(caught.exception))

	def test_a_file_that_is_not_text_or_empty (self):
		def decode ():
			b'\xff'.decode('utf-8')
		for wrong, errors in ((decode, ()), (lambda: next(iter(())),
													(StopIteration, ))):
			with self.assertRaises(UserError):
				with open_file.chosen_file('/x', *errors):
					wrong()

	def test_a_fault_of_posting_stays_one (self):
		with self.assertRaises(KeyError):
			with open_file.chosen_file('/x'):
				{}['y']


class NobodyGoesAroundIt (unittest.TestCase):
	'''every one of these was a way for a document's name, or a program that was
	not there, to go wrong without a word'''

	def test_no_module_does_it_itself (self):
		found = []
		for folder, folders, names in os.walk(harness.SRC):
			folders[:] = [name for name in folders
							if name not in ('linuxzpl', 'pyjon', 'py3o')]
			for name in names:
				if not name.endswith('.py') or name == 'open_file.py':
					continue
				with open(os.path.join(folder, name)) as f:
					tree = ast.parse(f.read())
				for node in ast.walk(tree):
					if isinstance(node, ast.keyword) and node.arg == 'shell':
						found.append((name, node.value.lineno, 'shell'))
					elif isinstance(node, ast.Constant) and \
							isinstance(node.value, str) and \
							(node.value.startswith('/tmp') or
							node.value.split(' ')[0] in open_file.PACKAGES):
						found.append((name, node.lineno, node.value))
		self.assertEqual(found, [])


if __name__ == '__main__':
	unittest.main()
