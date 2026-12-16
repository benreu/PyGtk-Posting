# open_file.py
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

'''Files handed to other programs: a PDF to a viewer, a document to
LibreOffice, and a document made into a PDF.

Every file goes into a folder of its own that only its user can read. They used
to be put straight into /tmp under names such as check.pdf, where a second one
replaced the first, where everybody on the computer could read a tax form, and
where a conversion that failed left the previous check to be printed instead.

No command goes through a shell. A document is named after a customer, and a
name may hold a quote, a space or an ampersand.'''

from gi.repository import Gio, GLib
import contextlib, logging, os, re, subprocess, tempfile, time
from gui_utils import show_error, UserError

log = logging.getLogger(__name__)

NAME_LIMIT = 200 # bytes; a file name may have 255

# what to install when it is not there
PACKAGES = {'xdg-open': 'xdg-utils', 'soffice': 'libreoffice',
			'odt2pdf': 'unoconv'}

# what xdg-open says when nothing on the computer shows such a file
NO_VIEWER = (3, 4)

# odt2pdf has LibreOffice do it. One that is already open, or slow to start, is
# not always ready for it the first time
CONVERT_TRIES = 3
CONVERT_PAUSE = 1 # seconds between them
CONVERT_LIMIT = 120 # seconds, after which it is not going to finish


################################################################ where it goes

def file_name (name):
	"name as a file can be called; A/C Supply is a customer, not a folder"
	name = re.sub(r'[/\x00-\x1f\x7f]', '_', str(name)).strip()
	if name.strip('.') == '':
		name = 'document' + name
	stem, extension = os.path.splitext(name)
	if len(extension.encode()) > 20: # a dot somewhere in the name
		stem, extension = name, ''
	room = NAME_LIMIT - len(extension.encode())
	return stem.encode()[:room].decode(errors = 'ignore') + extension

def new_path (name):
	'''a path for a file called name, in a new private folder. It is left there
	for the viewer, which may have it open for longer than Posting runs; the
	system empties /tmp.'''
	return os.path.join(tempfile.mkdtemp(prefix = 'posting_'), file_name(name))


################################################################# looking at it

def view_bytes (parent, name, data):
	"show a file that is kept in the database, as the program for it does"
	if data is None:
		show_error(parent, "There is no file saved for %s." % name)
		return False
	data = bytes(data)
	if data[:5] == b'%PDF-' and not name.lower().endswith('.pdf'):
		name += '.pdf' # what is saved for an invoice is called after the invoice
	path = new_path(name)
	with open(path, 'wb') as f:
		f.write(data)
	return view_file(parent, path)

def view_file (parent, path):
	return _start(parent, ['xdg-open', path])

def edit_document (parent, path):
	"open a document in LibreOffice, to be changed or printed there"
	return _start(parent, ['soffice', path])

def _start (parent, command):
	'''whether the program started. It is not waited for; when it turns out
	later that there was nothing to show the file with, that is said then.'''
	try:
		process = Gio.Subprocess.new(command, Gio.SubprocessFlags.NONE)
	except GLib.Error as e:
		log.error("%s: %s", command, e.message)
		show_error(parent, "%s\n\nThe file is %s" % (
			missing(command[0], "the file was not opened"), command[-1]))
		return False
	process.wait_async(None, _ended, command)
	return True

def _ended (process, result, command):
	process.wait_finish(result)
	status = process.get_exit_status() if process.get_if_exited() else None
	if status == 0:
		return
	log.warning("%s ended with status %s", command, status)
	if command[0] == 'xdg-open' and status in NO_VIEWER:
		# not on the window it was asked from, which may be closed by now
		show_error(None, "This computer has no program set to open %s.\n\n"
						"The file is %s" % (os.path.basename(command[-1]),
											command[-1]))

def missing (program, result):
	return ("%s could not be started, so %s. If it is not installed:\n\n"
			"sudo apt install %s"
			% (program, result, PACKAGES.get(program, program)))


#################################################### what the rest depends on
# These raise UserError. What comes after them is usually a posting, which must
# not go on without the document that belongs to it.

def convert_to_pdf (path):
	"the path of the PDF made of a document, beside it"
	pdf_path = os.path.splitext(path)[0] + '.pdf'
	if os.path.exists(pdf_path):
		os.remove(pdf_path) # never take an earlier one for this one
	said = ''
	for attempt in range(CONVERT_TRIES):
		if attempt > 0:
			time.sleep(CONVERT_PAUSE)
		status, said = _run(['odt2pdf', '-o', pdf_path, path], CONVERT_LIMIT)
		if status == 0 and os.path.exists(pdf_path) \
									and os.path.getsize(pdf_path) > 0:
			return pdf_path
		log.warning("odt2pdf, attempt %d, status %s: %s",
												attempt + 1, status, said)
		if status is None:
			break # two minutes were enough
	raise UserError("%s could not be made into a PDF, so nothing was printed "
					"or posted.\n\nClosing LibreOffice and trying again may "
					"help.\n\n%s" % (os.path.basename(path), said))

def print_document (path, copies = 1):
	"print a document on the default printer, without opening it"
	for copy in range(copies):
		status, said = _run(['soffice', '--headless', '-p', path],
															CONVERT_LIMIT)
		if status != 0:
			raise UserError("LibreOffice did not print %s.\n\n%s"
										% (os.path.basename(path), said))

def _run (command, limit):
	'''the exit status, None when it took too long, and the end of what it
	said'''
	# a file and not a pipe: LibreOffice inherits it, and may outlive the
	# command, with the other end of the pipe still open
	with tempfile.TemporaryFile() as output:
		try:
			status = subprocess.run(command, stdin = subprocess.DEVNULL,
									stdout = output, stderr = output,
									timeout = limit).returncode
		except FileNotFoundError:
			raise UserError(missing(command[0],
							"nothing was printed or posted")) from None
		except subprocess.TimeoutExpired:
			status = None
		output.seek(0)
		return status, output.read().decode(errors = 'replace').strip()[-500:]


############################################################ a file they chose

@contextlib.contextmanager
def chosen_file (path, *errors):
	'''around the reading or writing of a file the user picked: a folder that
	can not be written to, or a file that is not what it should be, is theirs
	to know and no fault of Posting's. errors are those the file's own format
	can raise, besides a plain file error.'''
	try:
		yield
	except (OSError, UnicodeDecodeError) + errors as e:
		reason = getattr(e, 'strerror', None) or str(e) or "The file is empty."
		raise UserError("%s could not be used.\n\n%s" % (path, reason)) from e
