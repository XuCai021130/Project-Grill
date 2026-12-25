import redis
from app.model.order import Order

r = redis.Redis(host="localhost", port=6379, db=0)

LOCK_KEY = "lock:goods:{gid}"

def create_order(db, goods_id: int, buyer_id: int):
    # 1. 分布式锁，防止同一商品并发下单
    lock = r.lock(LOCK_KEY.format(gid=goods_id), timeout=5)
    if not lock.acquire(blocking=True, blocking_timeout=2):
        raise RuntimeError("下单太频繁，请稍后")
    try:
        goods = db.query(Goods).filter(Goods.id == goods_id).first()
        if goods is None or goods.stock <= 0:
            raise ValueError("商品已售罄")
        order = Order(goods_id=goods_id, buyer_id=buyer_id, amount=goods.price)
        db.add(order)
        # 2. 乐观锁更新库存
        rows = (db.query(Goods)
                  .filter(Goods.id == goods_id, Goods.version == goods.version)
                  .update({"stock": Goods.stock - 1, "version": Goods.version + 1}))
        if rows == 0:
            db.rollback()
            raise RuntimeError("库存并发冲突，请重试")
        db.commit()
        return order
    finally:
        lock.release()

def pay_callback(db, out_trade_no: str, payload: dict):
    order = db.query(Order).filter(Order.out_trade_no == out_trade_no).first()
    if order is None:
        raise ValueError("order not found")
    if order.status != 0:      # 幂等：已处理过直接返回
        return order
    # TODO: 验签未实现
    order.status = 1
    db.commit()
    return order
