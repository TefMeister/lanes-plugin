#!/usr/bin/env python3
"""vb_pad_test - the pad driver's mapping, with no pad, no game, no simulator and no headset (2026-12-08).

Tefa: "i would need to have the movement and shooting of the normal game with the gamepad for this, so i can use
keyboard and mouse for enhanced vr presence later", then "extend that way of doing things into all games, re8 as well".
A real Xbox pad drives the VR Bench pretend controllers: left stick walks, right stick turns (x) and tilts the
simulator's head (y), triggers, bumpers as grips, A/B on the right hand, X/Y on the left, stick clicks, Start/Back as
the menu buttons; both hands held in front of the head, the right hand aiming where the head looks.
Run: python tools/tests/vb_pad_test.py
"""
import atexit
import json
import math
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
TMP = tempfile.mkdtemp(prefix="vbpad-test-")
atexit.register(shutil.rmtree, TMP, True)
os.environ["LANES_VRBENCH_DIR"] = os.path.join(TMP, "VRBench")
os.environ["LANES_OPENXRSIM_DATA"] = os.path.join(TMP, "OpenXR-Simulator")
sys.path.insert(0, os.path.join(TOOLS, "vrbench"))
sys.path.insert(0, TOOLS)

import vb_pad  # noqa: E402
import vb_settings as S  # noqa: E402


def pad(**kw):
    p = vb_pad.PadState()
    for k, v in kw.items():
        setattr(p, k, v)
    return p


class PadMapping(unittest.TestCase):
    def test_left_stick_walks_on_the_left_hand(self):
        f = vb_pad.frame(pad(lx=0.5, ly=-1.0), pitch_deg=0.0)
        left = f.as_dict()["vr"][S.HAND_NAMES[S.HAND_LEFT]]
        self.assertEqual(left["stick"], [round(vb_pad._dz(0.5), 3), -1.0])   # rescaled past the dead zone

    def test_right_stick_x_turns_and_y_tilts_the_head(self):
        f = vb_pad.frame(pad(rx=0.8, ry=0.7), pitch_deg=0.0)
        right = f.as_dict()["vr"][S.HAND_NAMES[S.HAND_RIGHT]]
        self.assertEqual(right["stick"], [round(vb_pad._dz(0.8), 3), 0.0])      # turning goes to the game; looking up / down is the head's
        self.assertGreater(vb_pad.next_pitch(0.0, ry=1.0, dt=0.5), 0.0)
        self.assertLess(vb_pad.next_pitch(0.0, ry=-1.0, dt=0.5), 0.0)

    def test_head_pitch_stays_inside_the_limits(self):
        p = 0.0
        for _ in range(200):
            p = vb_pad.next_pitch(p, ry=1.0, dt=0.1)
        self.assertAlmostEqual(p, vb_pad.PITCH_LIMIT_DEG)
        for _ in range(400):
            p = vb_pad.next_pitch(p, ry=-1.0, dt=0.1)
        self.assertAlmostEqual(p, -vb_pad.PITCH_LIMIT_DEG)

    def test_triggers_and_bumpers(self):
        f = vb_pad.frame(pad(lt=0.25, rt=1.0, lb=True, rb=False), pitch_deg=0.0).as_dict()["vr"]
        L, R = f[S.HAND_NAMES[S.HAND_LEFT]], f[S.HAND_NAMES[S.HAND_RIGHT]]
        self.assertEqual((L["trigger"], R["trigger"]), (0.25, 1.0))
        self.assertEqual((L["squeeze"], R["squeeze"]), (1.0, 0.0))

    def test_face_buttons_clicks_and_menus(self):
        f = vb_pad.frame(pad(a=True, b=False, x=True, y=True, ls=True, rs=False, start=True, back=False),
                         pitch_deg=0.0).as_dict()["vr"]
        L, R = f[S.HAND_NAMES[S.HAND_LEFT]], f[S.HAND_NAMES[S.HAND_RIGHT]]
        self.assertEqual((R["a"], R["b"]), (True, False))
        self.assertEqual((L["x"], L["y"]), (True, True))
        self.assertEqual((L["stick_click"], R["stick_click"]), (True, False))
        self.assertEqual((L["menu"], R["menu"]), (True, False))   # Start = the left menu button, Back = the right one

    def test_deadzone(self):
        f = vb_pad.frame(pad(lx=0.05, ly=-0.08, rx=0.06), pitch_deg=0.0).as_dict()["vr"]
        self.assertEqual(f[S.HAND_NAMES[S.HAND_LEFT]]["stick"], [0.0, 0.0])
        self.assertEqual(f[S.HAND_NAMES[S.HAND_RIGHT]]["stick"], [0.0, 0.0])

    def test_hands_in_front_and_the_gun_hand_aims_with_the_head(self):
        level = vb_pad.frame(pad(), pitch_deg=0.0).as_dict()["vr"][S.HAND_NAMES[S.HAND_RIGHT]]
        up = vb_pad.frame(pad(), pitch_deg=30.0).as_dict()["vr"][S.HAND_NAMES[S.HAND_RIGHT]]
        g = level["grip_pose"]
        self.assertLess(g["p"][2], 0.0)              # in front (OpenXR: -Z is forward)
        self.assertGreater(g["p"][0], 0.0)           # right hand on the right
        self.assertLess(g["p"][1], S.DEFAULT_HEAD["y"])   # below the eyes
        # aiming up: the aim pose's forward axis tilts up (a quaternion other than the level one)
        self.assertNotEqual(level["aim_pose"]["q"], up["aim_pose"]["q"])

    def test_frame_writes_through_vb_input(self):
        import vb_input
        f = vb_pad.frame(pad(rt=1.0), pitch_deg=0.0)
        vb_input.write(f)
        with open(S.INPUT_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
        self.assertEqual(d["mode"], {"poses": "set", "buttons": "set"})
        self.assertEqual(d["vr"][S.HAND_NAMES[S.HAND_RIGHT]]["trigger"], 1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
