"""Interactive offline scene. The on-screen marker moves in response to camera input."""
import threading

import cv2
import numpy as np

from devices import Frames
from journal import Journal
from player import Player


class Scene:
    def __init__(self, frames):
        self.frames = frames
        self.velocity = 0
        self.x = 240.0
        self.sent = []
        self.halt = threading.Event()
        self.thread = threading.Thread(target=self.render, daemon=True)
        self.thread.start()

    def render(self):
        while not self.halt.is_set():
            self.x = max(5, min(315, self.x - self.velocity*6))
            frame = np.full((180,320,3), 26, np.uint8)
            cv2.circle(frame, (round(self.x),90), 7, (0,220,255), -1)
            cv2.putText(frame, "TEST STREAM", (8,22), cv2.FONT_HERSHEY_SIMPLEX,.5,(210,210,210),1)
            self.frames.publish(frame)
            self.halt.wait(.025)

    def send(self, state):
        self.sent.append(state)
        self.velocity = state["rx"]

    def neutral(self):
        self.velocity = 0

    def close(self):
        self.halt.set()
        self.thread.join()


def start_fixture(stack, root, action_review=False):
    frames = Frames()
    scene = Scene(frames)
    stack.callback(scene.close)
    frames.get()
    journal = Journal(root, frames, ocr=False)
    stack.callback(journal.close)
    player = Player(frames, scene, journal, hotkey=False, action_review=action_review)
    stack.callback(player.close)
    return player
