# UML-модель цветочной мастерской

## Диаграмма состояний

```mermaid
stateDiagram-v2
    state "В мастерской" as Open
    state "Выдан" as Released
    [*] --> Open : принять заказ
    Open --> Open : назначить флориста / изменить рабочий этап
    Open --> Released : выдать при отсутствии ожидаемых материалов
    Released --> [*]
    note right of Open
        Начальный этап: принят.
        Другие рабочие этапы: эскиз,
        согласование, сборка,
        ждём цветы, готов.
    end note
```

Рабочие этапы свободно выбирает оператор. Готовность оставляет заказ в обзоре. Выдача записывает время, убирает из открытых и блокирует последующие изменения. Ожидаемые материалы запрещают выдачу независимо от текущего этапа.

## Диаграмма классов

```mermaid
classDiagram
    class Customer {
        id
        name
        phone
        notes
    }
    class Composition {
        id
        name
        category
        palette
    }
    class Florist {
        id
        name
        specialty
    }
    class Order {
        id
        reference
        brief
        status
        received_at
        promised_at
        released_at
        version
    }
    class OrderItem {
        kind
        description
        quantity
        unit_price
        supply_status
        expected_at
    }
    class Supplier {
        name
        contact_name
        phone
    }
    Customer "1" -- "0..*" Order : заказывает
    Composition "1" -- "0..*" Order : образец
    Florist "0..1" -- "0..*" Order : собирает
    Order "1" *-- "0..*" OrderItem : включает
    Supplier "0..1" -- "0..*" OrderItem : поставляет
```

## Диаграмма последовательности выдачи

```mermaid
sequenceDiagram
    actor Admin as Администратор
    participant UI as Браузер
    participant GW as Шлюз
    participant OS as Сервис заказов
    participant DB as PostgreSQL
    Admin->>UI: Выбрать «Выдан», сохранить
    UI->>GW: POST /api/orders/{id}/stage + version
    GW->>OS: Передать запрос
    OS->>DB: SELECT заказ FOR UPDATE
    alt Заказ открыт и версия совпала
        OS->>DB: Проверить ожидаемые материалы
        alt Материалов в ожидании нет
            OS->>DB: Этап = выдан, время = now(), версия + 1
            OS->>DB: COMMIT
            OS-->>UI: 200 через шлюз
            UI->>GW: Обновить обзор и карточку
        else Есть ожидаемые материалы
            OS->>DB: ROLLBACK
            OS-->>UI: 409 и объяснение через шлюз
        end
    else Закрыт или версия устарела
        OS->>DB: ROLLBACK
        OS-->>UI: 409 через шлюз
    end
```
