run:
	docker build -t bondpricer . && docker run --rm bondpricer

test:
	python -m pytest -q
