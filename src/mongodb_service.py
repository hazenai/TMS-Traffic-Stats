"""
MongoDB Service
Handles storage of computed traffic metrics to MongoDB.
"""
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Dict, Any
import json

from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, OperationFailure

# Define Gulf Standard Time (GMT+4) timezone
GST = timezone(timedelta(hours=4))

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class MongoDBService:
    """Service for storing traffic metrics in MongoDB"""
    
    def __init__(self,
                 mongo_uri: str = "mongodb://localhost:27017/",
                 database_name: str = "traffic_metrics",
                 collection_name: str = "window_metrics",
                 window_duration_minutes: int = 15):
        """
        Initialize MongoDB service
        
        Args:
            mongo_uri: MongoDB connection URI
            database_name: Name of the database to use
            collection_name: Name of the collection to store metrics
            window_duration_minutes: Duration of each window in minutes
        """
        self.mongo_uri = mongo_uri
        self.database_name = database_name
        self.collection_name = collection_name
        self.window_duration_minutes = window_duration_minutes
        
        try:
            # Initialize MongoDB client with connection pooling
            self.client = MongoClient(
                mongo_uri,
                serverSelectionTimeoutMS=5000,  # 5 second timeout
                connectTimeoutMS=5000,
                socketTimeoutMS=5000
            )
            
            # Test connection
            self.client.admin.command('ping')
            logger.info(f"✓ Connected to MongoDB at {mongo_uri}")
            
            # Get database and collection references
            self.db = self.client[database_name]
            self.collection = self.db[collection_name]
            
            # Create indexes for efficient querying
            self._create_indexes()
            
            logger.info(f"✓ MongoDB service initialized: {database_name}.{collection_name}")
            
        except ConnectionFailure as e:
            logger.error(f"Failed to connect to MongoDB: {e}")
            raise
        except Exception as e:
            logger.error(f"Error initializing MongoDB service: {e}")
            raise
    
    def _create_indexes(self):
        """Create indexes for efficient querying"""
        try:
            # Index on window start time for time-range queries
            self.collection.create_index("window_start_time")
            
            # Index on window filename for lookups
            self.collection.create_index("window_filename", unique=True)
            
            # Index on processed_at for tracking
            self.collection.create_index("processed_at")
            
            logger.info("✓ MongoDB indexes created")
        except Exception as e:
            logger.warning(f"Could not create indexes: {e}")
    
    def _parse_window_times(self, window_file: Path) -> tuple[datetime, datetime]:
        """
        Parse window start and end times from filename
        
        Args:
            window_file: Path to window file (format: window_YYYYMMDD_HHMMSS.json)
            
        Returns:
            Tuple of (window_start_time, window_end_time) as datetime objects
        """
        try:
            # Extract timestamp from filename: window_20251012_170000.json
            filename = window_file.stem  # Removes .json
            timestamp_str = filename.replace("window_", "")  # 20251012_170000
            
            # Parse datetime from YYYYMMDD_HHMMSS format
            window_start = datetime.strptime(timestamp_str, "%Y%m%d_%H%M%S")
            
            # Add GST timezone
            window_start = window_start.replace(tzinfo=GST)
            
            # Calculate end time
            window_end = window_start + timedelta(minutes=self.window_duration_minutes)
            
            return window_start, window_end
            
        except Exception as e:
            logger.error(f"Failed to parse window times from {window_file}: {e}")
            # Return current time as fallback
            now = datetime.now(GST)
            return now, now + timedelta(minutes=self.window_duration_minutes)
    
    def save_metrics(self,
                    window_file: Path,
                    metrics: Dict[str, Any],
                    metrics_file: Path = None) -> bool:
        """
        Save computed metrics to MongoDB with metadata
        
        Args:
            window_file: Path to the window JSON file
            metrics: Complete metrics dictionary from metrics_service
            metrics_file: Path to the metrics JSON file (optional)
            
        Returns:
            True if saved successfully, False otherwise
        """
        try:
            # Parse window times from filename
            window_start, window_end = self._parse_window_times(window_file)
            
            # Create metadata
            metadata = {
                "window_filename": window_file.name,
                "window_filepath": str(window_file),
                "metrics_filepath": str(metrics_file) if metrics_file else None,
                "window_start_time": window_start,
                "window_end_time": window_end,
                "window_duration_minutes": self.window_duration_minutes,
                "processed_at": datetime.now(GST),
            }
            
            # Copy metrics and remove fields we don't want in MongoDB
            metrics_copy = metrics.copy()
            metrics_copy.pop("detection_line_y", None)
            metrics_copy.pop("lane_bounds_x", None)
            
            # Combine metadata + cleaned metrics
            document = {**metadata, **metrics_copy}
            
            # Insert to MongoDB (update if exists based on window_filename)
            result = self.collection.update_one(
                {"window_filename": window_file.name},
                {"$set": document},
                upsert=True
            )
            
            if result.upserted_id:
                logger.info(f"✓ Metrics inserted to MongoDB: {window_file.name} (ID: {result.upserted_id})")
            else:
                logger.info(f"✓ Metrics updated in MongoDB: {window_file.name}")
            
            return True
            
        except OperationFailure as e:
            logger.error(f"MongoDB operation failed for {window_file.name}: {e}")
            return False
        except Exception as e:
            logger.error(f"Failed to save metrics to MongoDB for {window_file.name}: {e}", exc_info=True)
            return False
    
    def get_metrics_by_time_range(self,
                                  start_time: datetime,
                                  end_time: datetime) -> list[Dict[str, Any]]:
        """
        Retrieve metrics within a time range
        
        Args:
            start_time: Start of time range
            end_time: End of time range
            
        Returns:
            List of metric documents
        """
        try:
            query = {
                "window_start_time": {
                    "$gte": start_time,
                    "$lte": end_time
                }
            }
            
            results = list(self.collection.find(query).sort("window_start_time", 1))
            logger.info(f"Retrieved {len(results)} metrics from {start_time} to {end_time}")
            return results
            
        except Exception as e:
            logger.error(f"Error retrieving metrics: {e}")
            return []
    
    def get_latest_metrics(self, limit: int = 10) -> list[Dict[str, Any]]:
        """
        Get the most recent metrics
        
        Args:
            limit: Number of recent metrics to retrieve
            
        Returns:
            List of metric documents
        """
        try:
            results = list(
                self.collection.find()
                .sort("window_start_time", -1)
                .limit(limit)
            )
            logger.info(f"Retrieved {len(results)} latest metrics")
            return results
        except Exception as e:
            logger.error(f"Error retrieving latest metrics: {e}")
            return []
    
    def health_check(self) -> bool:
        """
        Check if MongoDB connection is healthy
        
        Returns:
            True if connection is healthy, False otherwise
        """
        try:
            self.client.admin.command('ping')
            return True
        except Exception as e:
            logger.error(f"MongoDB health check failed: {e}")
            return False
    
    def close(self):
        """Close MongoDB connection"""
        try:
            if self.client:
                self.client.close()
                logger.info("MongoDB connection closed")
        except Exception as e:
            logger.error(f"Error closing MongoDB connection: {e}")


if __name__ == "__main__":
    # Test the MongoDB service
    logger.info("Testing MongoDB service...")
    
    try:
        service = MongoDBService()
        
        # Health check
        if service.health_check():
            logger.info("✓ MongoDB health check passed")
        
        # Test data
        test_window_file = Path("data/windows/window_20251012_170000.json")
        test_metrics = {
            "detection_line_y": 540.5,
            "lane_bounds_x": [0.0, 245.3, 389.7],
            "lanes": [
                {
                    "lane_index": 0,
                    "count": 5,
                    "detections": [],
                    "vehicle_types": {"car": 5}
                }
            ],
            "average_flow_rate_all_lanes": 100.0
        }
        
        # Test save
        success = service.save_metrics(test_window_file, test_metrics)
        if success:
            logger.info("✓ Test metrics saved successfully")
        
        # Test retrieval
        latest = service.get_latest_metrics(limit=1)
        logger.info(f"✓ Retrieved {len(latest)} metrics")
        
        service.close()
        logger.info("✓ MongoDB service test complete")
        
    except Exception as e:
        logger.error(f"MongoDB service test failed: {e}")



