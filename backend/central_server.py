from __future__ import annotations

import os
import json
from typing import Dict, List

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Make python-dotenv optional
try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except Exception:
    pass

import requests
import uvicorn

# Configuration
MICROSERVICE_URL = os.getenv("MICROSERVICE_URL", "http://localhost:8001").rstrip("/")
HARD_CODED_JSON_PATH = "scai/track.json"
OUTPUT_FILE = "server_output.json"


# ---------------- Pydantic response spec (schema) ----------------
class VehicleLengthAnalysis(BaseModel):
    minimum: float = Field(..., description="Minimum vehicle length in meters")
    average: float = Field(..., description="Average vehicle length in meters")
    maximum: float = Field(..., description="Maximum vehicle length in meters")


class LaneMetrics(BaseModel):
    count: int
    speed_sum: float
    vehicle_types: Dict[str, int]
    flow_rate: int
    avg_vehicle_length: float
    occupancy_rate: float
    vehicle_density: float
    avg_headway: float
    avg_gap: float
    road_occupancy: float
    vehicle_length_analysis: VehicleLengthAnalysis


class MicroserviceOutput(BaseModel):
    total_vehicles: int
    detected_track_ids: List[int]
    # Note: JSON keys are strings ("1", "2", ...). Using str for compatibility.
    lane_metrics: Dict[str, LaneMetrics]
    log_file: str


app = FastAPI(title="Central Aggregator Server")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],  # Frontend URLs
    allow_credentials=True,
    allow_methods=["*"],  # Allow all methods (GET, POST, OPTIONS, etc.)
    allow_headers=["*"],  # Allow all headers
)


@app.get("/count", response_model=MicroserviceOutput)
def count_via_microservice() -> MicroserviceOutput:
    """
    Proxy endpoint that calls the downstream microservice /count with a hardcoded
    json_path (scai/track_data.json), validates the response against the schema,
    writes it to server_output.json, and returns it.
    """
    url = f"{MICROSERVICE_URL}/count"
    try:
        resp = requests.get(url, params={"json_path": HARD_CODED_JSON_PATH}, timeout=120)
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"Failed to reach microservice: {e}")

    if resp.status_code != 200:
        # propagate microservice error message if any
        try:
            detail = resp.json()
        except Exception:
            detail = resp.text
        raise HTTPException(status_code=resp.status_code, detail=f"Microservice error: {detail}")

    # Validate and normalize using the schema
    try:
        payload = resp.json()
        validated = MicroserviceOutput.model_validate(payload)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Invalid response format from microservice: {e}")

    # Persist to disk so we know the connection is working
    try:
        with open(OUTPUT_FILE, "w") as f:
            json.dump(validated.model_dump(), f, indent=2)
        print(f"[central_server] Wrote microservice response to {OUTPUT_FILE}")
    except Exception as e:
        # Don't fail the request just because writing failed, but signal it
        raise HTTPException(status_code=500, detail=f"Failed to write {OUTPUT_FILE}: {e}")

    return validated


@app.get("/health")
async def health_check():
    """Health check endpoint for Docker container monitoring"""
    return {"status": "healthy", "service": "traffic-dashboard-central-server"}


if __name__ == "__main__":
    port = int(os.getenv("CENTRAL_SERVER_PORT", "9000"))
    uvicorn.run("central_server:app", host="0.0.0.0", port=port)
