from functools import cached_property

from searchkit.constraints import TimestampMatcherBase
from hotsos.core.config import HotSOSConfig
from hotsos.core.host_helpers import CLIHelperFile
from hotsos.core.log import log
from hotsos.core.search import (
    FileSearcher,
    SearchConstraintSearchSince,
    SearchDef,
    SequenceSearchDef,
)


class KdumpTimestampMatcher(TimestampMatcherBase):
    """ Matches the timestamp in /var/crash/<YYYYMMDDHHMM>: headers. """
    @property
    def patterns(self):
        return [(r'^/var/crash/+(?P<year>\d{4})(?P<month>\d{2})(?P<day>\d{2})'
                r'(?P<hours>\d{2})(?P<minutes>\d{2})/?:$')]

    @property
    def seconds(self):
        """ kdump directory names have minute granularity. """
        return 0


class KdumpCrashes:
    """
    Interface to kernel crash dumps saved by kdump-tools in
    /var/crash/<YYYYMMDDHHMM>/ (dump.<ts> and/or dmesg.<ts>).
    """
    @property
    def recent_hours(self):
        """
        Age in hours of crashes considered recent. Uses the same history
        window as log searches i.e. 24 hours unless --all-logs is used.
        """
        if HotSOSConfig.use_all_logs:
            return HotSOSConfig.max_logrotate_depth * 24

        return 24

    @staticmethod
    def _find_crashes(constraint=None):
        """
        Return a sorted list of crash dumps found in /var/crash. Each entry is
        a dict with keys 'timestamp', 'has_dump' and 'has_dmesg'. Directories
        containing neither a dump nor a dmesg file are ignored.

        @param constraint: optional constraint applied to crash dir headers.
        """
        seqdef = SequenceSearchDef(
            start=SearchDef(r'^/var/crash/+(\d{12})/?:$'),
            body=SearchDef(r'.+\s(dump|dmesg)\.(\d{12})$'),
            end=SearchDef(r'^$'),
            tag='kdump-crash-dirs',
            constraints=[constraint] if constraint else None)
        s = FileSearcher()
        with CLIHelperFile() as cli:
            s.add(seqdef, path=cli.ls_alZR_var_crash())
            results = s.run()

        crashes = {}
        for section in results.find_sequence_sections(seqdef).values():
            current = None
            for result in section:
                if result.tag == seqdef.start_tag:
                    current = result.get(1)
                elif (result.tag == seqdef.body_tag and
                        result.get(2) == current):
                    entry = crashes.setdefault(current,
                                               {'timestamp': current,
                                                'has_dump': False,
                                                'has_dmesg': False})
                    entry[f'has_{result.get(1)}'] = True

        return [crashes[ts] for ts in sorted(crashes)]

    @cached_property
    def all(self):
        """ All crash dumps found in /var/crash. """
        return self._find_crashes()

    @cached_property
    def recent(self):
        """
        Sorted list of crash timestamps (YYYYMMDDHHMM) no older than
        recent_hours relative to the current (or sosreport) date.
        """
        try:
            constraint = SearchConstraintSearchSince(
                ts_matcher_cls=KdumpTimestampMatcher,
                hours=self.recent_hours)
        except ValueError as exc:
            log.warning("unable to determine recent kdump crashes: %s", exc)
            return []

        return [c['timestamp'] for c in self._find_crashes(constraint)]

    @cached_property
    def summary(self):
        """
        List of all crash timestamps, with those lacking a dump file marked
        as incomplete.
        """
        return [c['timestamp'] if c['has_dump'] else
                f"{c['timestamp']} (incomplete - no dump file)"
                for c in self.all]
