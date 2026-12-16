import os
import shutil
import tempfile
import threading
import time
from datetime import datetime
from unittest import mock

from searchkit.constraints import (
    SearchConstraintSearchSince as _SearchConstraintSearchSince,
)
from hotsos.core.config import HotSOSConfig
from hotsos.core.search import (
    CommonTimestampMatcher,
    FileSearcher,
    SearchConstraintSearchSince,
    SearchDef,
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


class TestSearchConstraintsOnLiveHost(utils.BaseTestCase):
    """
    The searchkit file constraint seeks through a file to find where the
    search window starts and breaks if the file changes while it does so. It
    must therefore be skipped unless the data root is a sosreport, since on a
    live host files can be written to while they are being searched. The line
    constraint does not seek so is applied on live hosts too.
    """
    NOW = '2022-02-10 16:19:17'
    OLD_LINE = '2022-02-07 10:00:00.000 old event\n'
    NEW_LINE = '2022-02-10 15:00:00.000 new event\n'

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._tmp)
        # no sos_commands so this looks like a live host, not a sosreport
        HotSOSConfig.set(data_root=self._tmp, use_all_logs=False,
                         max_parallel_tasks=1)
        self.logfile = os.path.join(self._tmp, 'foo.log')

        def fake_date(**kwargs):
            return '2022' if kwargs.get('format') == '+%Y' else self.NOW

        patcher = mock.patch('hotsos.core.search.CLIHelper')
        self.addCleanup(patcher.stop)
        patcher.start().return_value.date.side_effect = fake_date

    def _make_sosreport(self):
        os.makedirs(os.path.join(self._tmp, 'sos_commands'))

    def _write(self, lines, mode='w'):
        with open(self.logfile, mode, encoding='utf-8') as fd:
            fd.writelines(lines)

    def _search(self, global_constraint=True, line_constraint=False):
        """
        @param global_constraint: apply constraint to the whole searcher (file
                                  constraint).
        @param line_constraint: apply constraint to the SearchDef (line
                                constraint).
        """
        def new_constraint():
            return SearchConstraintSearchSince(
                ts_matcher_cls=CommonTimestampMatcher)

        s = FileSearcher(
            constraint=new_constraint() if global_constraint else None)
        constraints = [new_constraint()] if line_constraint else None
        s.add(SearchDef(r'^(\S+) (\S+) (\w+) event', tag='ev',
                        constraints=constraints), self.logfile)
        return [r.get(3) + ' ' + r.get(1) + ' ' + r.get(2)
                for r in s.run().find_by_tag('ev')]

    def test_file_constraint_skipped_on_live_host(self):
        """ The file seek is never run and no lines are filtered out. """
        self._write([self.OLD_LINE, self.NEW_LINE])
        with mock.patch.object(_SearchConstraintSearchSince,
                               'apply_to_file') as mock_apply:
            results = self._search()
            mock_apply.assert_not_called()

        self.assertEqual(len(results), 2)

    def test_file_constraint_applied_to_sosreport(self):
        """ Sanity check that the constraint does work for a sosreport. """
        self._make_sosreport()
        self._write([self.OLD_LINE, self.NEW_LINE])
        self.assertEqual(self._search(), ['new 2022-02-10 15:00:00.000'])

    def test_file_constraint_all_lines_old_sosreport(self):
        """ A sosreport file containing only old lines is excluded. """
        self._make_sosreport()
        self._write([self.OLD_LINE] * 3)
        self.assertEqual(self._search(), [])

    def test_live_host_no_timestamps_in_file(self):
        """ A file with no timestamps is searched without error. """
        self._write(['foo bar baz event\n'] * 3)
        self.assertEqual(len(self._search()), 3)

    def test_live_host_empty_file(self):
        """ An empty file yields no results and no error. """
        self._write([])
        self.assertEqual(self._search(), [])

    def test_live_host_partially_written_last_line(self):
        """ A writer may have flushed only part of the last line. """
        for partial in ['2022-02-10 16:1', '2022-02-10 16:10:00.000 new ev',
                        '2022-']:
            self._write([self.OLD_LINE, self.NEW_LINE])
            self._write([partial], mode='a')
            self.assertEqual(len(self._search()), 2, partial)

    def test_live_host_lines_appended_between_searches(self):
        """ Lines appended after a first search are found by the next. """
        self._write([self.OLD_LINE, self.NEW_LINE])
        self.assertEqual(len(self._search()), 2)
        self._write(['2022-02-10 16:00:00.000 new event\n',
                     '2022-02-10 16:10:00.000 new event\n'], mode='a')
        self.assertEqual(len(self._search()), 4)

    def test_live_host_file_truncated_between_searches(self):
        """ A log truncated in place (e.g. copytruncate) is handled. """
        self._write([self.OLD_LINE, self.NEW_LINE])
        self.assertEqual(len(self._search()), 2)
        self._write([self.OLD_LINE])
        self.assertEqual(len(self._search()), 1)

    def test_live_host_file_growing_during_search(self):
        """ Searching a file that is being appended to does not fail. """
        self._write([self.OLD_LINE] * 50 + [self.NEW_LINE] * 5)
        stop = threading.Event()
        written = []

        def writer():
            i = 0
            while not stop.is_set():
                ts = f'2022-02-10 16:{i % 19:02d}:00.000 new event\n'
                with open(self.logfile, 'a', encoding='utf-8') as fd:
                    fd.write(ts)

                written.append(ts)
                i += 1
                time.sleep(0.001)

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            for _ in range(20):
                self.assertGreaterEqual(len(self._search()), 55)
        finally:
            stop.set()
            thread.join()

        self.assertGreater(len(written), 0)
        self.assertEqual(len(self._search()), 55 + len(written))

    def test_live_host_line_constraint_excludes_old_lines(self):
        """ The line constraint is applied on a live host. """
        # Logs are chronological so once the first in-window line is reached
        # all subsequent lines are searched.
        self._write([self.OLD_LINE] * 3 + [self.NEW_LINE] * 2)
        self.assertEqual(
            self._search(global_constraint=False, line_constraint=True),
            ['new 2022-02-10 15:00:00.000'] * 2)

    def test_live_host_line_constraint_all_lines_old(self):
        """ A live host file with only old lines yields no results. """
        self._write([self.OLD_LINE] * 3)
        self.assertEqual(
            self._search(global_constraint=False, line_constraint=True), [])

    def test_live_host_line_constraint_with_file_constraint(self):
        """ Line constraint still filters when the file one is skipped. """
        self._write([self.OLD_LINE, self.NEW_LINE])
        self.assertEqual(
            self._search(global_constraint=True, line_constraint=True),
            ['new 2022-02-10 15:00:00.000'])

    def test_live_host_line_constraint_lines_appended(self):
        """ Recent lines appended between searches are found, old are not. """
        self._write([self.OLD_LINE, self.NEW_LINE])
        self.assertEqual(
            len(self._search(global_constraint=False, line_constraint=True)),
            1)
        self._write(['2022-02-10 16:00:00.000 new event\n',
                     '2022-02-10 16:10:00.000 new event\n'], mode='a')
        results = self._search(global_constraint=False, line_constraint=True)
        self.assertEqual(len(results), 3)
        self.assertTrue(all(r.startswith('new ') for r in results))

    def test_live_host_line_constraint_old_then_recent_appended(self):
        """ Appended old lines are excluded until a recent line arrives. """
        self._write([self.OLD_LINE] * 2)
        self.assertEqual(
            self._search(global_constraint=False, line_constraint=True), [])
        self._write([self.OLD_LINE], mode='a')
        self.assertEqual(
            self._search(global_constraint=False, line_constraint=True), [])
        self._write([self.NEW_LINE], mode='a')
        self.assertEqual(
            self._search(global_constraint=False, line_constraint=True),
            ['new 2022-02-10 15:00:00.000'])

    def test_live_host_line_constraint_file_truncated(self):
        """ A file truncated in place only yields its remaining new lines. """
        self._write([self.OLD_LINE, self.NEW_LINE])
        self.assertEqual(
            len(self._search(global_constraint=False, line_constraint=True)),
            1)
        self._write([self.OLD_LINE, self.OLD_LINE])
        self.assertEqual(
            self._search(global_constraint=False, line_constraint=True), [])

    def _search_while_appending(self, initial, num_old_appended):
        """
        Repeatedly search with a line constraint while another thread appends
        to the file: first num_old_appended old lines then recent ones.

        @return: tuple of number of recent lines written and final results.
        """
        self._write(initial)
        stop = threading.Event()
        new_written = []

        def writer():
            i = 0
            while not stop.is_set():
                if i < num_old_appended:
                    line = self.OLD_LINE
                else:
                    line = f'2022-02-10 16:00:{i % 60:02d}.000 new event\n'
                    new_written.append(line)

                with open(self.logfile, 'a', encoding='utf-8') as fd:
                    fd.write(line)

                i += 1
                time.sleep(0.001)

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            searches = 0
            while (searches < 20 or len(new_written) < 5) and \
                    time.monotonic() < deadline:
                results = self._search(global_constraint=False,
                                       line_constraint=True)
                self.assertTrue(all(r.startswith('new ') for r in results),
                                results)
                searches += 1
                time.sleep(0.002)
        finally:
            stop.set()
            thread.join()

        return len(new_written), self._search(global_constraint=False,
                                              line_constraint=True)

    def test_live_host_line_constraint_recent_lines_growing_file(self):
        """ Old lines stay excluded and recent kept as a file grows. """
        num_new, results = self._search_while_appending(
            [self.OLD_LINE] * 50 + [self.NEW_LINE] * 5, 0)
        self.assertGreater(num_new, 0)
        self.assertEqual(len(results), 5 + num_new)
        self.assertTrue(all(r.startswith('new ') for r in results))

    def test_live_host_line_constraint_old_lines_growing_file(self):
        """ Old lines appended during searches are never returned. """
        num_new, results = self._search_while_appending(
            [self.OLD_LINE] * 50, 20)
        self.assertGreater(num_new, 0)
        self.assertEqual(len(results), num_new)
        self.assertTrue(all(r.startswith('new ') for r in results))
