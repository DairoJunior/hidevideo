import unittest
from unittest.mock import patch

import numpy as np
import torch

from backend.attacks.combined_attack import CombinedAttack


class HV5ModelLifecycleTests(unittest.TestCase):
    def test_retained_ensemble_is_released_only_when_attack_closes(self):
        attack = CombinedAttack(
            target_text="server-owned",
            lambda_clip=0,
            steps=0,
            ensemble_models=["yolov8n"],
            retain_ensemble_models=True,
            device=torch.device("cpu"),
        )
        frame = np.zeros((2, 2, 3), dtype=np.uint8)

        with patch(
            "backend.models.ensemble_registry.unload_all_ensemble_models"
        ) as unload:
            attack.perturb_frames([frame])
            unload.assert_not_called()

            attack.close()
            unload.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
