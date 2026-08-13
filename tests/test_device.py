import unittest
from unittest.mock import patch

import torch

from backend.core import device as device_module


class DeviceSelectionTests(unittest.TestCase):
    def setUp(self):
        device_module._device = None
        device_module._amp_supported = None

    def tearDown(self):
        device_module._device = None
        device_module._amp_supported = None

    def test_cuda_is_preferred_when_available(self):
        with patch.object(torch.cuda, "is_available", return_value=True):
            selected = device_module.get_device()

        self.assertEqual(selected.type, "cuda")

    def test_cuda_cache_is_released(self):
        device_module._device = torch.device("cuda")

        with patch.object(torch.cuda, "empty_cache") as empty_cache:
            device_module.empty_cache()

        empty_cache.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
