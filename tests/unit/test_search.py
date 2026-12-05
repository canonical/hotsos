from datetime import datetime

from hotsos.core.search import (
    CommonTimestampMatcher,
    SearchConstraintSearchSince,
)

from . import utils


class TestCommonTimestampMatcher(utils.BaseTestCase):
    """Tests for CommonTimestampMatcher timestamp formats."""

    def test_apache_error_log_timestamp(self):
        """Apache error logs use [Www Mmm DD HH:MM:SS.ffffff YYYY]."""
        line = ('[Thu Feb 10 06:14:46.123456 2022] [wsgi:error] '
                '[pid 19692:tid 140252996032064] 2022-02-10 06:14:46.123 '
                '19692 ERROR octavia.api.drivers.driver_factory [-] done')
        matcher = CommonTimestampMatcher(line)
        self.assertTrue(matcher.matched)
        self.assertEqual(matcher.strptime,
                         datetime(2022, 2, 10, 6, 14, 46))

    def test_openstack_timestamp(self):
        """Existing OpenStack service log timestamp format still matches."""
        line = ('2022-02-10 06:14:46.123 19692 ERROR '
                'octavia.api.drivers.driver_factory [-] done')
        matcher = CommonTimestampMatcher(line)
        self.assertTrue(matcher.matched)
        self.assertEqual(matcher.strptime,
                         datetime(2022, 2, 10, 6, 14, 46))

    def test_apache_access_log_timestamp(self):
        """Existing Apache access log timestamp format still matches."""
        line = ('127.0.0.1 - - [10/Feb/2022:06:14:46 +0000] '
                '"GET / HTTP/1.0" 200 -')
        matcher = CommonTimestampMatcher(line)
        self.assertTrue(matcher.matched)
        self.assertEqual(matcher.strptime,
                         datetime(2022, 2, 10, 6, 14, 46))


class TestSearchTimestamps(utils.BaseTestCase):
    """Tests for timestamps used by file search constraints."""

    def test_priority_syslog_age_constraint(self):
        """Apply the age boundary to traditional syslog priority prefixes."""
        constraint = SearchConstraintSearchSince(
            ts_matcher_cls=CommonTimestampMatcher, hours=24)
        for prefix in ('', '<6>'):
            for timestamp, expected in (('Feb 09 16:19:18', True),
                                        ('Feb 09 16:19:16', False)):
                with self.subTest(prefix=prefix, timestamp=timestamp):
                    self.assertEqual(constraint.apply_to_line(
                        f'{prefix}{timestamp} host kernel: message'), expected)

    def test_iso_timestamp_timezone(self):
        """Convert ISO timestamps to the constraint's UTC time base."""
        for prefix in ('', '<6>'):
            for timestamp in ('2022-02-09T16:19:18Z',
                              '2022-02-09T16:19:18.000000+00:00',
                              '2022-02-09T16:19:18.123456789+00:00',
                              '2022-02-09T21:49:18+05:30',
                              '2022-02-09T12:19:18-04:00'):
                with self.subTest(prefix=prefix, timestamp=timestamp):
                    matcher = CommonTimestampMatcher(
                        f'{prefix}{timestamp} host kernel: message')
                    self.assertTrue(matcher.matched)
                    self.assertEqual(matcher.strptime,
                                     datetime(2022, 2, 9, 16, 19, 18))

    def test_iso_timestamp_age_constraint(self):
        """Apply the age boundary to priority-prefixed ISO timestamps."""
        constraint = SearchConstraintSearchSince(
            ts_matcher_cls=CommonTimestampMatcher, hours=24)
        for prefix in ('', '<6>'):
            for timestamp, expected in (
                    ('2022-02-09T16:19:18+00:00', True),
                    ('2022-02-09T16:19:16+00:00', False),
                    ('2022-02-09T21:49:18+05:30', True),
                    ('2022-02-09T21:49:16+05:30', False)):
                with self.subTest(prefix=prefix, timestamp=timestamp):
                    self.assertEqual(constraint.apply_to_line(
                        f'{prefix}{timestamp} host kernel: message'), expected)
