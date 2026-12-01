# Copyright 2020-2026 The StackStorm Authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
Tests for the wsgi_server() compatibility wrapper, which has to work with whichever
concurrency library is configured, with and without TLS.
"""

import http.client
import os
import ssl
import unittest

from st2common.util import concurrency
from st2tests.fixtures.ssl_certs.fixture import FIXTURE_PATH as CERTS_FIXTURES_PATH

CERT_FILE = os.path.join(CERTS_FIXTURES_PATH, "server", "server_certificate.pem")
KEY_FILE = os.path.join(CERTS_FIXTURES_PATH, "server", "private_key.pem")


def app(environ, start_response):
    # Anything which needs to switch to the event loop fails if the request is being handled in
    # the gevent hub greenlet itself (e.g. a DNS lookup when the DB layer opens a new connection)
    concurrency.sleep(0.01)
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [b"ok"]


class WSGIServerTestCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.sock = concurrency.listen_server("127.0.0.1", 0)
        self.port = self.sock.getsockname()[1]
        self.server = None

    def tearDown(self):
        if self.server:
            concurrency.kill(self.server)
        self.sock.close()
        super().tearDown()

    def _start(self, **kwargs):
        self.server = concurrency.spawn(
            concurrency.wsgi_server, self.sock, app, log_output=False, **kwargs
        )
        concurrency.sleep(0.1)

    def _get(self, https):
        if https:
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            conn = http.client.HTTPSConnection(
                "127.0.0.1", self.port, timeout=10, context=context
            )
        else:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", "/")
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def test_http(self):
        self._start()
        self.assertEqual(self._get(https=False), (200, b"ok"))

    def test_http_custom_pool(self):
        pool = concurrency.get_green_pool_class()(10)
        self._start(custom_pool=pool)
        self.assertEqual(self._get(https=False), (200, b"ok"))

    def test_https(self):
        # The listening socket is a plain socket, the server does the TLS handshake
        self._start(certfile=CERT_FILE, keyfile=KEY_FILE)
        self.assertEqual(self._get(https=True), (200, b"ok"))

    def test_https_rejects_plain_http(self):
        self._start(certfile=CERT_FILE, keyfile=KEY_FILE)
        with self.assertRaises((http.client.HTTPException, OSError)):
            self._get(https=False)
        # a client speaking the wrong protocol must not take the server down
        self.assertEqual(self._get(https=True), (200, b"ok"))
