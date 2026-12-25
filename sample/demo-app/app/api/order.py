from fastapi import APIRouter, Depends
from app.service.order_service import create_order, pay_callback

router = APIRouter()

@router.post("/")
def post_order(goods_id: int, buyer_id: int, db=Depends(get_db)):
    return create_order(db, goods_id, buyer_id)

@router.post("/pay/callback")
def callback(out_trade_no: str, payload: dict, db=Depends(get_db)):
    return pay_callback(db, out_trade_no, payload)
