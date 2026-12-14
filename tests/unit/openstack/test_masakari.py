import os

from hotsos.core.config import HotSOSConfig
from hotsos.core.plugins.openstack.masakari import MasakariProcessMonitorHelper
from tests.unit import utils

PROCESS_LIST_VALID = """
- process_name: /usr/bin/nova-compute
  start_command: systemctl start nova-compute
  restart_command: systemctl restart nova-compute
  run_as_root: true
"""


class TestMasakariProcessMonitorHelper(utils.BaseTestCase):
    """ Tests for MasakariProcessMonitorHelper. """

    @utils.create_data_root({})
    def test_process_list_path_default(self):
        """ Default path is used when process_list_path is not set. """
        helper = MasakariProcessMonitorHelper()
        self.assertEqual(helper.process_list_path,
                         '/etc/masakarimonitors/process_list.yaml')

    @utils.create_data_root(
        {'etc/masakarimonitors/masakarimonitors.conf':
         '[process]\nprocess_list_path = /var/lib/masakari/list.yaml\n'})
    def test_process_list_path_custom(self):
        """ A configured process_list_path overrides the default. """
        helper = MasakariProcessMonitorHelper()
        self.assertEqual(helper.process_list_path,
                         '/var/lib/masakari/list.yaml')

    @utils.create_data_root(
        {'etc/masakarimonitors/masakarimonitors.conf':
         '[process]\nprocess_list_path = /../../etc/passwd\n'})
    def test_process_list_path_traversal_confined(self):
        """ ".." components must not escape the data root. """
        helper = MasakariProcessMonitorHelper()
        self.assertEqual(helper.process_list_path, '/etc/passwd')

    @utils.create_data_root(
        {'etc/masakarimonitors/masakarimonitors.conf':
         '[process]\nprocess_list_path = ../../../etc/passwd\n'})
    def test_process_list_relative_path_traversal_confined(self):
        """ Relative ".." components must not escape the data root. """
        helper = MasakariProcessMonitorHelper()
        self.assertEqual(helper.process_list_path, '/etc/passwd')

    @utils.create_data_root(
        {'etc/masakarimonitors/process_list.yaml': PROCESS_LIST_VALID})
    def test_process_list_unreadable_returns_none(self):
        """
        An existing but unreadable process_list.yaml (e.g. a permissions
        problem) must not raise and should be treated the same as a missing
        file i.e. result in process_list_is_valid returning False.
        """
        path = os.path.join(HotSOSConfig.data_root,
                            'etc/masakarimonitors/process_list.yaml')
        os.chmod(path, 0o000)
        try:
            helper = MasakariProcessMonitorHelper()
            self.assertIsNone(helper.process_list)
            self.assertFalse(helper.process_list_is_valid)
            self.assertFalse(helper.monitors_nova_compute)
        finally:
            os.chmod(path, 0o644)
