from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, Form
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
import asyncio
import json
import threading
import time
from datetime import datetime
from app.imap_monitor import IMAPDualMessageNotifier
import logging
import os

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="LOCALERTS - IMAP Monitor", version="1.0.0")

# Mount templates
templates = Jinja2Templates(directory="app/templates")

# Global variables to manage monitoring state
monitor_thread = None
monitor_instance = None
is_monitoring = False

# Email configuration - you can set these as environment variables
EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS", "your-email@gmail.com")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "your-app-password")

class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def send_personal_message(self, message: str, websocket: WebSocket):
        await websocket.send_text(message)

    async def broadcast(self, message: str):
        disconnected_connections = []
        for connection in self.active_connections:
            try:
                await connection.send_text(message)
            except Exception as e:
                logger.error(f"Error sending message to WebSocket: {e}")
                disconnected_connections.append(connection)
        
        # Remove disconnected connections
        for connection in disconnected_connections:
            self.disconnect(connection)

manager = ConnectionManager()

def notification_callback(message_data):
    """Callback function to send notifications to WebSocket clients"""
    try:
        # Run the async broadcast in a new event loop
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(manager.broadcast(json.dumps({
            "type": "notification",
            "data": message_data,
            "timestamp": datetime.now().isoformat()
        })))
        loop.close()
    except Exception as e:
        logger.error(f"Error in notification callback: {e}")

@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            # Handle incoming messages if needed
            try:
                message = json.loads(data)
                if message.get("type") == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
            except json.JSONDecodeError:
                logger.warning("Received invalid JSON from WebSocket")
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        manager.disconnect(websocket)

@app.post("/start_monitoring")
async def start_monitoring(
    sender1: str = Form(...),
    sender2: str = Form(...), 
    check_interval: int = Form(30)
):
    global monitor_thread, monitor_instance, is_monitoring
    
    if is_monitoring:
        return {"status": "error", "message": "Monitoring is already running"}
    
    try:
        # Validate inputs
        if not sender1 or not sender2:
            return {"status": "error", "message": "Both sender emails are required"}
        
        if check_interval < 10:
            return {"status": "error", "message": "Check interval must be at least 10 seconds"}
        
        # Check if email credentials are configured
        if EMAIL_ADDRESS == "your-email@gmail.com" or EMAIL_PASSWORD == "your-app-password":
            return {
                "status": "error", 
                "message": "Please configure your email credentials in the server configuration"
            }
        
        # Initialize monitor with callback
        monitor_instance = IMAPDualMessageNotifier(
            sender1=sender1,
            sender2=sender2,
            email_address=EMAIL_ADDRESS,
            email_password=EMAIL_PASSWORD,
            check_interval=check_interval,
            notification_callback=notification_callback
        )
        
        # Start monitoring in a separate thread
        def run_monitor():
            global is_monitoring
            is_monitoring = True
            logger.info(f"Monitoring thread started for {sender1} and {sender2}")
            try:
                monitor_instance.start_monitoring()
            except Exception as e:
                logger.error(f"Monitor error: {e}")
            finally:
                is_monitoring = False
                logger.info("Monitoring thread stopped")
        
        monitor_thread = threading.Thread(target=run_monitor, daemon=True)
        monitor_thread.start()
        
        return {
            "status": "success", 
            "message": f"Monitoring started for {sender1} and {sender2}",
            "check_interval": check_interval
        }
    
    except Exception as e:
        logger.error(f"Failed to start monitoring: {e}")
        return {"status": "error", "message": f"Failed to start monitoring: {str(e)}"}

@app.post("/stop_monitoring")
async def stop_monitoring():
    global monitor_instance, is_monitoring
    
    if monitor_instance and is_monitoring:
        try:
            monitor_instance.stop_monitoring()
            is_monitoring = False
            logger.info("Monitoring stopped by user request")
            return {"status": "success", "message": "Monitoring stopped"}
        except Exception as e:
            logger.error(f"Error stopping monitoring: {e}")
            return {"status": "error", "message": f"Error stopping monitoring: {str(e)}"}
    else:
        return {"status": "error", "message": "No active monitoring session"}

@app.get("/status")
async def get_status():
    return {
        "is_monitoring": is_monitoring,
        "senders": {
            "sender1": monitor_instance.sender1 if monitor_instance else None,
            "sender2": monitor_instance.sender2 if monitor_instance else None
        } if monitor_instance else None,
        "timestamp": datetime.now().isoformat()
    }

@app.get("/health")
async def health_check():
    return {
        "status": "healthy", 
        "timestamp": datetime.now().isoformat(),
        "monitoring_active": is_monitoring
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)