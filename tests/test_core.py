import itertools
import random
import unittest

import cv2
import numpy as np
from pydantic import ValidationError

from server import ambulance, autozones, cameras, controller, ground, guide
from server.analysis import JunctionAnalyzer, condition, turn_type
from server.risk import time_to_collision
from server.schemas import JunctionConfig, Settings
from server.signals import decide, simulate

SIZE = (1000, 1000)


def box(x, y, w=60, h=60):
    return [x - w / 2, y - h, x + w / 2, y]


def rect(x1, y1, x2, y2):
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def junction(**extra):
    data = {"approaches": [
        {"id": "A", "direction": "N", "region": rect(.4, 0, .6, .4), "stop_line": [[.4, .35], [.6, .35]]},
        {"id": "B", "direction": "E", "region": rect(.6, .4, 1, .6), "exit": rect(.85, .4, 1, .6)},
        {"id": "C", "direction": "S", "region": rect(.4, .6, .6, 1)},
        {"id": "D", "direction": "W", "region": rect(0, .4, .4, .6)}]}
    data.update(extra)
    return JunctionConfig.model_validate(data)


def run(config, seconds, scene, fps=8):
    analyzer = JunctionAnalyzer(config, SIZE, Settings(long_wait_s=20))
    for i in range(int(seconds * fps) + 1):
        analyzer.update(i / fps, scene(i / fps))
    return analyzer.report(seconds, fps)


def demand(queue=(0, 0, 0, 0), waiting=0, longest=0, on_crossing=0, measured=True):
    return {"t": 0, "approaches": {a: {"queue": q, "vehicles": q, "wait_s": q * 5, "density": min(1, q / 10)}
                                   for a, q in zip("ABCD", queue)},
            "pedestrians": {"measured": measured, "waiting": waiting, "longest_wait_s": longest,
                            "on_crossing": on_crossing, "blocked_crossings": 0, "on_road": 0}}


class ConfigTests(unittest.TestCase):
    def test_default_plan_is_one_approach_at_a_time(self):
        self.assertEqual([p.approaches for p in junction().plan.phases], [["A"], ["B"], ["C"], ["D"]])

    def test_detection_only_run(self):
        result = run(JunctionConfig(), 3, lambda t: [(1, "car", box(500, 500)), (2, "person", box(200, 200, 20, 50))])
        self.assertEqual((result["overview"]["vehicles"], result["overview"]["pedestrians"]), (1, 1))
        self.assertEqual((result["plan"], result["events"]), ([], []))
        self.assertTrue(result["dependencies"][0].startswith("Detection only"))

    def test_conflicting_phase_rejected(self):
        plan = {"phases": [{"id": "x", "approaches": ["A", "B"]}, {"id": "y", "approaches": ["C", "D"]}]}
        with self.assertRaises(ValidationError):
            junction(plan=plan)
        plan["compatible_pairs"] = [["B", "A"], ["C", "D"]]
        self.assertEqual(len(junction(plan=plan).plan.phases), 2)

    def test_unsafe_timings_and_unserved_approach_rejected(self):
        for plan in ({"amber_s": 1}, {"all_red_s": 0}, {"min_green_s": 50, "max_green_s": 20},
                     {"phases": [{"id": "x", "approaches": ["A"]}]}):
            with self.assertRaises(ValidationError):
                junction(plan=plan)

    def test_bow_tie_calibration_rejected(self):
        with self.assertRaises(ValidationError):
            junction(calibration={"points": [[0, 0], [1, 1], [1, 0], [0, 1]], "width_m": 10, "length_m": 10})


class VehicleTests(unittest.TestCase):
    def test_queue_wait_and_counts(self):
        result = run(junction(), 30, lambda t: [(1, "car", box(500, 200)), (2, "auto_rickshaw", box(500, 280)),
                                                (3, "bus", box(100 + 20 * t, 500))])
        a = result["approaches"][0]
        self.assertEqual((a["vehicle_count"], a["peak_queue"]), (2, 2))
        self.assertAlmostEqual(a["average_wait_s"], 29.4, delta=1.0)
        self.assertEqual(a["by_type"]["auto_rickshaw"], 1)
        self.assertEqual(result["overview"]["vehicles"], 3)

    def test_stop_line_throughput_and_turn(self):
        def scene(t):  # enters from north, passes the stop line, leaves east (a left turn)
            x, y = (500, 100 + 100 * t) if t < 4 else (500 + 100 * (t - 4), 500)
            return [(1, "car", box(x, y, 40, 40))]

        result = run(junction(), 8, scene)
        self.assertEqual(result["approaches"][0]["throughput"], 1)
        self.assertEqual(result["approaches"][0]["turns"], {"left": 1})
        self.assertEqual(result["approaches"][1]["vehicle_count"], 0)

    def test_one_vehicle_is_never_busy(self):
        self.assertEqual([condition(1, 0.9), condition(3, 0.1), condition(3, 0.7), condition(12, 0.2)],
                         ["Light", "Moderate", "Heavy", "Severe"])

    def test_turn_geometry(self):
        self.assertEqual([turn_type("S", x) for x in "WNE"], ["left", "straight", "right"])
        self.assertIsNone(turn_type(None, "N"))

    def test_missing_approach_marked_not_configured(self):
        config = JunctionConfig.model_validate({"approaches": [{"id": "A", "region": rect(0, 0, 1, 1)}]})
        result = run(config, 2, lambda t: [])
        self.assertEqual([a["configured"] for a in result["approaches"]], [True, False, False, False])


class SafetyTests(unittest.TestCase):
    crossing = {"crossings": [{"id": "X1", "approach": "A", "polygon": rect(.4, .3, .6, .4)}],
                "waiting_zones": [{"id": "W1", "approach": "A", "polygon": rect(.3, .3, .39, .4)}]}

    def categories(self, result):
        return {e["category"]: e for e in result["events"]}

    def test_blocked_crossing(self):
        result = run(junction(**self.crossing), 8, lambda t: [(1, "car", box(500, 370))])
        self.assertEqual(self.categories(result)["Blocked pedestrian crossing"]["basis"], "observed")

    def test_long_wait_and_waiting_time(self):
        result = run(junction(**self.crossing), 30, lambda t: [(1, "person", box(340, 360, 20, 50))])
        self.assertAlmostEqual(result["pedestrians"]["longest_wait_s"], 30, delta=0.5)
        self.assertIn("Long pedestrian wait", self.categories(result))
        self.assertEqual(result["overview"]["alerts"], 0)

    def test_outside_crossing(self):
        result = run(junction(**self.crossing), 5, lambda t: [(1, "person", box(420 + 25 * t, 200, 20, 50))])
        self.assertIn("Crossing outside marked crossing", self.categories(result))

    def test_pet_for_crossing_paths_only(self):
        config = junction(**self.crossing)

        def crossing_paths(t):
            out = [(1, "person", box(300 + 100 * t, 380, 20, 50))]  # at x=500 when t=2
            if 1.5 <= t <= 4.5:
                out.append((2, "car", box(500, 380 + 200 * (t - 3.0), 40, 30)))  # there at t=3
            return out

        events = self.categories(run(config, 5, crossing_paths))
        self.assertLess(events["Crossing paths with short gap (PET)"]["metric"]["pet_s"], 2)

        def parallel(t):
            return [(1, "person", box(500, 380 - 40 * t, 20, 50)), (2, "car", box(580, 100 + 150 * t, 40, 30))]

        self.assertNotIn("Crossing paths with short gap (PET)", self.categories(run(config, 4, parallel)))

    def test_ttc_needs_calibration(self):
        scene = lambda t: [(1, "person", box(500, 350, 20, 50)), (2, "car", box(500, 20 + 160 * t, 40, 30))]
        plain = run(junction(**self.crossing), 1.8, scene)
        self.assertFalse([e for e in plain["events"] if "TTC" in e["category"]])
        calibration = {"points": rect(0, 0, 1, 1), "width_m": 50, "length_m": 50}
        result = run(junction(calibration=calibration, **self.crossing), 1.8, scene)
        self.assertIn("Collision-course conflict (TTC)", self.categories(result))

    def test_ttc_formula(self):
        self.assertAlmostEqual(time_to_collision((0, 0), (0, 0), (8, 0), (-8, 0)), 1.0)
        self.assertIsNone(time_to_collision((0, 0), (0, 0), (8, 5), (-8, 0)))
        self.assertIsNone(time_to_collision((0, 0), (0, 0), (8, 0), (8, 0)))


class SignalTests(unittest.TestCase):
    def test_pedestrian_on_crossing_holds_red(self):
        d = decide(demand((20, 0, 0, 0), on_crossing=1), junction(), {})
        self.assertEqual((d["type"], d["approaches"]), ("clearance", []))

    def test_long_waiting_pedestrian_beats_big_queue(self):
        d = decide(demand((30, 0, 0, 0), waiting=1, longest=70), junction(), {})
        self.assertEqual(d["type"], "pedestrian")
        self.assertGreaterEqual(d["walk_s"], 7)
        self.assertEqual(d["clearance_s"], 15)

    def test_starved_phase_served_before_largest_queue(self):
        d = decide(demand((30, 1, 0, 0)), junction(), {"PB": 200})
        self.assertEqual(d["approaches"], ["B"])

    def test_green_shortened_for_waiting_pedestrians(self):
        d = decide(demand((30, 0, 0, 0), waiting=1, longest=40), junction(), {})
        self.assertEqual((d["type"], d["green_s"]), ("vehicle", 14))

    def test_signal_state_unknown_and_unmeasured_pedestrians_flagged(self):
        d = decide(demand(measured=False), junction(), {})
        self.assertEqual(d["type"], "hold")
        self.assertTrue(d["signal_state"].startswith("Unknown"))
        self.assertTrue(any("UNKNOWN" in c for c in d["constraints"]))

    def test_constant_demand_starves_nobody(self):
        snapshots = [{**demand((30, 4, 2, 1), waiting=25, longest=200), "t": t} for t in range(900)]
        plan = simulate(snapshots, junction())
        for letter in "ABCD":
            starts = [0] + [s["start_s"] for s in plan if s["approaches"] == [letter]] + [900]
            self.assertLess(max(b - a for a, b in zip(starts, starts[1:])), 250, letter)
        starts = [0] + [s["start_s"] for s in plan if s["type"] == "pedestrian"] + [900]
        self.assertLess(max(b - a for a, b in zip(starts, starts[1:])), 150)

    def test_safety_invariants_over_random_demand(self):
        config = junction(plan={"compatible_pairs": [["A", "C"]], "phases": [
            {"id": "NS", "approaches": ["A", "C"]}, {"id": "E", "approaches": ["B"]},
            {"id": "W", "approaches": ["D"]}]})
        random.seed(7)
        snapshots = []
        for t in range(3000):
            s = demand([random.randint(0, 40) for _ in range(4)], random.choice([0, 0, 3]),
                       random.randint(0, 150), random.choice([0, 0, 0, 2]))
            s["t"] = t
            snapshots.append(s)
        plan = simulate(snapshots, config)
        previous_end = 0
        for step in plan:
            self.assertGreaterEqual(step["start_s"], previous_end - 0.05)  # never overlapping
            previous_end = step["end_s"]
            for pair in itertools.combinations(step["approaches"], 2):
                self.assertEqual(set(pair), {"A", "C"})
            if step["type"] == "vehicle":
                self.assertTrue(config.plan.min_green_s <= step["green_s"] <= config.plan.max_green_s)
                self.assertGreaterEqual(step["end_s"] - step["start_s"], step["green_s"] + 6 - 0.05)
                self.assertEqual(step["pedestrians"]["on_crossing"], 0)
            if step["type"] == "pedestrian":
                self.assertEqual(step["approaches"], [])
        self.assertEqual({s["type"] for s in plan}, {"vehicle", "pedestrian", "clearance"})


class UnmarkedCrossingTests(unittest.TestCase):
    def test_people_on_road_hold_traffic_when_crossings_are_unknown(self):
        state = demand((20, 0, 0, 0), measured=False)
        state["pedestrians"]["on_road"] = 1
        self.assertEqual(decide(state, junction(), {})["type"], "clearance")
        marked = junction(crossings=[{"id": "X1", "polygon": rect(.4, .3, .6, .4)}])
        self.assertEqual(decide(state, marked, {})["type"], "vehicle")


class AutomaticSetupTests(unittest.TestCase):
    @staticmethod
    def traffic(t):
        out = [(99, "car", box(900, 900))]  # parked for the whole clip
        for k in range(4):
            if k * 6 <= t < k * 6 + 6:  # from the left, heading right
                out.append((k + 1, "car", box(50 + 140 * (t - k * 6), 500)))
            if k * 6 + 2 <= t < k * 6 + 8:  # from the top of the picture, heading down
                out.append((k + 10, "bus", box(500, 80 + 140 * (t - k * 6 - 2))))
        return out

    def test_approaches_learned_from_movement(self):
        frames = [(i / 6, self.traffic(i / 6)) for i in range(180)]
        data, members, parked = autozones.learn(frames, SIZE)
        self.assertEqual(sorted(a["name"] for a in data["approaches"]), ["Far side", "Left side"])
        self.assertEqual(parked, {99})
        self.assertEqual(len({members[k] for k in (1, 2, 3, 4)}), 1)
        self.assertNotEqual(members[1], members[10])
        config = JunctionConfig.model_validate(data)
        self.assertEqual((config.crossings, config.waiting_zones), ([], []))
        analyzer = JunctionAnalyzer(config, SIZE, Settings(), members)
        for t, detections in frames:
            analyzer.update(t, [d for d in detections if d[0] not in parked])
        result = analyzer.report(30, 6)
        self.assertEqual([a["vehicle_count"] for a in result["approaches"] if a["configured"]], [4, 4])
        self.assertTrue(result["live"])

    def test_too_little_movement_means_no_guess(self):
        frames = [(i / 6, [(1, "car", box(100 + 20 * i, 500))]) for i in range(30)]
        data, members, _ = autozones.learn(frames, SIZE)
        self.assertEqual((data["approaches"], members), ([], {}))

    def test_camera_recognition(self):
        random.seed(3)
        view = [random.randint(0, 255) for _ in range(96 * 72)]
        other = [random.randint(0, 255) for _ in range(96 * 72)]
        known = {"pixels": view, "aspect": 1.333}
        brighter = {"pixels": [min(255, v + 12) for v in view], "aspect": 1.333}
        self.assertGreater(cameras.similarity(known, brighter), cameras.MATCH)
        self.assertLess(cameras.similarity(known, {"pixels": other, "aspect": 1.333}), cameras.MATCH)
        self.assertEqual(cameras.similarity(known, {"pixels": view, "aspect": 1.778}), 0)


class GroundTests(unittest.TestCase):
    def test_ground_and_picture_are_inverse(self):
        camera = ground.Camera((800, 600), 120, 8)
        for point in ((400, 400), (50, 590), (700, 200)):
            back = camera.picture(*camera.ground(*point))
            self.assertAlmostEqual(back[0], point[0], places=3)
            self.assertAlmostEqual(back[1], point[1], places=3)

    def test_points_above_the_horizon_stay_within_range(self):
        camera = ground.Camera((800, 600), 120, 8)
        self.assertAlmostEqual(camera.ground(400, 0)[1], ground.FAR_M, delta=0.5)

    def scene_frames(self, camera):
        """People of normal height standing at many distances, drawn as the camera would see them."""
        frames = []
        for step, z in enumerate(np.linspace(10, 60, 60)):
            u, foot = camera.picture((step % 5) - 2, z)
            tall = foot - camera.horizon
            height = tall * 1.7 / camera.height
            frames.append((step / 6, [(step, "person", [u - 5, foot - height, u + 5, foot])]))
        return frames

    def test_camera_estimate_recovers_a_known_camera(self):
        truth = ground.Camera((800, 600), 130, 7)
        found = ground.estimate_camera(self.scene_frames(truth), (800, 600))
        self.assertEqual(found.basis, "estimated")
        self.assertAlmostEqual(found.horizon, 130, delta=6)
        self.assertAlmostEqual(found.height, 7, delta=0.5)

    def test_camera_is_marked_assumed_without_enough_to_go_on(self):
        self.assertEqual(ground.estimate_camera([(0, [])], (800, 600)).basis, "assumed")

    def test_crossing_stripes_stay_inside_and_leave_gaps(self):
        outline = [[0, 0], [12, 0], [12, 3], [0, 3]]
        stripes = ground._stripes(outline)
        self.assertGreaterEqual(len(stripes), 8)
        area = sum(cv2.contourArea(np.array(s, np.float32)) for s in stripes)
        self.assertAlmostEqual(area, 18, delta=2)
        self.assertTrue(all(-0.01 <= x <= 12.01 and -0.01 <= z <= 3.01 for s in stripes for x, z in s))

    def test_scene_follows_a_vehicle_and_marks_waiting(self):
        config = JunctionConfig.model_validate({"approaches": []})
        camera = ground.Camera((800, 600), 120, 8)
        history = []
        for i in range(48):
            u, v = camera.picture(0, 40 - i * 0.5)  # driving towards the camera
            history.append((i / 6, [(7, "car", [u - 20, v - 30, u + 20, v])], set(), {7} if i > 40 else set()))
        scene = ground.build_scene(history, (800, 600), 6, config, {}, set())
        car = scene["objects"][0]
        first, last = car["frames"][0], car["frames"][-1]
        self.assertLess(last[2], first[2])
        self.assertAlmostEqual(abs(car["frames"][20][3]), np.pi, delta=0.2)  # heading back towards the camera
        self.assertEqual(first[4], 0)
        self.assertEqual(last[4], ground.WAITING)


class ControllerTests(unittest.TestCase):
    """The safety rules of officer control."""
    PERSON = {"count": 1, "where": "a crossing"}

    def setUp(self):
        square = [[0, 0], [0.1, 0], [0.1, 0.1]]
        self.config = JunctionConfig.model_validate(
            {"approaches": [{"id": i, "region": square} for i in "ABC"]})
        self.plan = self.config.plan  # min 10, max 60, amber 4, all red 2
        self.c = controller.Controller(self.config, 0)

    def at(self, t, hold=None):
        self.c.tick(t, hold)
        return self.c.stage, self.c.phase if self.c.stage in ("green", "amber") else None

    def test_green_waits_for_the_all_red_pause(self):
        self.c.command("go", 0.5, None, "PA")
        self.assertEqual(self.at(1.9), ("clearing", None))
        self.assertEqual(self.at(2.0), ("green", "PA"))

    def test_change_respects_minimum_green_amber_and_all_red(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("go", 5, None, "PB")
        self.assertEqual(self.at(12.9), ("green", "PA"))
        self.assertEqual(self.at(13.0), ("amber", "PA"))
        self.assertEqual(self.at(16.9), ("amber", "PA"))
        self.assertEqual(self.at(18.9), ("clearing", None))
        self.assertEqual(self.at(19.0), ("green", "PB"))

    def test_stop_skips_the_minimum_green_but_still_shows_amber(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("stop", 8, None)
        self.assertEqual(self.at(8), ("amber", "PA"))
        self.assertEqual(self.at(14), ("red", None))
        self.assertEqual(self.at(500), ("red", None))

    def test_a_green_that_has_only_just_lit_stays_on_briefly(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("stop", 3.1, None)
        self.assertEqual(self.at(5.9), ("green", "PA"))
        self.assertEqual(self.at(6.0), ("amber", "PA"))

    def test_green_ends_at_the_maximum(self):
        self.c.command("go", 3, None, "PA")
        self.assertEqual(self.at(62.9), ("green", "PA"))
        self.assertEqual(self.at(63.0), ("amber", "PA"))
        self.assertIn("maximum", self.c.note)
        self.assertEqual(self.at(70), ("red", None))

    def test_maximum_green_holds_even_if_nobody_looked_for_a_while(self):
        self.c.command("go", 3, None, "PA")
        self.c.tick(500, self.PERSON)
        self.assertEqual((self.c.stage, self.c.since), ("red", 69))  # lit and ended on time

    def test_repeating_the_same_green_does_not_extend_it(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("go", 50, None, "PA")
        self.assertEqual(self.at(63.0), ("amber", "PA"))
        self.assertEqual(self.at(80), ("red", None))

    def test_no_green_while_people_are_in_the_way(self):
        with self.assertRaises(controller.Refused):
            self.c.command("go", 3, self.PERSON, "PA")
        self.assertEqual(self.at(30), ("red", None))

    def test_people_end_a_running_green_through_amber(self):
        self.c.command("go", 3, None, "PA")
        self.assertEqual(self.at(5, self.PERSON), ("amber", "PA"))
        self.assertEqual(self.at(11, self.PERSON), ("red", None))

    def test_queued_green_waits_until_people_are_clear(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("go", 4, None, "PB")
        self.assertEqual(self.at(13), ("amber", "PA"))
        self.assertEqual(self.at(40, self.PERSON), ("clearing", None))
        self.assertEqual(self.at(41), ("green", "PB"))
        self.assertEqual(self.at(50.9), ("green", "PB"))  # a full green from when it really started

    def test_walk_is_never_cut_short(self):
        self.c.command("walk", 3, None, waiting=2)
        self.assertEqual(self.at(3), ("walk", None))
        walk, clear = self.c.walk_s, self.c.clear_s
        self.c.command("go", 4, None, "PA")
        self.c.command("stop", 5, None)
        self.c.command("go", 6, None, "PA")
        self.assertEqual(self.at(3 + walk - 0.1), ("walk", None))
        self.assertEqual(self.at(3 + walk + clear - 0.1), ("walk_clear", None))
        self.assertEqual(self.at(3 + walk + clear + 1.9), ("clearing", None))
        self.assertEqual(self.at(3 + walk + clear + 2.0), ("green", "PA"))

    def test_walk_after_a_green_clears_the_road_first(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("walk", 20, None)
        self.assertEqual(self.at(20), ("amber", "PA"))
        self.assertEqual(self.at(25.9), ("clearing", None))
        self.assertEqual(self.at(26), ("walk", None))

    def test_release_ends_with_every_road_red(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("release", 4, None)
        self.at(12.9)
        self.assertFalse(self.c.released)
        self.at(19.1)
        self.assertTrue(self.c.released)

    def test_release_from_all_red_is_not_forgotten(self):
        self.c.command("stop", 3, None)
        self.c.command("release", 10, None)
        self.assertTrue(self.c.released)
        self.c.tick(10, None)  # the server looks again straight afterwards
        self.assertTrue(self.c.released)
        self.c.command("go", 11, None, "PA")
        self.assertFalse(self.c.released)

    def test_taking_over_keeps_what_is_on_screen(self):
        step = {"type": "vehicle", "phase": "PB", "start_s": 20, "green_s": 12}
        self.assertEqual(controller.Controller.take_over(self.config, step, 25, 100, None).stage, "green")
        self.assertEqual(controller.Controller.take_over(self.config, step, 33, 100, None).stage, "amber")
        self.assertEqual(controller.Controller.take_over(self.config, step, 25, 100, self.PERSON).stage, "clearing")

    def test_people_rule_matches_what_is_marked(self):
        live = [{"t": 1.0, "pedestrians": {"on_crossing": 0, "on_road": 2}}]
        self.assertIsNone(controller.people_in_the_way(live, True, 1.5))
        self.assertEqual(controller.people_in_the_way(live, False, 1.5)["count"], 2)
        self.assertIsNone(controller.people_in_the_way(live, False, 9))

    def test_random_commands_never_break_the_rules(self):
        """Every change of light is recorded, including any that happen between two looks."""
        for seed in range(300):
            rng = random.Random(seed)
            c = controller.Controller(self.config, 0)
            changes, t, hold = [], 0.0, None
            enter = c._enter

            def record(stage, at):
                enter(stage, at)
                changes.append((at, stage, c.phase, bool(hold), c.walk_s, c.clear_s, t))
            c._enter = record
            while t < 600:
                t = round(t + 0.1, 1)
                if rng.random() < 0.004:
                    hold = None if hold else self.PERSON
                if rng.random() < 0.025:
                    command = rng.choice(["go", "go", "go", "walk", "stop", "release"])
                    try:
                        c.command(command, t, hold, rng.choice(["PA", "PB", "PC"]))
                    except controller.Refused:
                        self.assertIsNotNone(hold)
                c.tick(t, hold)
            for (start, stage, phase, _, walk, clear, _), (end, after, other, held, *_, seen) in zip(changes, changes[1:]):
                length = end - start + 1e-6
                if stage == "green":
                    self.assertEqual((after, other), ("amber", phase))  # never straight to red or another green
                    self.assertLessEqual(length, self.plan.max_green_s + 0.11)
                    if not held:  # only people in the way may cut a green shorter than this
                        self.assertGreaterEqual(length, controller.SHORTEST_GREEN_S)
                elif stage == "amber":
                    self.assertEqual(after, "clearing")
                    self.assertGreaterEqual(length, self.plan.amber_s)
                elif stage == "clearing":
                    self.assertIn(after, ("green", "walk", "red"))
                    self.assertGreaterEqual(length, self.plan.all_red_s)
                elif stage == "red":
                    self.assertIn(after, ("green", "walk"))
                elif stage == "walk":
                    self.assertEqual(after, "walk_clear")
                    self.assertGreaterEqual(length, walk)
                elif stage == "walk_clear":
                    self.assertEqual(after, "clearing")
                    self.assertGreaterEqual(length, clear)
                if after == "green":
                    self.assertFalse(held)  # never starts with people in the way

    # ----- ambulance priority -----
    def test_ambulance_cuts_another_green_early_but_keeps_amber_and_all_red(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("emergency", 7, None, "PB")
        self.assertEqual(self.at(7), ("amber", "PA"))
        self.assertEqual(self.at(10.9), ("amber", "PA"))
        self.assertEqual(self.at(12.9), ("clearing", None))
        self.assertEqual(self.at(13.0), ("green", "PB"))
        self.assertTrue(self.c.state(13, None)["ambulance"]["green"])

    def test_ambulance_never_cuts_the_walk(self):
        self.c.command("walk", 3, None)
        self.c.command("emergency", 4, None, "PB")
        ends = 3 + self.c.walk_s + self.c.clear_s
        self.assertEqual(self.at(3 + self.c.walk_s - 0.1)[0], "walk")
        self.assertEqual(self.at(ends - 0.1)[0], "walk_clear")
        self.assertEqual(self.c.state(ends - 0.1, None)["ambulance"]["waiting_for"], "walk")
        self.assertEqual(self.at(ends + self.plan.all_red_s), ("green", "PB"))

    def test_ambulance_waits_for_people_and_comes_back_after_them(self):
        self.c.command("emergency", 3, self.PERSON, "PA")
        self.assertEqual(self.at(30, self.PERSON)[0], "red")
        self.assertEqual(self.c.state(30, self.PERSON)["ambulance"]["waiting_for"], "people")
        self.assertEqual(self.at(31), ("green", "PA"))
        self.assertEqual(self.at(35, self.PERSON), ("amber", "PA"))
        self.assertEqual(self.at(42, self.PERSON)[0], "clearing")
        self.assertEqual(self.at(43), ("green", "PA"))

    def test_other_greens_are_refused_during_ambulance_priority(self):
        self.c.command("emergency", 3, None, "PA")
        for command, phase in (("go", "PB"), ("walk", None)):
            with self.assertRaises(controller.Refused):
                self.c.command(command, 4, None, phase)
        self.assertEqual(self.at(20), ("green", "PA"))

    def test_stop_cancels_ambulance_priority(self):
        self.c.command("emergency", 3, None, "PA")
        self.c.command("stop", 10, None)
        self.assertEqual(self.at(20), ("red", None))
        self.assertIsNone(self.c.state(20, None)["ambulance"])

    def test_passed_ends_the_green_and_leaves_the_officer_in_control(self):
        self.c.command("emergency", 3, None, "PA")
        self.c.command("passed", 8, None)
        self.assertEqual(self.at(8), ("amber", "PA"))
        self.assertEqual(self.at(20), ("red", None))
        self.assertFalse(self.c.released)

    def test_passed_hands_back_if_the_system_was_in_charge(self):
        self.c.command("emergency", 3, None, "PA", from_system=True)
        self.c.command("passed", 8, None)
        self.assertEqual(self.at(8), ("amber", "PA"))
        self.assertFalse(self.c.released)
        self.at(14.1)
        self.assertTrue(self.c.released)

    def test_ambulance_green_still_has_a_maximum(self):
        self.c.command("emergency", 3, None, "PA", from_system=True)
        self.assertEqual(self.at(62.9), ("green", "PA"))
        self.assertEqual(self.at(63), ("amber", "PA"))
        self.assertEqual(self.at(100), ("red", None))
        self.assertIsNone(self.c.state(100, None)["ambulance"])
        self.assertIn("maximum", self.c.note)
        self.assertFalse(self.c.released)

    def test_second_ambulance_moves_the_priority(self):
        self.c.command("emergency", 3, None, "PA")
        self.c.command("emergency", 10, None, "PB")
        self.assertEqual(self.at(10), ("amber", "PA"))
        self.assertEqual(self.at(16), ("green", "PB"))

    def test_passed_without_priority_is_refused(self):
        with self.assertRaises(controller.Refused):
            self.c.command("passed", 3, None)

    def test_an_ordinary_change_after_an_ambulance_respects_the_minimum_green_again(self):
        self.c.command("emergency", 3, None, "PA")
        self.c.command("passed", 8, None)
        self.c.command("go", 20, None, "PB")
        self.c.command("go", 22, None, "PC")
        self.assertEqual(self.at(29.9), ("green", "PB"))
        self.assertEqual(self.at(30.0), ("amber", "PB"))


class GuideTests(unittest.TestCase):
    """The checks, release order and steps shown to the officer."""
    PERSON = {"count": 1, "where": "the road"}

    def setUp(self):
        self.config = junction()  # no crossings; min 10, max 60, amber 4, all red 2
        self.c = controller.Controller(self.config, 0)

    def ask(self, now, state, hold=None):
        self.c.tick(now, hold)
        return guide.build(self.config, [{"start_s": 0}], [state], 0, hold, self.c, now)

    def press(self, view, now, state, hold=None):
        action = next(s["action"] for s in view["steps"] if s["action"])
        self.c.command(action["command"], now, hold, action["phase"])
        return self.ask(now, state, hold)

    @staticmethod
    def current(view):
        return next(s["text"] for s in view["steps"] if s["status"] == "now")

    def decided(self, view):
        found = [c["id"] for c in view["checks"] if c["decides"]]
        self.assertEqual(len(found), 1)
        return found[0]

    def test_busiest_road_is_released_first_and_the_rest_are_ranked(self):
        view = self.ask(3, demand((2, 9, 4, 0)))
        self.assertEqual(view["headline"], "Release Road B first")
        self.assertEqual([(r["phase"], r["rank"]) for r in view["order"]],
                         [("PB", 1), ("PC", 2), ("PA", 3), ("PD", None)])
        self.assertEqual(self.decided(view), "busiest")
        self.assertEqual(view["steps"][0]["action"], {"command": "go", "phase": "PB", "label": "Give green to Road B"})

    def test_a_road_that_waited_too_long_goes_first(self):
        self.c.served = {"PA": -200, "PB": 0, "PC": 0, "PD": 0}
        view = self.ask(3, demand((1, 20, 0, 0)))
        self.assertEqual(view["order"][0]["phase"], "PA")
        self.assertIn("No green for", view["order"][0]["why"])
        self.assertEqual(self.decided(view), "overdue")

    def test_unmeasured_pedestrians_are_shown_as_unknown(self):
        view = self.ask(3, demand((1, 0, 0, 0), measured=False))
        waiting = next(c for c in view["checks"] if c["id"] == "waiting")
        self.assertEqual(waiting["level"], "unknown")

    def test_following_the_steps_gives_the_green_then_moves_to_the_next_road(self):
        state = demand((2, 9, 0, 0))
        view = self.press(self.ask(3, state), 3, state)
        self.assertEqual(self.c.state(3, None)["stage"], "green")
        self.assertEqual(self.current(view), "Road B is green")
        green = decide(state, self.config, {})["green_s"]
        self.assertEqual(self.current(self.ask(3 + green - 1, state)), "Road B is green")
        quieter = demand((6, 1, 0, 0))
        view = self.ask(3 + green + 0.5, quieter)
        self.assertEqual(view["headline"], "Release Road A first")
        view = self.press(view, 3 + green + 0.5, quieter)
        self.assertEqual(self.current(view), "Stopping Road B")

    def test_the_minimum_green_is_shown_before_a_switch(self):
        self.c.command("go", 3, None, "PA")
        view = self.ask(5, demand((0, 9, 0, 0)))
        self.assertEqual(self.current(view), "Road A keeps green for 8 s more")
        view = self.press(view, 5, demand((0, 9, 0, 0)))
        self.assertEqual(self.current(view), "Road A keeps green for 8 s more")

    def test_advice_stays_put_long_enough_to_be_followed(self):
        self.ask(3, demand((0, 9, 0, 0)))
        self.assertEqual(self.ask(12, demand((9, 0, 0, 0)))["headline"], "Release Road B first")
        self.assertEqual(self.ask(13.5, demand((9, 0, 0, 0)))["headline"], "Release Road A first")

    def test_people_in_the_way_turn_the_advice_into_stop(self):
        state = demand((0, 9, 0, 0))
        self.press(self.ask(3, state), 3, state)
        view = self.ask(4, state, self.PERSON)
        self.assertEqual((view["headline"], view["steps"][0]["text"]), ("Stop all vehicles", "Stop all vehicles"))
        self.assertEqual(self.decided(view), "crossing")
        self.assertEqual(self.current(self.ask(12, state, self.PERSON)), "Wait until the road is clear")
        self.assertEqual(self.ask(13, state)["headline"], "Release Road B first")

    def test_walk_steps_and_the_turn_is_remembered(self):
        state = demand((3, 0, 0, 0), waiting=2, longest=90)
        view = self.press(self.ask(3, state), 3, state)
        self.assertEqual(self.current(view), "People cross")
        self.assertEqual(self.current(self.ask(11, state)), "Wait for them to finish")
        view = self.ask(40, state)
        self.assertEqual(self.c.served["PED"], 25)
        self.assertEqual(view["headline"], "Release Road A first")

    def test_ambulance_steps(self):
        self.c.command("go", 3, None, "PA")
        self.c.command("emergency", 5, None, "PB")
        state = demand((9, 0, 0, 0))
        view = self.ask(5, state)
        self.assertEqual((view["order"][0]["phase"], self.decided(view)), ("PB", "ambulance"))
        self.assertEqual(self.current(view), "Stopping the other roads")
        view = self.ask(20, state)
        self.assertEqual(self.current(view), "Keep Road B green")
        self.press(view, 20, state)
        self.assertIsNone(self.c.ambulance)

    def test_every_button_the_steps_offer_is_allowed(self):
        random.seed(11)
        now, state, hold = 3.0, demand((1, 2, 3, 4)), None
        offered = set()
        for _ in range(4000):
            now += random.choice([0.4, 1, 3, 9])
            if random.random() < 0.2:
                state = demand([random.randint(0, 12) for _ in range(4)], random.choice([0, 0, 2]),
                               random.randint(0, 100))
            if random.random() < 0.08:
                hold = None if hold else self.PERSON
            view = self.ask(now, state, hold)
            self.assertEqual(sum(s["status"] == "now" for s in view["steps"]), 1, view["steps"])
            self.decided(view)
            actions = [s["action"] for s in view["steps"] if s["action"]]
            self.assertLessEqual(len(actions), 1)
            if actions and random.random() < 0.5:
                offered.add(actions[0]["command"])
                self.press(view, now, state, hold)  # raises Refused if the guide offered something unsafe
            elif random.random() < 0.02 and not hold:
                self.c.command("emergency", now, hold, random.choice(["PA", "PB"]))
            if self.c.released:
                self.c = controller.Controller(self.config, now)
        self.assertEqual(offered, {"go", "walk", "passed"})

    def test_suggestions_are_explained_with_the_decision_that_was_made(self):
        config = junction(crossings=[{"id": "X1", "polygon": rect(.4, .3, .6, .4)}])
        random.seed(5)
        live = [{**demand([random.randint(0, 30) for _ in range(4)], random.choice([0, 0, 3]),
                          random.randint(0, 150), random.choice([0, 0, 0, 1])), "t": t} for t in range(1200)]
        plan = simulate(live, config)
        for step in plan:
            view = guide.build(config, plan, live, step["start_s"], None)
            self.assertEqual(view["decision"], step["type"])
            if step["type"] == "vehicle":
                first = view["order"][0]
                self.assertEqual((first["phase"], first["green_s"]), (step["phase"], step["green_s"]))
            self.assertEqual(sum(s["status"] == "now" for s in view["steps"]), 1)
            self.assertFalse(any(s["action"] for s in view["steps"]))

    def test_no_guide_without_a_plan(self):
        self.assertIsNone(guide.build(JunctionConfig(), [], [demand()], 0, None))


class AmbulanceTallyTests(unittest.TestCase):
    """When a vehicle is reported as a possible ambulance."""
    BIG = (0, 0, 120, 90)

    def feed(self, tally, track, scores, start=0.0):
        for n, score in enumerate(scores):
            t = start + n * ambulance.EVERY_S
            tally.add(track, t, self.BIG, score, f"picture-{score}")
            tally.seen(track, t)

    def test_needs_several_confident_looks(self):
        tally = ambulance.Tally()
        self.feed(tally, 1, [0.99, 0.5, 0.99, 0.2])
        self.assertEqual(tally.sightings(lambda i: "A"), [])
        self.feed(tally, 1, [0.9], start=2)
        found = tally.sightings(lambda i: "A")
        self.assertEqual([(s["t"], s["approach"], s["picture"]) for s in found], [(2.0, "A", "picture-0.99")])

    def test_small_or_just_seen_vehicles_are_skipped(self):
        tally = ambulance.Tally()
        self.assertFalse(tally.wants(1, 0, (0, 0, 40, 90)))
        self.assertTrue(tally.wants(1, 0, self.BIG))
        tally.add(1, 0, self.BIG, 0.1, None)
        self.assertFalse(tally.wants(1, 0.2, self.BIG))
        self.assertTrue(tally.wants(1, 0.5, self.BIG))

    def test_stops_looking_unless_the_vehicle_comes_much_closer(self):
        tally = ambulance.Tally()
        self.feed(tally, 1, [0.1] * ambulance.MAX_LOOKS)
        self.assertFalse(tally.wants(1, 60, self.BIG))
        self.assertTrue(tally.wants(1, 60, (0, 0, 200, 150)))

    def test_a_lost_and_found_track_is_one_ambulance(self):
        tally = ambulance.Tally()
        self.feed(tally, 1, [0.9] * 3)
        self.feed(tally, 2, [0.95] * 3, start=2)
        self.feed(tally, 3, [0.9] * 3, start=30)
        found = tally.sightings({1: "A", 2: None, 3: "A"}.get)
        self.assertEqual([(s["id"], s["t"], s["end_t"], s["approach"]) for s in found],
                         [(1, 1.0, 3.0, "A"), (2, 31.0, 31.0, "A")])

    def test_ambulances_on_two_roads_stay_apart(self):
        tally = ambulance.Tally()
        self.feed(tally, 1, [0.9] * 3)
        self.feed(tally, 2, [0.9] * 3)
        self.assertEqual(len(tally.sightings({1: "A", 2: "B"}.get)), 2)


if __name__ == "__main__":
    unittest.main()
