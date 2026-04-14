all:
	docker compose down
	docker compose up -d --build

recreate:
	docker compose down
	docker compose up -d --build --force-recreate backend worker

conda_create:
	conda create -n virtual-queue python=3.11 -y

conda_activate:
	conda activate virtual-queue

locust_test:
	locust -f ./load-test/locustfile.py --host=http://localhost \
		--users=5000 \
		--spawn-rate=100 \
		--run-time=120s \
		--headless

redis_flushDB:
	docker compose exec redis redis-cli FLUSHDB