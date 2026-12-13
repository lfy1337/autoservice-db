# Автосервис — учёт заказов

Курсовая работа по дисциплине «Базы данных».
База PostgreSQL `autoservice` и веб-приложение на Flask: клиенты, автомобили,
заказы со статусами «запись» / «в процессе» / «работа закончена», работы с
исполнителями, запчасти и расходники, стоимость заказа.

## Подключение к базе

PostgreSQL 14 или новее.

| Параметр     | Значение      |
|--------------|---------------|
| Хост         | `localhost`   |
| Порт         | `5432`        |
| Имя базы     | `autoservice` |
| Пользователь | `postgres`    |
| Пароль       | `1337777` |
| Кодировка    | UTF-8         |

Строка подключения, которую читает приложение:

```
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/autoservice
```

Если пароль или пользователь другие, задайте переменную перед запуском:

```bash
# Linux / macOS
export DATABASE_URL=postgresql://postgres:МОЙ_ПАРОЛЬ@localhost:5432/autoservice
# Windows PowerShell
$env:DATABASE_URL="postgresql://postgres:МОЙ_ПАРОЛЬ@localhost:5432/autoservice"
```

## Как создать таблицы

Файл `autoservice.sql` создаёт базу `autoservice`, девять доменов, девять
таблиц, триггеры, представление `order_totals` и заполняет учебные строки.
Его выполняют, подключившись к служебной базе `postgres`:

```bash
psql -h localhost -p 5432 -U postgres -d postgres -f autoservice.sql
```

Повторный запуск стирает базу `autoservice` и собирает её заново
(перед этим остановите приложение, иначе база занята).
На Windows, если в консоли «кракозябры», выполните перед командой `chcp 65001`

## Как запустить приложение

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
set DATABASE_URL=postgresql://postgres:1337777@localhost:5432/autoservice
flask --app app run
```

Приложение открывается по адресу http://127.0.0.1:5000

## Состав репозитория

| Файл              | Что внутри |
|-------------------|------------|
| `autoservice.sql` | создание базы, домены, таблицы, триггеры, учебные данные |
| `app.py`          | веб-приложение: списки, добавление, изменение, удаление по всем таблицам |
| `templates/`      | HTML-шаблоны страниц |
| `static/style.css`| оформление |
| `requirements.txt`| зависимости Python |
"# autoservice-db" 
