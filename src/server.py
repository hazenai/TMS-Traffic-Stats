"""
Central Traffic Metrics Server
Orchestrates WebSocket ingestion and real-time metrics computation.
"""
import asyncio
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta
import sys
import json
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Define Gulf Standard Time (GMT+4) timezone
GST = timezone(timedelta(hours=4))

from websocket_ingest import WebSocketIngest
from metrics_service import MetricsService
from mongodb_service import MongoDBService

# Configure logging level from environment
log_level = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, log_level, logging.INFO),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class TrafficMetricsServer:
    """Central server for real-time traffic metrics computation"""
    
    def __init__(self,
                 ws_url: str,
                 homography_json: str,
                 window_duration_minutes: int = 1,
                 windows_dir: str = "data/windows",
                 metrics_dir: str = "data/metrics",
                 image_width: int = 4096,
                 image_height: int = 2176,
                 output_width: int = 1920,
                 output_height: int = 1080,
                 mongo_uri: str = "mongodb://localhost:27017/",
                 mongo_database: str = "traffic_metrics",
                 mongo_collection: str = "window_metrics",
                 save_metrics_to_disk: bool = True,
                 save_windows_to_disk: bool = True):
        """
        Initialize Traffic Metrics Server
        
        Args:
            ws_url: WebSocket URL for track data feed
            homography_json: Path to homography matrix JSON
            window_duration_minutes: Duration of each rolling window in minutes
            windows_dir: Directory to store window JSON files
            metrics_dir: Directory to store computed metrics JSON files
            image_width: Original image width in pixels
            image_height: Original image height in pixels
            output_width: Output rectified image width in pixels
            output_height: Output rectified image height in pixels
            mongo_uri: MongoDB connection URI (None to disable MongoDB)
            mongo_database: MongoDB database name
            mongo_collection: MongoDB collection name
            save_metrics_to_disk: Whether to save metrics JSON files to disk
            save_windows_to_disk: Whether to save window JSON files to disk
        """
        self.ws_url = ws_url
        self.homography_json = homography_json
        self.window_duration_minutes = window_duration_minutes
        self.windows_dir = Path(windows_dir)
        self.metrics_dir = Path(metrics_dir)
        self.save_metrics_to_disk = save_metrics_to_disk
        self.save_windows_to_disk = save_windows_to_disk
        
        # Create output directories only if saving to disk
        if self.save_windows_to_disk:
            self.windows_dir.mkdir(exist_ok=True, parents=True)
        if self.save_metrics_to_disk:
            self.metrics_dir.mkdir(exist_ok=True, parents=True)
        
        # Initialize services
        logger.info("Initializing MetricsService...")
        self.metrics_service = MetricsService(
            homography_json=homography_json,
            image_width=image_width,
            image_height=image_height,
            output_width=output_width,
            output_height=output_height
        )
        
        logger.info("Initializing WebSocketIngest...")
        self.ingest_service = WebSocketIngest(
            websocket_url=ws_url,
            window_duration_minutes=window_duration_minutes,
            output_directory_path=str(self.windows_dir),
            callback_on_window_complete=self.on_window_complete
        )
        
        # Initialize MongoDB service if enabled
        if mongo_uri is not None:
            logger.info("Initializing MongoDBService...")
            try:
                self.mongodb_service = MongoDBService(
                    mongo_uri=mongo_uri,
                    database_name=mongo_database,
                    collection_name=mongo_collection,
                    window_duration_minutes=window_duration_minutes
                )
            except Exception as e:
                logger.error(f"Failed to initialize MongoDB service: {e}")
                logger.warning("Server will continue without MongoDB storage")
                self.mongodb_service = None
        else:
            logger.info("MongoDB storage disabled (ENABLE_MONGODB=false)")
            self.mongodb_service = None
        
        logger.info("TrafficMetricsServer initialized successfully")
    
    async def on_window_complete(self, window_file: Path):
        """
        Callback triggered when a window is completed.
        Computes metrics for the window and saves results.
        
        Args:
            window_file: Path to the completed window JSON file
        """
        try:
            # Verify window file exists
            if not window_file.exists():
                logger.error(f"Window file does not exist: {window_file}")
                return
            
            logger.info(f"Window completed: {window_file}")
            logger.info(f"Starting metrics computation for {window_file.name}...")
            
            # Generate output path for metrics
            metrics_filename = f"{window_file.stem}_metrics.json"
            metrics_path = self.metrics_dir / metrics_filename
            
            # Ensure metrics directory exists if saving to disk
            if self.save_metrics_to_disk:
                self.metrics_dir.mkdir(exist_ok=True, parents=True)
            
            # Compute metrics (runs in current event loop)
            # Pass None as output path if not saving to disk
            output_path = str(metrics_path) if self.save_metrics_to_disk else None
            metrics_data = await asyncio.to_thread(
                self.metrics_service.compute_metrics_for_window,
                str(window_file),
                output_path
            )
            
            if self.save_metrics_to_disk:
                logger.info(f"✓ Metrics computed and saved: {metrics_path}")
            else:
                logger.info(f"✓ Metrics computed (disk storage disabled)")
            
            # Save metrics to MongoDB
            if self.mongodb_service is not None:
                try:
                    logger.info(f"Saving metrics to MongoDB for {window_file.name}...")
                    await asyncio.to_thread(
                        self.mongodb_service.save_metrics,
                        window_file,
                        metrics_data,
                        metrics_path
                    )
                except Exception as mongo_error:
                    logger.error(f"Failed to save metrics to MongoDB: {mongo_error}")
                    # Continue processing - MongoDB failures should not stop ingestion
            else:
                logger.debug("MongoDB service not available, skipping database storage")
            
            # Optionally delete window file after processing if not saving to disk
            if not self.save_windows_to_disk and window_file.exists():
                try:
                    window_file.unlink()
                    logger.info(f"Deleted window file (disk storage disabled): {window_file.name}")
                except Exception as delete_error:
                    logger.warning(f"Failed to delete window file: {delete_error}")
            
        except FileNotFoundError as e:
            logger.error(f"File not found during metrics computation: {e}")
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON in window file {window_file}: {e}")
        except PermissionError as e:
            logger.error(f"Permission denied accessing files: {e}")
        except Exception as e:
            logger.error(f"Failed to compute metrics for {window_file}: {e}", exc_info=True)
            # Don't raise - we want ingestion to continue regardless of metrics computation failures
    
    async def start(self):
        """Start the server - begins WebSocket ingestion and metric computation pipeline"""
        logger.info("="*80)
        logger.info("Starting Traffic Metrics Server")
        logger.info(f"WebSocket URL: {self.ws_url}")
        logger.info(f"Window Duration: {self.window_duration_minutes} minute(s)")
        logger.info(f"Windows Directory: {self.windows_dir}")
        logger.info(f"Metrics Directory: {self.metrics_dir}")
        logger.info("="*80)
        
        try:
            # Verify directories are accessible
            self.windows_dir.mkdir(exist_ok=True, parents=True)
            self.metrics_dir.mkdir(exist_ok=True, parents=True)
            logger.info("Output directories verified")
            
            # Start WebSocket ingestion (runs indefinitely)
            await self.ingest_service.connect_and_ingest_websocket_stream()
        except KeyboardInterrupt:
            logger.info("Server shutdown requested")
        except PermissionError as e:
            logger.error(f"Permission error accessing directories: {e}")
            raise
        except Exception as e:
            logger.error(f"Server error: {e}", exc_info=True)
            raise
    
    async def stop(self):
        """Stop the server gracefully"""
        logger.info("Stopping Traffic Metrics Server...")
        
        # Close MongoDB connection
        if self.mongodb_service is not None:
            try:
                self.mongodb_service.close()
            except Exception as e:
                logger.error(f"Error closing MongoDB connection: {e}")
        
        logger.info("Server stopped")


async def main():
    """Main entry point - loads configuration from environment variables"""
    
    # Load configuration from environment variables
    WS_URL = os.getenv("WS_URL", "ws://10.1.0.45:4000/tracks")
    HOMOGRAPHY_JSON = os.getenv("HOMOGRAPHY_JSON", "data/homography_info.json")
    WINDOW_DURATION_MINUTES = int(os.getenv("WINDOW_DURATION_MINUTES", "15"))
    
    # Storage directories
    WINDOWS_DIR = os.getenv("WINDOWS_DIR", "data/windows")
    METRICS_DIR = os.getenv("METRICS_DIR", "data/metrics")
    
    # Storage options
    SAVE_METRICS_TO_DISK = os.getenv("SAVE_METRICS_TO_DISK", "true").lower() in ("true", "1", "yes")
    SAVE_WINDOWS_TO_DISK = os.getenv("SAVE_WINDOWS_TO_DISK", "true").lower() in ("true", "1", "yes")
    
    # Image processing configuration
    IMAGE_WIDTH = int(os.getenv("IMAGE_WIDTH", "4096"))
    IMAGE_HEIGHT = int(os.getenv("IMAGE_HEIGHT", "2176"))
    OUTPUT_WIDTH = int(os.getenv("OUTPUT_WIDTH", "1920"))
    OUTPUT_HEIGHT = int(os.getenv("OUTPUT_HEIGHT", "1080"))
    
    # MongoDB configuration
    MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
    MONGO_DATABASE = os.getenv("MONGO_DATABASE", "traffic_metrics")
    MONGO_COLLECTION = os.getenv("MONGO_COLLECTION", "window_metrics")
    ENABLE_MONGODB = os.getenv("ENABLE_MONGODB", "true").lower() in ("true", "1", "yes")
    
    # Log configuration
    logger.info("="*80)
    logger.info("Traffic Metrics Server - Configuration")
    logger.info("="*80)
    logger.info(f"WebSocket URL: {WS_URL}")
    logger.info(f"Homography JSON: {HOMOGRAPHY_JSON}")
    logger.info(f"Window Duration: {WINDOW_DURATION_MINUTES} minutes")
    logger.info(f"Windows Directory: {WINDOWS_DIR}")
    logger.info(f"Metrics Directory: {METRICS_DIR}")
    logger.info(f"Save Windows to Disk: {SAVE_WINDOWS_TO_DISK}")
    logger.info(f"Save Metrics to Disk: {SAVE_METRICS_TO_DISK}")
    logger.info(f"Image Size: {IMAGE_WIDTH}x{IMAGE_HEIGHT} → {OUTPUT_WIDTH}x{OUTPUT_HEIGHT}")
    logger.info(f"MongoDB Enabled: {ENABLE_MONGODB}")
    if ENABLE_MONGODB:
        logger.info(f"MongoDB URI: {MONGO_URI}")
        logger.info(f"MongoDB Database: {MONGO_DATABASE}")
        logger.info(f"MongoDB Collection: {MONGO_COLLECTION}")
    logger.info("="*80)
    
    # Create and start server
    server = TrafficMetricsServer(
        ws_url=WS_URL,
        homography_json=HOMOGRAPHY_JSON,
        window_duration_minutes=WINDOW_DURATION_MINUTES,
        windows_dir=WINDOWS_DIR,
        metrics_dir=METRICS_DIR,
        image_width=IMAGE_WIDTH,
        image_height=IMAGE_HEIGHT,
        output_width=OUTPUT_WIDTH,
        output_height=OUTPUT_HEIGHT,
        mongo_uri=MONGO_URI if ENABLE_MONGODB else None,
        mongo_database=MONGO_DATABASE,
        mongo_collection=MONGO_COLLECTION,
        save_metrics_to_disk=SAVE_METRICS_TO_DISK,
        save_windows_to_disk=SAVE_WINDOWS_TO_DISK
    )
    
    try:
        await server.start()
    except KeyboardInterrupt:
        logger.info("Received interrupt signal")
        await server.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Shutdown complete")

