from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from sqlalchemy.orm import declarative_base

Base = declarative_base()

class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    out_trade_no = Column(String(64), unique=True, nullable=False, index=True)
    goods_id = Column(Integer, ForeignKey("goods.id"), nullable=False)
    buyer_id = Column(Integer, nullable=False)
    status = Column(Integer, default=0)  # 0待支付 1已支付 2已发货 3已完成 4已取消
    amount = Column(Integer, nullable=False)  # 单位：分
    version = Column(Integer, default=0, nullable=False)  # 乐观锁
    created_at = Column(DateTime)
