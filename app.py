"""Веб-приложение «Автосервис»: просмотр, добавление, изменение и удаление
строк во всех таблицах базы autoservice.

Запуск:  flask --app app run
Строка подключения берётся из переменной окружения DATABASE_URL.
"""
import os
import re
from dataclasses import dataclass, field

import psycopg
from flask import Flask, abort, flash, redirect, render_template, request, url_for

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/autoservice"
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "autoservice-dev-key")


# ---------------------------------------------------------------------------
#  Описание таблиц. По нему строятся списки и формы для всех девяти таблиц.
# ---------------------------------------------------------------------------
@dataclass
class Col:
    name: str
    label: str
    kind: str = "text"          # text | phone | plate | int | money | qty | datetime | fk | choice
    required: bool = True
    fk: str | None = None       # таблица, на которую ссылается внешний ключ
    choices: list = field(default_factory=list)
    hint: str = ""
    default: str = ""


@dataclass
class Table:
    name: str
    title: str
    group: str
    pk: list
    columns: list
    order: str
    options_sql: str = ""       # id + подпись для выпадающих списков в других таблицах
    identity: bool = True       # ключ id ставит база
    list_sql: str = ""          # особый запрос для списка (если нужны вычисляемые поля)
    extra: list = field(default_factory=list)   # вычисляемые столбцы списка: (имя, подпись)
    note: str = ""


STATUSES = ["запись", "в процессе", "работа закончена"]

TABLES = {
    t.name: t
    for t in [
        Table(
            "clients", "Клиенты", "Справочники", ["id"],
            [Col("full_name", "ФИО"),
             Col("phone", "Телефон", "phone", hint="+79123456789 или 8 912 345-67-89")],
            order="full_name",
            options_sql="SELECT id, full_name || ' · ' || phone FROM clients ORDER BY full_name",
            note="Уникальный номер клиента ставит база. Телефон не повторяется.",
        ),
        Table(
            "car_models", "Марки и модели", "Справочники", ["id"],
            [Col("make", "Марка"), Col("model", "Модель")],
            order="make, model",
            options_sql="SELECT id, make || ' ' || model FROM car_models ORDER BY make, model",
            note="Пара «марка + модель» заводится один раз.",
        ),
        Table(
            "cars", "Автомобили", "Справочники", ["id"],
            [Col("client_id", "Владелец", "fk", fk="clients"),
             Col("model_id", "Марка и модель", "fk", fk="car_models"),
             Col("plate", "Госномер", "plate", hint="А123ВС72 — латинские буквы заменятся на русские"),
             Col("release_year", "Год выпуска", "int")],
            order="plate",
            options_sql="""SELECT c.id, c.plate || ' · ' || m.make || ' ' || m.model || ' · ' || cl.full_name
                           FROM cars c JOIN car_models m ON m.id = c.model_id
                           JOIN clients cl ON cl.id = c.client_id ORDER BY c.plate""",
            note="У клиента может быть несколько машин.",
        ),
        Table(
            "employees", "Сотрудники", "Справочники", ["id"],
            [Col("full_name", "ФИО"), Col("position", "Должность"),
             Col("phone", "Телефон", "phone", hint="+79123456789")],
            order="full_name",
            options_sql="SELECT id, full_name || ' · ' || position FROM employees ORDER BY full_name",
        ),
        Table(
            "services", "Работы (прайс)", "Справочники", ["id"],
            [Col("name", "Работа"), Col("base_price", "Цена по прайсу, ₽", "money")],
            order="name",
            options_sql="SELECT id, name || ' · ' || trim_scale(base_price) || ' ₽' FROM services ORDER BY name",
        ),
        Table(
            "parts", "Запчасти и расходники", "Справочники", ["id"],
            [Col("name", "Наименование"),
             Col("kind", "Вид", "choice", choices=["запчасть", "расходник"]),
             Col("unit", "Ед. изм.", "choice", choices=["шт", "л", "компл"]),
             Col("unit_price", "Цена за единицу, ₽", "money")],
            order="name",
            options_sql="SELECT id, name || ' · ' || trim_scale(unit_price) || ' ₽/' || unit FROM parts ORDER BY name",
        ),
        Table(
            "orders", "Заказы", "Заказы", ["id"],
            [Col("car_id", "Автомобиль", "fk", fk="cars"),
             Col("appointment_at", "Запись на", "datetime"),
             Col("status", "Статус", "choice", choices=STATUSES, default="запись"),
             Col("finished_at", "Закончен", "datetime", required=False,
                 hint="заполняется только у статуса «работа закончена»")],
            order="appointment_at DESC",
            options_sql="""SELECT o.id, 'Заказ № ' || o.id || ' · ' || c.plate || ' · '
                                  || to_char(o.appointment_at, 'DD.MM.YYYY HH24:MI')
                           FROM orders o JOIN cars c ON c.id = o.car_id ORDER BY o.id""",
            list_sql="""SELECT o.*, t.client, t.total FROM orders o
                        JOIN order_totals t ON t.order_id = o.id
                        ORDER BY o.appointment_at DESC""",
            extra=[("client", "Клиент"), ("total", "Сумма, ₽")],
            note="Клиент берётся через автомобиль. Сумма считается из работ и запчастей.",
        ),
        Table(
            "order_works", "Работы в заказах", "Заказы", ["order_id", "service_id"],
            [Col("order_id", "Заказ", "fk", fk="orders"),
             Col("service_id", "Работа", "fk", fk="services"),
             Col("employee_id", "Исполнитель", "fk", fk="employees"),
             Col("price", "Стоимость, ₽", "money", required=False,
                 hint="пусто — цена из прайса")],
            order="order_id, service_id",
            identity=False,
            note="Закрытый заказ менять нельзя — так решает триггер в базе.",
        ),
        Table(
            "order_parts", "Запчасти в заказах", "Заказы", ["order_id", "part_id"],
            [Col("order_id", "Заказ", "fk", fk="orders"),
             Col("part_id", "Запчасть / расходник", "fk", fk="parts"),
             Col("quantity", "Количество", "qty"),
             Col("unit_price", "Цена за единицу, ₽", "money", required=False,
                 hint="пусто — цена из справочника")],
            order="order_id, part_id",
            identity=False,
            note="Если под машину ничего не заказывали, строк у заказа нет.",
        ),
    ]
}

# ---------------------------------------------------------------------------
#  Ошибки базы → понятный текст
# ---------------------------------------------------------------------------
CONSTRAINT_MESSAGES = {
    "clients_phone_unique": "Клиент с таким телефоном уже есть.",
    "employees_phone_unique": "Сотрудник с таким телефоном уже есть.",
    "car_models_unique": "Такая марка и модель уже заведены.",
    "cars_plate_unique": "Машина с таким госномером уже есть.",
    "services_name_unique": "Работа с таким названием уже есть в прайсе.",
    "parts_name_unique": "Позиция с таким наименованием уже есть.",
    "orders_car_time_unique": "Эта машина уже записана на это время.",
    "order_works_pkey": "Эта работа уже добавлена в заказ.",
    "order_parts_pkey": "Эта позиция уже добавлена в заказ — измените количество.",
    "person_name_not_blank": "ФИО не может быть пустым.",
    "title_not_blank": "Название не может быть пустым.",
    "phone_format": "Телефон должен быть в виде +7 и 10 цифр.",
    "plate_format": "Госномер должен быть вида А123ВС72: буквы А В Е К М Н О Р С Т У Х, регион из 2–3 цифр.",
    "money_not_negative": "Сумма не может быть отрицательной.",
    "quantity_positive": "Количество должно быть больше нуля.",
    "known_status": "Неизвестный статус заказа.",
    "known_part_kind": "Вид может быть только «запчасть» или «расходник».",
    "known_unit": "Единица измерения: шт, л или компл.",
    "car_year_range": "Год выпуска должен быть от 1950 до 2100.",
    "order_finish_time": "Время окончания указывают только у статуса «работа закончена» — и у него оно обязательно.",
    "order_times": "Заказ не может закончиться раньше времени записи.",
}

FORMAT_MESSAGES = {
    "22P02": "Неверный формат числа.",
    "22007": "Неверный формат даты или времени.",
    "22008": "Такой даты или времени не существует.",
    "22003": "Число слишком большое.",
    "22001": "Слишком длинный текст.",
}


def explain_error(err: psycopg.Error, table: Table, action: str) -> str:
    diag = err.diag
    code = err.sqlstate or ""
    cname = diag.constraint_name or ""
    if code == "P0001":                       # исключение из триггера
        return diag.message_primary
    if code == "23503":                       # внешний ключ
        if action == "delete":
            ref = TABLES.get(diag.table_name or "")
            where = f"«{ref.title}»" if ref else "других таблиц"
            return f"Запись нельзя удалить: на неё ссылаются строки таблицы {where}."
        return "Связанная запись не найдена — выберите её из списка."
    if code == "23502":                       # NOT NULL
        label = next((c.label for c in table.columns if c.name == diag.column_name), diag.column_name)
        return f"Не заполнено обязательное поле «{label}»."
    if code in ("23505", "23514"):
        return CONSTRAINT_MESSAGES.get(cname, "База отвергла запись: нарушено ограничение " + cname)
    if code in FORMAT_MESSAGES:
        return FORMAT_MESSAGES[code]
    return "База отвергла запись: " + (diag.message_primary or str(err))


def error_code(err: psycopg.Error) -> str:
    parts = [err.sqlstate or ""]
    if err.diag.constraint_name:
        parts.append(err.diag.constraint_name)
    return " · ".join(p for p in parts if p)


# ---------------------------------------------------------------------------
#  Работа с базой
# ---------------------------------------------------------------------------
def connect():
    return psycopg.connect(DATABASE_URL)


def fetch_options(conn, table: Table) -> dict:
    """{ имя FK-столбца: [(id, подпись), ...] }"""
    result = {}
    for col in table.columns:
        if col.kind == "fk":
            result[col.name] = conn.execute(TABLES[col.fk].options_sql).fetchall()
    return result


LATIN_TO_CYR = str.maketrans("ABEKMHOPCTYX", "АВЕКМНОРСТУХ")


def normalize(col: Col, raw: str):
    value = (raw or "").strip()
    if value == "":
        return None
    if col.kind == "phone":
        value = re.sub(r"[\s\-()]", "", value)
        if re.fullmatch(r"8\d{10}", value):
            value = "+7" + value[1:]
    elif col.kind == "plate":
        value = value.replace(" ", "").upper().translate(LATIN_TO_CYR)
    elif col.kind in ("money", "qty"):
        value = value.replace(" ", "").replace(",", ".")
    return value


def form_values(table: Table) -> dict:
    return {c.name: normalize(c, request.form.get(c.name, "")) for c in table.columns}


def pk_from(source, table: Table, prefix: str = "") -> dict:
    key = {}
    for name in table.pk:
        value = source.get(prefix + name)
        if value in (None, ""):
            abort(400)
        key[name] = value
    return key


def get_table(name: str) -> Table:
    if name not in TABLES:
        abort(404)
    return TABLES[name]


def display_value(col: Col, value):
    if value is None:
        return ""
    if col.kind == "datetime":
        return value.strftime("%d.%m.%Y %H:%M")
    if col.kind in ("money", "qty"):
        text = f"{value:,.2f}".replace(",", " ")
        return text[:-3] if text.endswith(".00") else text
    return value


def input_value(col: Col, value):
    if value is None:
        return ""
    if col.kind == "datetime" and hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%dT%H:%M")
    if col.kind in ("money", "qty") and not isinstance(value, str):
        text = f"{value:.2f}"
        return text[:-3] if text.endswith(".00") else text
    return str(value)


app.jinja_env.globals.update(TABLES=TABLES, display_value=display_value, input_value=input_value)


# ---------------------------------------------------------------------------
#  Страницы
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    with connect() as conn:
        counts = {
            name: conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in TABLES
        }
        by_status = dict(conn.execute(
            "SELECT status, count(*) FROM orders GROUP BY status").fetchall())
        orders = conn.execute(
            """SELECT order_id, client, car, plate, appointment_at, status, total
               FROM order_totals ORDER BY appointment_at DESC""").fetchall()
        revenue = conn.execute(
            "SELECT COALESCE(SUM(total), 0) FROM order_totals WHERE status = 'работа закончена'"
        ).fetchone()[0]
    return render_template("index.html", counts=counts, by_status=by_status,
                           orders=orders, statuses=STATUSES, revenue=revenue)


@app.route("/t/<name>")
def list_rows(name):
    table = get_table(name)
    with connect() as conn:
        sql = table.list_sql or f"SELECT * FROM {table.name} ORDER BY {table.order}"
        cur = conn.execute(sql)
        cols = [d.name for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        labels = {k: dict(v) for k, v in fetch_options(conn, table).items()}
    return render_template("list.html", table=table, rows=rows, labels=labels)


@app.route("/t/<name>/new", methods=["GET", "POST"])
def create_row(name):
    table = get_table(name)
    error = code = None
    values = {c.name: c.default for c in table.columns}
    with connect() as conn:
        if request.method == "POST":
            values = form_values(table)
            cols = list(values)
            sql = (f"INSERT INTO {table.name} ({', '.join(cols)}) "
                   f"VALUES ({', '.join(['%s'] * len(cols))})")
            try:
                conn.execute(sql, list(values.values()))
                conn.commit()
                flash(f"Запись добавлена в «{table.title}».", "ok")
                return redirect(url_for("list_rows", name=name))
            except psycopg.Error as err:
                conn.rollback()
                error, code = explain_error(err, table, "insert"), error_code(err)
        options = fetch_options(conn, table)
    return render_template("form.html", table=table, values=values, options=options,
                           error=error, code=code, mode="new", key={})


@app.route("/t/<name>/edit", methods=["GET", "POST"])
def edit_row(name):
    table = get_table(name)
    error = code = None
    with connect() as conn:
        if request.method == "POST":
            key = pk_from(request.form, table, prefix="_old_")
            values = form_values(table)
            sets = ", ".join(f"{c} = %s" for c in values)
            where = " AND ".join(f"{k} = %s" for k in key)
            try:
                cur = conn.execute(f"UPDATE {table.name} SET {sets} WHERE {where}",
                                   list(values.values()) + list(key.values()))
                if cur.rowcount == 0:
                    abort(404)
                conn.commit()
                flash(f"Изменения в «{table.title}» сохранены.", "ok")
                return redirect(url_for("list_rows", name=name))
            except psycopg.Error as err:
                conn.rollback()
                error, code = explain_error(err, table, "update"), error_code(err)
        else:
            key = pk_from(request.args, table)
            where = " AND ".join(f"{k} = %s" for k in key)
            cur = conn.execute(f"SELECT * FROM {table.name} WHERE {where}", list(key.values()))
            row = cur.fetchone()
            if row is None:
                abort(404)
            values = dict(zip([d.name for d in cur.description], row))
        options = fetch_options(conn, table)
    return render_template("form.html", table=table, values=values, options=options,
                           error=error, code=code, mode="edit", key=key)


@app.route("/t/<name>/delete", methods=["POST"])
def delete_row(name):
    table = get_table(name)
    key = pk_from(request.form, table)
    where = " AND ".join(f"{k} = %s" for k in key)
    with connect() as conn:
        try:
            conn.execute(f"DELETE FROM {table.name} WHERE {where}", list(key.values()))
            conn.commit()
            flash("Запись удалена.", "ok")
        except psycopg.Error as err:
            conn.rollback()
            flash(explain_error(err, table, "delete") + f" [{error_code(err)}]", "error")
    return redirect(url_for("list_rows", name=name))


if __name__ == "__main__":
    app.run(debug=True)
