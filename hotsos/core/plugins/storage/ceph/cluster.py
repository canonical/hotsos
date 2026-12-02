import logging
import re
from functools import cached_property

from hotsos.core.host_helpers import (
    CLIHelper,
    CLIHelperFile,
)
from hotsos.core.search import (
    FileSearcher,
    SequenceSearchDef,
    SearchDef
)
from hotsos.core.plugins.storage.ceph.crushmap import CephCrushMap
from hotsos.core.plugins.storage.ceph.daemon import (
    CephMon,
    CephOSD,
)
from hotsos.core.utils import sorted_dict

log = logging.getLogger()

# Percentage by which OSD sizes within a device class may differ
# before we consider them "mixed".
OSD_MIXED_SIZE_THRESHOLD_PERCENT = 10


class CephCluster():  # pylint: disable=too-many-public-methods
    """
    Provides an interface to a Ceph cluster.

    NOTE: we disable the too-many-public-methods pylint warning because by
          nature this is going to have a large number of public methods.
    """
    OSD_META_LIMIT_PERCENT = 5
    # Ceph defaults for PG overdose protection
    MON_MAX_PG_PER_OSD_DEFAULT = 250
    OSD_MAX_PG_PER_OSD_HARD_RATIO_DEFAULT = 3.0
    # Fraction of the hard limit at which we warn
    OSD_PG_MAX_LIMIT_FRACTION = 2.0 / 3.0
    # min cluster utilisation required to trigger this warning
    OSD_PG_OPTIMAL_MIN_UTIL = 10
    OSD_PG_OPTIMAL_NUM_MAX = 200
    OSD_PG_OPTIMAL_NUM_MIN = 50
    OSD_DISCREPANCY_ALLOWED = 5
    # If a pool's utilisation is below this value, we consider it "empty"
    POOL_EMPTY_THRESHOLD = 2

    def __init__(self):
        self.crush_map = CephCrushMap()

    @cached_property
    def ceph_config_dump(self):
        """ Return decoded JSON from ceph config dump. """
        return CLIHelper().ceph_config_dump_json_decoded() or []

    @cached_property
    def _osd_daemon_config(self):
        """
        Try to get daemon config from any local OSD. Returns a dict of config
        values or empty dict if unavailable.
        """
        cli = CLIHelper()
        for osd in self.osds:
            config = cli.ceph_daemon_osd_config_show(osd_id=osd.id)
            if config:
                return config

        return {}

    @cached_property
    def osd_pg_max_limit(self):
        """
        Compute the PG-per-OSD warning threshold dynamically based on the
        configured mon_max_pg_per_osd and osd_max_pg_per_osd_hard_ratio.

        The hard limit (at which Ceph refuses to create PGs) is:
            mon_max_pg_per_osd * osd_max_pg_per_osd_hard_ratio

        We warn at 2/3 of the hard limit to give operators time to act.
        """
        config = self._osd_daemon_config
        try:
            mon_max = int(config.get('mon_max_pg_per_osd',
                                     self.MON_MAX_PG_PER_OSD_DEFAULT))
        except (TypeError, ValueError):
            mon_max = self.MON_MAX_PG_PER_OSD_DEFAULT

        try:
            hard_ratio = float(config.get(
                'osd_max_pg_per_osd_hard_ratio',
                self.OSD_MAX_PG_PER_OSD_HARD_RATIO_DEFAULT))
        except (TypeError, ValueError):
            hard_ratio = self.OSD_MAX_PG_PER_OSD_HARD_RATIO_DEFAULT

        hard_limit = mon_max * hard_ratio
        limit = int(hard_limit * self.OSD_PG_MAX_LIMIT_FRACTION)
        log.debug("OSD PG max limit computed as %d (mon_max_pg_per_osd=%d, "
                  "osd_max_pg_per_osd_hard_ratio=%.2f, hard_limit=%d)",
                  limit, mon_max, hard_ratio, int(hard_limit))
        return limit

    @cached_property
    def _ceph_status(self):
        """ Decoded 'ceph status' output, looked up once per instance. """
        return CLIHelper().ceph_status_json_decoded()

    @cached_property
    def health_status(self):
        """ Return the cluster health status string. """
        status = self._ceph_status
        if status and 'health' in status:
            return status['health']['status']

        return None

    @cached_property
    def status_health_checks(self):
        """
        Return health checks from 'ceph status', the same snapshot as
        health_status. 'ceph health detail' is used only when 'ceph status'
        has no health section, so the two snapshots are never mixed.
        """
        status = self._ceph_status
        if status and 'health' in status:
            return status['health'].get('checks', {})

        return self.health_checks

    @cached_property
    def health_checks(self):
        """Return collected health checks, including muted checks."""
        detail = CLIHelper().ceph_health_detail_json_decoded()
        if not detail:
            return {}

        return detail.get('checks', {})

    @cached_property
    def health_checks_unmuted(self):
        """
        Return list of health check codes from 'ceph health detail' that are
        not muted. Muted checks are still listed by ceph but do not affect
        the overall health status.
        """
        return sorted(code for code, check in self.health_checks.items()
                      if not check.get('muted', False))

    @cached_property
    def _mon_dump(self):
        return CLIHelper().ceph_mon_dump_json_decoded() or {}

    @cached_property
    def _osd_dump(self):
        return CLIHelper().ceph_osd_dump_json_decoded() or {}

    @cached_property
    def pg_dump(self):
        """ Return decoded JSON from ceph pg dump. """
        return CLIHelper().ceph_pg_dump_json_decoded() or {}

    @cached_property
    def _ceph_mgr_module_ls(self):
        return CLIHelper().ceph_mgr_module_ls() or {}

    @cached_property
    def mons(self):
        """ Return a list of CephMon objects for the cluster. """
        _mons = []
        for mon in self._mon_dump.get('mons', {}):
            _mons.append(CephMon(mon['name']))

        return _mons

    @cached_property
    def mgr_modules(self):
        """
        Returns a list of modules that are enabled. This includes both
        the 'always on' as well as modules enabled explicitly.
        """
        if not self._ceph_mgr_module_ls:
            return []

        _modules = []
        for category in ['always_on_modules', 'enabled_modules']:
            if self._ceph_mgr_module_ls[category]:
                _modules += self._ceph_mgr_module_ls[category]

        return _modules

    @cached_property
    def osd_df_tree(self):
        """ Return decoded JSON from ceph osd df tree. """
        return CLIHelper().ceph_osd_df_tree_json_decoded() or {}

    @cached_property
    def ceph_df(self):
        """ Return decoded JSON from ceph df. """
        return CLIHelper().ceph_df_json_decoded() or {}

    @cached_property
    def osd_map_entries(self):
        """ Return OSD map entries from 'ceph osd dump' keyed by OSD id. """
        return {osd['osd']: osd for osd in self._osd_dump.get('osds', [])}

    @cached_property
    def osds(self):
        """ Returns a list of CephOSD objects for all osds in the cluster. """
        _osds = []
        for osd in self._osd_dump.get('osds', {}):
            _osds.append(CephOSD(osd['osd'], osd['uuid'], dump=osd))

        return _osds

    @cached_property
    def nearfull_ratio(self):
        """Return the cluster nearfull ratio from ``ceph report``.

        Returns the value if available, otherwise ``None``.
        """
        report = self.crush_map.ceph_report
        if not report:
            return None

        val = None
        if 'osdmap' in report:
            val = report['osdmap'].get('nearfull_ratio')
        if val is None:
            val = report.get('nearfull_ratio')

        try:
            return round(val, 2) if val is not None else None
        except (TypeError, ValueError):
            return None

    @cached_property
    def backfillfull_ratio(self):
        """Return the cluster backfillfull ratio from ``ceph report``.

        Returns the value if available, otherwise ``None``.
        """
        report = self.crush_map.ceph_report
        if not report:
            return None

        val = None
        if 'osdmap' in report:
            val = report['osdmap'].get('backfillfull_ratio')
        if val is None:
            val = report.get('backfillfull_ratio')

        try:
            return round(val, 2) if val is not None else None
        except (TypeError, ValueError):
            return None

    @cached_property
    def full_ratio(self):
        """Return the cluster full ratio from ``ceph report``.

        Returns the value if available, otherwise ``None``.
        """
        report = self.crush_map.ceph_report
        if not report:
            return None

        val = None
        if 'osdmap' in report:
            val = report['osdmap'].get('full_ratio')
        if val is None:
            val = report.get('full_ratio')

        try:
            return round(val, 2) if val is not None else None
        except (TypeError, ValueError):
            return None

    @cached_property
    def cluster_osds_without_v2_messenger_protocol(self):
        """ Return list of OSD ids still using v1 messenger. """
        v1_osds = []
        for osd in self.osds:
            for key, val in osd.dump.items():
                if key.endswith('_addrs'):
                    vers = [info['type'] for info in val.get('addrvec', [])]
                    if 'v2' not in vers:
                        v1_osds.append(osd.id)

        return v1_osds

    @staticmethod
    def _get_version_info(daemon_type=None):
        """
        Returns a dict of ceph versions info for the provided daemon type. If
        no daemon type provided, version info is collected for all types and
        the resulting dict is keyed by daemon type otherwise it is keyed by
        version (and only versions for that daemon type.)
        """
        versions = {}
        s = FileSearcher()
        body = SearchDef(r"\s+\"ceph version (\S+) .+ (\S+) "
                         r"\([^)]+\)\":\s+(\d+),?$")
        if daemon_type is None:
            # all/any - start matches any so no seq ending needed
            sd = SequenceSearchDef(start=SearchDef(r"^\s+\"(\S+)\":\s+{"),
                                   body=body, tag='versions')
        else:
            start = SearchDef(rf"^\s+\"({daemon_type})\":\s+{{")
            sd = SequenceSearchDef(start=start, body=body,
                                   end=SearchDef(r"^\s+\"\S+\":\s+{"),
                                   tag='versions')

        with CLIHelperFile() as cli:
            s.add(sd, path=cli.ceph_versions())
            for section in s.run().find_sequence_sections(sd).values():
                _versions = {}
                for result in section:
                    if result.tag == sd.start_tag:
                        _daemon_type = result.get(1)
                        versions[_daemon_type] = _versions
                    elif result.tag == sd.body_tag:
                        version = result.get(1)
                        rname = result.get(2)
                        amount = result.get(3)
                        _versions[version] = {'release_name': rname,
                                              'count': int(amount)}

        # If specific daemon_type provided only return version for that type
        # otherwise all.
        if daemon_type is not None:
            versions = versions.get(daemon_type)

        return versions

    def daemon_versions(self, daemon_type=None):
        """
        Returns a dict of versions of daemon type associated with the
        number of each that is running. Ideally this would only return a single
        version showing that all daemons are in sync but sometimes e.g.
        during an upgrade this may not be the case.
        """
        _versions = {}
        version_info = self._get_version_info(daemon_type)
        if version_info:
            if daemon_type:
                for ver, info in version_info.items():
                    _versions[ver] = info['count']
            else:
                for daemon, _version_info in version_info.items():
                    for ver, info in _version_info.items():
                        if daemon not in _versions:
                            _versions[daemon] = {}

                        _versions[daemon][ver] = info['count']

        return _versions

    def daemon_release_names(self, daemon_type=None):
        """
        Same as versions property but with release names instead of versions.
        """
        _releases = {}
        version_info = self._get_version_info(daemon_type)
        if version_info:
            if daemon_type:
                for info in version_info.values():
                    rname = info['release_name']
                    if rname in _releases:
                        _releases[rname] += info['count']
                    else:
                        _releases[rname] = info['count']
            else:
                for daemon, _version_info in version_info.items():
                    for info in _version_info.values():
                        if daemon not in _releases:
                            _releases[daemon] = {}

                        rname = info['release_name']
                        if rname in _releases:
                            _releases[daemon][rname] += info['count']
                        else:
                            _releases[daemon][rname] = info['count']

        return _releases

    @cached_property
    def osd_release_names(self):
        """
        Same as versions property but with release names instead of versions.
        """
        return self.daemon_release_names('osd')

    @cached_property
    def require_osd_release(self):
        """ Return the require_osd_release value from osd dump. """
        return self._osd_dump.get('require_osd_release')

    @cached_property
    def osd_daemon_release_names_match_required(self):
        """
        Does the cluster have require_osd_release set to a specific release
        name and if so, do all osds match that release name.
        """
        required_rname = self.require_osd_release
        if not required_rname:
            return True

        rnames = set(self.daemon_release_names('osd').keys())
        return len(rnames) == 1 and required_rname in rnames

    @cached_property
    def laggy_pgs(self):
        """ Return PGs in laggy or wait states. """
        if not self.pg_dump:
            return []

        laggy_pgs = []
        # The states we consider problematic for network related issues
        laggy_like_states = ['laggy', 'wait']
        for pg in self.pg_dump['pg_map']['pg_stats']:
            if any(x in pg['state'].split('+') for x in laggy_like_states):
                laggy_pgs.append(pg)

        return laggy_pgs

    def pool_id_to_name(self, pool_id):
        """ Translate a numeric pool id to its pool name. """
        if not self._osd_dump:
            return None

        pools = self._osd_dump.get('pools', [])
        for pool in pools:
            if pool['pool'] == int(pool_id):
                return pool['pool_name']

        return None

    @cached_property
    def large_omap_pgs(self):
        """ Return dict of PGs flagged with large omap objects. """
        _large_omap_pgs = {}
        if not self.pg_dump:
            return _large_omap_pgs

        for pg in self.pg_dump['pg_map']['pg_stats']:
            if pg['stat_sum']['num_large_omap_objects'] > 0:
                pg_id = pg['pgid']
                pg_pool_id = pg_id.partition('.')[0]
                _large_omap_pgs[pg['pgid']] = {
                    'pool': self.pool_id_to_name(pg_pool_id),
                    'last_scrub_stamp': pg['last_scrub_stamp'],
                    'last_deep_scrub_stamp': pg['last_deep_scrub_stamp']
                }

        return _large_omap_pgs

    @cached_property
    def large_omap_pgs_str(self):
        """ Return comma-separated PG ids with large omap. """
        if not self.large_omap_pgs:
            return None

        return ', '.join(self.large_omap_pgs.keys())

    @cached_property
    def bluefs_oversized_metadata_osds(self):
        """ Return OSDs where BlueFS metadata exceeds threshold. """
        _bad_meta_osds = []
        if not self.osd_df_tree:
            return _bad_meta_osds

        for device in self.osd_df_tree['nodes']:
            if device['id'] >= 0:
                meta_kb = device['kb_used_meta']
                # Util under under 2G are ignored (treated as non-issue).
                # See #434 for relevant info.
                if meta_kb < (2 * 1024 * 1024):
                    continue
                total_kb = device['kb_used']
                if meta_kb > (self.OSD_META_LIMIT_PERCENT / 100.0 * total_kb):
                    _bad_meta_osds.append(device['name'])

        return sorted(_bad_meta_osds)

    @cached_property
    def cluster_has_non_empty_pools(self):
        """
        Although we say "non-empty", we don't actually expect pools to have
        0% utilisation in practice because:
          - there may test pools after a fresh deployment done by FE/users
          - device_health_metrics pool created automatically
        So we consider that pools empty if the usage is below a threshold.
        """
        if not self.ceph_df:
            return False

        for pool in self.ceph_df['pools']:
            if pool['stats']['percent_used'] > \
                    self.POOL_EMPTY_THRESHOLD / 100.0:
                return True
        return False

    @cached_property
    def pools_with_size_equal_min_size(self):
        """
        Returns a list of pool names where size == min_size. This is a risky
        configuration because it means the pool cannot tolerate any OSD
        failures without becoming unavailable.
        """
        bad_pools = []
        ceph_report = self.crush_map.ceph_report
        if not ceph_report:
            return bad_pools

        pools = ceph_report.get('osdmap', {}).get('pools', [])
        for pool in pools:
            size = pool.get('size', 0)
            min_size = pool.get('min_size', 0)
            if 0 < size <= min_size:
                bad_pools.append(pool['pool_name'])

        return bad_pools

    @staticmethod
    def version_as_a_tuple(ver):
        """
        Converts dotted version strings to a tuple so that they can be
        compared with standard operators.

        For example 1.2.3 becomes (1, 2, 3).
        """
        return tuple(map(int, (ver.split("."))))

    def ceph_daemon_versions_unique(self, exclude_daemons=None):
        """
        Returns dict of unique daemon versions from the Cluster. In an ideal
        world all versions would be the same but it is common for them to get
        out of sync as components are upgraded asynchronously.
        """
        versions = self.daemon_versions()
        if not versions:
            return {}

        unique_versions = {}
        for daemon_type, count in versions.items():
            # skip the catchall
            if daemon_type == 'overall':
                continue

            if exclude_daemons:
                if daemon_type in exclude_daemons:
                    continue

            unique_versions[daemon_type] = sorted(
                list(set(count)))

        return unique_versions

    @cached_property
    def ceph_versions_aligned(self):
        """ Return True if all daemon types run the same version. """
        versions = self.ceph_daemon_versions_unique()
        if not versions:
            return True

        gloval_vers = set()
        for vers in versions.values():
            if len(vers) > 1:
                return False

            gloval_vers.add(vers[0])

        return len(gloval_vers) == 1

    @cached_property
    def mon_versions_aligned_with_cluster(self):
        """
        While it is not critical to have minor version mismatches across
        daemons in the cluster, it is required for the Ceph mons to always
        be >= to the rest of the cluster. This returns True if the requirement
        is met otherwise False.
        """
        non_mon = self.ceph_daemon_versions_unique(exclude_daemons='mon')
        mon_versions = self.daemon_versions('mon')
        if not non_mon or not mon_versions:
            return True

        mon_top = sorted(mon_versions.keys(),
                         key=self.version_as_a_tuple)[0]
        for vers in non_mon.values():
            cl_top = sorted(vers, key=self.version_as_a_tuple)[0]
            if cl_top > mon_top:
                return False

        return True

    @cached_property
    def osdmaps_count(self):
        """ Return the number of pinned OSD maps in the cluster. """
        report = CLIHelper().ceph_report_json_decoded()
        if not report:
            return 0

        try:
            return len(report['osdmap_manifest']['pinned_maps'])
        except (ValueError, KeyError):
            return 0

    @cached_property
    def osds_pgs(self):
        """ Return dict mapping each OSD name to its PG count. """
        _osds_pgs = {}
        if not self.osd_df_tree:
            return _osds_pgs

        for device in self.osd_df_tree['nodes']:
            if device['id'] >= 0:
                _osds_pgs[device['name']] = device['pgs']

        return _osds_pgs

    @cached_property
    def osds_pgs_above_max(self):
        """ Return OSDs whose PG count exceeds the maximum limit. """
        _osds_pgs = {}
        for osd, num_pgs in self.osds_pgs.items():
            if num_pgs > self.osd_pg_max_limit:
                _osds_pgs[osd] = num_pgs

        return sorted_dict(_osds_pgs, key=lambda e: e[1], reverse=True)

    @cached_property
    def osds_pgs_suboptimal(self):
        """ Return OSDs with PG counts outside the optimal range. """
        _osds_pgs = {}
        if not self.osd_df_tree:
            return _osds_pgs

        total_util = self.osd_df_tree['summary']['average_utilization']
        # If the overall cluster utilisation is lower than 10%, we
        # skip this warning as this is likely to be non-issue due to
        # the cluster being near-empty where the PG count can't be
        # increased (unless done manually which isn't recommended).
        # The PG autoscaler will adjust the PGs (split or merge) as
        # the cluster grows in size.
        if total_util < self.OSD_PG_OPTIMAL_MIN_UTIL:
            return _osds_pgs

        for osd, num_pgs in self.osds_pgs.items():
            # allow 30% margin from optimal OSD_PG_OPTIMAL_NUM_* values
            margin_high = self.OSD_PG_OPTIMAL_NUM_MAX * 1.3
            margin_low = self.OSD_PG_OPTIMAL_NUM_MIN * .7
            if margin_high < num_pgs or margin_low > num_pgs:
                _osds_pgs[osd] = num_pgs

        return sorted_dict(_osds_pgs, key=lambda e: e[1], reverse=True)

    @cached_property
    def ssds_using_bcache(self):
        """ Return SSD-backed OSD ids that use bcache devices. """
        report = CLIHelper().ceph_report_json_decoded()
        if not report:
            return []

        ssd_osds_using_bcache = []
        for osd in report['osd_metadata']:
            if osd['bluestore_bdev_type'] == 'ssd' and \
                    osd['bluestore_bdev_rotational'] == '0' and \
                    re.search("bcache", osd['bluestore_bdev_devices']):
                ssd_osds_using_bcache.append(osd['id'])

        return sorted(ssd_osds_using_bcache)

    @staticmethod
    def _get_db_size_of_osd(osd_id):
        """
        Returns the bluefs DB size of the given OSD.
        Returned size is in bytes.
        """

        report = CLIHelper().ceph_report_json_decoded()
        if report:
            for osd in report['osd_metadata']:
                if osd['id'] == osd_id:
                    try:
                        return int(osd['bluefs_db_size'])
                    except KeyError:
                        # older versions do not output bluefs_db_size
                        return 0

        return 0

    @cached_property
    def osd_raw_usage_higher_than_data(self):
        """ Return OSDs where raw usage exceeds tracked data. """
        _bad_osds = []

        if not self.osd_df_tree:
            return _bad_osds

        for osd in self.osd_df_tree['nodes']:
            osd_id = osd['id']
            if osd_id >= 0:
                raw_usage = osd['kb_used']
                db_size_kb = self._get_db_size_of_osd(osd_id) / 1024.0
                total_usage = osd['kb_used_data'] + osd['kb_used_omap'] + \
                    osd['kb_used_meta'] + db_size_kb
                # There's always some additional space used by OSDs that's not
                # by data/omap/meta for journaling, internal structures, etc.
                # Thus we allow 5% discrepancy.
                allowance = total_usage * self.OSD_DISCREPANCY_ALLOWED / 100.0
                if raw_usage > (total_usage + allowance):
                    _bad_osds.append(osd['name'])

        return sorted(_bad_osds)

    @cached_property
    def osds_missing_device_class(self):
        """Return OSDs with no device class set in the CRUSH map.

        An OSD lacking a device class cannot benefit from device-class-based
        CRUSH rules, which may lead to unintended data placement.
        """
        _bad_osds = []

        if not self.osd_df_tree:
            return _bad_osds

        for osd in self.osd_df_tree['nodes']:
            if osd['id'] >= 0 and not osd.get('device_class'):
                _bad_osds.append(osd['name'])

        return sorted(_bad_osds)

    @cached_property
    def mixed_size_osd_device_classes(self):
        """Return device classes that contain OSDs with mixed sizes.

        Groups OSDs by device class and checks whether the smallest and
        largest OSD within each class differ by more than
        OSD_MIXED_SIZE_THRESHOLD_PERCENT.  Returns a list of strings
        describing the affected classes and size ranges.
        """
        if not self.osd_df_tree:
            return []

        # Collect sizes per device class
        class_sizes = {}
        for osd in self.osd_df_tree['nodes']:
            if osd['id'] < 0:
                continue
            device_class = osd.get('device_class')
            if not device_class:
                continue
            kb = osd.get('kb', 0)
            if kb <= 0:
                continue
            class_sizes.setdefault(device_class, []).append(kb)

        results = []
        threshold = OSD_MIXED_SIZE_THRESHOLD_PERCENT / 100.0
        for device_class, sizes in sorted(class_sizes.items()):
            if len(sizes) < 2:
                continue
            min_size = min(sizes)
            max_size = max(sizes)
            if (max_size - min_size) > (min_size * threshold):
                min_tb = round(min_size / (1024 * 1024 * 1024), 2)
                max_tb = round(max_size / (1024 * 1024 * 1024), 2)
                results.append(
                    f"'{device_class}' ({min_tb} TiB - {max_tb} TiB)")

        return results

    @staticmethod
    def _rule_root_and_failure_domain(rule):
        """Extract the (root_item_id, failure_domain_type) from a crush rule.

        A rule selects a starting bucket with a 'take' step then chooses
        leaves at a bucket type (the failure domain) with a 'choose' step.
        Returns None if the rule has no such pair of steps.
        """
        root = None
        for step in rule.get('steps', []):
            op = step.get('op', '')
            if op == 'take':
                root = step.get('item')
            elif 'choose' in op and 'type' in step and root is not None:
                return (root, step['type'])

        return None

    @staticmethod
    def _map_osds_to_failure_domain(root_id, fd_type, buckets_by_id):
        """Map each OSD under a crush tree to its failure domain bucket.

        Walks the subtree rooted at root_id (the tree selected by a rule's
        'take' step) returning {osd_id: fd_bucket_id} where fd_bucket_id is
        the ancestor bucket of type fd_type. Restricting the walk to the
        rule's root means shadow trees (e.g. 'default~ssd') that share the
        same OSDs do not interfere.
        """
        mapping = {}
        # (node_id, enclosing failure-domain bucket id or None)
        stack = [(root_id, None)]
        while stack:
            node_id, fd_bucket = stack.pop()
            bucket = buckets_by_id.get(node_id)
            if bucket is None:
                continue
            cur_fd = node_id if bucket['type_name'] == fd_type else fd_bucket
            for item in bucket.get('items', []):
                iid = item['id']
                if iid < 0:
                    stack.append((iid, cur_fd))
                # OSD leaf - only meaningful inside a failure-domain bucket.
                elif cur_fd is not None:
                    mapping[iid] = cur_fd

        return mapping

    def _manual_upmap_placements(self, osd_dump, upmap_pgids):
        """Return {pgid: [osd, ...]} placement for each manually-upmapped PG.

        'ceph osd dump' carries the full override OSD list for pg_upmap
        entries; for pg_upmap_items (pairwise from->to) we use the resulting
        up set which is authoritative in 'ceph pg dump'.
        """
        placements = {e['pgid']: list(e.get('osds', []))
                      for e in osd_dump.get('pg_upmap', [])}
        if self.pg_dump:
            for pg in self.pg_dump['pg_map']['pg_stats']:
                if pg['pgid'] in upmap_pgids:
                    placements[pg['pgid']] = pg.get('up', [])

        return placements

    @staticmethod
    def _failure_domain_collisions(osds, osd_fd, buckets_by_id):
        """Return {bucket_name: [osds]} for failure domains holding >1 OSD."""
        buckets_seen = {}
        for osd_id in osds:
            fd_bucket = osd_fd.get(osd_id)
            if fd_bucket is None:
                continue
            buckets_seen.setdefault(fd_bucket, []).append(osd_id)

        return {buckets_by_id[fd_bucket]['name']: sorted(ids)
                for fd_bucket, ids in buckets_seen.items() if len(ids) > 1}

    @cached_property
    def manual_upmaps_disrespecting_failure_domain(self):
        """Detect manual pg-upmap placements that break the failure domain.

        Operators can use 'ceph osd pg-upmap' or 'ceph osd pg-upmap-items' to
        override where a PG is placed. Because these overrides bypass the
        crush rule, they can put two or more shards/replicas of a PG into the
        same failure domain (e.g. two OSDs on the same host when the rule
        requires host-level separation). This silently defeats the
        redundancy guarantee and can lead to data loss if that domain fails.

        Returns a dict keyed by pgid with the offending failure domain type
        and the buckets that hold more than one OSD of the PG, e.g.

            {'3.326': {'failure_domain': 'host',
                       'shared': {'compute4': [6, 18]}}}
        """
        osd_dump = self._osd_dump
        crush_dump = self.crush_map.osd_crush_dump
        if not osd_dump or not crush_dump:
            return {}

        # PGs that have a manual upmap of either kind.
        upmap_pgids = {e['pgid'] for e in osd_dump.get('pg_upmap', [])}
        upmap_pgids |= {e['pgid'] for e in osd_dump.get('pg_upmap_items', [])}
        if not upmap_pgids:
            return {}

        buckets_by_id = {b['id']: b for b in crush_dump.get('buckets', [])}
        rules_by_id = {r['rule_id']: r for r in crush_dump.get('rules', [])}
        pool_rule = {p['pool']: p['crush_rule']
                     for p in osd_dump.get('pools', [])}
        placements = self._manual_upmap_placements(osd_dump, upmap_pgids)

        # Cache osd->failure-domain maps keyed by (root, fd_type).
        fd_cache = {}
        violations = {}
        for pgid in sorted(upmap_pgids):
            osds = placements.get(pgid)
            info = self._pg_rule_failure_domain(pgid, pool_rule, rules_by_id)
            if not osds or info is None:
                continue

            if info not in fd_cache:
                fd_cache[info] = self._map_osds_to_failure_domain(
                    info[0], info[1], buckets_by_id)

            shared = self._failure_domain_collisions(
                osds, fd_cache[info], buckets_by_id)
            if shared:
                violations[pgid] = {'failure_domain': info[1],
                                    'shared': shared}

        return violations

    def _pg_rule_failure_domain(self, pgid, pool_rule, rules_by_id):
        """Return (root_id, failure_domain_type) for the PG's crush rule."""
        try:
            pool_id = int(pgid.split('.')[0])
        except (ValueError, IndexError):
            return None

        rule = rules_by_id.get(pool_rule.get(pool_id))
        if rule is None:
            return None

        return self._rule_root_and_failure_domain(rule)

    @cached_property
    def manual_upmaps_disrespecting_failure_domain_str(self):
        """Human-readable summary of failure-domain-breaking pg-upmaps."""
        violations = self.manual_upmaps_disrespecting_failure_domain
        if not violations:
            return None

        parts = []
        for pgid, info in violations.items():
            groups = ', '.join(f"{bucket}={ids}"
                               for bucket, ids in info['shared'].items())
            parts.append(f"{pgid} (failure domain '{info['failure_domain']}'"
                         f": {groups})")

        return '; '.join(parts)
