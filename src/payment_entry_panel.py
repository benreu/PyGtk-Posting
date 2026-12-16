# payment_entry_panel.py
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

import re
from gi.repository import Gtk, GObject
from db_connection import DB

CHECK, TRANSFER, CASH, CARD = range(4)

# a card has 13 to 19 digits, typed with or without spaces and dashes. The
# reference number on a terminal's receipt has 12, and a processor's payment id
# can hold more, but with letters in between
CARD_NUMBER = re.compile(r'(?:\d[ -]?){13}')

class PaymentMethodEntry (GObject.GObject):
	'''Check/card/transfer/cash entry cluster, shared by
	miscellaneous_revenue.py and customer_payment.py. Exposes `box` as a
	single packable widget to drop into either window's layout.

	A transfer is money already in the bank, so it goes to the account chosen.
	A card payment is not: the processor pays it out days later, less its fee.
	It goes to the holding account gl_account_flow names for
	credit_card_payment, and waits there for the Card payouts window.'''

	__gtype_name__ = 'PaymentMethodEntry'

	__gsignals__ = {
		'changed': (GObject.SignalFlags.RUN_FIRST, GObject.TYPE_NONE, ()),
	}

	def __init__ (self):
		GObject.GObject.__init__(self)

		self.payment_type_id = CHECK

		self.box = Gtk.Grid()

		self.check_entry = Gtk.Entry()
		self.card_entry = Gtk.Entry()
		self.credit_account_combo = Gtk.ComboBoxText()
		self.cash_entry = Gtk.Entry()
		for entry in (self.check_entry, self.card_entry, self.cash_entry):
			entry.set_alignment(1)
		self.card_entry.set_placeholder_text('Receipt or last 4')
		self.card_entry.set_tooltip_text("Optional: the receipt number, or "
										"the card's last four digits. Never "
										"the card number.")
		self.populate_credit_account_combo()
		for widget in (self.check_entry, self.card_entry,
						self.credit_account_combo):
			widget.connect('changed', self._entry_changed)

		self.check_radio = Gtk.RadioButton()
		self.card_radio, self.credit_radio, self.cash_radio = (
					Gtk.RadioButton.new_from_widget(self.check_radio)
					for _ in range(3))
		self.check_radio.set_active(True)

		self.entries = {}
		rows = (
			('Check number', CHECK, self.check_radio, self.check_entry),
			('Card', CARD, self.card_radio, self.card_entry),
			('Transfer to', TRANSFER, self.credit_radio,
												self.credit_account_combo),
			('Cash', CASH, self.cash_radio, self.cash_entry),
		)
		for row_index, (text, type_id, radio, entry) in enumerate(rows):
			self.entries[type_id] = entry
			entry.set_sensitive(type_id == CHECK)
			radio.connect('toggled', self._radio_toggled, type_id)
			label = Gtk.Label(label = text)
			label_box = Gtk.Box()
			label_box.pack_start(label, True, True, 0)
			label_box.pack_end(radio, False, True, 0)
			self.box.attach(label_box, 0, row_index, 1, 1)
			self.box.attach(entry, 1, row_index, 1, 1)
		self.box.show_all()

	def populate_credit_account_combo (self):
		account_id = self.credit_account_combo.get_active_id()
		self.credit_account_combo.remove_all()
		cursor = DB.cursor()
		cursor.execute("SELECT number::text, name FROM gl_accounts "
							"WHERE deposits = True ORDER BY number")
		for row in cursor.fetchall():
			self.credit_account_combo.append(row[0], row[1])
		cursor.close()
		self.credit_account_combo.set_active_id(account_id)
		DB.rollback()

	def _radio_toggled (self, radio, type_id):
		if not radio.get_active():
			return # the one that took over says so itself
		self.payment_type_id = type_id
		for entry_type_id, entry in self.entries.items():
			entry.set_sensitive(entry_type_id == type_id)
		self.emit('changed')

	def _entry_changed (self, widget):
		self.emit('changed')

	def reset (self):
		self.check_entry.set_text('')
		self.card_entry.set_text('')
		self.cash_entry.set_text('')
		self.credit_account_combo.set_active_id(None)
		self.check_radio.set_active(True)

	def get_payment_text (self):
		if self.payment_type_id == TRANSFER:
			return self.credit_account_combo.get_active_text() or ''
		return self.entries[self.payment_type_id].get_text()

	def get_credit_card_account_number (self):
		'''the account a transfer or a card payment is posted to'''
		if self.payment_type_id == TRANSFER:
			return self.credit_account_combo.get_active_id()
		cursor = DB.cursor()
		cursor.execute("SELECT account FROM gl_account_flow "
							"WHERE function = 'credit_card_payment'")
		account_number = cursor.fetchone()[0]
		cursor.close()
		return account_number

	def why_not (self):
		'''what stops this payment from being posted, or None'''
		if self.payment_type_id == CHECK and self.check_entry.get_text() == '':
			return 'No check number'
		if (self.payment_type_id == TRANSFER and
					self.credit_account_combo.get_active_id() is None):
			return 'No deposit account selected'
		if (self.payment_type_id == CARD and
					CARD_NUMBER.search(self.card_entry.get_text())):
			return 'Do not enter a card number'
		return None
