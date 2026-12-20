"""Fast offline unit tests for calibration, safety guards, and pick/place/sort skills."""

from __future__ import annotations

import unittest

import cv2
import numpy as np

from skills.arm import MockArm, validate_pose_safety
from skills.pick import pick
from skills.place import place
from skills.scene_map import SceneMap
from skills.sort import select_next_item, sort_one


def make_test_scene_map() -> SceneMap:
    # Exact 4-corner mapping: 200x200 px square -> 100x100 mm tray centered at (180, 0)
    src = np.array([[200, 300], [400, 300], [400, 500], [200, 500]], dtype=np.float64)
    dst = np.array([[230, 50], [230, -50], [130, -50], [130, 50]], dtype=np.float64)
    H, _ = cv2.findHomography(src, dst)
    assert H is not None
    return SceneMap(
        H=H,
        frame_size=(1000, 1000),
        bins={
            "trash": [160.0, 140.0, 55.0],
            "cutlery": [160.0, -140.0, 55.0],
            "dishes": [220.0, -100.0, 55.0],
        },
        zones={"tray": [300.0, 200.0, 500.0, 400.0]},
    )


class TestHawkerSkills(unittest.TestCase):
    def test_homography_projection(self) -> None:
        sm = make_test_scene_map()
        # Center of tray [300, 200, 500, 400] -> pixel (300, 400) -> world [180.0, 0.0]
        xy = sm.box_to_world_mm([300, 200, 500, 400])
        self.assertAlmostEqual(xy[0], 180.0, places=1)
        self.assertAlmostEqual(xy[1], 0.0, places=1)

    def test_safety_guards(self) -> None:
        ok, _ = validate_pose_safety([180.0, 0.0, 10.0])
        self.assertTrue(ok)
        ok_low, reason_low = validate_pose_safety([180.0, 0.0, 2.0])
        self.assertFalse(ok_low)
        self.assertIn("below safety floor", reason_low)
        ok_far, reason_far = validate_pose_safety([260.0, 150.0, 50.0])
        self.assertFalse(ok_far)
        self.assertIn("exceeds limit", reason_far)

    def test_sort_priority_and_skip_liquid(self) -> None:
        dets = [
            {"id": 1, "label": "plate", "confidence": 0.95, "box_2d": [350, 250, 450, 350]},
            {"id": 2, "label": "liquid spill", "confidence": 0.99, "box_2d": [350, 250, 450, 350]},
            {"id": 3, "label": "fork", "confidence": 0.90, "box_2d": [350, 250, 450, 350]},
            {"id": 4, "label": "tissue", "confidence": 0.85, "box_2d": [350, 250, 450, 350]},
        ]
        choice = select_next_item(dets, {"trash", "cutlery", "dishes"})
        self.assertIsNotNone(choice)
        assert choice is not None
        self.assertEqual(choice[0]["label"], "tissue")
        self.assertEqual(choice[1], "trash")

        # Without tissue, fork should be picked next -> cutlery
        choice2 = select_next_item(dets[:3], {"trash", "cutlery", "dishes"})
        assert choice2 is not None
        self.assertEqual(choice2[0]["label"], "fork")
        self.assertEqual(choice2[1], "cutlery")

    def test_pick_place_and_sort_one_mock(self) -> None:
        sm = make_test_scene_map()
        arm = MockArm()
        dets = [
            {"id": 1, "label": "fork", "confidence": 0.91, "box_2d": [350, 250, 450, 350]},
        ]
        res = sort_one(arm, sm, dets, (1000, 1000))
        self.assertTrue(res.success, res.message)
        self.assertEqual(res.code, "ok")
        self.assertEqual(res.data["bin"], "cutlery")
        self.assertEqual(len(arm.jobs_run), 2)  # 1 batched pick job + 1 batched place job

    def test_pick_rejects_out_of_reach(self) -> None:
        sm = make_test_scene_map()
        arm = MockArm()
        res = pick(arm, sm, {"table_mm": [300.0, 200.0]}, label="cup")
        self.assertFalse(res.success)
        self.assertEqual(res.code, "unreachable")

    def test_place_unknown_bin(self) -> None:
        sm = make_test_scene_map()
        arm = MockArm()
        res = place(arm, sm, "nonexistent_bin")
        self.assertFalse(res.success)
        self.assertEqual(res.code, "unknown_bin")


if __name__ == "__main__":
    unittest.main()
