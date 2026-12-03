#!/usr/bin/env python3
"""Failed builds must not be sent, and failed swaps must be undone."""
import hashlib
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

import jinja2

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'roles/geo_refresh/templates'
VALUES = {
    'ansible_managed': 'fixture', 'docker_base_path': '/unused',
    'valhalla_host_port': 1, 'overpass_host_port': 2,
    'geo_refresh_receiver_min_free_gib': 0, 'geo_refresh_builder_min_free_gib': 0,
    'geo_refresh_valhalla_data_path': '/srv/kizuna-router',
    'geo_refresh_valhalla_uid': 977, 'geo_refresh_valhalla_gid': 988,
    'geo_refresh_overpass_data_path': '/srv/overpass',
    'geo_refresh_overpass_uid': 1000, 'geo_refresh_overpass_gid': 1000,
    'geo_refresh_root': '/unused', 'geo_refresh_overpass_image': 'overpass:fixture',
    'geo_refresh_valhalla_image': 'valhalla:fixture', 'geo_refresh_check_port': 3,
    'geo_refresh_cpu_shares': 256, 'geo_refresh_threads': 1,
    'geo_refresh_receiver_user': 'geo-refresh',
    'geo_refresh_receiver_address': 'fixture',
}


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.log = self.root / 'calls.log'
        self.log.touch()
        self.env = os.environ | {'PATH': f'{self.bin}:{os.environ["PATH"]}',
                                 'CALLS': str(self.log)}
        self.fake('flock', 'exit 0')

    def fake(self, name, body, directory=None):
        path = (directory or self.bin) / name
        path.write_text('#!/bin/bash\n' + body + '\n')
        path.chmod(0o755)

    def render(self, name):
        environment = jinja2.Environment(undefined=jinja2.StrictUndefined)
        environment.filters['basename'] = os.path.basename
        path = self.root / name
        path.write_text(environment.from_string(
            (TEMPLATES / f'{name}.j2').read_text()).render(VALUES))
        return path

    def calls(self):
        return self.log.read_text()


class Receive(Fixture):
    """The fake geo-check reads the timestamp stored in the live directory."""

    def setUp(self):
        super().setUp()
        self.script = self.render('geo-receive.sh')
        self.srv = self.root / 'srv'
        self.live = self.srv / 'overpass'
        self.live.mkdir(parents=True)
        (self.live / 'stamp').write_text('100')
        (self.root / 'compose/overpass').mkdir(parents=True)
        self.env |= {'GEO_RECEIVE_SRV': str(self.srv),
                     'GEO_RECEIVE_COMPOSE_ROOT': str(self.root / 'compose'),
                     'GEO_RECEIVE_LOCK': str(self.root / 'lock')}
        self.fake('logger', 'cat >> "$CALLS.journal"')
        self.fake('chown', 'echo "chown $*" >> "$CALLS"')
        self.fake('install', 'mkdir "${@: -1}"')
        self.fake('setpriv', 'while [ "$1" != -- ]; do shift; done; shift; exec "$@"')
        self.fake('docker', 'echo "docker $*" >> "$CALLS"')
        self.fake('geo-check',
                  f'value=$(cat {self.live}/stamp); [ "$value" != bad ] && echo "$value"')

    def send(self, stamp, service=b'overpass', corrupt=False, manifest=True):
        stream = io.BytesIO()
        digest = hashlib.sha256(b'other' if corrupt else stamp).hexdigest()
        files = {'./stamp': stamp}
        files['./SHA256SUMS'] = f'{digest}  ./stamp\n'.encode() if manifest else b''
        with tarfile.open(fileobj=stream, mode='w') as archive:
            for name, content in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
        return subprocess.run(['bash', str(self.script)], env=self.env,
                              input=service + b'\n' + stream.getvalue(),
                              capture_output=True)

    def assert_live(self, stamp):
        self.assertEqual((self.live / 'stamp').read_text(), stamp)
        self.assertFalse((self.srv / 'overpass-staging').exists())
        self.assertFalse((self.srv / 'overpass-failed').exists())

    def test_newer_data_is_published_and_one_copy_kept(self):
        result = self.send(b'200')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_live('200')
        self.assertEqual((self.srv / 'overpass-previous/stamp').read_text(), '100')
        self.assertEqual(self.send(b'300').returncode, 0)
        self.assertEqual((self.srv / 'overpass-previous/stamp').read_text(), '200')

    def test_lost_connection_does_not_interrupt_the_swap(self):
        # docker writes to its output and fails if that is the closed pipe.
        self.fake('docker', 'echo "docker $*" >> "$CALLS"; echo progress')
        real_run = subprocess.run
        reader, writer = os.pipe()
        os.close(reader)

        def closed(*args, **kwargs):
            kwargs.pop('capture_output')
            return real_run(*args, stdout=writer, stderr=writer, **kwargs)

        subprocess.run = closed
        try:
            self.assertEqual(self.send(b'200').returncode, 0)
        finally:
            subprocess.run = real_run
            os.close(writer)
        self.assert_live('200')

    def test_failed_check_restores_previous(self):
        self.assertNotEqual(self.send(b'bad').returncode, 0)
        self.assert_live('100')
        self.assertTrue(self.calls().rstrip().endswith('up -d --wait --wait-timeout 180'))

    def test_unchanged_data_restores_previous(self):
        self.assertNotEqual(self.send(b'100').returncode, 0)
        self.assert_live('100')

    def test_bad_transfers_never_stop_the_service(self):
        for options in ({'corrupt': True}, {'manifest': False}):
            with self.subTest(options):
                self.assertNotEqual(self.send(b'200', **options).returncode, 0)
                self.assert_live('100')
                self.assertNotIn('stop', self.calls())

    def test_truncated_stream_never_stops_the_service(self):
        result = subprocess.run(['bash', str(self.script)], env=self.env,
                                input=b'overpass\nnot a tar', capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assert_live('100')
        self.assertNotIn('stop', self.calls())

    def test_failed_stop_leaves_the_service_running(self):
        self.fake('docker', 'echo "docker $*" >> "$CALLS"; [ "$2" != stop ]')
        self.assertNotEqual(self.send(b'200').returncode, 0)
        self.assert_live('100')
        self.assertIn('compose up', self.calls())

    def test_unknown_service_is_refused(self):
        self.assertEqual(self.send(b'200', service=b'../etc').returncode, 64)

    def test_interrupted_swap_is_recovered(self):
        self.live.rename(self.srv / 'overpass-previous')
        self.assertEqual(self.send(b'200').returncode, 0)
        self.assert_live('200')


class Refresh(Fixture):
    def setUp(self):
        super().setUp()
        self.script = self.render('geo-refresh.sh')
        self.lib = self.root / 'lib'
        config = self.root / 'config'
        for path in (self.lib, config, self.root / 'work'):
            path.mkdir()
        (config / 'healthchecks_url').write_text('https://hc.invalid/x\n')
        self.env |= {'GEO_REFRESH_ROOT': str(self.root / 'work'),
                     'GEO_REFRESH_LIB': str(self.lib), 'GEO_REFRESH_RETRY_SECONDS': '0',
                     'GEO_REFRESH_CONFIG': str(config)}
        self.fake('docker', 'exit 0')
        self.fake('curl', 'echo "ping ${@: -1}" >> "$CALLS"')
        self.fake('ssh', 'read -r s; cat >/dev/null; echo "sent $s" >> "$CALLS"')
        self.fake('geo-check', 'echo 1', self.lib)
        for name in ('overpass_build.sh', 'router_build.sh'):
            self.fake(name, 'mkdir -p "$1/out"; echo data > "$1/out/file"', self.lib)

    def execute(self):
        return subprocess.run(['bash', str(self.script)], env=self.env,
                              capture_output=True).returncode

    def test_success_sends_both(self):
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.calls().splitlines(), [
            'ping https://hc.invalid/x/start', 'sent overpass', 'sent valhalla',
            'ping https://hc.invalid/x'])
        self.assertFalse((self.root / 'work/overpass').exists())

    def assert_failed_without(self, service, other):
        self.assertNotEqual(self.execute(), 0)
        self.assertNotIn(f'sent {service}', self.calls())
        self.assertIn(f'sent {other}', self.calls())
        self.assertTrue(self.calls().endswith('/fail\n'))

    def test_failed_build_is_not_sent(self):
        self.fake('overpass_build.sh', 'exit 1', self.lib)
        self.assert_failed_without('overpass', 'valhalla')

    def test_failed_check_is_not_sent(self):
        self.fake('geo-check', '[ "$1" = overpass ]', self.lib)
        self.assert_failed_without('valhalla', 'overpass')

    def test_rejected_transfer_is_reported(self):
        self.fake('ssh', 'cat >/dev/null; exit 1')
        self.assertNotEqual(self.execute(), 0)
        self.assertTrue(self.calls().endswith('/fail\n'))


if __name__ == '__main__':
    unittest.main()
