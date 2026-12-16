# net_worth.py
#
# Copyright (C) 2019 - reuben rissler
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

from gi.repository import Gtk
from decimal import Decimal
from db_connection import DB
from db import ledger
from constants import ui_directory
import user_manual

UI_FILE = ui_directory + "/reports/net_worth.ui"

class NetWorthGUI(Gtk.Builder):
	def __init__(self):

		Gtk.Builder.__init__(self)
		self.add_from_file(UI_FILE)
		self.connect_signals(self)

		self.account_treestore = self.get_object("net_worth_store")
		self.populate_net_worth ()

		self.window = self.get_object("window")
		user_manual.bind_f1(self.window, "net_worth")
		self.window.show_all()

	def destroy (self, widget):
		pass

	def populate_net_worth (self):
		'''liabilities come out of balance_tree as what is owed, so they come off,
		and an account below zero - a bill paid twice, a card in credit - comes off
		them. Equities are listed but not added: an opening balance has its other
		side in an asset or a liability, which is counted already'''
		totals = {1: Decimal(), 5: Decimal(), 2: Decimal()}
		accounts = ledger.balance_tree(*ledger.ALWAYS)
		for type_ in totals: # assets first, then liabilities and equities
			for account in accounts:
				if account.type == type_:
					self.append_account(None, '', account)
					totals[type_] += account.amount
		net_worth = totals[1] - totals[5]
		self.get_object("income_amount_label").set_label(str(net_worth))
		DB.rollback()

	def append_account (self, parent, number, account):
		row = self.account_treestore.append(parent, [number,
														account.name,
														str(account.amount)])
		if account.own != None:
			self.account_treestore.append(row, [str(account.number),
								account.name + ', posted to it directly',
								str(account.own)])
		for child in account.children:
			self.append_account(row, str(child.number), child)

	def report_hub_clicked (self, button):
		treeview = self.get_object('net_worth_treeview')
		from reports import report_hub
		report_hub.ReportHubGUI(treeview)

	def expand_all_clicked (self, button):
		self.get_object('net_worth_treeview').expand_all()

	def collapse_all_clicked (self, button):
		self.get_object('net_worth_treeview').collapse_all()



		