# make up          启动 Postgres 并等待可连接
# make reset-db    删除数据卷后按 init.sql 重灌
# make seed        在已有库上再执行一遍幂等种子
# make install     安装后端与前端依赖
# make backend     启动 FastAPI（需 backend/.env）
# make frontend    启动 Next.js :3000

.PHONY: up reset-db seed install backend frontend

up:
	docker compose up -d --wait

reset-db:
	docker compose down -v
	docker compose up -d --wait

seed:
	docker compose exec -T db psql -U aml -d aml -f /docker-entrypoint-initdb.d/init.sql

install:
	python3 -m venv backend/.venv
	backend/.venv/bin/pip install -r backend/requirements.txt
	cd frontend && npm install

backend:
	cd backend && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

frontend:
	cd frontend && npm run dev
