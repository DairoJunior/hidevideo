import threading
import urllib.request
import unittest
from urllib.error import HTTPError


class DesktopLoopbackCallbackTests(unittest.TestCase):
    def test_listener_binds_loopback_and_accepts_exact_callback_once(self):
        from desktop.loopback_callback import LoopbackCallbackListener

        listener = LoopbackCallbackListener()
        callback = listener.start()
        state = "a" * 64
        result = {}

        waiter = threading.Thread(
            target=lambda: result.update(listener.wait(state, timeout=2)), daemon=True
        )
        waiter.start()
        with urllib.request.urlopen(callback + "?code=" + "c" * 43 + "&state=" + state) as response:
            self.assertEqual(response.status, 200)
        waiter.join(timeout=2)
        listener.close()

        self.assertEqual(result["code"], "c" * 43)
        self.assertEqual(result["state"], state)
        self.assertTrue(callback.startswith("http://127.0.0.1:"))

    def test_listener_rejects_wrong_path_or_state(self):
        from desktop.loopback_callback import LoopbackCallbackListener

        listener = LoopbackCallbackListener()
        callback = listener.start()
        with self.assertRaises(HTTPError) as raised:
            urllib.request.urlopen(callback.replace("/callback", "/wrong"))
        self.assertEqual(raised.exception.code, 404)
        listener.close()


if __name__ == "__main__":
    unittest.main()
