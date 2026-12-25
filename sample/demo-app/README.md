# Campus Mart 校园二手交易平台

基于 FastAPI + PostgreSQL + Redis 的校园二手交易系统，支持商品发布、站内聊天、订单与担保支付。

## 技术栈
- FastAPI / SQLAlchemy 2.0 / PostgreSQL 15 / Redis 7 / Celery / Docker Compose
- 前端 Vue3 + Vite + Pinia

## 架构
- API 层：`app/api/*.py` 路由，统一依赖注入鉴权
- 服务层：`app/service/*.py` 业务逻辑，订单状态机在 `order_service.py`
- 模型层：`app/model/*.py` SQLAlchemy 模型

## 关键设计
- 商品列表用 Redis 缓存，写操作双删延迟
- 下单用 Redis 分布式锁 + 数据库乐观锁（version 字段）防超卖
- 聊天消息走 WebSocket，离线消息写 Redis List，上线拉取
- 支付回调做幂等（out_trade_no 唯一键 + 状态机校验）
