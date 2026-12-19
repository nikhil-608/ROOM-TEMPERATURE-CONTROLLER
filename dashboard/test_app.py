import unittest
from secrets import token_hex

from sqlalchemy import create_engine
import app


class ClimateTest(unittest.TestCase):
    def test_round_trip(self):
        engine = create_engine("sqlite://")
        original = app.ENGINE
        self.addCleanup(app.DBSession.configure, bind=original)
        self.addCleanup(setattr, app, "ENGINE", original)
        app.ENGINE = engine
        app.DBSession.configure(bind=engine)
        key = token_hex(24)
        app.initialize(key)
        client = app.server.test_client()
        self.assertEqual(client.get("/dashboard/").status_code, 200)
        self.assertEqual(len(app.update_graph_live(0)), 2)
        for feed, value in [("temperature", 28.5), ("humidity", 65)]:
            url = "/api/feeds/wemos1/" + feed
            for supplied, status in [("invalid", 401), (key, 200)]:
                response = client.post(url, headers={"X-Device-Key": supplied},
                                       data={"value": str(value)})
                self.assertEqual(response.status_code, status)
        temp, humidity = app.update_graph_live(1)
        self.assertEqual(list(temp.data[0].y), [28.5])
        self.assertEqual(list(humidity.data[0].y), [65])
