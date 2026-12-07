# cоздать network
    docker network create rag-network


# контракты
    cd rag-platform-contracts
    python -m build
    cp dist/*.whl packages/
    cd ../
    cp rag-platform-contracts/dist/*.whl packages/


# Запросы
## Оркестратор
### получаем источники
curl -X 'GET' \
  'http://127.0.0.1:8000/api/v1/workflows/sources' \
  -H 'accept: */*'
### задаем вопрос
    curl -X 'POST' \
    'http://127.0.0.1:8000/api/v1/workflows/run' \
    -H 'accept: application/json' \
    -H 'Content-Type: application/json' \
    -d '{
        "user_input": "Узнай в документах, что такое task decomposition для LLM агентов. После этого посчитай: если у нас есть задача, которую агент разбивает на 4 подзадачи, и на каждую подзадачу тратится по 3 вызова API, сколько всего вызовов API сделает система?",
        "max_iterations": 6,
        "source_ids": ["lilian-weng-agent"]
    }'

## Researcher
    curl -X 'POST' \
    'http://0.0.0.0:8002/api/v1/researcher/search' \
    -H 'accept: application/json' \
    -H 'Content-Type: application/json' \
    -d '{
        "workflow_id": "ea881a87-7519-46b1-8fdc-6f42ddb1c313",
        "task": "Ищите определение task decomposition для LLM агентов.",
        "source_ids": ["lilian-weng-agent"]
    }'

## Analyst
    curl -X POST "http://127.0.0.1:8003/api/v1/analyst/analyze" -H "accept: */*" -H "Content-Type: application/json" -d '{
        "context": {
            "workflow_id": "204801b2-0678-4e51-abed-5f4ad42217c4",
            "task": "Analyze the details of task decomposition methods for LLM agents.",
            "researcher_result": "Task decomposition для LLM агентов включает в себя разбиение сложной задачи на более мелкие и управляемые подзадачи, чтобы эффективно обрабатывать сложные задачи. Этот процесс может осуществляться несколькими способами:\n1. С помощью LLM с простым подсказыванием, например, \\\"Шаги для XYZ.\\n1.\\\" , \\\"Какие подзадачи необходимо выполнить для достижения XYZ?\\\" .\n2. С использованием специфических инструкций для задач; например, \\\"Напишите план рассказа\\\" для написания романа.\n3. С помощью человеческого ввода.\nВ дополнительном подходе LLM+P (Liu et al. 2023) планирование делегируется внешнему классическому планировщику через промежуточный интерфейсPlanning Domain Definition Language (PDDL)."
        },
        "user_input": "Узнай в документах, что такое task decomposition для LLM агентов. После этого посчитай: если у нас есть задача, которую агент разбивает на 4 подзадачи, и на каждую подзадачу тратится по 3 вызова API, сколько всего вызовов API сделает система?"
    }'

## Director
    curl -X 'POST' \
    'http://0.0.0.0:8001/api/v1/director/decide' \
    -H 'accept: application/json' \
    -H 'Content-Type: application/json' \
    -d '{
        "user_input": "Узнай в документах, что такое task decomposition для LLM агентов. После этого посчитай: если у нас есть задача, которую агент разбивает на 4 подзадачи, и на каждую подзадачу тратится по 3 вызова API, сколько всего вызовов API сделает система?",
        "context": {
        "workflow_id": "0caa5270-205c-47c2-aa12-d09f2bbbb033",
        "iteration": 0,
        "max_iterations": 6,
        "research_result": null,
        "current_agent": null,
        "current_task": null,
        "analysis_result": null,
        "agent_results": [],
        "errors": [],
        "completed_tasks": null,
        "last_action": null,
        "final_answer": null,
        "last_agent_success": null,
        "last_error": null
        }
    }
    '
    
# проверить метрики в базе
    docker exec -it ai_agetn_laggraph-postgres-1 psql -U rag -d rag_evaluation
    \dt
    \d evaluation_runs
    SELECT * FROM evaluation_runs;


# tests
# установка зависимостей
    pip install  --force-reinstall --find-links=packages/   packages/rag_platform_finalizer-1.0.0-py3-none-any.whl
# прокидываем системные переменные
    export RAG_SPLITS_PATH="$(pwd)/data/rag-platform-researcher/data/my_splits.pkl"

## orcetration
    export DIRECTOR_SERVICE_URL="http://0.0.0.0:8001"
    export RESEARCHER_SERVICE_URL="http://0.0.0.0:8002"
    export ANALYST_SERVICE_URL="http://0.0.0.0:8003"
    export FINALIZER_SERVICE_URL="http://0.0.0.0:8004"
## fake services
    ## orcetration
    export DIRECTOR_SERVICE_URL="http://0.0.0.0:9000"
    export RESEARCHER_SERVICE_URL="http://0.0.0.0:9000"
    export ANALYST_SERVICE_URL="http://0.0.0.0:9000"
    export FINALIZER_SERVICE_URL="http://0.0.0.0:9000"

## адрес внутри докера
    export DIRECTOR_SERVICE_URL="http://fake-agents:9000"
    export RESEARCHER_SERVICE_URL="http://fake-agents:9000"
    export ANALYST_SERVICE_URL="http://fake-agents:9000"
    export FINALIZER_SERVICE_URL="http://fake-agents:9000"

    .venv/bin/python -m pytest tests/e2e/orchestrator/ -v

## researcher
    export DATA_DIR="real_path/ai_multy_agent/data"

    .venv/bin/python -m pytest tests/e2e/researcher/ -v

### mock researcher
    export RESEARCHER_SERVICE_URL="http://localhost:9000"
    export RESEARCHER_TIMEOUT=10
### real researcher
    export RESEARCHER_SERVICE_URL="http://localhost:8001"
    export RESEARCHER_TIMEOUT=300

.venv/bin/python -m pytest tests/e2e/researcher/test_researcher.py -v



# load test
    docker compose  up -d
    locust \
  -f tests/load/orchestrator/locustfile.py \
  --host http://localhost:8000
## запуск нагрузочного теста с фейк сервисами
    docker compose -f docker-compose.ci.yml up -d

    export DIRECTOR_SERVICE_URL="http://0.0.0.0:9000"
    export RESEARCHER_SERVICE_URL="http://0.0.0.0:9000"
    export ANALYST_SERVICE_URL="http://0.0.0.0:9000"
    export FINALIZER_SERVICE_URL="http://0.0.0.0:9000"

    locust \
  -f tests/load/orchestrator/locustfile.py \
  --host http://localhost:8000


# build base docker
    docker build  --no-cache  -f docker/transformer-base.Dockerfile   -t transformer-base:latest   .
    docker build  --no-cache -f docker/rag-python-base.Dockerfile   -t rag-python-base:latest   .

# build orchestrator
./scripts/build_orchestrator.sh
## и переименовываем его если не хотим подтягивть из гит репозитория
docker tag rag-orchestrator:latest ghcr.io/snosachyev/rag-platform-orchestrator:latest


# evaluation
## orchestrator
    python -m evaluation.orchestrator.run_evaluation --mode smoke --no-db
    ./evaluation/run_orchestrator_evaluate.sh 

## researcher
## smoke mode
    ./evaluation/run_researcher_evaluate.sh
### full mode
    ./evaluation/run_researcher_evaluate.sh --mode=full



# postgress evaluation
    docker compose exec postgres psql -U rag -d rag_evaluation

# условие запуска CI
    git add .
    git commit -m "ci: add github actions pipeline"
    git push


# Чтобы код подсвечивался прямо в вашей IDE на компьютере (без запуска Docker)
# Активируйте ваше локальное venv и выполните из корня проекта:
## Полная очистка от старых пакетов
    ```bash
        # Удаляем старые статические версии из site-packages
        pip uninstall -y rag-platform-analyst rag-platform-contracts
        # Очищаем кэш сборки в папках пакетов
        cd rag-platform-analyst && rm -rf build dist *.egg-info src/*.egg-info && cd ..
        cd rag-platform-contracts && rm -rf build dist *.egg-info src/*.egg-info && cd ..
    ```
## Корректный перезапуск Editable-установки
    ```bash 
        pip install -e ./rag-platform-contracts
        pip install -e ./rag-platform-analyst
    ```

## Настройка IDE (Сброс кэша)
может потребоваться для сброска кэша
`Ctrl+Shift+P -> Developer: Reload Window`


## requirements для локального запуска и для ci
pip list --not-required --format=freeze | grep -v "rag-platform-" > requirements.txt




# ollama server
## Посмотерть список моделей
    docker exec -it ai_multy_agent-ollama-service-1 ollama list
    или
    curl http://localhost:11434/api/tags
## Скачать нужную модель
    docker exec -it ai_multy_agent-ollama-service-1 ollama run qwen2.5:7b



# скрипт развертывания k8s
chmod +x deploy.sh
## Для локального запуска в Minikube
./deploy.sh local

## Для запуска в продакшн-облаке (или через GitHub Actions):
./deploy.sh prod


# qdrant
docker pull ghcr.io/qdrant/qdrant/qdrant:v1.20.2
docker tag ghcr.io/qdrant/qdrant/qdrant:v1.20.2 qdrant/qdrant:latest
docker compose up -d qdrant


# data ingestion
## qdrant
    docker compose run --rm ingestion --backend qdrant --file /app/data/chunked.pkl --source-id lilian-weng-agent
### clean qdrant
    curl -X DELETE "http://localhost:6333/collections/rag_documents"
## chroma
    docker compose run --rm ingestion --backend chroma --file /app/data/chunked.pkl --source-id lilian-weng-agent

# Загрузка модели bge-reranker-base или подобно для другой
docker run --rm \
  --entrypoint python \
  -e PORT=8000 -e PROVIDER=ollama -e LLM_MODEL=qwen2.5:7b \
  -v "$HOME/.cache/huggingface:/root/.cache/huggingface" \
  researcher-evaluation \
  -c "from sentence_transformers import CrossEncoder; CrossEncoder('BAAI/bge-reranker-base')"


# run metrics
docker compose --env-file .env.metrics -f docker-compose-metrics.yml up -d

# add runtime nvidea to docker
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker


