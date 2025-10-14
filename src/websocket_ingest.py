"""
WebSocket Ingest Service
Connects to live WebSocket feed and accumulates track data into rolling windows.
"""
import asyncio
import websockets
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Callable, Optional, Awaitable
import logging

# Define Gulf Standard Time (GMT+4) timezone
GST = timezone(timedelta(hours=4))

# Configure logging for the service
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class WebSocketIngest:
    """
    WebSocket ingestion service that collects streaming track data into time-based rolling windows.
    
    This service connects to a WebSocket endpoint, receives track chunk data, and organizes it into
    time-windowed JSON files. When each window period completes, it can trigger a callback for
    downstream processing (e.g., model inference, data analysis).
    
    Attributes:
        websocket_url (str): The WebSocket endpoint URL to connect to
        rolling_window_duration (timedelta): The duration of each data collection window
        current_window_start_time (datetime): Timestamp when the current window started
        current_window_file_path (Path): File path to the current window's JSON file
        window_output_directory (Path): Directory where window files are stored
        callback_on_window_complete (Callable): Optional async callback invoked when window completes
    """
    
    def __init__(self, 
                 websocket_url: str, 
                 window_duration_minutes: int = 1,
                 output_directory_path: str = "data/windows",
                 callback_on_window_complete: Optional[Callable[[Path], Awaitable[None]]] = None):
        """
        Initialize the WebSocket ingestion service with configuration parameters.
        
        Args:
            websocket_url: The WebSocket URL to connect to (e.g., "ws://host:port/tracks")
            window_duration_minutes: Duration in minutes for each rolling window (default: 1)
            output_directory_path: Directory path where window JSON files will be stored
            callback_on_window_complete: Optional async callback function called when a window
                                        is finalized. Receives the path to the completed window file.
        """
        self.websocket_url = websocket_url
        self.rolling_window_duration = timedelta(minutes=window_duration_minutes)
        self.window_duration_minutes = window_duration_minutes
        self.current_window_start_time = None
        self.current_window_end_time = None
        self.current_window_file_path = None
        self.window_output_directory = Path(output_directory_path)
        
        # Ensure the output directory exists, create if necessary
        self.window_output_directory.mkdir(exist_ok=True, parents=True)
        
        self.callback_on_window_complete = callback_on_window_complete
    
    def _get_current_gst_time(self) -> datetime:
        """
        Get the current time in Gulf Standard Time (GMT+4).
        
        Returns:
            datetime: Current time with GST timezone
        """
        return datetime.now(GST)
    
    def _calculate_next_window_boundary(self, current_time: datetime) -> datetime:
        """
        Calculate the next aligned window boundary based on the window duration.
        
        For 15-minute windows: aligns to 00, 15, 30, 45 minutes past the hour.
        For example, if current time is 12:07, returns 12:15.
        
        Args:
            current_time: The current time in GST
            
        Returns:
            datetime: The next aligned window boundary time
        """
        # Calculate minutes since the start of the hour
        minutes_into_hour = current_time.minute
        
        # Calculate the next boundary
        next_boundary_minute = ((minutes_into_hour // self.window_duration_minutes) + 1) * self.window_duration_minutes
        
        # If next boundary is >= 60, move to next hour
        if next_boundary_minute >= 60:
            next_boundary = current_time.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        else:
            next_boundary = current_time.replace(minute=next_boundary_minute, second=0, microsecond=0)
        
        return next_boundary
    
    def _calculate_current_window_boundary(self, current_time: datetime) -> datetime:
        """
        Calculate the current aligned window boundary (start of current window).
        
        For 15-minute windows: aligns to 00, 15, 30, 45 minutes past the hour.
        For example, if current time is 12:07, returns 12:00.
        If current time is 12:17, returns 12:15.
        
        Args:
            current_time: The current time in GST
            
        Returns:
            datetime: The current aligned window boundary time
        """
        minutes_into_hour = current_time.minute
        current_boundary_minute = (minutes_into_hour // self.window_duration_minutes) * self.window_duration_minutes
        return current_time.replace(minute=current_boundary_minute, second=0, microsecond=0)
        
    def _generate_window_filename_from_timestamp(self, window_start_time: datetime) -> Path:
        """
        Generate a standardized filename for a window based on its start timestamp.
        
        Format: window_YYYYMMDD_HHMMSS.json
        Example: window_20240115_143022.json
        
        Args:
            window_start_time: The datetime when this window started collecting data
            
        Returns:
            Path object representing the full path to the window file
        """
        timestamp_string = window_start_time.strftime("%Y%m%d_%H%M%S")
        window_filename = f"window_{timestamp_string}.json"
        return self.window_output_directory / window_filename

    def _check_if_window_rotation_needed(self) -> bool:
        """
        Determine if the current window boundary has been crossed and rotation is needed.
        
        Uses clock-based boundary checking instead of duration-based checking to ensure
        perfect alignment to wall clock times (e.g., 12:00, 12:15, 12:30, 12:45).
        
        Returns:
            True if we've crossed the window boundary and rotation is needed, False otherwise
        """
        # No rotation needed if no window has been started yet
        if self.current_window_end_time is None:
            return False
        
        current_time = self._get_current_gst_time()
        # Rotation needed if current time is at or past the window end boundary
        return current_time >= self.current_window_end_time
    
    async def _finalize_current_window_and_trigger_callback(self):
        """
        Finalize the current window and invoke the completion callback if configured.
        
        This method is called when a window's time period has elapsed. It verifies the
        window file exists, logs the finalization, and calls any registered callback
        function for downstream processing.
        
        Errors in the callback are caught and logged but do not stop the ingestion process.
        """
        # No window to finalize if none is active
        if self.current_window_file_path is None:
            logger.debug("No active window to finalize")
            return
        
        try:
            # Verify the window file exists before attempting finalization
            if not self.current_window_file_path.exists():
                logger.warning(
                    f"Window file {self.current_window_file_path} is missing during finalization attempt"
                )
                return
            
            logger.info(f"Finalizing completed window: {self.current_window_file_path}")
            
            # Invoke the completion callback if one was provided during initialization
            if self.callback_on_window_complete:
                try:
                    await self.callback_on_window_complete(self.current_window_file_path)
                except Exception as callback_error:
                    logger.error(
                        f"Error occurred in window completion callback: {callback_error}", 
                        exc_info=True
                    )
                    # Continue ingestion even if callback fails - callbacks should not break the pipeline
                    
        except Exception as finalization_error:
            logger.error(f"Error finalizing window: {finalization_error}", exc_info=True)
    
    def _initialize_new_rolling_window(self):
        """
        Initialize a new rolling window aligned to clock boundaries.
        
        Creates a new window file with an empty chunks array, ready to receive
        incoming track data. Sets the window start time to the current aligned boundary
        and calculates the end time for the next boundary.
        
        Window filename is based on the aligned boundary time in GST.
        
        If window creation fails, resets tracking to prevent data loss on retry.
        """
        try:
            current_time = self._get_current_gst_time()
            
            # Align to the current window boundary (in GST)
            self.current_window_start_time = self._calculate_current_window_boundary(current_time)
            self.current_window_end_time = self.current_window_start_time + self.rolling_window_duration
            
            # Generate filename using the aligned boundary time (already in GST)
            self.current_window_file_path = self._generate_window_filename_from_timestamp(
                self.current_window_start_time
            )
            
            # Ensure the output directory exists (defensive programming)
            self.window_output_directory.mkdir(exist_ok=True, parents=True)
            
            # Initialize the window file with an empty data structure
            initial_window_structure = {"chunks": []}
            with open(self.current_window_file_path, "w") as window_file:
                json.dump(initial_window_structure, window_file, indent=2)
            
            logger.info(
                f"Started new rolling window: {self.current_window_file_path} "
                f"[{self.current_window_start_time.strftime('%Y-%m-%d %H:%M:%S %Z')} - "
                f"{self.current_window_end_time.strftime('%H:%M:%S %Z')}]"
            )
            
        except Exception as window_creation_error:
            logger.error(f"Failed to start new window: {window_creation_error}", exc_info=True)
            # Reset window tracking on failure to allow retry
            current_time = self._get_current_gst_time()
            self.current_window_start_time = self._calculate_current_window_boundary(current_time)
            self.current_window_end_time = None
            self.current_window_file_path = None
    
    def _append_track_chunk_to_current_window(self, track_chunk_data: Dict):
        """
        Append a single track data chunk to the current active window file.
        
        Reads the existing window file, appends the new chunk to its chunks array,
        and writes it back atomically using a temporary file to prevent corruption.
        
        If the window file is missing or corrupted, attempts to recreate it and retry.
        
        Args:
            track_chunk_data: Dictionary containing track data for a single chunk
        """
        # Ensure we have an active window file, create one if needed
        if self.current_window_file_path is None:
            logger.warning("No active window file exists, creating new window")
            self._initialize_new_rolling_window()
            if self.current_window_file_path is None:
                logger.error("Failed to create window file, this chunk will be lost")
                return
        
        try:
            # Check if window file still exists, recreate if it was deleted externally
            if not self.current_window_file_path.exists():
                logger.warning(
                    f"Window file {self.current_window_file_path} is missing, recreating..."
                )
                initial_window_structure = {"chunks": []}
                with open(self.current_window_file_path, "w") as window_file:
                    json.dump(initial_window_structure, window_file, indent=2)
            
            # Read the existing window data
            with open(self.current_window_file_path, "r") as window_file:
                existing_window_data = json.load(window_file)
            
            # Ensure the chunks array exists in the structure
            if "chunks" not in existing_window_data:
                logger.warning("Window file is missing 'chunks' array, recreating structure")
                existing_window_data = {"chunks": []}
            
            # Append the new chunk to the chunks array
            existing_window_data["chunks"].append(track_chunk_data)
            
            # Write back to file atomically (write to temp file, then rename)
            # This prevents corruption if process crashes during write
            temporary_file_path = self.current_window_file_path.with_suffix('.tmp')
            with open(temporary_file_path, "w") as temp_file:
                json.dump(existing_window_data, temp_file, indent=2)
            temporary_file_path.replace(self.current_window_file_path)
            
            chunk_identifier = track_chunk_data.get('Chunk_id', 'unknown')
            logger.debug(f"Successfully appended chunk {chunk_identifier} to current window")
            
        except FileNotFoundError as file_error:
            logger.error(f"Window file disappeared: {file_error}, creating new window")
            self._initialize_new_rolling_window()
            
            # Retry appending the chunk to the newly created window
            try:
                if self.current_window_file_path and self.current_window_file_path.exists():
                    with open(self.current_window_file_path, "r") as window_file:
                        existing_window_data = json.load(window_file)
                    existing_window_data["chunks"].append(track_chunk_data)
                    with open(self.current_window_file_path, "w") as window_file:
                        json.dump(existing_window_data, window_file, indent=2)
                    logger.info("Successfully appended chunk to newly created window")
            except Exception as retry_error:
                logger.error(
                    f"Failed to append chunk even after creating new window: {retry_error}"
                )
                
        except json.JSONDecodeError as json_error:
            logger.error(f"Window file is corrupted: {json_error}, creating new window")
            self._initialize_new_rolling_window()
            
        except PermissionError as permission_error:
            logger.error(f"Permission denied writing to window file: {permission_error}")
            
        except Exception as unexpected_error:
            logger.error(
                f"Failed to append chunk to window: {unexpected_error}", 
                exc_info=True
            )
    
    async def _wait_for_next_window_boundary(self):
        """
        Wait until the next aligned window boundary before starting collection.
        
        This ensures that windows always start exactly on boundary times
        (e.g., 12:00, 12:15, 12:30, 12:45 for 15-minute windows).
        
        If already at a boundary (seconds and microseconds are 0), starts immediately.
        """
        current_time = self._get_current_gst_time()
        current_boundary = self._calculate_current_window_boundary(current_time)
        
        # Check if we're already exactly at a window boundary
        if current_time.second == 0 and current_time.microsecond == 0 and current_time == current_boundary:
            logger.info(f"Already at window boundary {current_time.strftime('%Y-%m-%d %H:%M:%S %Z')}, starting immediately")
            return
        
        # Otherwise, wait for the next boundary
        next_boundary = self._calculate_next_window_boundary(current_time)
        wait_seconds = (next_boundary - current_time).total_seconds()
        
        if wait_seconds > 0:
            logger.info(
                f"Waiting {wait_seconds:.1f} seconds until next window boundary at "
                f"{next_boundary.strftime('%Y-%m-%d %H:%M:%S %Z')}"
            )
            await asyncio.sleep(wait_seconds)
            logger.info(f"Window boundary reached, starting data collection")
 
    async def connect_and_ingest_websocket_stream(self):
        """
        Main WebSocket connection and data ingestion loop with automatic reconnection.
        
        This is the core service loop that:
        1. Connects to the WebSocket endpoint
        2. Receives track chunk messages
        3. Manages rolling window rotation
        4. Handles connection failures with exponential backoff
        5. Continues indefinitely until manually stopped
        
        The loop implements robust error handling and automatic reconnection with
        exponential backoff to handle network instability.
        """
        initial_reconnect_delay_seconds = 5
        maximum_reconnect_delay_seconds = 60
        current_reconnect_delay_seconds = initial_reconnect_delay_seconds
        
        # Main service loop - runs indefinitely
        while True:
            try:
                logger.info(f"Attempting to connect to WebSocket: {self.websocket_url}")
                
                # Establish WebSocket connection with keepalive settings
                async with websockets.connect(
                    self.websocket_url,
                    ping_interval=20,      # Send ping every 20 seconds
                    ping_timeout=10,       # Wait 10 seconds for pong response
                    close_timeout=10       # Wait 10 seconds for graceful close
                ) as websocket_connection:
                    
                    logger.info("WebSocket connection established successfully")
                    current_reconnect_delay_seconds = initial_reconnect_delay_seconds  # Reset backoff on success
                    
                    # Initialize the first window if none exists
                    if self.current_window_file_path is None:
                        # Wait for the next aligned boundary before starting
                        await self._wait_for_next_window_boundary()
                        self._initialize_new_rolling_window()
                    
                    # Process incoming messages from the WebSocket stream
                    async for raw_message in websocket_connection:
                        try:
                            # Validate message is not empty or whitespace-only
                            if not raw_message or not raw_message.strip():
                                logger.warning("Received empty message from WebSocket, skipping")
                                continue
                            
                            # Parse the JSON message into a dictionary
                            track_chunk_data = json.loads(raw_message)
                            
                            # Validate that the parsed data is a dictionary
                            if not isinstance(track_chunk_data, dict):
                                logger.warning(
                                    f"Invalid chunk data type received: {type(track_chunk_data)}, skipping"
                                )
                                continue
                            
                            # Check if we need to rotate to a new window
                            try:
                                if self._check_if_window_rotation_needed():
                                    await self._finalize_current_window_and_trigger_callback()
                                    self._initialize_new_rolling_window()
                            except Exception as rotation_error:
                                logger.error(
                                    f"Error during window rotation: {rotation_error}, creating new window", 
                                    exc_info=True
                                )
                                self._initialize_new_rolling_window()
                            
                            # Append this chunk to the current window
                            try:
                                self._append_track_chunk_to_current_window(track_chunk_data)
                            except Exception as append_error:
                                logger.error(
                                    f"Failed to append chunk, but continuing ingestion: {append_error}"
                                )
                            
                            # Log progress for monitoring
                            chunk_identifier = track_chunk_data.get("Chunk_id", "unknown")
                            number_of_tracks = track_chunk_data.get("num_tracks", 0)
                            logger.info(
                                f"Processed chunk {chunk_identifier} containing {number_of_tracks} tracks"
                            )
                            
                        except json.JSONDecodeError as json_error:
                            logger.error(f"Failed to decode JSON message: {json_error}")
                            logger.debug(f"Problematic message (first 200 chars): {raw_message[:200]}")
                            continue
                            
                        except KeyError as key_error:
                            logger.error(f"Missing expected key in chunk data: {key_error}")
                            continue
                            
                        except Exception as message_processing_error:
                            logger.error(
                                f"Error processing message: {message_processing_error}", 
                                exc_info=True
                            )
                            # Continue processing despite errors - don't break the ingestion loop
                            continue
                            
            except websockets.exceptions.ConnectionClosed as connection_closed_error:
                logger.warning(
                    f"WebSocket connection closed: {connection_closed_error}, "
                    f"reconnecting in {current_reconnect_delay_seconds}s..."
                )
                await asyncio.sleep(current_reconnect_delay_seconds)
                current_reconnect_delay_seconds = min(
                    current_reconnect_delay_seconds * 1.5, 
                    maximum_reconnect_delay_seconds
                )
                
            except websockets.exceptions.WebSocketException as websocket_error:
                logger.error(
                    f"WebSocket error: {websocket_error}, "
                    f"reconnecting in {current_reconnect_delay_seconds}s..."
                )
                await asyncio.sleep(current_reconnect_delay_seconds)
                current_reconnect_delay_seconds = min(
                    current_reconnect_delay_seconds * 1.5, 
                    maximum_reconnect_delay_seconds
                )
                
            except OSError as network_error:
                logger.error(
                    f"Network error: {network_error}, "
                    f"reconnecting in {current_reconnect_delay_seconds}s..."
                )
                await asyncio.sleep(current_reconnect_delay_seconds)
                current_reconnect_delay_seconds = min(
                    current_reconnect_delay_seconds * 1.5, 
                    maximum_reconnect_delay_seconds
                )
                
            except Exception as unexpected_error:
                logger.error(
                    f"Unexpected error: {unexpected_error}, "
                    f"reconnecting in {current_reconnect_delay_seconds}s...", 
                    exc_info=True
                )
                await asyncio.sleep(current_reconnect_delay_seconds)
                current_reconnect_delay_seconds = min(
                    current_reconnect_delay_seconds * 1.5, 
                    maximum_reconnect_delay_seconds
                )


async def main():
    """
    Main entry point for the WebSocket ingestion service.
    
    Configures and starts the ingestion service with default parameters.
    This function runs indefinitely until the process is terminated.
    """
    websocket_endpoint_url = "ws://10.1.0.45:4000/tracks"
    window_duration_in_minutes = 1
    
    websocket_ingest_service = WebSocketIngest(
        websocket_url=websocket_endpoint_url, 
        window_duration_minutes=window_duration_in_minutes
    )
    
    await websocket_ingest_service.connect_and_ingest_websocket_stream()


if __name__ == "__main__":
    asyncio.run(main())
