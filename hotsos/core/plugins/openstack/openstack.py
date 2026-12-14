import os
from datetime import datetime
from functools import cached_property
from dataclasses import dataclass, field

from hotsos.core.config import HotSOSConfig
from hotsos.core import host_helpers
from hotsos.core.log import log
from hotsos.core.plugins.openstack.exceptions import (
    OSLO_MESSAGING_EXCEPTIONS,
    EXCEPTIONS_COMMON,
)
from hotsos.core.plugins.openstack.exceptions_barbican import (
    BARBICAN_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_castellan import (
    CASTELLAN_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_cinder import (
    CINDER_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_designate import (
    DESIGNATE_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_glance import (
    GLANCE_EXCEPTIONS,
    GLANCE_STORE_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_heat import (
    HEAT_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_keystone import (
    KEYSTONE_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_manila import (
    MANILA_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_masakari import (
    MASAKARI_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_neutron import (
    NEUTRON_EXCEPTIONS,
    NEUTRONCLIENT_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_nova import (
    NOVA_EXCEPTIONS,
    OS_VIF_EXCEPTIONS,
    PLACEMENT_EXCEPTIONS,
    PYTHON_LIBVIRT_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_ovsdbapp import (
    OVSDBAPP_EXCEPTIONS,
)
from hotsos.core.plugins.openstack.exceptions_octavia import (
    OCTAVIA_EXCEPTIONS,
)


# NOTE(tpsilva): when updating this, refer to the Charmed Openstack supported
# versions page: https://ubuntu.com/openstack/docs/supported-versions
# and the Sunbeam supported versions page:
# https://canonical-openstack.readthedocs-hosted.com/en/latest/reference/release-cycle-and-supported-versions/  # noqa, pylint: disable=line-too-long
OST_EOL_INFO = {
    'gazpacho': datetime(2031, 4, 30),
    'flamingo': datetime(2027, 4, 30),
    'epoxy': datetime(2026, 10, 30),
    'dalmatian': datetime(2026, 4, 30),
    'caracal': datetime(2029, 4, 30),
    'bobcat': datetime(2025, 4, 30),
    'antelope': datetime(2026, 4, 30),
    'zed': datetime(2024, 4, 30),
    'yoga': datetime(2027, 4, 30),
    'xena': datetime(2023, 4, 30),
    'wallaby': datetime(2024, 4, 30),
    'victoria': datetime(2022, 4, 30),
    'ussuri': datetime(2030, 4, 30),
    'train': datetime(2021, 2, 28),
    'stein': datetime(2022, 4, 30),
    'rocky': datetime(2020, 2, 29),
    'queens': datetime(2028, 4, 30),
    'mitaka': datetime(2024, 4, 30)
}

# NOTE(dosaboy): Find package versions at:
# https://openstack-ci-reports.ubuntu.com/reports/cloud-archive/index.html
OST_REL_INFO = {
    'aodh-common': {
        'gazpacho': '1:22.0.0',
        'flamingo': '1:21.0.0',
        'epoxy': '1:20.0.0',
        'dalmatian': '1:19.0.0',
        'caracal': '1:18.0.0',
        'bobcat': '1:17.0.0',
        'antelope': '1:16.0.0',
        'zed': '1:15.0.0',
        'yoga': '1:14.0.0',
        'xena': '1:13.0.0',
        'wallaby': '1:12.0.0',
        'victoria': '11.0.0',
        'ussuri': '10.0.0',
        'train': '9.0.0',
        'stein': '8.0.0',
        'rocky': '7.0.0',
        'queens': '6.0.0'},
    'barbican-common': {
        'gazpacho': '2:22.0.0',
        'flamingo': '2:21.0.0',
        'epoxy': '2:20.0.0',
        'dalmatian': '2:19.0.0',
        'caracal': '2:18.0.0',
        'bobcat': '2:17.0.0',
        'antelope': '2:16.0.0',
        'zed': '2:15.0.0',
        'yoga': '2:14.0.0',
        'xena': '1:13.0.0',
        'wallaby': '1:12.0.0',
        'victoria': '1:11.0.0',
        'ussuri': '1:10.0.0',
        'train': '1:9.0.0',
        'stein': '1:8.0.0',
        'rocky': '1:7.0.0',
        'queens': '1:6.0.0'},
    'cinder-common': {
        'gazpacho': '2:28.0.0',
        'flamingo': '2:27.0.0',
        'epoxy': '2:26.0.0',
        'dalmatian': '2:25.0.0',
        'caracal': '2:24.0.0',
        'bobcat': '2:23.0.0',
        'antelope': '2:22.0.0',
        'zed': '2:21.0.0',
        'yoga': '2:20.0.0',
        'xena': '2:19.0.0',
        'wallaby': '2:18.0.0',
        'victoria': '2:17.0.0',
        'ussuri': '2:16.0.0',
        'train': '2:15.0.0',
        'stein': '2:14.0.0',
        'rocky': '2:13.0.0',
        'queens': '2:12.0.0'},
    'designate-common': {
        'gazpacho': '1:22.0.0',
        'flamingo': '1:21.0.0',
        'epoxy': '1:20.0.0',
        'dalmatian': '1:19.0.0',
        'caracal': '1:18.0.0',
        'bobcat': '1:17.0.0',
        'antelope': '1:16.0.0',
        'zed': '1:15.0.0',
        'yoga': '1:14.0.0',
        'xena': '1:13.0.0',
        'wallaby': '1:12.0.0',
        'victoria': '1:11.0.0',
        'ussuri': '1:10.0.0',
        'train': '1:9.0.0',
        'stein': '1:8.0.0',
        'rocky': '1:7.0.0',
        'queens': '1:6.0.0'},
    'glance-common': {
        'gazpacho': '2:32.0.0-0',
        'flamingo': '2:31.0.1',
        'epoxy': '2:30.0.1',
        'dalmatian': '2:29.0.1',
        'caracal': '2:28.0.1',
        'bobcat': '2:27.0.0',
        'antelope': '2:26.0.0',
        'zed': '2:25.0.0',
        'yoga': '2:24.0.0',
        'xena': '2:23.0.0',
        'wallaby': '2:22.0.0',
        'victoria': '2:21.0.0',
        'ussuri': '2:20.0.0',
        'train': '2:19.0.0',
        'stein': '2:18.0.0',
        'rocky': '2:17.0.0',
        'queens': '2:16.0.0'},
    'heat-common': {
        'gazpacho': '1:26.0.0',
        'flamingo': '1:25.0.0',
        'epoxy': '1:24.0.0',
        'dalmatian': '1:23.0.0',
        'caracal': '1:22.0.0',
        'bobcat': '1:21.0.0',
        'antelope': '1:20.0.0',
        'zed': '1:19.0.0',
        'yoga': '1:18.0.0',
        'xena': '1:17.0.0',
        'wallaby': '1:16.0.0',
        'victoria': '1:15.0.0',
        'ussuri': '1:14.0.0',
        'train': '1:13.0.0',
        'stein': '1:12.0.0',
        'rocky': '1:11.0.0',
        'queens': '1:10.0.0'},
    'ironic-common': {
        'gazpacho': '1:35.0.0',
        'flamingo': '1:32.0.0',
        'epoxy': '1:29.0.0',
        'dalmatian': '1:26.1.0',
        'caracal': '1:24.1.1',
        'bobcat': '1:23.0.0',
        'antelope': '1:21.2',
        'zed': '1:20.2.0',
        'yoga': '1:19.0.0'},
    'keystone': {
        'gazpacho': '2:29.0.0',
        'flamingo': '2:28.0.0',
        'epoxy': '2:27.0.0',
        'dalmatian': '2:26.0.0',
        'caracal': '2:25.0.0',
        'bobcat': '2:24.0.0',
        'antelope': '2:23.0.0',
        'zed': '2:22.0.0',
        'yoga': '2:21.0.0',
        'xena': '2:20.0.0',
        'wallaby': '2:19.0.0',
        'victoria': '2:18.0.0',
        'ussuri': '2:17.0.0',
        'train': '2:16.0.0',
        'stein': '2:15.0.0',
        'rocky': '2:14.0.0',
        'queens': '2:13.0.0',
        'pike': '2:12.0.0',
        'ocata': '2:11.0.0'},
    'masakari-common': {
        'gazpacho': '21.0.0',
        'flamingo': '20.0.0',
        'epoxy': '19.0.0',
        'dalmatian': '18.0.0',
        'caracal': '17.0.0',
        'bobcat': '16.0.0',
        'antelope': '15.0.0',
        'zed': '14.0.0',
        'yoga': '13.0.0',
        'xena': '12.0.0',
        'wallaby': '11.0.0',
        'victoria': '10.0.0',
        'ussuri': '9.0.0',
        'train': '8.0.0',
        'stein': '7.0.0',
        'rocky': '6.0.0'},
    'neutron-common': {
        'gazpacho': '2:28.0.0',
        'flamingo': '2:27.0.0',
        'epoxy': '2:26.0.0',
        'dalmatian': '2:25.0.0',
        'caracal': '2:24.0.0',
        'bobcat': '2:23.0.0',
        'antelope': '2:22.0.0',
        'zed': '2:21.0.0',
        'yoga': '2:20.0.0',
        'xena': '2:19.0.0',
        'wallaby': '2:18.0.0',
        'victoria': '2:17.0.0',
        'ussuri': '2:16.0.0',
        'train': '2:15.0.0',
        'stein': '2:14.0.0',
        'rocky': '2:13.0.0',
        'queens': '2:12.0.0',
        'pike': '2:11.0.0',
        'ocata': '2:10.0.0',
        'newton': '2:9.0.0',
        'mitaka': '2:8.0.0',
        'liberty': '2:7.0.0',
        'kilo': '1:2015.1.0',
        'juno': '1:2014.2.0',
        'icehouse': '1:2014.1.0'},
    'nova-common': {
        'gazpacho': '3:33.0.0',
        'flamingo': '3:32.0.0',
        'epoxy': '3:31.0.0',
        'dalmatian': '3:30.0.0',
        'caracal': '3:29.0.1',
        'bobcat': '3:28.0.0',
        'antelope': '3:27.0.0',
        'zed': '3:26.0.0',
        'yoga': '3:25.0.0',
        'xena': '3:24.0.0',
        'wallaby': '3:23.0.0',
        'victoria': '2:22.0.0',
        'ussuri': '2:21.0.0',
        'train': '2:20.0.0',
        'stein': '2:19.0.0',
        'rocky': '2:18.0.0',
        'queens': '2:17.0.0',
        'pike': '2:16.0.0',
        'ocata': '2:15.0.0',
        'newton': '2:14.0.0',
        'mitaka': '2:13.0.0',
        'liberty': '2:12.0.0',
        'kilo': '1:2015.1.0',
        'juno': '1:2014.2.0',
        'icehouse': '1:2014.1.0'},
    'octavia-common': {
        'gazpacho': '1:18.0.0',
        'flamingo': '1:17.0.0',
        'epoxy': '1:16.0.0',
        'dalmatian': '1:15.0.0',
        'caracal': '1:14.0.0',
        'bobcat': '1:13.0.0',
        'antelope': '1:12.0.0',
        'zed': '1:11.0.0',
        'yoga': '1:10.0.0',
        'xena': '1:9.0.0',
        'wallaby': '1:8.0.0',
        'victoria': '7.0.0',
        'ussuri': '6.0.0',
        'train': '5.0.0',
        'stein': '4.0.0',
        'rocky': '3.0.0'},
    'openstack-dashboard-common': {
        'gazpacho': '4:25.7.1',
        'flamingo': '4:25.5.1',
        'epoxy': '4:25.3.0',
        'dalmatian': '4:25.1.0',
        'caracal': '4:24.0.0',
        'bobcat': '4:23.3.0',
        'antelope': '4:23.1.0',
        'zed': '4:22.2.0',
        'yoga': '4:22.0.0',
        'xena': '4:20.0.0',
        'wallaby': '4:19.0.0',
        'victoria': '4:18.0.0',
        'ussuri': '3:18.0.0',
        'train': '3:16.0.0',
        'stein': '3:15.0.0',
        'rocky': '3:14.0.0',
        'queens': '3:13.0.0'},
    'placement-common': {
        'gazpacho': '1:15.0.0',
        'flamingo': '1:14.0.0',
        'epoxy': '1:13.0.0',
        'dalmatian': '1:12.0.0',
        'caracal': '1:11.0.0',
        'bobcat': '1:10.0.0',
        'antelope': '1:9.0.0',
        'zed': '1:8.0.0',
        'yoga': '1:7.0.0',
        'xena': '1:6.0.0',
        'wallaby': '1:5.0.0',
        'victoria': '4.0.0',
        'ussuri': '3.0.0',
        'train': '2.0.0',
        'stein': '1.0.0'}
}

OST_SUNBEAM_NETWORKING_SNAPS = [
    'openstack-hypervisor',
    'openstack-network-agents',
]

OST_SUNBEAM_SNAP_NAMES = [
    'openstack',
    'epa-orchestrator',
    'cinder-volume',
] + OST_SUNBEAM_NETWORKING_SNAPS

OST_SUNBEAM_REL_INFO = {
    '2026.1': 'gazpacho',
    '2025.2': 'flamingo',
    '2025.1': 'epoxy',
    '2024.2': 'dalmation',
    '2024.1': 'caracal',
    '2023.2': 'bobcat',
    '2023.1': 'antelope',
}

OST_EXCEPTIONS = {'barbican': BARBICAN_EXCEPTIONS + CASTELLAN_EXCEPTIONS +
                  OSLO_MESSAGING_EXCEPTIONS,
                  'cinder': CINDER_EXCEPTIONS + CASTELLAN_EXCEPTIONS +
                  OSLO_MESSAGING_EXCEPTIONS,
                  'designate': DESIGNATE_EXCEPTIONS +
                  OSLO_MESSAGING_EXCEPTIONS,
                  'glance': GLANCE_EXCEPTIONS + GLANCE_STORE_EXCEPTIONS,
                  'heat': HEAT_EXCEPTIONS +
                  OSLO_MESSAGING_EXCEPTIONS,
                  'keystone': KEYSTONE_EXCEPTIONS,
                  'manila': MANILA_EXCEPTIONS + OSLO_MESSAGING_EXCEPTIONS,
                  'masakari': MASAKARI_EXCEPTIONS + OSLO_MESSAGING_EXCEPTIONS,
                  'neutron': NEUTRON_EXCEPTIONS + OVSDBAPP_EXCEPTIONS +
                  OSLO_MESSAGING_EXCEPTIONS,
                  'nova': NOVA_EXCEPTIONS + PYTHON_LIBVIRT_EXCEPTIONS +
                  NEUTRONCLIENT_EXCEPTIONS + OS_VIF_EXCEPTIONS +
                  OSLO_MESSAGING_EXCEPTIONS + OVSDBAPP_EXCEPTIONS,
                  'octavia': OCTAVIA_EXCEPTIONS + OSLO_MESSAGING_EXCEPTIONS,
                  'placement': PLACEMENT_EXCEPTIONS +
                  OSLO_MESSAGING_EXCEPTIONS,
                  }


class OpenstackConfig(host_helpers.IniConfigBase):
    """ Openstack config interface. """
    def __getattr__(self, key):
        return self.get(key)


@dataclass
class OSTProjectAptHelperParams:
    """ APTPackageHelper package matching expression lists. """
    deps: list
    core: list


@dataclass
class OSTProjectSystemdHelperParams:
    """SystemdHelper service matching expression lists.

     Masked services: used if e.g. if they are actually being run by apache.
     Deprecated services: helpful if e.g. you want to skip checks for resources
                          related to these services.
     Extra services: this is useful e.g. if components are run under apache
                     and/or if a package runs components using services whose
                     name don't match the name of the project.
    """
    extra_services: list = field(default_factory=lambda: [])
    masked_services: list = field(default_factory=lambda: [])
    deprecated_services: list = field(default_factory=lambda: [])


@dataclass(frozen=True)
class OSTProjectParameters:
    """Parameters for OSTProject class.

        @param name: name of this project
        @param config: dict of config files keyed by a label used to identify
                       them. All projects should have a config file labeled
                       'main'.
        @param apt_api_packages: list of one or more packages required for
                                 api agent(s) to be running. This is used to
                                 distinguish between api agents and other
                                 e.g. library packages for a project.
        @param apt_core_alt: optional list of apt packages (regex) that are
                             used by this project where the name of the project
                             is not the same as the name used for its packages.
        @param systemd_services_info: OSTProjectSystemdHelperParams for masked,
                                      deprecated and extra services.
        @param log_path_overrides: specify log path for a given service that
                                   overrides the default format i.e.
                                   /var/log/<project>/<svc>.log.
    """
    name: str = None
    config: dict = None
    apt_api_packages: list = None
    apt_core_alt: list = None
    systemd_services_info: OSTProjectSystemdHelperParams = None
    log_path_overrides: dict = field(default_factory=lambda: {})


class OSTProject():
    """
    Representation of an Openstack project/service.

    Provides service state, version, packages etc.
    """
    SVC_VALID_SUFFIX = r'[0-9a-zA-Z-_]*'
    PY_CLIENT_PREFIX = r"python3?-{}\S*"

    def __init__(self, params: OSTProjectParameters):
        self.params = params
        self.name = params.name

        self.apt_params = OSTProjectAptHelperParams([self.PY_CLIENT_PREFIX.
                                                     format(params.name)],
                                                    [params.name])
        if params.apt_core_alt:
            self.apt_params.core.extend(params.apt_core_alt)
            for c in params.apt_core_alt:
                self.apt_params.deps.append(self.PY_CLIENT_PREFIX.format(c))

        self.systemd_params = (params.systemd_services_info or
                               OSTProjectSystemdHelperParams())

        self.logs_path = os.path.join("var/log", params.name)
        self.log_path_overrides = params.log_path_overrides
        self.exceptions = EXCEPTIONS_COMMON + OST_EXCEPTIONS.get(
            params.name,
            []
        )

    @cached_property
    def config(self):
        """ Load and return project config file objects. """
        config = {}
        if not self.params.config:
            return config

        for label, path in self.params.config.items():
            path = os.path.join(
                HotSOSConfig.data_root,
                "etc",
                self.params.name,
                path
            )
            config[label] = OpenstackConfig(path)

        return config

    @cached_property
    def api_installed(self):
        """ Return True if the openstack service is installed incl. an api
        component. """
        if not self.installed:
            return False

        _installed_packages = host_helpers.APTPackageHelper(
                          core_pkgs=self.apt_params.core).core
        api_packages = self.params.apt_api_packages or []
        return bool(not api_packages or [p for p in api_packages
                    if p in _installed_packages])

    @cached_property
    def installed(self):
        """ Return True if the openstack service is installed. """
        return bool(host_helpers.APTPackageHelper(
                                  core_pkgs=self.apt_params.core).core)

    @cached_property
    def services_expr(self):
        """ Return systemd service match expressions. """
        exprs = [f'{self.name}{self.SVC_VALID_SUFFIX}']
        if self.systemd_params.extra_services:
            exprs += self.systemd_params.extra_services
        return exprs

    @cached_property
    def services(self):
        """ Return discovered systemd or pebble services. """
        exprs = self.services_expr
        info = host_helpers.SystemdHelper(service_exprs=exprs)
        if not info.services:
            log.debug("no systemd services found for '%s' - trying pebble",
                      self.name)
            info = host_helpers.PebbleHelper(service_exprs=exprs)

        return info.services

    def log_paths(self, include_deprecated_services=True):
        """
        Returns tuples of daemon name, log path for each agent/daemon.
        """
        proj_manage = f"{self.name}-manage"
        path = os.path.join('var/log', self.name, f"{proj_manage}.log")
        yield proj_manage, [path]
        for svc in self.services:
            if (not include_deprecated_services and
                    svc in self.systemd_params.deprecated_services):
                continue

            path = os.path.join('var/log', self.name,
                                f"{svc}.log")
            yield svc, self.log_path_overrides.get(svc, [path])


class OSTProjectCatalog():
    """ Catalog of Openstack projects tracked by this plugin. """
    # Services that are not actually openstack projects but are used by them
    OST_SERVICES_DEPS = ['dnsmasq',
                         r'(?:nfs-)?ganesha\S*',
                         'haproxy',
                         rf"keepalived{OSTProject.SVC_VALID_SUFFIX}",
                         rf"vault{OSTProject.SVC_VALID_SUFFIX}",
                         r'qemu-system-\S+',
                         'radvd',
                         ]

    # Set of packages that any project can depend on
    APT_DEPS_COMMON = ['conntrack',
                       'dnsmasq',
                       'haproxy',
                       'keepalived',
                       'libvirt-daemon',
                       'libvirt-bin',
                       r'nfs-ganesha\S*',
                       r'python3?-oslo[.-]',
                       r'python3?-os-brick',
                       'qemu-kvm',
                       'radvd',
                       ]

    # ref: https://github.com/orgs/canonical/repositories?q=%22snap-open%22
    SNAP_DEPS_SUNBEAM = [r'openstack\S*'] + OST_SUNBEAM_SNAP_NAMES

    def __init__(self):
        self._projects = {}
        self.add('aodh', config={'main': 'aodh.conf'},
                 apt_api_packages=['aodh-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     masked_services=['aodh-api'],
                     extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/aodh/aodh-api.log']})
        self.add('barbican', config={'main': 'barbican.conf'},
                 apt_api_packages=['barbican-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     masked_services=['barbican-api'],
                     extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/barbican/barbican-api.log']})
        self.add('ceilometer', config={'main': 'ceilometer.conf'},
                 systemd_services_info=OSTProjectSystemdHelperParams(
                    masked_services=['ceilometer-api']))
        self.add('cinder', config={'main': 'cinder.conf'},
                 apt_api_packages=['cinder-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/apache2/cinder_*.log']})
        self.add('designate', config={'main': 'designate.conf'},
                 apt_api_packages=['designate'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     extra_services=['apache2']))
        self.add('glance', config={'main': 'glance-api.conf'},
                 apt_api_packages=['glance-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     extra_services=['apache2']))
        self.add('gnocchi', config={'main': 'gnocchi.conf'},
                 apt_api_packages=['gnocchi-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     masked_services=['gnocchi-api'],
                     extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/gnocchi/gnocchi-api.log']})
        self.add('heat', config={'main': 'heat.conf'},
                 apt_api_packages=['heat-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     extra_services=['apache2']))
        self.add('horizon', apt_core_alt=['openstack-dashboard'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     extra_services=['apache2']))
        self.add('ironic', config={'main': 'ironic.conf'})
        self.add('keystone', config={'main': 'keystone.conf'},
                 apt_api_packages=['keystone'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     masked_services=['keystone'],
                     extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/keystone/keystone.log']})
        self.add('neutron',
                 apt_api_packages=['neutron-server'],
                 config={'main': 'neutron.conf',
                         'openvswitch-agent':
                         'plugins/ml2/openvswitch_agent.ini',
                         'l3-agent': 'l3_agent.ini',
                         'dhcp-agent': 'dhcp_agent.ini',
                         'ovn': 'ovn.ini',
                         'ml2': 'plugins/ml2/ml2_conf.ini'},
                 systemd_services_info=OSTProjectSystemdHelperParams(
                    masked_services=['nova-api-metadata'],
                    extra_services=['apache2'],
                    deprecated_services=['neutron-lbaas-agent',
                                         'neutron-lbaasv2-agent',
                                         'neutron-fwaas-agent']))
        self.add('nova', config={'main': 'nova.conf'},
                 apt_api_packages=['nova-api', 'nova-api-os-compute'],
                 # See LP bug 1957760 for reason why neutron-server is added.
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     masked_services=['nova-api-os-compute',
                                      'neutron-server'],
                     extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/apache2/nova-*.log',
                                      'var/log/nova/nova-api-wsgi.log']})
        self.add('manila', config={'main': 'manila.conf'},
                 apt_api_packages=['manila-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     masked_services=['manila-api'],
                     extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/manila/manila-api.log']})
        self.add('masakari', config={'main': 'masakari.conf'},
                 apt_api_packages=['masakari-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                                        masked_services=['masakari'],
                                        extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/apache2/masakari_error.log']})
        # Masakari monitors are a separate project to masakari itself with
        # their own etc and log directories. Their services (e.g.
        # masakari-hostmonitor) don't match the project name prefix so are
        # registered as extra services.
        self.add('masakarimonitors',
                 config={'main': 'masakarimonitors.conf'},
                 apt_core_alt=[r'masakari-[a-z-]*monitor'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     extra_services=[rf'masakari-[a-z-]*monitor'
                                     rf'{OSTProject.SVC_VALID_SUFFIX}']))
        self.add('octavia', config={'main': 'octavia.conf',
                                    'amphora': 'amphora-agent.conf'},
                 apt_api_packages=['octavia-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                                            masked_services=['octavia-api'],
                                            extra_services=['apache2',
                                                            'amphora-agent']),
                 apt_core_alt=[r'amphora-\S+'],
                 log_path_overrides={'apache2':
                                     ['var/log/octavia/octavia-api.log']})
        self.add('placement', config={'main': 'placement.conf'},
                 apt_api_packages=['placement-api'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     masked_services=['placement'],
                     extra_services=['apache2']),
                 log_path_overrides={'apache2':
                                     ['var/log/apache2/*error.log']})
        self.add('swift', config={'main': 'swift-proxy.conf',
                                  'proxy': 'swift-proxy.conf'},
                 apt_api_packages=['swift-proxy'],
                 systemd_services_info=OSTProjectSystemdHelperParams(
                     extra_services=['apache2']))

    def __getitem__(self, name):
        return self._projects[name]

    def __getattr__(self, name):
        if name in self._projects:
            return self._projects[name]

        raise AttributeError(f"project {name} not found")

    @cached_property
    def all(self):
        """ Return the full dictionary of registered projects. """
        return self._projects

    @cached_property
    def service_exprs(self):
        """ Return service match expressions for all installed projects. """
        # Expressions used to match openstack systemd services for each project
        exprs = []
        for p in self.all.values():
            if p.installed:
                exprs.extend(p.services_expr)

        exprs.extend(self.OST_SERVICES_DEPS)
        return exprs

    @cached_property
    def default_masked_services(self):
        """
        Returns a list of services that are expected to be marked as masked in
        systemd.
        """
        masked = []
        for p in self.all.values():
            masked += p.systemd_params.masked_services

        return sorted(masked)

    def add(self, name, *args, **kwargs):
        """ Register a new OpenStack project in the catalog. """
        params = OSTProjectParameters(name=name, *args, **kwargs)
        self._projects[name] = OSTProject(params)

    @cached_property
    def snap_core_exprs(self):
        """ Return snap package match expressions. """
        return self.SNAP_DEPS_SUNBEAM

    @cached_property
    def apt_core_exprs(self):
        """ Return combined core APT package expressions. """
        core = set()
        for p in self.all.values():
            core.update(p.apt_params.core)

        return list(core)

    @cached_property
    def apt_dep_exprs(self):
        """ Return combined dependency APT package expressions. """
        deps = set(self.APT_DEPS_COMMON)
        for p in self.all.values():
            deps.update(p.apt_params.deps)

        return list(deps)


class OSTServiceBase():
    """ Representation of an Openstack service. """
    PROJECT_NAME = None

    @cached_property
    def nethelp(self):
        """ Return a host networking helper instance. """
        return host_helpers.HostNetworkingHelper()

    @cached_property
    def project(self):
        """ Return the OSTProject for this service. """
        return OSTProjectCatalog()[self.PROJECT_NAME]

    @cached_property
    def installed(self):
        """ Return True if the openstack service is installed. """
        return self.project.installed
