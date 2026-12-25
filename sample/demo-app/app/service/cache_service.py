import json, redis, time
from app.service.goods_service import get_goods

r = redis.Redis(host="localhost", port=6379, db=1)

def get_goods_cached(goods_id: int):
    key = f"goods:{goods_id}"
    v = r.get(key)
    if v:
        return json.loads(v)
    goods = get_goods(goods_id)
    r.set(key, json.dumps(goods), ex=300)
    return goods

def update_goods(goods_id: int, data: dict):
    update_goods_db(goods_id, data)
    r.delete(f"goods:{goods_id}")
    time.sleep(0.5)          # 延迟双删
    r.delete(f"goods:{goods_id}")
