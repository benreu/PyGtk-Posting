import unittest
from decimal import Decimal
import os, sys, random
# no database: money.py is plain arithmetic, so only src is needed
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
								'..', '..', 'src'))

from money import (to_cents, is_whole_cents, split_evenly, typed_amount,
					amount_so_far)


class SplitEvenlyTest(unittest.TestCase):
	'''an amount split over expense rows has to come out in whole cents that
	add up to it exactly: the database rounds each row as it stores it, so
	two halves of 98.69 kept as 49.345 were posted as 98.70'''

	def test_an_odd_cent_goes_to_the_first_row(self):
		self.assertEqual(split_evenly('98.69', 2),
						[Decimal('49.35'), Decimal('49.34')])

	def test_two_left_over_cents_go_to_the_first_two_rows(self):
		self.assertEqual(split_evenly('10.02', 4), [Decimal('2.51'),
						Decimal('2.51'), Decimal('2.50'), Decimal('2.50')])

	def test_a_third_comes_out_in_cents(self):
		self.assertEqual(split_evenly('10.00', 3),
						[Decimal('3.34'), Decimal('3.33'), Decimal('3.33')])

	def test_an_even_split_needs_no_odd_cent(self):
		self.assertEqual(split_evenly('61.96', 2),
						[Decimal('30.98'), Decimal('30.98')])

	def test_zero_splits_into_zeros_not_exponents(self):
		amounts = split_evenly('0.00', 3)
		self.assertEqual([str(a) for a in amounts], ['0.00', '0.00', '0.00'])

	def test_a_negative_amount_keeps_its_sign(self):
		self.assertEqual(split_evenly('-0.05', 2),
						[Decimal('-0.03'), Decimal('-0.02')])

	def test_one_row_takes_it_all(self):
		self.assertEqual(split_evenly(Decimal('133.83'), 1), [Decimal('133.83')])

	def test_no_rows_is_an_error(self):
		with self.assertRaises(ValueError):
			split_evenly('1.00', 0)

	def test_the_parts_always_add_up_in_whole_cents(self):
		generator = random.Random(1214)
		for _ in range(2000):
			total = Decimal(generator.randint(0, 10 ** 7)) / 100
			parts = generator.randint(1, 12)
			amounts = split_evenly(total, parts)
			self.assertEqual(sum(amounts), total, (total, parts))
			self.assertTrue(all(map(is_whole_cents, amounts)), (total, parts))
			self.assertLessEqual(max(amounts) - min(amounts), Decimal('0.01'))


class CentsTest(unittest.TestCase):

	def test_a_half_cent_rounds_up_as_the_database_does(self):
		self.assertEqual(to_cents('49.345'), Decimal('49.35'))
		self.assertEqual(to_cents(Decimal('-49.345')), Decimal('-49.35'))

	def test_a_float_is_read_as_written(self):
		# Decimal(1.005) is 1.00499999..., which would round down
		self.assertEqual(to_cents(1.005), Decimal('1.01'))

	def test_whole_cents(self):
		self.assertTrue(is_whole_cents('49.35'))
		self.assertTrue(is_whole_cents('49.350'))
		self.assertTrue(is_whole_cents(Decimal('0E-30')))
		self.assertFalse(is_whole_cents('49.345'))


class TypedTest(unittest.TestCase):
	'''what somebody typed into an amount cell. Decimal on its own raised on
	most of it and took nan, which numeric(12,2) stores'''

	def test_an_amount_comes_back_in_whole_cents(self):
		for text, amount in (('5', '5.00'), (' 49.345 ', '49.35'),
							('-3.5', '-3.50'), ('.5', '0.50'),
							('12.50*3', '37.50'), ('100/3', '33.33')):
			self.assertEqual(str(typed_amount(text)), amount, text)

	def test_it_is_read_as_people_write_it(self):
		for text in ('$1,234,567.50', '1,234,567.50', '1234567.5'):
			self.assertEqual(typed_amount(text), Decimal('1234567.50'), text)

	def test_a_misplaced_comma_is_not_a_thousands_comma(self):
		# 12,50 read as 1250 would be a hundred times what was meant
		for text in ('12,50', '1,2345', '1234,567', '1,,234', '1.234,567'):
			with self.assertRaises(ValueError, msg = text):
				typed_amount(text)

	def test_what_is_no_amount_is_named_as_typed(self):
		for text in ('', 'ten', 'nan', 'inf', '1e5', '5/0', '$'):
			with self.assertRaises(ValueError, msg = text) as caught:
				typed_amount(text)
			self.assertEqual(str(caught.exception),
							"'%s' is not an amount of money" % text)

	def test_a_price_can_be_finer_than_a_cent(self):
		self.assertEqual(str(typed_amount('0.12345', Decimal('0.0001'))),
						'0.1235')

	def test_an_unfinished_entry_counts_as_nothing(self):
		for text in ('', '-', '.', 'nan', 'inf', '12.5x'):
			self.assertEqual(amount_so_far(text), 0, text)
		self.assertEqual(amount_so_far('12.5'), Decimal('12.5'))

	def test_a_check_takes_no_more_than_posting_does(self):
		# posting reads the entry with Decimal, which refuses these
		for text in ('$5', '1,234.50', '2*3'):
			self.assertEqual(amount_so_far(text), 0, text)

if __name__ == '__main__':
	unittest.main()
