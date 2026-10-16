import unittest
from unittest.mock import patch
import run_app


class LauncherTests(unittest.TestCase):
    def test_nested_launch_does_not_start_or_patch_server(self):
        from streamlit.web.server.starlette import starlette_server
        factory = starlette_server.create_starlette_app
        with patch("streamlit.runtime.exists", return_value=True), patch("streamlit.error") as error, patch("streamlit.code") as code, patch("streamlit.web.cli.main") as cli:
            run_app.main()
            cli.assert_not_called()
            error.assert_called_once()
            code.assert_called_once_with("python3 run_app.py", language="bash")
            self.assertIs(starlette_server.create_starlette_app, factory)


if __name__ == "__main__":
    unittest.main()
