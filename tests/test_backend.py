import os
import unittest

from fastapi import HTTPException

from backend.database import init_db, get_connection
from backend.main import (
    EventDatePatch,
    LifeEventRequest,
    PersonRequest,
    ProfileRequest,
    api_create_event,
    api_create_person,
    api_delete_event,
    api_get_events,
    api_get_persons,
    api_get_profile,
    api_patch_event_date,
    api_save_profile,
)


class TestBygoneLifeTrajectory(unittest.TestCase):
    def setUp(self):
        if not os.environ.get("BYGONE_DSN"):
            self.skipTest("Set BYGONE_DSN to a local PostgreSQL 19 test database")
        os.environ["BYGONE_SQLITE"] = os.path.join(self.id(), "missing.db")
        init_db()
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "TRUNCATE event_persons, asset_persons, life_events, assets, persons, milestones, user_profile RESTART IDENTITY CASCADE"
        )
        conn.commit()
        conn.close()

    def test_expanded_schema(self):
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "INSERT INTO user_profile (name, birth_date, birth_place, birth_lat, birth_lon, death_date) VALUES (%s, %s, %s, %s, %s, %s)",
            ("张三", "1995-01-01", "北京市海淀区", 39.9, 116.3, None),
        )
        cursor.execute(
            "INSERT INTO milestones (title, category, start_date, description) VALUES (%s, %s, %s, %s) RETURNING id",
            ("XX小学", "school", "2001-09-01", "快乐童年"),
        )
        milestone_id = cursor.fetchone()["id"]
        cursor.execute(
            "INSERT INTO persons (name, relation_type, notes) VALUES (%s, %s, %s) RETURNING id",
            ("李四", "同学", "小学同桌"),
        )
        person_id = cursor.fetchone()["id"]
        conn.commit()

        cursor.execute("SELECT * FROM user_profile")
        profile = cursor.fetchone()
        self.assertEqual(profile["name"], "张三")
        self.assertEqual(profile["birth_place"], "北京市海淀区")
        self.assertIsNone(profile["death_date"])

        cursor.execute("SELECT * FROM milestones WHERE id = %s", (milestone_id,))
        milestone = cursor.fetchone()
        self.assertEqual(milestone["title"], "XX小学")

        cursor.execute("SELECT * FROM persons WHERE id = %s", (person_id,))
        person = cursor.fetchone()
        self.assertEqual(person["name"], "李四")
        self.assertEqual(person["relation_type"], "同学")
        conn.close()

    def test_life_event_api(self):
        api_save_profile(ProfileRequest(
            name="张三",
            birth_date="1995-01-01",
            birth_place="北京市海淀区",
            birth_lat=39.9,
            birth_lon=116.3,
        ))
        api_create_person(PersonRequest(name="李四", relation_type="同学", notes="同桌"))
        person_id = api_get_persons()[0]["id"]

        created = api_create_event(LifeEventRequest(
            title="小学入学",
            category="school",
            event_date="2001-09-01",
            summary="第一次背上书包",
            emotion="joy",
            insight="陌生也会慢慢变熟",
            place_name="XX小学",
            person_ids=[person_id],
        ))
        self.assertEqual(created["status"], "success")

        with self.assertRaises(HTTPException):
            api_create_event(LifeEventRequest(
                title="不该出现",
                category="guessed",
                event_date="2002-01-01",
            ))

        events = api_get_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["title"], "小学入学")
        self.assertEqual(events[0]["emotion"], "joy")
        self.assertEqual(events[0]["persons"][0]["name"], "李四")

        saved = api_get_profile()
        self.assertEqual(saved["birth_date"], "1995-01-01")
        self.assertIsNone(saved["death_date"])

        moved = api_patch_event_date(events[0]["id"], EventDatePatch(event_date="2001-09-08"))
        self.assertEqual(moved["status"], "success")
        self.assertEqual(api_get_events()[0]["event_date"], "2001-09-08")

        deleted = api_delete_event(events[0]["id"])
        self.assertEqual(deleted["status"], "success")
        self.assertEqual(api_get_events(), [])


if __name__ == "__main__":
    unittest.main()
