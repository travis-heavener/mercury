"""Exercise concurrent HTTP and TLS requests against a running Mercury instance."""

from concurrent.futures import ThreadPoolExecutor
import gzip
import http.client
from pathlib import Path
import unittest

from harness import HOST, ServerTestCase, tls_context


class ConcurrencyTests(ServerTestCase):
    def test_concurrent_http_tls_and_compression(self):
        proc = self.serve(
            "<IdleThreadsPerChild> 4 </IdleThreadsPerChild>"
            "<MaxThreadsPerChild> 16 </MaxThreadsPerChild>"
            "<MaxRequestBacklog> 100 </MaxRequestBacklog>",
            tls=True
        )
        expected = (Path(__file__).resolve().parent / "root" / "index.html").read_bytes()
        context = tls_context()

        def fetch(index):
            if index % 2:
                connection = http.client.HTTPSConnection(HOST, self.tls_port, context=context, timeout=10)
            else:
                connection = http.client.HTTPConnection(HOST, self.port, timeout=10)
            try:
                connection.request("GET", "/index.html", headers={"Accept-Encoding": "gzip", "Connection": "close"})
                response = connection.getresponse()
                body = response.read()
                encoding = response.getheader("Content-Encoding")
                if encoding == "gzip":
                    body = gzip.decompress(body)
                return response.status, body, encoding
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(fetch, range(128)))
        self.assertTrue(all(status == 200 and body == expected and encoding == "gzip"
                            for status, body, encoding in responses))
        self.assertIsNone(proc.poll(), "Mercury exited during concurrent requests")
        self.assertEqual(fetch(0), (200, expected, "gzip"))
        self.assertEqual(fetch(1), (200, expected, "gzip"))


if __name__ == "__main__":
    unittest.main()
