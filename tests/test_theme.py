"""The look: very dark by default, written into the page by the server so it never flashes light."""

import http.client
import os
import sys
import threading
import unittest
from http.server import HTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Base  # noqa: E402


class ThemeTests(Base):
    def get(self, path):
        from poortwachter import server
        srv = HTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
            c.request("GET", path, headers={"Host": "127.0.0.1:7623"})
            return c.getresponse().read().decode()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_dark_by_default(self):
        self.assertIn('<html lang="en" data-theme="dark">', self.get("/"))
        self.assertIn('"theme": "dark"', self.get("/api/theme"))

    def test_the_setting_is_used_and_checked(self):
        from poortwachter import server
        self.db.set_setting("theme", "light")
        self.assertIn('data-theme="light"', self.get("/#today"))
        self.db.set_setting("theme", "neon")
        self.assertEqual(server.theme(), "dark")
        self.assertIn("system", server.THEMES)

    def test_every_dark_colour_is_defined(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "web", "app.css")) as f:
            css = f.read()
        light = css[css.index(":root {"):css.index("}", css.index(":root {"))]
        dark = css[css.index(':root[data-theme="dark"] {'):]
        dark = dark[:dark.index("}")]
        names = lambda block: {line.split(":")[0].strip() for line in block.replace(";", "\n").splitlines()
                               if line.strip().startswith("--")}
        self.assertEqual(names(light) - names(dark) - {"--radius"}, set())


if __name__ == "__main__":
    unittest.main()
