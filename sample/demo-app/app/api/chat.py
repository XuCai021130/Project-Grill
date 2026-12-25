from fastapi import APIRouter, WebSocket
import redis, json

router = APIRouter()
r = redis.Redis(db=2)

@router.websocket("/ws/{user_id}")
async def ws_chat(websocket: WebSocket, user_id: int):
    await websocket.accept()
    pending = r.lrange(f"msg:{user_id}", 0, -1)
    for m in pending:
        await websocket.send_text(m.decode())
    r.delete(f"msg:{user_id}")
    while True:
        msg = await websocket.receive_text()
        data = json.loads(msg)
        r.lpush(f"msg:{data['to']}", msg)
