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
import argparse, asyncio, json, math, os, secrets, time
from aiohttp import web, WSMsgType

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {
    "car_name": "Car 1",
    "access_code": "",            # drivers must enter this; set it in config.json
    "port": 8000,
    "video_url": "",              # blank: same host as this page, port 8889, path /car/whep
    "session_minutes": 30,        # how long one driver keeps the car
    "failsafe_ms": 300,
    "driver": "pico",             # "pico": Raspberry Pi Pico on USB; "pca9685": PCA9685 board on I2C
    "pico_port": "auto",          # "auto" finds it; or e.g. "/dev/ttyACM0"
    "steer_channel": 0, "esc_channel": 1,   # PCA9685 only (the Pico always uses GP0 steering, GP1 speed control)
    "steer_center_us": 1500, "steer_range_us": 400, "steer_invert": False,
    "esc_neutral_us": 1500, "esc_range_us": 500, "esc_invert": False,
    "max_forward": 0.4,           # 0..1 share of full throttle allowed; crawling needs little
    "max_reverse": 0.35,
    # optional tilt sensor (MPU-6050 on the Pi's I2C pins)
    "tilt_sensor": "auto",        # "auto": use it if found; "off": never
    "tilt_warn_deg": 30,          # the driver's gauge turns red past this lean
    "tilt_pitch_offset": 0.0, "tilt_roll_offset": 0.0,   # set by: python3 server.py --level
    "tilt_swap_axes": False,      # sensor mounted sideways
    "tilt_invert_pitch": False, "tilt_invert_roll": False,
}


def load_config(path):
    cfg = dict(DEFAULTS)
    if os.path.exists(path):
        with open(path) as f:
            cfg.update(json.load(f))
    return cfg


def open_i2c():
    import board, busio
    return busio.I2C(board.SCL, board.SDA)


def find_pico(port):
    """The Pico's USB serial port: the configured one, or the first MicroPython board plugged in."""
    if port and port != "auto":
        return port
    import glob
    found = sorted(glob.glob("/dev/serial/by-id/*MicroPython*")) or sorted(glob.glob("/dev/ttyACM*"))
    if not found:
        raise SystemExit("No Pico found. Plug it into the Pi with a USB data cable, or set pico_port in config.json.")
    return found[0]


class Outputs:
    """Turns steering/throttle (-1..1) into servo pulses, through a Pico (over USB) or a PCA9685 board (over I2C)."""

    def __init__(self, cfg, simulate, i2c=None):
        self.cfg, self.simulate, self.last = cfg, simulate, (0.0, 0.0)
        self.pca = self.pico = None
        self.us = [1500, 1500]                  # steering, throttle pulse widths now being sent
        if not simulate:
            if cfg["driver"] == "pico":
                import serial, threading
                self.pico = serial.Serial(find_pico(cfg["pico_port"]), 115200, timeout=0, write_timeout=0.2)
                self.lock = threading.Lock()
                # keep repeating the latest command: if the Pi stops, the Pico goes to neutral on its own after 0.5 s
                threading.Thread(target=self._heartbeat, daemon=True).start()
            else:
                from adafruit_pca9685 import PCA9685
                self.pca = PCA9685(i2c)
                self.pca.frequency = 50
        self.set(0.0, 0.0)

    def _send(self):
        with self.lock:
            try:
                self.pico.write(b"P %d %d\n" % (round(self.us[0]), round(self.us[1])))
            except Exception as e:                # unplugged or busy; the Pico stops the truck by itself
                print("pico write failed:", e)

    def _heartbeat(self):
        while True:
            time.sleep(0.1)
            self._send()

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
        self.us = [c["steer_center_us"] + steer * c["steer_range_us"] / 2, c["esc_neutral_us"] + throttle * c["esc_range_us"]]
        if self.pico:
            self._send()
        else:
            self._pulse(c["steer_channel"], self.us[0])
            self._pulse(c["esc_channel"], self.us[1])
        self.last = (round(steer, 3), round(throttle, 3))

    def stop(self):
        self.set(0.0, 0.0)


class Tilt:
    """How far the truck leans, from an MPU-6050 accelerometer. Degrees: pitch + is nose up, roll + is left side up."""

    def __init__(self, cfg, simulate, i2c=None):
        self.cfg, self.simulate, self.sensor, self.p, self.r = cfg, simulate, None, 0.0, 0.0
        if simulate or cfg["tilt_sensor"] == "off":
            return
        try:
            import adafruit_mpu6050
            self.sensor = adafruit_mpu6050.MPU6050(i2c)
        except Exception as e:              # no sensor fitted: the gauge just stays hidden
            print("tilt sensor not found:", e)

    @property
    def available(self):
        return self.simulate or self.sensor is not None

    def raw(self):
        ax, ay, az = self.sensor.acceleration
        if self.cfg["tilt_swap_axes"]:
            ax, ay = ay, -ax
        p = math.degrees(math.atan2(ax, math.hypot(ay, az)))
        r = math.degrees(math.atan2(ay, az))
        if self.cfg["tilt_invert_pitch"]: p = -p
        if self.cfg["tilt_invert_roll"]: r = -r
        return p, r

    def read(self):
        if self.simulate:                   # gentle rocking, so the page can be tested without hardware
            t = time.time()
            p, r = 12 * math.sin(t / 3), 18 * math.sin(t / 2.2)
        else:
            p, r = self.raw()
            p -= self.cfg["tilt_pitch_offset"]; r -= self.cfg["tilt_roll_offset"]
        self.p += (p - self.p) * 0.35; self.r += (r - self.r) * 0.35     # smooth out bumps
        return round(self.p, 1), round(self.r, 1)


class Car:
    def __init__(self, cfg, outputs, tilt=None):
        self.cfg, self.out, self.tilt = cfg, outputs, tilt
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

    async def telemetry(self):          # tilt to every viewer, 10 times a second
        if not (self.tilt and self.tilt.available):
            return
        while True:
            await asyncio.sleep(0.1)
            if not self.clients:
                continue
            try:
                p, r = self.tilt.read()
            except Exception:
                continue
            msg = {"type": "tilt", "p": p, "r": r, "warn": self.cfg["tilt_warn_deg"]}
            for ws in list(self.clients):
                try:
                    await ws.send_json(msg)
                except Exception:
                    pass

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
    i2c = None
    if not simulate and (cfg["driver"] != "pico" or cfg["tilt_sensor"] != "off"):
        try:
            i2c = open_i2c()
        except Exception as e:
            if cfg["driver"] != "pico":
                raise
            print("I2C not available, so no tilt sensor:", e)
    app["car"] = Car(cfg, Outputs(cfg, simulate, i2c), Tilt(cfg, simulate, i2c))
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
        app["tm"] = asyncio.create_task(app["car"].telemetry())

    async def cleanup(app):
        app["wd"].cancel(); app["tm"].cancel(); app["car"].out.stop()

    app.on_startup.append(start)
    app.on_cleanup.append(cleanup)
    return app


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--simulate", action="store_true", help="no hardware; print nothing, expose /debug")
    ap.add_argument("--level", action="store_true", help="truck on flat ground: save the tilt sensor's zero to config.json")
    a = ap.parse_args()
    cfg = load_config(a.config)
    if a.level:
        t = Tilt(cfg, False, open_i2c())
        if not t.sensor:
            raise SystemExit("No tilt sensor found. Check its four wires.")
        ps, rs = zip(*[(t.raw(), time.sleep(0.02))[0] for _ in range(50)])
        saved = json.load(open(a.config)) if os.path.exists(a.config) else {}
        saved["tilt_pitch_offset"], saved["tilt_roll_offset"] = round(sum(ps) / 50, 2), round(sum(rs) / 50, 2)
        json.dump(saved, open(a.config, "w"), indent=2)
        raise SystemExit(f"Saved: pitch offset {saved['tilt_pitch_offset']}°, roll offset {saved['tilt_roll_offset']}°. Restart with: sudo systemctl restart rctopia-car")
    if not cfg["access_code"]:
        raise SystemExit("Set access_code in config.json first.")
    web.run_app(make_app(cfg, a.simulate), port=int(cfg["port"]))
