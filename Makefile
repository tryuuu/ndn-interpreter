ifneq ($(wildcard seed/main.py),)
COMPOSE = docker compose --profile seed
S ?= examples/remote_modify.ndn
else
COMPOSE = docker compose
S ?= examples/remote.ndn
endif

.PHONY: all build up down run logs

all: build up

build:
	$(COMPOSE) build

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

run:
	$(COMPOSE) run --rm consumer ndnc run $(S)

logs:
	$(COMPOSE) logs -f
