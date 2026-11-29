import os
from fastapi import FastAPI, HTTPException, Body
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Optional
from backend.database import init_db, get_connection
from backend.scanner import scan_directory

app = FastAPI(title="Bygone (昔我) - Life Trajectory & Personal Memory Retrieval")

class ScanRequest(BaseModel):
    folder_path: str

class ProfileRequest(BaseModel):
    name: str
    birth_date: str
    birth_place: str
    birth_lat: Optional[float] = None
    birth_lon: Optional[float] = None
    death_date: Optional[str] = None

class MilestoneRequest(BaseModel):
    title: str
    category: str # 'birth', 'kindergarten', 'school', 'university', 'work', 'family'
    start_date: str
    end_date: Optional[str] = None
    description: Optional[str] = None

class PersonRequest(BaseModel):
    name: str
    relation_type: str # '发小', '同学', '朋友', '同事', '家人'
    notes: Optional[str] = None

class AssetPersonRequest(BaseModel):
    asset_path: str
    person_id: int


ALLOWED_EVENT_CATEGORIES = {
    'birth', 'growth', 'kindergarten', 'school', 'university', 'study',
    'friendship', 'work', 'marriage', 'child', 'family', 'parting', 'death', 'other',
}
ALLOWED_EMOTIONS = {'joy', 'anger', 'sorrow', 'delight', 'mixed', 'calm', 'unspecified'}

class LifeEventRequest(BaseModel):
    title: str
    category: str
    event_date: str
    end_date: Optional[str] = None
    summary: Optional[str] = None
    emotion: Optional[str] = None
    insight: Optional[str] = None
    place_name: Optional[str] = None
    person_ids: List[int] = []

def blank_to_none(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    return value or None

@app.on_event("startup")
def startup_event():
    init_db()

@app.post("/api/scan")
def api_scan(req: ScanRequest):
    try:
        result = scan_directory(req.folder_path)
        return {"status": "success", **result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/assets")
def api_get_assets():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT a.*, m.title as milestone_title 
        FROM assets a 
        LEFT JOIN milestones m ON a.milestone_id = m.id 
        ORDER BY a.shooting_time DESC
    """)
    rows = cursor.fetchall()
    
    # Also fetch associated persons for each asset
    assets = []
    for row in rows:
        d = dict(row)
        cursor.execute("""
            SELECT p.* FROM persons p
            JOIN asset_persons ap ON p.id = ap.person_id
            WHERE ap.asset_path = ?
        """, (d['path'],))
        d['persons'] = [dict(pr) for pr in cursor.fetchall()]
        assets.append(d)

    conn.close()
    return assets

@app.get("/api/profile")
def api_get_profile():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_profile LIMIT 1")
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

@app.post("/api/profile")
def api_save_profile(req: ProfileRequest):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM user_profile") # Single user profile
    cursor.execute("""
        INSERT INTO user_profile (name, birth_date, birth_place, birth_lat, birth_lon, death_date)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        req.name.strip(),
        req.birth_date,
        req.birth_place.strip(),
        req.birth_lat,
        req.birth_lon,
        blank_to_none(req.death_date),
    ))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.get("/api/milestones")
def api_get_milestones():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM milestones ORDER BY start_date ASC")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/milestones")
def api_create_milestone(req: MilestoneRequest):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO milestones (title, category, start_date, end_date, description)
        VALUES (?, ?, ?, ?, ?)
    """, (req.title, req.category, req.start_date, req.end_date, req.description))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.get("/api/persons")
def api_get_persons():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM persons")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.post("/api/persons")
def api_create_person(req: PersonRequest):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO persons (name, relation_type, notes)
        VALUES (?, ?, ?)
    """, (req.name, req.relation_type, req.notes))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.post("/api/asset-person")
def api_link_asset_person(req: AssetPersonRequest):
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT OR IGNORE INTO asset_persons (asset_path, person_id)
            VALUES (?, ?)
        """, (req.asset_path, req.person_id))
        conn.commit()
    finally:
        conn.close()
    return {"status": "success"}


@app.get("/api/events")
def api_get_events():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM life_events ORDER BY event_date ASC, id ASC")
    events = [dict(row) for row in cursor.fetchall()]
    cursor.execute("""
        SELECT ep.event_id, p.id, p.name, p.relation_type, p.notes
        FROM persons p
        JOIN event_persons ep ON p.id = ep.person_id
        ORDER BY p.name ASC
    """)
    people_by_event = {}
    for row in cursor.fetchall():
        item = dict(row)
        event_id = item.pop("event_id")
        people_by_event.setdefault(event_id, []).append(item)
    conn.close()
    for event in events:
        event["persons"] = people_by_event.get(event["id"], [])
    return events

@app.post("/api/events")
def api_create_event(req: LifeEventRequest):
    title = req.title.strip()
    category = req.category.strip()
    event_date = req.event_date.strip()
    emotion = (req.emotion or "unspecified").strip() or "unspecified"
    if not title or not event_date:
        raise HTTPException(status_code=400, detail="Title and date are required")
    if category not in ALLOWED_EVENT_CATEGORIES:
        raise HTTPException(status_code=400, detail="Unknown life event category")
    if emotion not in ALLOWED_EMOTIONS:
        raise HTTPException(status_code=400, detail="Unknown emotion")

    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO life_events (title, category, event_date, end_date, summary, emotion, insight, place_name)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            title,
            category,
            event_date,
            blank_to_none(req.end_date),
            blank_to_none(req.summary),
            emotion,
            blank_to_none(req.insight),
            blank_to_none(req.place_name),
        ))
        event_id = cursor.lastrowid
        person_ids = sorted(set(req.person_ids))
        if person_ids:
            placeholders = ",".join("?" * len(person_ids))
            cursor.execute(f"SELECT id FROM persons WHERE id IN ({placeholders})", person_ids)
            valid_ids = {row[0] for row in cursor.fetchall()}
            for person_id in person_ids:
                if person_id not in valid_ids:
                    continue
                cursor.execute(
                    "INSERT OR IGNORE INTO event_persons (event_id, person_id) VALUES (?, ?)",
                    (event_id, person_id),
                )
        conn.commit()
    finally:
        conn.close()
    return {"status": "success", "id": event_id}

class EventDatePatch(BaseModel):
    event_date: str

class MilestoneDatePatch(BaseModel):
    start_date: str

@app.patch("/api/events/{event_id}")
def api_patch_event_date(event_id: int, req: EventDatePatch):
    event_date = req.event_date.strip()
    if not event_date:
        raise HTTPException(status_code=400, detail="Date is required")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE life_events SET event_date = ? WHERE id = ?", (event_date, event_id))
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    if not updated:
        raise HTTPException(status_code=404, detail="Life event not found")
    return {"status": "success"}

@app.patch("/api/milestones/{milestone_id}")
def api_patch_milestone_date(milestone_id: int, req: MilestoneDatePatch):
    start_date = req.start_date.strip()
    if not start_date:
        raise HTTPException(status_code=400, detail="Date is required")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE milestones SET start_date = ? WHERE id = ?", (start_date, milestone_id))
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    if not updated:
        raise HTTPException(status_code=404, detail="Milestone not found")
    return {"status": "success"}

@app.delete("/api/events/{event_id}")
def api_delete_event(event_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM event_persons WHERE event_id = ?", (event_id,))
    cursor.execute("DELETE FROM life_events WHERE id = ?", (event_id,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    if not deleted:
        raise HTTPException(status_code=404, detail="Life event not found")
    return {"status": "success"}

@app.get("/api/map")
def api_get_map_data():
    conn = get_connection()
    cursor = conn.cursor()
    
    # Get profile birth place
    cursor.execute("SELECT name, birth_date, birth_place, birth_lat, birth_lon FROM user_profile LIMIT 1")
    profile = cursor.fetchone()

    # Get assets with GPS
    cursor.execute("SELECT path, file_type, shooting_time, time_confidence, latitude, longitude FROM assets WHERE latitude IS NOT NULL AND longitude IS NOT NULL")
    assets = [dict(r) for r in cursor.fetchall()]
    
    conn.close()
    return {
        "profile": dict(profile) if profile else None,
        "assets": assets
    }

# Serve static frontend if exists
if os.path.exists("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")

    @app.get("/")
    def read_index():
        return FileResponse("static/index.html")
else:
    @app.get("/")
    def read_root():
        return {"message": "Bygone API is running."}
