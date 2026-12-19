import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import List

router = APIRouter(tags=["WebSockets"])


class ConnectionManager:
    """Gestionnaire de connexions WebSocket pour la diffusion temps réel."""

    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        payload = json.dumps(message)
        for connection in list(self.active_connections):
            try:
                await connection.send_text(payload)
            except Exception:
                self.disconnect(connection)


manager = ConnectionManager()


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Canal WebSocket pour diffuser l'état de diffusion et les métadonnées de piste."""
    await manager.connect(websocket)
    try:
        # Message de bienvenue initial
        await websocket.send_json({
            "event": "connected",
            "message": "Connecté au flux temps réel RADIO",
        })
        while True:
            # Réception de pings / messages clients si nécessaire
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)

