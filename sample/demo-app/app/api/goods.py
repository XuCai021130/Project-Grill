from fastapi import APIRouter
from app.service.cache_service import get_goods_cached
router = APIRouter()

@router.get("/{goods_id}")
def get_one(goods_id: int):
    return get_goods_cached(goods_id)
