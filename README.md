# Traffic Metrics Server

Real-time traffic monitoring and analysis microservice that processes vehicle tracking data from video streams.

## Overview

This system connects to a live WebSocket feed, collects vehicle tracking data into time-based windows, computes comprehensive traffic metrics, and stores results to JSON files and MongoDB.

### Key Features

- **Real-time Data Ingestion**: WebSocket-based streaming with automatic reconnection
- **Time-Windowed Processing**: Configurable rolling windows (1-60 minutes)
- **Comprehensive Metrics**: Speed, flow, occupancy, density, headway, gaps, vehicle types
- **Lane-Level Analysis**: Individual metrics for each traffic lane (up to 7 lanes)
- **Computer Vision**: Homography transforms for accurate spatial measurements
- **Dual Storage**: JSON files + MongoDB database
- **Resilient Design**: Automatic reconnection, error recovery, graceful degradation
- **Environment-Based Config**: Easy deployment across different environments

## Quick Start

### Option A: Docker (Recommended)

```bash
# Start everything with Docker Compose
docker-compose up -d

# View logs
docker-compose logs -f traffic-app

# Access Mongo Express UI
open http://localhost:8081
```

See **[DOCKER_GUIDE.md](DOCKER_GUIDE.md)** for complete Docker documentation.

### Publishing to Docker Hub (CI)

This repository includes a GitHub Actions workflow that builds and pushes the application image to Docker Hub when commits are pushed to `main`.

1. Add the following repository secrets in GitHub: `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (or a personal access token).
2. On push to `main`, the workflow will publish `hazenai/traffic-metrics-app:latest` and a commit-tagged image.

Using the published image in docker-compose (already configured):

```bash
# Pull and start services using the public image from Docker Hub
docker-compose pull
docker-compose up -d
```

If you prefer to develop locally with code mounted into the container, use the dev override file and uncomment the volume mounts in `docker-compose.dev.yml`.

### Option B: Local Installation

#### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

#### 2. Configure Environment

```bash
# Copy example configuration
cp example.env .env

# Edit with your settings
nano .env
```

**Minimum required configuration:**

```env
WS_URL=ws://10.1.0.45:4000/tracks
HOMOGRAPHY_JSON=data/homography_info.json  # Relative path from project root
ENABLE_MONGODB=true  # or false to skip MongoDB
```

#### 3. Start MongoDB (Optional)

```bash
# If ENABLE_MONGODB=true
sudo systemctl start mongodb

# Or use Docker
docker run -d -p 27017:27017 --name mongodb mongo:latest

# Or skip: set ENABLE_MONGODB=false in .env
```

#### 4. Run the Server

```bash
python src/server.py
```

## Architecture

```
┌─────────────────┐
│ Video Camera    │
│  + Tracker      │
└────────┬────────┘
         │ WebSocket (ws://...)
         ▼
┌─────────────────────────────────────────────────────────┐
│              Traffic Metrics Server                      │
│                                                          │
│  ┌──────────────────┐     ┌─────────────────────┐      │
│  │ WebSocket        │────▶│ Metrics Service     │      │
│  │ Ingest Service   │     │ (Computer Vision)   │      │
│  │ (15-min windows) │     │ - Homography        │      │
│  └──────────────────┘     │ - Lane Detection    │      │
│                           │ - Metric Computation │      │
│                           └──────────┬───────────┘      │
│                                      │                  │
│                           ┌──────────▼───────────┐      │
│                           │ MongoDB Service      │      │
│                           └──────────────────────┘      │
└─────────────────────────────────────────────────────────┘
         │                            │
         ▼                            ▼
  ┌─────────────┐           ┌──────────────────┐
  │ JSON Files  │           │    MongoDB       │
  │ (Backup)    │           │ (Primary Store)  │
  └─────────────┘           └──────────────────┘
```

## Components

### 1. WebSocket Ingest Service (`websocket_ingest.py`)
- Connects to live WebSocket feed
- Accumulates data into rolling time windows
- Saves window files to `data/windows/`
- Triggers callback when window completes

### 2. Metrics Service (`metrics_service.py`)
- Loads homography transformation matrix
- Converts camera coordinates to bird's-eye view
- Detects vehicles crossing detection line
- Assigns vehicles to lanes
- Computes traffic metrics

### 3. MongoDB Service (`mongodb_service.py`)
- Stores computed metrics to MongoDB
- Adds metadata (timestamps, file paths)
- Provides query methods
- Handles connection failures gracefully

### 4. Central Server (`server.py`)
- Orchestrates all services
- Manages configuration
- Handles lifecycle and shutdown

## Configuration

All configuration is managed through environment variables in `.env`:

```env
# WebSocket Configuration
WS_URL=ws://10.1.0.45:4000/tracks

# Processing Configuration
HOMOGRAPHY_JSON=data/homography_info.json
WINDOW_DURATION_MINUTES=15

# Storage
WINDOWS_DIR=data/windows
METRICS_DIR=data/metrics

# Image Processing
IMAGE_WIDTH=4096
IMAGE_HEIGHT=2176
OUTPUT_WIDTH=1920
OUTPUT_HEIGHT=1080

# MongoDB
MONGO_URI=mongodb://localhost:27017/
MONGO_DATABASE=traffic_metrics
MONGO_COLLECTION=window_metrics
ENABLE_MONGODB=true

# Logging
LOG_LEVEL=INFO
```

See `example.env` for complete options.

## Computed Metrics

### Per-Lane Metrics

For each lane:
- **Vehicle Count**: Total vehicles detected
- **Vehicle Types**: Distribution (car, truck, bus, etc.)
- **Average Speed**: Mean velocity in km/h
- **Speed Range**: Min/max velocities
- **Average Headway**: Time between vehicles (seconds)
- **Average Gap**: Space between vehicles (seconds)
- **Occupancy Rate**: Percentage of time lane is occupied
- **Flow Rate**: Vehicles per hour
- **Vehicle Density**: Vehicles per kilometer
- **Vehicle Length**: Average, min, max (meters)

### Aggregate Metrics

Across all lanes:
- Average flow rate
- Average occupancy rate
- Average vehicle velocity
- Vehicle type distribution
- Total vehicle counts
- Overall density and headway

### Detection Data

For each vehicle:
- Timestamp of crossing
- Track ID
- Vehicle type
- Velocity
- Length
- Lane assignment
- Front/centroid/back crossing times

## Output

### JSON Files

**Window Files** (`data/windows/window_YYYYMMDD_HHMMSS.json`):
```json
{
  "chunks": [
    {
      "Chunk_id": 123,
      "tracks": [...]
    }
  ]
}
```

**Metrics Files** (`data/metrics/window_YYYYMMDD_HHMMSS_metrics.json`):
```json
{
  "lanes": [...],
  "average_flow_rate_all_lanes": 508.0,
  "average_occupancy_rate_all_lanes": 0.245,
  ...
}
```

### MongoDB Documents

```javascript
{
  "_id": ObjectId,
  "window_filename": "window_20251012_170000.json",
  "window_start_time": ISODate("2025-10-12T17:00:00+04:00"),
  "window_end_time": ISODate("2025-10-12T17:15:00+04:00"),
  "processed_at": ISODate("2025-10-12T17:15:05+04:00"),
  "lanes": [...],
  "average_flow_rate_all_lanes": 508.0,
  ...
}
```

## Documentation

- **[DOCKER_GUIDE.md](DOCKER_GUIDE.md)** - Docker deployment guide (recommended)
- **[SETUP_GUIDE.md](SETUP_GUIDE.md)** - Complete setup and deployment guide
- **[MONGODB_SETUP.md](MONGODB_SETUP.md)** - MongoDB configuration and queries
- **[ENV_MIGRATION.md](ENV_MIGRATION.md)** - Environment variables guide
- **[example.env](example.env)** - Configuration template

## Usage Examples

### Basic Usage

```bash
# With .env configured
cd src
python server.py
```

### Disable MongoDB

```bash
# In .env
ENABLE_MONGODB=false

# Then run
python src/server.py
```

### Custom Window Duration

```bash
# In .env
WINDOW_DURATION_MINUTES=5  # 5-minute windows

# Then run
python src/server.py
```

### Debug Mode

```bash
# In .env
LOG_LEVEL=DEBUG

# Then run
python src/server.py
```

## Querying Data

### MongoDB Queries

```python
from mongodb_service import MongoDBService
from datetime import datetime, timedelta, timezone

GST = timezone(timedelta(hours=4))
service = MongoDBService()

# Get last hour of metrics
end = datetime.now(GST)
start = end - timedelta(hours=1)
metrics = service.get_metrics_by_time_range(start, end)

# Get latest 10 windows
latest = service.get_latest_metrics(limit=10)
```

### MongoDB Shell

```javascript
mongo
use traffic_metrics

// Count windows
db.window_metrics.count()

// Latest metrics
db.window_metrics.find().sort({window_start_time: -1}).limit(5)

// Average flow rate over time
db.window_metrics.aggregate([
  {
    $group: {
      _id: { $hour: "$window_start_time" },
      avg_flow: { $avg: "$average_flow_rate_all_lanes" }
    }
  }
])
```

## System Requirements

- Python 3.8+
- MongoDB 4.0+ (optional)
- Network access to WebSocket server
- Sufficient disk space for window/metrics files

### Dependencies

- `websockets` - WebSocket client
- `pymongo` - MongoDB driver
- `opencv-python` - Computer vision
- `numpy` - Numerical processing
- `python-dotenv` - Environment config
- See `requirements.txt` for complete list

## Deployment

### Docker (Recommended)

```bash
# Start all services
docker-compose up -d

# View logs
docker-compose logs -f

# Stop services
docker-compose down
```

See **[DOCKER_GUIDE.md](DOCKER_GUIDE.md)** for complete Docker deployment.

### Local Development

```bash
cp example.env .env
# Edit .env for dev settings
python src/server.py
```

### Production (systemd)

```bash
# Create service file
sudo nano /etc/systemd/system/traffic-metrics.service

# Enable and start
sudo systemctl enable traffic-metrics
sudo systemctl start traffic-metrics
sudo systemctl status traffic-metrics
```

See `SETUP_GUIDE.md` for complete deployment instructions.

## Monitoring

### Check Status

```bash
# If running as systemd service
sudo systemctl status traffic-metrics
journalctl -u traffic-metrics -f

# Check data directories
ls -lth data/windows/ | head
ls -lth data/metrics/ | head

# Check MongoDB
mongo
use traffic_metrics
db.window_metrics.count()
```

### Health Checks

The server logs configuration on startup and provides detailed logging:

```
✓ Connected to MongoDB at mongodb://localhost:27017/
✓ MongoDB service initialized: traffic_metrics.window_metrics
WebSocket connection established successfully
Window completed: data/windows/window_20251012_170000.json
✓ Metrics computed and saved
✓ Metrics inserted to MongoDB
```

## Troubleshooting

### Common Issues

**WebSocket Connection Failed**
- Check `WS_URL` in `.env`
- Verify WebSocket server is running
- Check network connectivity

**MongoDB Connection Failed**
- Check if MongoDB is running: `sudo systemctl status mongodb`
- Verify `MONGO_URI` in `.env`
- Or disable: `ENABLE_MONGODB=false`

**File Not Found**
- Check `HOMOGRAPHY_JSON` path in `.env`
- Verify file exists and has read permissions

**Permission Denied**
- Check directory permissions: `chmod 755 data/windows data/metrics`
- Ensure user has write access

See `SETUP_GUIDE.md` for complete troubleshooting guide.

## License

[Add your license here]

## Contributing

[Add contribution guidelines here]

## Support

For issues or questions:
1. Check documentation in `/docs` directory
2. Review logs for error messages
3. Verify configuration in `.env`
4. Consult `SETUP_GUIDE.md` and `MONGODB_SETUP.md`

## Authors

- Danish - Initial development

## Acknowledgments

Based on traffic monitoring system with computer vision-based vehicle tracking.

