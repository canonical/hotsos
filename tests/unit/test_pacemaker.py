import os

from hotsos.core.config import HotSOSConfig
from hotsos.core.plugins.pacemaker import PacemakerBase
from hotsos.plugin_extensions.pacemaker import summary
from tests.unit import utils


class TestPacemakerBase(utils.BaseTestCase):
    """ Custom base testcase that sets pacemaker plugin context. """
    def setUp(self, *args, **kwargs):
        super().setUp(*args, **kwargs)
        HotSOSConfig.plugin_name = 'pacemaker'
        HotSOSConfig.data_root = os.path.join(utils.TESTS_DIR,
                                              'fake_data_root/vault')


class TestPacemakerSummary(TestPacemakerBase):
    """ Unit tests for pacemaker summary """
    def test_dpkg(self):
        """Test pacemaker dpkg package list output."""
        expected = ['corosync 3.0.3-2ubuntu2.1',
                    'crmsh 4.2.0-2ubuntu1',
                    'pacemaker 2.0.3-3ubuntu4.3',
                    'pacemaker-cli-utils 2.0.3-3ubuntu4.3',
                    'pacemaker-common 2.0.3-3ubuntu4.3',
                    'pacemaker-resource-agents 2.0.3-3ubuntu4.3']
        inst = summary.PacemakerSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertEqual(actual["dpkg"], expected)

    def test_services(self):
        """Test pacemaker services output."""
        expected = {'ps': ['corosync (1)', 'pacemakerd (1)'],
                    'systemd': {
            'enabled': [
                'corosync',
                'pacemaker']
        }}
        inst = summary.PacemakerSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertEqual(actual["services"], expected)

    def test_offline_nodes(self):
        """Test pacemaker offline nodes detection."""
        expected = ['node1']
        inst = summary.PacemakerSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertEqual(actual["nodes"]["offline"], expected)

    def test_online_nodes(self):
        """Test pacemaker online nodes detection."""
        expected = ['juju-04f1e3-0-lxd-5',
                    'juju-04f1e3-1-lxd-6',
                    'juju-04f1e3-2-lxd-6']
        inst = summary.PacemakerSummary()
        actual = self.part_output_to_actual(inst.output)
        self.assertEqual(actual["nodes"]["online"], expected)

    def test_failed_fencing_actions_none(self):
        """Test no failed fencing actions are reported by default."""
        self.assertEqual(PacemakerBase().failed_fencing_actions, [])

    @utils.create_data_root(
        {'sos_commands/pacemaker/crm_status': """
Node List:
  * Online: [ juju-04f1e3-0-lxd-5 ]

Failed Fencing Actions:
  * reboot of node1 failed: delegate=juju-04f1e3-0-lxd-5, \
client=pacemaker-controld.2112, origin=juju-04f1e3-0-lxd-5, \
last-failed='Thu Feb 10 09:00:00 2022'
  * off of node2 failed: delegate=juju-04f1e3-0-lxd-5, \
client=pacemaker-controld.2112, origin=juju-04f1e3-0-lxd-5, \
last-failed='Thu Feb 10 09:05:00 2022'
"""})
    def test_failed_fencing_actions_detected(self):
        """Test detection of failed fencing actions for multiple nodes."""
        self.assertEqual(PacemakerBase().failed_fencing_actions,
                         ['node1', 'node2'])


@utils.load_templated_tests('scenarios/pacemaker')
class TestPacemakerScenarios(TestPacemakerBase):
    """
    Scenario tests can be written using YAML templates that are auto-loaded
    into this test runner. This is the recommended way to write tests for
    scenarios. It is however still possible to write the tests in Python if
    required. See https://hotsos.readthedocs.io/en/latest/contrib/testing.html
    for more information.
    """
