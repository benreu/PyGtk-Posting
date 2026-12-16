# test_gui_utils.py
#
# What was typed and can not be read, and text that is not markup. Needs a
# display but no database.

import os, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')]

import harness
from gi.repository import Gtk
import gui_utils
from money import typed_amount


class Typed (unittest.TestCase):

	def setUp (self):
		patch = mock.patch.object(gui_utils, 'message')
		self.message = patch.start()
		self.addCleanup(patch.stop)

	def test_what_can_be_read_is_returned (self):
		self.assertEqual(str(gui_utils.typed(None, typed_amount, '5')), '5.00')
		self.message.assert_not_called()

	def test_zero_is_not_nothing (self):
		self.assertIsNotNone(gui_utils.typed(None, typed_amount, '0'))

	def test_an_emptied_cell_says_nothing (self):
		for text in ('', '  '):
			self.assertIsNone(gui_utils.typed(None, typed_amount, text))
		self.message.assert_not_called()

	def test_what_can_not_be_read_is_told (self):
		self.assertIsNone(gui_utils.typed('window', typed_amount, 'ten'))
		parent, kind, text = self.message.call_args[0]
		self.assertEqual((parent, kind), ('window', Gtk.MessageType.ERROR))
		self.assertIn("'ten'", str(text))

	def test_a_fault_in_the_reading_is_not_swallowed (self):
		with self.assertRaises(ZeroDivisionError):
			gui_utils.typed(None, lambda text: 1 / 0, '5')


class Completion (unittest.TestCase):

	def test_gtk_is_stopped_only_when_the_entry_is_gone (self):
		completion = Gtk.EntryCompletion()
		self.assertTrue(gui_utils.entry_gone(completion))
		entry = Gtk.Entry()
		entry.set_completion(completion)
		self.assertFalse(gui_utils.entry_gone(completion))


class Markup (unittest.TestCase):

	def test_markup_is_left_alone (self):
		for text in ('<b>Total</b>', 'R&amp;D', 'plain'):
			self.assertEqual(gui_utils.as_markup(text), text)

	def test_what_is_not_markup_is_text (self):
		self.assertEqual(gui_utils.as_markup('Smith & Sons'),
							'Smith &amp; Sons')
		self.assertEqual(gui_utils.as_markup(ValueError('1 < 2')), '1 &lt; 2')


class Messages (unittest.TestCase):
	"as main.py sets them up, put back afterward"

	def setUp (self):
		for name in ('set_markup', 'format_secondary_markup'):
			self.addCleanup(setattr, Gtk.MessageDialog, name,
									getattr(Gtk.MessageDialog, name))
		gui_utils.install_readable_messages()
		self.dialog = Gtk.MessageDialog()
		self.addCleanup(self.dialog.destroy)

	def shown (self):
		return [label.get_text() for label
						in self.dialog.get_message_area().get_children()]

	def test_a_name_with_an_ampersand_is_shown (self):
		self.dialog.set_markup('Smith & Sons is already there')
		self.dialog.format_secondary_markup('1 < 2')
		self.assertEqual(self.shown(),
							['Smith & Sons is already there', '1 < 2'])

	def test_an_exception_is_shown (self):
		self.dialog.set_markup(ValueError('no such & such'))
		self.assertEqual(self.shown()[0], 'no such & such')

	def test_markup_is_still_markup (self):
		self.dialog.set_markup('<b>Total</b>')
		self.assertEqual(self.shown()[0], 'Total')


UI = '''<?xml version="1.0" encoding="UTF-8"?>
<interface>
  <requires lib="gtk+" version="3.20"/>
  <object class="GtkListStore" id="store">
    <columns><column type="gint"/><column type="gchararray"/></columns>
    <data><row><col id="0">1</col><col id="1">Building &amp; repairs</col></row>
      <row><col id="0">2</col><col id="1"></col></row></data>
  </object>
  <object class="GtkTreeView" id="with">
    <property name="model">store</property>
    <property name="tooltip_column">1</property>
  </object>
  <object class="GtkTreeView" id="without">
    <property name="model">store</property>
  </object>
</interface>'''

class Tooltips (unittest.TestCase):

	def setUp (self):
		self.addCleanup(setattr, Gtk.Builder, 'add_from_file',
												Gtk.Builder.add_from_file)
		gui_utils.install_readable_tooltips()
		with tempfile.NamedTemporaryFile('w', suffix = '.ui') as ui_file:
			ui_file.write(UI)
			ui_file.flush()
			self.builder = Gtk.Builder()
			self.builder.add_from_file(ui_file.name)

	def ask (self, row):
		"the tooltip of a row, as Gtk asks for it when the pointer rests there"
		treeview = self.builder.get_object('with')
		model = treeview.get_model()
		path = Gtk.TreePath(row)
		tooltip = mock.Mock()
		with mock.patch.object(Gtk.TreeView, 'get_tooltip_context',
						return_value = (True, 0, 0, model, path,
										model.get_iter(path))), \
				mock.patch.object(Gtk.TreeView, 'set_tooltip_row'):
			shown = gui_utils._query_tooltip(treeview, 0, 0, False, tooltip, 1)
		return shown, tooltip.set_markup.call_args

	def test_only_a_list_that_names_a_column_is_taken_over (self):
		self.assertTrue(self.builder.get_object('with').get_has_tooltip())
		self.assertFalse(self.builder.get_object('without').get_has_tooltip())
		# Gtk's own would go on showing nothing next to ours
		self.assertEqual(
					self.builder.get_object('with').get_tooltip_column(), -1)

	def test_a_name_with_an_ampersand_has_a_tooltip (self):
		shown, call = self.ask(0)
		self.assertTrue(shown)
		self.assertEqual(call[0][0], 'Building &amp; repairs')

	def test_nothing_to_say_shows_no_empty_box (self):
		self.assertEqual(self.ask(1), (False, None))


if __name__ == '__main__':
	unittest.main()
