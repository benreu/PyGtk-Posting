# money.py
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

'''Amounts of money as Decimal whole cents.

The database stores amounts as numeric(12,2) and rounds anything finer as it
stores it. So a window that shows or checks an amount with more than two
decimals is not checking what gets posted: two halves of 98.69 are 49.345
each and add up to 98.69 exactly, yet both are stored as 49.35, which posts
98.70 of expense against a 98.69 payment. Keep every amount in whole cents
before it is shown, compared or saved.'''

from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal('0.01')

def to_cents (value):
	'''value as a Decimal rounded to the cent, a half cent away from zero, the
	way numeric(12,2) rounds it'''
	if isinstance(value, float):
		value = repr(value) # Decimal(0.1) is the binary fraction, not 0.1
	return Decimal(value).quantize(CENT, rounding = ROUND_HALF_UP)

def is_whole_cents (value):
	"True when value has nothing finer than a cent, so storing it changes nothing"
	value = Decimal(value)
	return value == value.quantize(CENT)

def split_evenly (total, parts):
	'''total divided into parts amounts in whole cents that add up to it
	exactly. Any cents left over go one each to the first amounts:
	98.69 over 2 is 49.35, 49.34 and 10.00 over 3 is 3.34, 3.33, 3.33'''
	if parts < 1:
		raise ValueError("cannot split an amount into %s parts" % parts)
	cents = int(to_cents(total) / CENT)
	sign = -1 if cents < 0 else 1
	share, left_over = divmod(abs(cents), parts)
	return [sign * (share + (1 if part < left_over else 0)) * CENT
			for part in range(parts)]
