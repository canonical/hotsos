import os

from hotsos.core.config import HotSOSConfig
from hotsos.core.host_helpers import config as host_config

from .. import utils

DUMMY_CONFIG = """
[a-section]
a-key = 1023
b-key = 10-23
c-key = 2-8,10-31
"""

# This has a key with no value ("no-value-key") which is not accepted by
# the strict parser used by default but is accepted when the fallback
# retries with allow_no_value=True.
NOVALUE_CONFIG = """
[a-section]
no-value-key
a-key = 1023
"""

# This is malformed in a way that cannot be recovered from even with the
# allow_no_value=True fallback (missing section header).
UNRECOVERABLE_CONFIG = """
a-key = 1023
"""


class TestConfigHelper(utils.BaseTestCase):
    """ Unit tests for config helper """
    @utils.create_data_root({'test.conf': DUMMY_CONFIG})
    def test_iniconfig_base(self):
        """Test INI config key lookup and list expansion."""
        conf = os.path.join(HotSOSConfig.data_root, 'test.conf')
        cfg = host_config.IniConfigBase(conf)
        self.assertTrue(cfg.exists)
        self.assertEqual(cfg.get('a-key'), '1023')
        self.assertEqual(cfg.get('a-key', section='a-section'), '1023')
        self.assertIsNone(cfg.get('a-key', section='missing-section'))
        self.assertEqual(cfg.get('a-key', expand_to_list=True), [1023])

        expanded = cfg.get('b-key', expand_to_list=True)
        self.assertEqual(expanded, list(range(10, 24)))
        self.assertEqual(cfg.squash_int_range(expanded), '10-23')

        expanded = cfg.get('c-key', expand_to_list=True)
        self.assertEqual(expanded, list(range(2, 9)) + list(range(10, 32)))
        self.assertEqual(cfg.squash_int_range(expanded), '2-8,10-31')

    @utils.create_data_root({'test.conf': NOVALUE_CONFIG})
    def test_iniconfig_load_fallback_recovers(self):
        """Test that a config file containing a key with no value is
        recovered by retrying the load with allow_no_value=True."""
        conf = os.path.join(HotSOSConfig.data_root, 'test.conf')
        cfg = host_config.IniConfigBase(conf)
        self.assertIsNotNone(cfg.config)
        self.assertEqual(cfg.get('a-key'), '1023')
        self.assertIsNone(cfg.get('no-value-key'))

    @utils.create_data_root({'test.conf': UNRECOVERABLE_CONFIG})
    def test_iniconfig_load_fallback_fails(self):
        """Test that a config file that is malformed in a way that cannot
        be recovered from (even with allow_no_value=True) results in
        self.config being set to None."""
        conf = os.path.join(HotSOSConfig.data_root, 'test.conf')
        cfg = host_config.IniConfigBase(conf)
        self.assertIsNone(cfg.config)
        self.assertIsNone(cfg.get('a-key'))

    @utils.create_data_root({'test.conf': DUMMY_CONFIG})
    def test_squash_int_range(self):
        """Test integer list to range string conversion."""
        self.assertEqual(host_config.ConfigBase.squash_int_range([]), '')
        expanded = list(range(2, 9))
        self.assertEqual(host_config.ConfigBase.squash_int_range(expanded),
                         '2-8')
        expanded = list(range(2, 9)) + list(range(10, 32))
        self.assertEqual(host_config.ConfigBase.squash_int_range(expanded),
                         '2-8,10-31')
        expanded = list(range(2, 9)) + [10] + list(range(12, 32))
        self.assertEqual(host_config.ConfigBase.squash_int_range(expanded),
                         '2-8,10,12-31')
