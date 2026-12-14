import os
import posixpath
from functools import cached_property

import yaml
from hotsos.core.config import HotSOSConfig
from hotsos.core.host_helpers import IniConfigBase
from hotsos.core.log import log


class MasakariProcessMonitorHelper():
    """
    Helper used to validate the masakari-process-monitor process list file.

    masakari-process-monitor reads its list of monitored processes from the
    file configured as process_list_path in the [process] section of
    masakarimonitors.conf (defaulting to DEFAULT_PROCESS_LIST_PATH when
    unset) and requires that file to have a YAML list as its root element,
    even when only a single process is defined. This is checked by parsing
    the file since the YAML syntax cannot be reliably matched using regular
    expressions e.g. flow style lists. If the file does not meet this
    requirement (or is missing/unreadable) masakari-process-monitor will
    fail to start and will therefore not detect or recover any process
    failures on the host.
    """
    MASAKARIMONITORS_CONF_PATH = 'etc/masakarimonitors/masakarimonitors.conf'
    DEFAULT_PROCESS_LIST_PATH = '/etc/masakarimonitors/process_list.yaml'

    @cached_property
    def process_list_path(self):
        """
        Path to the process list file as it would appear on the host,
        resolved from process_list_path in masakarimonitors.conf and
        falling back to the upstream default only when that setting is
        unset (i.e. the config file is missing or does not override it).

        This is the single source of truth for the path: it is used both to
        read the file (rebased under the data root) and to report it in
        check messages, so the two can never disagree.
        """
        conf = IniConfigBase(os.path.join(HotSOSConfig.data_root,
                                          self.MASAKARIMONITORS_CONF_PATH))
        configured = conf.get('process_list_path', section='process')
        if configured:
            path = str(configured)
        else:
            path = self.DEFAULT_PROCESS_LIST_PATH

        # Normalise as if rooted at / so that any ".." components are
        # collapsed at the root and the result can never escape the data
        # root once rebased onto it below.
        return posixpath.normpath(posixpath.join('/', path))

    @cached_property
    def _local_process_list_path(self):
        """ process_list_path rebased under the data root. """
        return os.path.join(HotSOSConfig.data_root,
                            self.process_list_path.lstrip('/'))

    @cached_property
    def process_list(self):
        """
        Return the parsed contents of the process list file, or None if it
        is missing, unreadable or could not be parsed.
        """
        path = self._local_process_list_path
        try:
            with open(path, encoding='utf-8') as fd:
                return yaml.safe_load(fd)
        except (OSError, UnicodeError, yaml.YAMLError):
            log.info("failed to read contents from '%s'", path)
            return None

    @property
    def process_list_is_valid(self):
        """ True if the process list file root element is a list. """
        return isinstance(self.process_list, list)

    @property
    def monitors_nova_compute(self):
        """ True if a monitored process corresponds to nova-compute. """
        if not self.process_list_is_valid:
            return False

        return any(posixpath.basename(str(p.get('process_name') or '')) ==
                   'nova-compute'
                   for p in self.process_list if isinstance(p, dict))
