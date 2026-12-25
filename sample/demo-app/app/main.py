from fastapi import FastAPI
from app.api import goods, order, chat

app = FastAPI(title="Campus Mart")
app.include_router(goods.router, prefix="/api/goods")
app.include_router(order.router, prefix="/api/orders")
app.include_router(chat.router, prefix="/api/chat")

@app.get("/health")
def health():
    return {"ok": True}
