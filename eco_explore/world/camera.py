"""Smooth orbit / follow camera for the 3D environments."""

from __future__ import annotations

import math


class OrbitCamera:
    def __init__(self, camera, ground_fn, bounds: float, underwater: bool = False) -> None:
        self.camera = camera
        self.ground_fn = ground_fn
        self.bounds = bounds
        self.underwater = underwater
        self.target = [0.0, 0.0, 2.0]
        self.yaw = 35.0
        self.pitch = 22.0
        self.dist = 38.0
        self.goal = {"yaw": self.yaw, "pitch": self.pitch, "dist": self.dist, "target": list(self.target)}
        self.follow = None          # callable returning (x, y, z) or None
        self.min_dist, self.max_dist = 6.0, 110.0
        self.cinematic = False
        self._t = 0.0

    # ---------------------------------------------------------------- input
    def rotate(self, d_yaw: float, d_pitch: float) -> None:
        self.goal["yaw"] += d_yaw
        self.goal["pitch"] = max(3.0, min(80.0, self.goal["pitch"] + d_pitch))

    def zoom(self, factor: float) -> None:
        self.goal["dist"] = max(self.min_dist, min(self.max_dist, self.goal["dist"] * factor))

    def pan(self, forward: float, right: float) -> None:
        if self.follow is not None:
            self.follow = None
        y = math.radians(self.goal["yaw"])
        fx, fy = -math.sin(y), math.cos(y)
        rx, ry = math.cos(y), math.sin(y)
        speed = self.goal["dist"] * 0.9
        t = self.goal["target"]
        t[0] = max(-self.bounds, min(self.bounds, t[0] + (fx * forward + rx * right) * speed))
        t[1] = max(-self.bounds, min(self.bounds, t[1] + (fy * forward + ry * right) * speed))

    def focus(self, x: float, y: float, z: float, dist: float | None = None) -> None:
        self.goal["target"] = [x, y, z]
        if dist is not None:
            self.goal["dist"] = dist

    # --------------------------------------------------------------- update
    def update(self, dt: float) -> None:
        self._t += dt
        if self.follow is not None:
            p = self.follow()
            if p is None:
                self.follow = None
            else:
                self.goal["target"] = [p[0], p[1], p[2] + 0.8]
        if self.cinematic:
            self.goal["yaw"] += dt * 4.0
        k = min(1.0, dt * 4.0)
        self.yaw += (self.goal["yaw"] - self.yaw) * k
        self.pitch += (self.goal["pitch"] - self.pitch) * k
        self.dist += (self.goal["dist"] - self.dist) * k
        for i in range(3):
            self.target[i] += (self.goal["target"][i] - self.target[i]) * min(1.0, dt * 3.0)
        tx, ty, tz = self.target
        gz = self.ground_fn(tx, ty)
        if self.follow is None:
            tz = max(tz, gz + 1.0)
            self.target[2] += (max(gz + 1.5, self.goal["target"][2]) - self.target[2]) * min(1.0, dt * 2.0)
        yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
        cx = tx + math.sin(yaw) * math.cos(pitch) * self.dist
        cy = ty - math.cos(yaw) * math.cos(pitch) * self.dist
        cz = tz + math.sin(pitch) * self.dist
        # Never go below the ground (or above the water surface when underwater).
        cz = max(cz, self.ground_fn(cx, cy) + 1.2)
        if self.follow is not None:
            # Keep the followed animal in sight: if a hill or bank rises above the line from the camera
            # to the animal, lift the camera (smoothly) until it looks over it.
            need = 0.0
            for s in (0.2, 0.35, 0.5, 0.65, 0.8):
                px, py = tx + (cx - tx) * s, ty + (cy - ty) * s
                line_z = tz + (cz - tz) * s
                over = self.ground_fn(px, py) + 0.6 - line_z
                if over > 0:
                    need = max(need, over / s)       # lifting the camera end raises the line by s per metre
            self._lift = getattr(self, "_lift", 0.0)
            self._lift += (need - self._lift) * min(1.0, dt * (3.0 if need > self._lift else 1.0))
            cz += self._lift
        self.camera.setPos(cx, cy, cz)
        self.camera.lookAt(tx, ty, tz)

    def position(self):
        p = self.camera.getPos()
        return (p.x, p.y, p.z)
