import unittest
from unittest.mock import patch

import numpy as np

from backend.models import face_wrapper


class FaceDetectorFallbackTests(unittest.TestCase):
    def test_missing_haar_api_returns_no_regions_instead_of_crashing(self):
        frame = np.zeros((32, 32, 3), dtype=np.uint8)
        with patch.object(face_wrapper, "_get_cv_face_detector", return_value=None), patch.object(
            face_wrapper.cv2, "CascadeClassifier", None, create=True
        ):
            self.assertEqual(face_wrapper.detect_faces_cv(frame), [])


if __name__ == "__main__":
    unittest.main()
