#!/usr/bin/env python3
"""RCTopia car server: runs on the Raspberry Pi inside each RC car.

- Serves the driving page (static/index.html).
- Takes steering and throttle from one driver at a time over a WebSocket.
- Drives the steering servo and the ESC through a PCA9685 board.
- Failsafe: if no command arrives for FAILSAFE_MS (dropped Wi-Fi, closed tab, frozen phone),
  the throttle goes to neutral and the steering centers.

The camera video is served by MediaMTX (see mediamtx.yml) and the page plays it over WebRTC.

Run without hardware (for testing on a laptop):  python3 server.py --simulate
"""
import argparse, asyncio, json, os, secrets, time
from aiohttp import web, WSMsgType

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {
    "car_name": "Car 1",
    "access_code": "",            # drivers must enter this; set it in config.json
    "port": 8000,
    "video_url": "",              # blank: same host as this page, port 8889, path /car/whep
    "session_minutes": 5,         # how long one driver keeps the car
    "failsafe_ms": 300,
    "steer_channel": 0, "esc_channel": 1,
    "steer_center_us": 1500, "steer_range_us": 400, "steer_invert": False,
    "esc_neutral_us": 1500, "esc_range_us": 500, "esc_invert": False,
    "max_forward": 0.5,           # 0..1 share of full throttle allowed; start low
    "max_reverse": 0.4,
}


def load_config(path):
    cfg = dict(DEFAULTS)
    if os.path.exists(path):
        with open(path) as f:
            cfg.update(json.load(f))
    return cfg


class Outputs:
    """Turns steering/throttle (-1..1) into servo pulses."""

    def __init__(self, cfg, simulate):
        self.cfg, self.simulate, self.last = cfg, simulate, (0.0, 0.0)
        self.pca = None
        if not simulate:
            import board, busio
            from adafruit_pca9685 import PCA9685
            self.pca = PCA9685(busio.I2C(board.SCL, board.SDA))
            self.pca.frequency = 50
        self.set(0.0, 0.0)

    def _pulse(self, ch, us):
        if self.pca:
            self.pca.channels[ch].duty_cycle = int(us / 20000 * 0xFFFF)  # 50 Hz => 20 ms frame

    def set(self, steer, throttle):
        c = self.cfg
        steer = max(-1.0, min(1.0, float(steer)))
        throttle = max(-1.0, min(1.0, float(throttle)))
        throttle = throttle * (c["max_forward"] if throttle > 0 else c["max_reverse"])
        if c["steer_invert"]: steer = -steer
        if c["esc_invert"]: throttle = -throttle
        self._pulse(c["steer_channel"], c["steer_center_us"] + steer * c["steer_range_us"] / 2)
        self._pulse(c["esc_channel"], c["esc_neutral_us"] + throttle * c["esc_range_us"])
        self.last = (round(steer, 3), round(throttle, 3))

    def stop(self):
        self.set(0.0, 0.0)


class Car:
    def __init__(self, cfg, outputs):
        self.cfg, self.out = cfg, outputs
        self.driver = None          # websocket of the current driver
        self.driver_until = 0.0
        self.last_cmd = 0.0
        self.clients = set()
        self.failsafe_trips = 0

    def status(self, ws):
        left = max(0, int(self.driver_until - time.time())) if self.driver else 0
        return {"type": "status", "car": self.cfg["car_name"], "driving": ws is self.driver,
                "busy": self.driver is not None and ws is not self.driver, "seconds_left": left,
                "watchers": len(self.clients)}

    async def broadcast(self):
        for ws in list(self.clients):
            try:
                await ws.send_json(self.status(ws))
            except Exception:
                pass

    async def release(self, reason):
        ws, self.driver = self.driver, None
        self.out.stop()
        if ws is not None:
            try:
                await ws.send_json({"type": "ended", "reason": reason})
            except Exception:
                pass
        await self.broadcast()

    async def watchdog(self):
        stopped = True
        while True:
            await asyncio.sleep(0.05)
            now = time.time()
            if self.driver and now > self.driver_until:
                await self.release("Your session is over. Thanks for driving!")
            idle = (now - self.last_cmd) * 1000 > self.cfg["failsafe_ms"]
            if idle and not stopped:
                self.out.stop(); self.failsafe_trips += 1
            stopped = idle or self.driver is None


async def ws_handler(request):
    car: Car = request.app["car"]
    ws = web.WebSocketResponse(heartbeat=5, max_msg_size=4096)
    await ws.prepare(request)
    car.clients.add(ws)
    await ws.send_json(car.status(ws))
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                m = json.loads(msg.data)
            except ValueError:
                continue
            kind = m.get("type")
            if kind == "ping":
                await ws.send_json({"type": "pong", "t": m.get("t")})
            elif kind == "drive":
                code = car.cfg["access_code"]
                if not code or not secrets.compare_digest(str(m.get("code", "")), code):
                    await ws.send_json({"type": "error", "message": "That access code is not right."})
                elif car.driver is not None and car.driver is not ws:
                    await ws.send_json({"type": "error", "message": "Someone else is driving this car. Try again when their session ends."})
                else:
                    car.driver = ws
                    car.driver_until = time.time() + car.cfg["session_minutes"] * 60
                    await car.broadcast()
            elif kind == "stop" and ws is car.driver:
                await car.release("You ended your session.")
            elif kind == "cmd" and ws is car.driver:
                try:
                    car.out.set(m.get("s", 0), m.get("t", 0))
                    car.last_cmd = time.time()
                except (TypeError, ValueError):
                    car.out.stop()
    finally:
        car.clients.discard(ws)
        if ws is car.driver:
            await car.release("disconnected")
        else:
            await car.broadcast()
    return ws


CORS = {"Access-Control-Allow-Origin": "*"}   # the garage page may list cars that live on other Pis


async def config_handler(request):
    c = request.app["car"].cfg
    return web.json_response({"car": c["car_name"], "video_url": c["video_url"], "session_minutes": c["session_minutes"]}, headers=CORS)


async def status_handler(request):
    car = request.app["car"]
    left = max(0, int(car.driver_until - time.time())) if car.driver else 0
    return web.json_response({"car": car.cfg["car_name"], "online": True, "busy": car.driver is not None,
                              "seconds_left": left, "watchers": len(car.clients)}, headers=CORS)


async def debug_handler(request):   # simulate mode only: lets tests see the outputs
    car = request.app["car"]
    return web.json_response({"steer": car.out.last[0], "throttle": car.out.last[1], "failsafe_trips": car.failsafe_trips})


def make_app(cfg, simulate):
    app = web.Application()
    app["car"] = Car(cfg, Outputs(cfg, simulate))
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/config", config_handler)
    app.router.add_get("/status", status_handler)
    if simulate:
        app.router.add_get("/debug", debug_handler)
    app.router.add_get("/", lambda r: web.FileResponse(os.path.join(HERE, "static", "index.html")))

    async def cars_json(request):   # optional list of all cars for the garage page
        f = os.path.join(HERE, "static", "cars.json")
        if not os.path.exists(f):
            raise web.HTTPNotFound()
        return web.FileResponse(f)
    app.router.add_get("/cars.json", cars_json)
    app.router.add_static("/static", os.path.join(HERE, "static"))

    async def start(app):
        app["wd"] = asyncio.create_task(app["car"].watchdog())

    async def cleanup(app):
        app["wd"].cancel(); app["car"].out.stop()

    app.on_startup.append(start)
    app.on_cleanup.append(cleanup)
    return app


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--simulate", action="store_true", help="no hardware; print nothing, expose /debug")
    a = ap.parse_args()
    cfg = load_config(a.config)
    if not cfg["access_code"]:
        raise SystemExit("Set access_code in config.json first.")
    web.run_app(make_app(cfg, a.simulate), port=int(cfg["port"]))
