import json
from unittest import mock

from hotsos.core.config import HotSOSConfig
from hotsos.core import host_helpers
from hotsos.core.host_helpers.cli.common import CmdOutput
from hotsos.core.plugins.storage import ceph
from hotsos.core.ycheck.common import GlobalSearcher
from hotsos.plugin_extensions.storage import (
    ceph_summary,
    ceph_event_checks,
)

from .. import utils

# pylint: disable=duplicate-code


CEPH_CONF_NO_BLUESTORE = """
[global]
[osd]
osd objectstore = filestore
osd journal size = 1024
filestore xattr use omap = true
"""

# Newer sosreport ps axo output includes a PSR (processor) column between
# PRI and ADDR so that threads can be mapped to the CPU they are running on.
# The etime lookup must not depend on a fixed column offset for the lstart
# field since its position shifts depending on whether PSR is present.
PS_AXO_FLAGS_PSR_OSD = (
    "F S   UID     PID    PPID    PGID     SID CLS PRI PSR ADDR    SZ "
    "WCHAN                                 STARTED TT           TIME CMD\n"
    "4 S 64045 1113152       1 1113152 1113152  TS  19   2    - 267116 "
    "futex_wait_queue_me Thu Feb 10 09:32:05 2022 ?        00:02:07 "
    "/usr/bin/ceph-osd -f --cluster ceph --id 0 --setuser ceph "
    "--setgroup ceph\n"
)


class StorageCephOSDTestsBase(utils.BaseTestCase):
    """ Custom test case that sets the storage plugin context. """
    def setUp(self):
        super().setUp()
        HotSOSConfig.plugin_name = 'storage'


class TestCephOSDChecks(StorageCephOSDTestsBase):
    """ Unit tests for Ceph osd checks. """
    @mock.patch.object(ceph.daemon, 'CLIHelper')
    def test_get_date_secs(self, mock_helper):
        """Test date conversion to epoch seconds."""
        mock_helper.return_value = mock.MagicMock()
        mock_helper.return_value.date.return_value = "1234\n"
        self.assertEqual(ceph.daemon.CephDaemonBase.get_date_secs(), 1234)

    def test_get_date_secs_from_timestamp(self):
        """Test date string to epoch seconds conversion."""
        date_string = "Thu Mar 25 10:55:05 MDT 2021"
        self.assertEqual(ceph.daemon.CephDaemonBase.get_date_secs(date_string),
                         1616691305)

    def test_get_date_secs_from_timestamp_w_tz(self):
        """Test date string with UTC timezone conversion."""
        date_string = "Thu Mar 25 10:55:05 UTC 2021"
        self.assertEqual(ceph.daemon.CephDaemonBase.get_date_secs(date_string),
                         1616669705)

    def test_release_name(self):
        """Test ceph release name detection."""
        release_name = ceph.common.CephChecks().release_name
        self.assertEqual(release_name, 'octopus')

    @mock.patch('hotsos.core.host_helpers.cli.catalog.DateFileCmd.format_date')
    def test_release_eol(self, mock_date):
        """Test release is detected as end-of-life."""
        # 2030-04-30
        mock_date.return_value = CmdOutput('1903748400')

        base = ceph.common.CephChecks()

        self.assertEqual(base.release_name, 'octopus')
        self.assertLessEqual(base.days_to_eol, 0)

    @mock.patch('hotsos.core.host_helpers.cli.catalog.DateFileCmd.format_date')
    def test_release_not_eol(self, mock_date):
        """Test release is not yet end-of-life."""
        # 2030-01-01
        mock_date.return_value = CmdOutput('1893466800')

        base = ceph.common.CephChecks()

        self.assertEqual(base.release_name, 'octopus')
        self.assertGreater(base.days_to_eol, 0)

    def test_bluestore_enabled(self):
        """Test bluestore is detected as enabled."""
        enabled = ceph.common.CephChecks().bluestore_enabled
        self.assertTrue(enabled)

    @utils.create_data_root({'etc/ceph/ceph.conf': CEPH_CONF_NO_BLUESTORE})
    def test_bluestore_not_enabled(self):
        """Test bluestore disabled with filestore config."""
        enabled = ceph.common.CephChecks().bluestore_enabled
        self.assertFalse(enabled)

    def test_daemon_osd_config(self):
        """Test OSD config attributes are accessible."""
        config = ceph.common.CephDaemonConfigShow(osd_id=0)
        with self.assertRaises(AttributeError):
            _ = config.foo

        self.assertEqual(config.bluefs_buffered_io, 'true')

    def test_daemon_osd_config_no_exist(self):
        """Test non-existent OSD config raises error."""
        config = ceph.common.CephDaemonConfigShow(osd_id=100)
        with self.assertRaises(AttributeError):
            _ = config.bluefs_buffered_io

    def test_daemon_osd_all_config(self):
        """Test aggregated config across all OSDs."""
        config = ceph.common.CephDaemonAllOSDsCommand('CephDaemonConfigShow')
        self.assertEqual(config.foo, [])
        self.assertEqual(config.bluefs_buffered_io, ['true'])

    def test_daemon_osd_perf_dump(self):
        """Test OSD perf dump values are accessible."""
        perf = ceph.common.CephDaemonPerfDump(osd_id=0)
        self.assertEqual(perf.bluefs.get('log_bytes'), 8388608)
        self.assertEqual(perf.bluefs.get('log_compactions'), 3)

    def test_daemon_osd_perf_dump_no_exist(self):
        """Test non-existent OSD perf dump returns empty."""
        perf = ceph.common.CephDaemonPerfDump(osd_id=100)
        self.assertEqual(perf.bluefs, {})

    @utils.create_data_root(
        {'sos_commands/ceph_osd/'
         'ceph_daemon_.var.snap.microceph.current.run.ceph-osd.0.'
         'asok_perf_dump': '{"bluefs": {"db_total_bytes": 1073741824}}'})
    def test_daemon_osd_perf_dump_microceph(self):
        """Test MicroCeph OSD perf dump values are accessible."""
        perf = ceph.common.CephDaemonPerfDump(osd_id=0)
        self.assertEqual(perf.bluefs.get('db_total_bytes'), 1073741824)

    def test_oversized_bluefs_log_no_issue(self):
        """Test no oversized bluefs log with healthy data."""
        checks = ceph.common.CephChecks()
        # default fake data has healthy bluefs counters
        self.assertEqual(checks.local_osds_with_oversized_bluefs_log, [])

    @utils.create_data_root(
        {'sos_commands/ceph_osd/ceph_daemon_osd.0_perf_dump': (
            '{"bluefs": {"log_bytes": 639122546688, '
            '"log_compactions": 0}}')},
        copy_from_original=[
            'sos_commands/ceph_osd/ceph-volume_lvm_list',
            'sos_commands/dpkg/dpkg_-l',
            'sos_commands/systemd/systemctl_list-units',
            'sos_commands/systemd/systemctl_list-unit-files'])
    def test_oversized_bluefs_log_detected(self):
        """Test oversized bluefs log is flagged."""
        checks = ceph.common.CephChecks()
        self.assertEqual(checks.local_osds_with_oversized_bluefs_log,
                         ['osd.0'])

    @utils.create_data_root(
        {'sos_commands/ceph_osd/ceph_daemon_osd.0_perf_dump': (
            '{"bluefs": {"log_bytes": 1073741824, '
            '"log_compactions": 0}}')},
        copy_from_original=[
            'sos_commands/ceph_osd/ceph-volume_lvm_list',
            'sos_commands/dpkg/dpkg_-l',
            'sos_commands/systemd/systemctl_list-units',
            'sos_commands/systemd/systemctl_list-unit-files'])
    def test_oversized_bluefs_log_under_limit(self):
        """Test bluefs log under threshold is not flagged."""
        # log_bytes (1 GiB) is well under the 50 GiB threshold
        checks = ceph.common.CephChecks()
        self.assertEqual(checks.local_osds_with_oversized_bluefs_log, [])

    @utils.create_data_root(
        {'sos_commands/ceph_mon/json_output/'
         'ceph_osd_df_tree_--format_json-pretty':
         '{"nodes": [{"id": 0, "name": "osd.0", "type": "osd"}]}'})
    def test_osd_devtype_no_device_class(self):
        """Test OSD devtype when the OSD has no device class."""
        self.assertIsNone(ceph.daemon.CephOSD(0).devtype)

    @utils.create_data_root(
        {'sos_commands/process/ps_axo_flags_state_uid_pid_ppid_pgid_sid_'
         'cls_pri_psr_addr_sz_wchan_20_lstart_tty_time_cmd':
         PS_AXO_FLAGS_PSR_OSD})
    def test_osd_etime_ps_axo_flags_psr_variant(self):
        """Test etime is correctly parsed from a ps axo row that includes
        the newer PSR column, so that the lstart timestamp is not located
        via a fixed column offset (which would break once PSR is added).
        """
        self.assertEqual(ceph.daemon.CephOSD(0).etime, '0d:6h:47m:12s')


class TestCephOSDSummary(StorageCephOSDTestsBase):
    """ Unit tests for Ceph osd summary. """
    def test_local_osd_ids(self):
        """Test local OSD IDs are reported."""
        inst = ceph_summary.CephSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertEqual(list(actual['local-osds'].keys()), [0])

    @utils.create_data_root(
        {'sos_commands/ceph_mon/json_output/'
         'ceph_osd_dump_--format_json-pretty':
         json.dumps({'osds': [{'osd': 0,
                               'uuid': '48858aa1-71a3-4f0e-95f3-a07d1d9a6749',
                               'up': 0, 'in': 1}]})},
        copy_from_original=['sos_commands/ceph_osd/ceph-volume_lvm_list'])
    def test_local_osd_up_from_osd_dump(self):
        """Test local OSD up state is taken from the OSD map."""
        inst = ceph_summary.CephSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertIs(actual['local-osds'][0]['up'], False)

    @utils.create_data_root(
        {'sos_commands/ceph_mon/json_output/'
         'ceph_osd_dump_--format_json-pretty':
         json.dumps({'osds': [{'osd': 0,
                               'uuid': '00000000-0000-0000-0000-000000000000',
                               'up': 1, 'in': 1}]})},
        copy_from_original=['sos_commands/ceph_osd/ceph-volume_lvm_list'])
    def test_local_osd_up_fsid_mismatch(self):
        """Test up state is omitted when the OSD map fsid differs."""
        inst = ceph_summary.CephSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertNotIn('up', actual['local-osds'][0])

    def test_local_osd_info(self):
        """Test local OSD details include dev and fsid."""
        fsid = "48858aa1-71a3-4f0e-95f3-a07d1d9a6749"
        expected = {0: {
                    'dev': f'/dev/mapper/crypt-{fsid}',
                    'fsid': fsid,
                    'etime': '0d:6h:47m:12s',
                    'rss': '317M'}}
        inst = ceph_summary.CephSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertEqual(actual["local-osds"], expected)

    def test_service_info(self):
        """Test OSD service and release summary."""
        svc_info = {'systemd': {'enabled': [
                                    'ceph-crash',
                                    'ceph-osd',
                                    'rbdmap'],
                                'disabled': [
                                    'ceph-mds',
                                    'ceph-mgr',
                                    'ceph-mon',
                                    'ceph-radosgw'],
                                'generated': ['radosgw']},
                    'ps': ['ceph-crash (1)', 'ceph-osd (1)']}
        release_info = {'name': 'octopus', 'days-to-eol': 3000}
        inst = ceph_summary.CephSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertEqual(actual['services'], svc_info)
        self.assertEqual(actual['release'], release_info)

    def test_network_info(self):
        """Test OSD network binding information."""
        expected = {'cluster': {
                        'br-ens3': {
                            'addresses': ['10.0.0.128'],
                            'hwaddr': '22:c2:7b:1c:12:1b',
                            'mtu': 1500,
                            'state': 'UP',
                            'speed': 'unknown'}},
                    'public': {
                        'br-ens3': {
                            'addresses': ['10.0.0.128'],
                            'hwaddr': '22:c2:7b:1c:12:1b',
                            'mtu': 1500,
                            'state': 'UP',
                            'speed': 'unknown'}}
                    }
        inst = ceph_summary.CephSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertEqual(actual['network'], expected)

    @mock.patch.object(host_helpers.packaging, 'CLIHelper')
    def test_service_info_unavailable(self, mock_helper):
        """Test summary without package or process data."""
        mock_helper.return_value = mock.MagicMock()
        mock_helper.return_value.ps.return_value = []
        mock_helper.return_value.dpkg_l.return_value = []
        inst = ceph_summary.CephSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertFalse('release' in actual)

    def test_package_info(self):
        """Test ceph dpkg package listing."""
        inst = ceph_summary.CephSummary()
        actual = self.part_output_to_actual(inst.output)
        expected = ['ceph 15.2.14-0ubuntu0.20.04.2',
                    'ceph-base 15.2.14-0ubuntu0.20.04.2',
                    'ceph-common 15.2.14-0ubuntu0.20.04.2',
                    'ceph-mds 15.2.14-0ubuntu0.20.04.2',
                    'ceph-mgr 15.2.14-0ubuntu0.20.04.2',
                    'ceph-mgr-modules-core 15.2.14-0ubuntu0.20.04.2',
                    'ceph-mon 15.2.14-0ubuntu0.20.04.2',
                    'ceph-osd 15.2.14-0ubuntu0.20.04.2',
                    'python3-ceph-argparse 15.2.14-0ubuntu0.20.04.2',
                    'python3-ceph-common 15.2.14-0ubuntu0.20.04.2',
                    'python3-cephfs 15.2.14-0ubuntu0.20.04.2',
                    'python3-rados 15.2.14-0ubuntu0.20.04.2',
                    'python3-rbd 15.2.14-0ubuntu0.20.04.2',
                    'radosgw 15.2.14-0ubuntu0.20.04.2']
        self.assertEqual(actual["dpkg"], expected)

    def test_ceph_daemon_interfaces(self):
        """Test ceph bind interface details."""
        expected = {'cluster': {'br-ens3': {'addresses': ['10.0.0.128'],
                                            'hwaddr': '22:c2:7b:1c:12:1b',
                                            'mtu': 1500,
                                            'state': 'UP',
                                            'speed': 'unknown'}},
                    'public': {'br-ens3': {'addresses': ['10.0.0.128'],
                                           'hwaddr': '22:c2:7b:1c:12:1b',
                                           'mtu': 1500,
                                           'state': 'UP',
                                           'speed': 'unknown'}}}
        ports = ceph.common.CephChecks().bind_interfaces
        _ports = {}
        for config, port in ports.items():
            _ports.update({config: port.to_dict()})

        self.assertEqual(_ports, expected)


class TestCephOSDEvents(StorageCephOSDTestsBase):
    """ Unit tests for Ceph osd event checks. """
    @mock.patch('hotsos.core.ycheck.engine.YDefsLoader._is_def',
                new=utils.is_def_filter('osd/osdlogs.yaml',
                                        'events/storage/ceph'))
    @mock.patch('hotsos.core.search.CLIHelper')
    def test_ceph_daemon_log_checker(self, mock_cli):
        """Test OSD log event patterns are detected."""
        mock_cli.return_value = mock.MagicMock()
        # ensure log file contents are within allowed timeframe ("since")
        mock_cli.return_value.date.return_value = "2021-01-01 00:00:00"
        result = {'crc-err-bluestore': {'2021-02-12': 5, '2021-02-13': 1},
                  'crc-err-rocksdb': {'2021-02-12': 7}}

        with GlobalSearcher() as global_searcher:
            inst = ceph_event_checks.CephEventHandler(global_searcher)
            actual = self.part_output_to_actual(inst.output)
            for key, value in result.items():
                self.assertEqual(actual[key], value)

    @utils.create_data_root(
        {'var/log/ceph/ceph-osd.0.log': (
            '2022-02-10T16:20:23.226+0000 7fc33ca06700  0 '
            'bluestore(/var/lib/ceph/osd/ceph-0) log_latency slow operation '
            'observed for submit_transact, latency = 6.402924154s\n'
            '2022-02-10T16:20:23.310+0000 7fc34e229700  0 '
            'bluestore(/var/lib/ceph/osd/ceph-0) log_latency_fn slow '
            'operation observed for _txc_committed_kv, latency = '
            '6.485089964s, txc = 0x55d96303af00\n'
            '2022-02-10T16:20:31.998+0000 7fc33ea0a700  0 '
            'bluestore(/var/lib/ceph/osd/ceph-0) log_latency slow operation '
            'observed for submit_transact, latency = 5.894541264s\n')})
    @mock.patch('hotsos.core.ycheck.engine.YDefsLoader._is_def',
                new=utils.is_def_filter('osd/osdlogs.yaml',
                                        'events/storage/ceph'))
    @mock.patch('hotsos.core.search.CLIHelper')
    def test_ceph_daemon_osd_latency(self, mock_cli):
        """Test detection of slow bluestore operations in osd logs."""
        mock_cli.return_value = mock.MagicMock()
        mock_cli.return_value.date.return_value = "2021-01-01 00:00:00"
        result = {'osd-latency': {'osd.0': {'2022-02-10': 3}}}

        with GlobalSearcher() as global_searcher:
            inst = ceph_event_checks.CephEventHandler(global_searcher)
            actual = self.part_output_to_actual(inst.output)
            for key, value in result.items():
                self.assertEqual(actual[key], value)


@utils.load_templated_tests('scenarios/storage/ceph/ceph-osd')
class TestCephOSDScenarios(StorageCephOSDTestsBase):
    """
    Scenario tests can be written using YAML templates that are auto-loaded
    into this test runner. This is the recommended way to write tests for
    scenarios. It is however still possible to write the tests in Python if
    required. See https://hotsos.readthedocs.io/en/latest/contrib/testing.html
    for more information.
    """
