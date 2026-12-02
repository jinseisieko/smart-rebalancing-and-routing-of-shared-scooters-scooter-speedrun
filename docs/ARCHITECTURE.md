# Архитектура системы перераспределения самокатов

> Статус: предложение для реализации прототипа хакатона.
>
> Цель документа — зафиксировать независимые модули и контракты между ними, чтобы пять участников могли работать параллельно и не дублировали логику.

## Содержание

1. [Основное архитектурное решение](#1-основное-архитектурное-решение)
2. [Общая схема](#2-общая-схема)
3. [Правила взаимодействия](#3-правила-взаимодействия)
4. [Модули и контракты](#4-модули-и-контракты)
5. [Основные сценарии работы](#5-основные-сценарии-работы)
6. [API для пользовательского интерфейса](#6-api-для-пользовательского-интерфейса)
7. [Распределение работы](#7-распределение-работы)
8. [Порядок реализации](#8-порядок-реализации)
9. [Критерии готовности](#9-критерии-готовности)

## 1. Основное архитектурное решение

Используем **модульный монолит**, а не микросервисы. Все алгоритмические модули вызываются внутри одного Python-приложения через типизированные функции и неизменяемые структуры данных. JSON используется на внешних границах: файлы бенчмарков, дорожный граф, API и сохранённые результаты.

Независимость модуля означает:

- его можно тестировать без остальных реализаций;
- он зависит только от согласованных контрактов;
- его можно заменить другой реализацией без переписывания проекта;
- он не использует глобальное изменяемое состояние.

Ключевое решение: **один planner и одна execution-модель, но два Router и два входных адаптера**:

- `BenchmarkLoader + EuclideanRouter` — для общих бенчмарков;
- `GraphLoader + GraphRouter` — для дорожного графа, трафика и блокировок.

## 2. Общая схема

```text
Benchmark JSON ──► BenchmarkLoader ──┐
                                     ├──► Scenario ──► Planner ──► Plan
Graph JSON ──────► GraphLoader ──────┘                   ▲          │
                                                         │          ▼
                                              Router ◄───┘      Execution Engine
                                                ▲                     │
                                                │                     ▼
                                     RoadBlock / Traffic        ExecutionResult
                                                │                     │
                                                ▼                     ▼
                                        Dynamic Replanning          Metrics
                                                                      │
                                        ┌─────────────────────────────┤
                                        ▼                             ▼
                              Benchmark Solution JSON             Demo / UI
                                        │
                                        ▼
                              Внешний evaluate()
```

Центральные сущности:

- `Scenario` — неизменяемые исходные данные;
- `Plan` — решение planner: маршруты и действия на остановках;
- `NetworkState` — трафик и заблокированные дороги;
- `ExecutionState` — изменяющиеся остатки, загрузка и положение фургонов;
- `ExecutionResult` — результат исполнения плана;
- `Metrics` — показатели качества и производительности.

Границы ответственности:

- planner не рисует карту;
- UI не оптимизирует маршруты;
- benchmark-адаптер не содержит алгоритм оптимизации;
- execution не выбирает задания;
- routing не решает, какие станции посещать.

## 3. Правила взаимодействия

### Единицы измерения

- расстояние — километры, `float`;
- время — минуты, `float`;
- координаты бенчмарка — километры;
- количество самокатов — неотрицательный `int`;
- скорость — км/ч;
- идентификаторы — строки;
- `depot` — зарезервированный идентификатор депо.

### Общие инварианты

1. `Scenario` и исходные JSON не изменяются во время решения.
2. Порядок маршрутов в `Plan.routes` значим: бенчмарк исполняет их последовательно.
3. Все фургоны начинают пустыми в депо и возвращаются туда.
4. Заряженные и разряженные самокаты делят вместимость фургона.
5. На станции действия выполняются в порядке `drop → pickup → collect`.
6. Оставшийся груз автоматически выгружается в депо; это учитывается во времени.
7. Planner возвращает только допустимый план либо лучший допустимый частичный план.
8. Глобальная нехватка самокатов не является ошибкой программы.
9. При одинаковых входных данных, состоянии сети и seed результат должен быть воспроизводимым.
10. Любое решение перед отправкой проверяется нашей execution-моделью и внешним `evaluate()`.

### Ошибки

Используем отдельные типы ошибок:

- `InvalidInputError` — некорректный сценарий;
- `NoPathError` — маршрут между точками отсутствует;
- `InvalidPlanError` — нарушены ограничения решения;
- `SolverTimeout` — только если невозможно вернуть даже начальный допустимый план.

`NoPathError` для отдельного варианта не должен ронять весь сценарий: planner исключает этот вариант и продолжает работу.

## 4. Модули и контракты

### 4.1. `core` — общие типы

Единственный модуль, от которого зависят почти все остальные. Содержит данные, идентификаторы, ошибки и `Protocol`-интерфейсы, но не алгоритмы.

```python
@dataclass(frozen=True)
class ScoreWeights:
    unmet_target: float
    uncollected: float
    distance_km: float


@dataclass(frozen=True)
class Place:
    id: str
    x_km: float
    y_km: float
    node_id: str | None  # Узел графа; None для евклидова бенчмарка


@dataclass(frozen=True)
class StationSpec:
    id: str
    place_id: str
    kind: str
    available: int
    low_battery: int
    target: int
    collection_required: int


@dataclass(frozen=True)
class TruckSpec:
    id: str
    capacity: int
    max_distance_km: float
    shift_minutes: float


@dataclass(frozen=True)
class Scenario:
    id: str
    period: str
    depot_place_id: str
    places: dict[str, Place]
    stations: dict[str, StationSpec]
    trucks: dict[str, TruckSpec]
    service_minutes_per_scooter: float
    weights: ScoreWeights
```

Формат решения:

```python
@dataclass(frozen=True)
class Stop:
    place_id: str
    pickup: int = 0   # Забрать заряженные
    drop: int = 0     # Выгрузить заряженные
    collect: int = 0  # Собрать разряженные


@dataclass(frozen=True)
class TruckRoute:
    truck_id: str
    stops: list[Stop]


@dataclass(frozen=True)
class Plan:
    routes: list[TruckRoute]
```

В `Plan` не входят метрики, пути по графу, комментарии и настройки solver. Это позволяет экспортировать его в строгий формат бенчмарка без очистки произвольных полей.

### 4.2. `adapters.input` — загрузчики сценариев

Ответственность: преобразовать внешний JSON в `Scenario`, не реализуя алгоритмы.

```python
class ScenarioLoader(Protocol):
    def load(self, path: Path) -> LoadedScenario:
        ...


@dataclass
class LoadedScenario:
    scenario: Scenario
    road_network: RoadNetwork | None
    raw_source: dict | None
```

Реализации:

- `BenchmarkLoader`: читает `cases/*.json`, сохраняет координаты и ограничения, устанавливает `road_network=None`;
- `GraphLoader`: читает станции, узлы, рёбра, длины, времена проезда, трафик и привязку станций к узлам.

Выход обоих загрузчиков одинаковый. Planner не знает, откуда получен сценарий.

### 4.3. `routing` — расстояния, пути и перепланирование

Отвечает только на вопрос: как добраться из точки А в точку Б и сколько это займёт.

```python
@dataclass(frozen=True)
class NetworkState:
    period: str
    blocked_edges: frozenset[str]
    traffic_multipliers: dict[str, float]
    revision: int


@dataclass(frozen=True)
class PathResult:
    origin_place_id: str
    destination_place_id: str
    place_ids: list[str]
    edge_ids: list[str]
    distance_km: float
    travel_minutes: float
    network_revision: int


class Router(Protocol):
    def shortest_path(
        self,
        origin_place_id: str,
        destination_place_id: str,
        state: NetworkState,
    ) -> PathResult:
        ...

    def build_matrix(
        self,
        place_ids: list[str],
        state: NetworkState,
    ) -> dict[tuple[str, str], PathResult]:
        ...
```

Реализации:

- `EuclideanRouter` — прямое евклидово расстояние для бенчмарков;
- `GraphRouter` — A* по дорожному графу с учётом трафика и блокировок.

`revision` увеличивается при каждом изменении сети. По нему можно определить, устарели ли путь или матрица расстояний.

Для MVP перепланирование локальное:

```python
router.shortest_path(current_place, next_stop_place, new_network_state)
```

Полная повторная оптимизация всех заданий после аварии — дополнительная функциональность, а не часть минимального прототипа.

### 4.4. `planner` — оптимизация перераспределения

Ответственность:

- вычислить избытки, дефициты и обязательный сбор;
- назначить задания фургонам;
- определить количество перевозимых самокатов;
- выбрать порядок посещения станций;
- добавить промежуточные посещения депо;
- улучшить допустимое решение за отведённое время.

```python
@dataclass(frozen=True)
class SolverConfig:
    random_seed: int
    time_budget_ms: int
    max_iterations: int


class Planner(Protocol):
    def plan(
        self,
        scenario: Scenario,
        router: Router,
        network_state: NetworkState,
        config: SolverConfig,
    ) -> Plan:
        ...
```

Ограничения модуля:

- не изменяет `Scenario`;
- работает с дорогами только через `Router`;
- не обращается к файлам, UI и консоли;
- при отсутствии фургонов возвращает пустой план;
- при невозможности полного покрытия возвращает частичное решение;
- при истечении времени возвращает лучший найденный допустимый план.

Рекомендуемое внутреннее разделение:

- `TaskBuilder` — избытки, дефициты и сбор;
- `ConstructionHeuristic` — быстрое начальное решение;
- `LocalSearch` — Tabu Search или Simulated Annealing;
- `PlanRepair` — исправление нарушений;
- `Objective` — целевая функция.

Для сравнения с бенчмарком используется его точная функция:

$$
\operatorname{score}=100U+50C+D,
$$

где $U$ — невыполненный целевой спрос, $C$ — невыполненный обязательный сбор, $D$ — суммарное расстояние. Меньшее значение лучше. Максимальное время маршрута можно использовать как дополнительный критерий при равном score.

### 4.5. `execution` — единая модель исполнения и проверки

Ответственность: исполнить план по общим правилам и вычислить фактическое конечное состояние.

Эта модель используется planner, симулятором и тестами, чтобы вместимость, остатки и время не проверялись тремя разными способами.

```python
@dataclass
class StationRuntime:
    available: int
    low_battery: int
    collected: int


@dataclass
class TruckRuntime:
    id: str
    place_id: str
    load_ready: int
    load_low: int
    distance_used_km: float
    minutes_used: float


@dataclass
class ExecutionState:
    stations: dict[str, StationRuntime]
    trucks: dict[str, TruckRuntime]
    completed_routes: list[CompletedRoute]
    events: list[ExecutionEvent]
```

Статическая проверка:

```python
def execute_plan(
    scenario: Scenario,
    plan: Plan,
    router: Router,
    network_state: NetworkState,
) -> ExecutionResult:
    ...
```

`ExecutionResult` содержит допустимость, нарушения, конечные остатки, метрики маршрутов и журнал операций.

### 4.6. `simulation` — динамическая демонстрация

Использует `ExecutionState`, но добавляет дорожные события:

```python
@dataclass(frozen=True)
class RoadBlocked:
    edge_id: str


@dataclass(frozen=True)
class TrafficChanged:
    edge_id: str
    multiplier: float
```

Интерфейс:

```python
class Simulation:
    def start(self, scenario: Scenario, plan: Plan) -> None: ...
    def step(self) -> SimulationView: ...
    def block_edge(self, edge_id: str) -> SimulationView: ...
    def change_traffic(self, edge_id: str, multiplier: float) -> SimulationView: ...
    def reset(self) -> None: ...
```

Для MVP события происходят между переездами по рёбрам. Логически фургон находится в узле, а UI лишь анимирует движение. Это устраняет неоднозначность блокировки посередине ребра.

При блокировке:

1. обновляется `NetworkState` и его `revision`;
2. находятся затронутые маршруты;
3. для каждого затронутого участка заново вызывается A*;
4. пересчитываются расстояние и время;
5. старый и новый пути записываются в журнал;
6. если пути нет, фургон получает состояние `stuck`, без телепортации.

### 4.7. `metrics` — показатели качества

Принимает `ExecutionResult` и не изменяет состояние.

```python
@dataclass(frozen=True)
class Metrics:
    unmet_target: int
    uncollected: int
    target_coverage: float
    collection_coverage: float
    total_distance_km: float
    total_vehicle_minutes: float
    makespan_minutes: float
    score: float
    runtime_ms: float
```

Необходимо различать суммарное время и время завершения всех заданий:

$$
T_{\text{sum}}=\sum_v T_v,
\qquad
T_{\max}=\max_v T_v.
$$

Поле `vehicle_minutes` бенчмарка соответствует $T_{\text{sum}}$, а в брифе хакатона дополнительно требуется $T_{\max}$.

### 4.8. `adapters.benchmark` — интеграция с общим набором

Состоит из трёх функций:

```python
def export_solution(plan: Plan) -> dict: ...
def run_case(case_path: Path, planner: Planner) -> CaseRunResult: ...
def run_suite(cases_dir: Path, planner: Planner) -> SuiteResult: ...
```

`export_solution()` выдаёт только разрешённый формат:

```json
{
  "routes": [
    {
      "truck_id": "v0",
      "stops": [
        {"station_id": "s002", "pickup": 5},
        {"station_id": "s000", "drop": 5}
      ]
    }
  ]
}
```

`run_case()`:

1. читает case;
2. создаёт `Scenario` и `EuclideanRouter`;
3. запускает planner;
4. экспортирует `Plan`;
5. вызывает внешний `evaluate()`;
6. сохраняет решение, метрики и runtime;
7. фиксирует ошибку, не прерывая остальной набор.

`run_suite()` формирует CSV, агрегаты по уровням и периодам, сравнение `ours / greedy / no_op`, список ошибок и статистику runtime. Внешний evaluator не изменяется.

### 4.9. `app` — оркестратор

Оркестратор соединяет реализации, но не содержит алгоритмов.

```python
def solve_file(input_path: Path, config: SolverConfig) -> SolveResponse:
    ...
```

Он выбирает загрузчик и Router, запускает planner, исполняет план, вычисляет метрики и возвращает результат UI или benchmark runner.

## 5. Основные сценарии работы

### Решение одного бенчмарка

```text
case.json
  → BenchmarkLoader
  → Scenario + EuclideanRouter
  → Planner.plan()
  → Plan
  → execute_plan()
  → export_solution()
  → внешний evaluate()
  → solution.json + metrics.json
```

### Основная демонстрация

```text
graph-scenario.json
  → GraphLoader
  → Scenario + GraphRouter
  → Planner.plan()
  → Plan
  → Simulation.start()
  → Simulation.step()
  → RoadBlocked
  → новый NetworkState
  → A* для затронутых участков
  → SimulationView + Metrics
```

## 6. API для пользовательского интерфейса

Если UI браузерный, достаточно небольшого REST API:

| Метод | Назначение |
|---|---|
| `POST /api/scenarios/load` | Загрузить сценарий |
| `POST /api/solve` | Построить план |
| `POST /api/simulation/start` | Запустить симуляцию |
| `POST /api/simulation/step` | Выполнить шаг |
| `POST /api/simulation/block-edge` | Заблокировать дорогу |
| `POST /api/simulation/reset` | Сбросить состояние |
| `GET /api/simulation/state` | Получить текущее состояние |

UI получает готовый `SimulationView`:

```json
{
  "status": "running",
  "network_revision": 3,
  "stations": [],
  "trucks": [],
  "paths": [],
  "metrics": {},
  "events": []
}
```

UI не рассчитывает остатки, загрузку фургонов или метрики самостоятельно.

## 7. Распределение работы

| Участник | Основная зона ответственности |
|---|---|
| 1 | `core`, загрузчики, оркестратор и интеграция |
| 2 | `routing`: Euclidean, A*, трафик и перепланирование |
| 3 | `planner`: начальное решение и оптимизация |
| 4 | `execution`, `simulation` и проверка ограничений |
| 5 | benchmark runner, метрики, UI и подготовка демонстрации |

Сначала команда совместно фиксирует `core`. После этого участники работают через заглушки:

- planner временно использует `greedy`;
- routing сначала реализует только Euclidean;
- UI использует сохранённый тестовый `SimulationView`;
- simulation сначала исполняет один простой перенос.

## 8. Порядок реализации

1. Зафиксировать `Scenario`, `Plan`, `PathResult` и единицы измерения.
2. Пройти `edge_single_transfer` через весь конвейер.
3. Подключить внешний `evaluate()`.
4. Воспроизвести `no_op` и `greedy` на всём наборе.
5. Добавить собственный planner.
6. Добавить дорожный граф и A*.
7. Добавить симуляцию блокировки дороги.
8. Подключить UI.
9. Сформировать таблицы результатов и маршрутные листы для презентации.

## 9. Критерии готовности

### Контракты и загрузчики

- оба формата преобразуются в один `Scenario`;
- исходные данные не изменяются;
- некорректные входы выдают понятную ошибку.

### Planner

- не превышает остатки, вместимость, расстояние и смену;
- поддерживает пустые, частичные и многоходовые решения;
- не зависает при глобальной нехватке самокатов;
- воспроизводим при фиксированном seed;
- укладывается в заданный лимит времени.

### Execution

- совпадает с авторскими граничными ответами;
- учитывает обратный путь и автоматическую выгрузку;
- корректно обрабатывает общие остатки станций и порядок маршрутов.

### Бенчмарки

- все сгенерированные решения проходят внешний `evaluate()` либо явно попадают в отчёт об ошибках;
- результаты сравниваются с `greedy` и `no_op` на одинаковых сценариях;
- сохраняются решения, метрики, runtime и версия corpus.

### Демонстрация

- показаны назначение зон, маршруты, погрузка и выгрузка;
- показаны суммарное расстояние и $T_{\max}$;
- блокировка дороги вызывает видимое перепланирование;
- отсутствие пути обрабатывается без аварийного завершения.
