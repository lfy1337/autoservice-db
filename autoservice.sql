DROP DATABASE IF EXISTS autoservice;
CREATE DATABASE autoservice ENCODING 'UTF8' TEMPLATE template0;

\connect autoservice

SET client_encoding = 'UTF8';

-- ---------------------------------------------------------------------
--  1. Домены: ограничения, которые повторяются в нескольких таблицах
-- ---------------------------------------------------------------------

-- ФИО клиента или сотрудника: не пустая строка
CREATE DOMAIN person_name AS varchar(100)
    CONSTRAINT person_name_not_blank CHECK (btrim(VALUE) <> '');

-- Название (марка, модель, работа, запчасть, должность): не пустая строка
CREATE DOMAIN title_text AS varchar(150)
    CONSTRAINT title_not_blank CHECK (btrim(VALUE) <> '');

-- Телефон в виде +7XXXXXXXXXX
CREATE DOMAIN phone_number AS varchar(12)
    CONSTRAINT phone_format CHECK (VALUE ~ '^\+7[0-9]{10}$');

-- Госномер: буква, три цифры, две буквы, код региона (А123ВС72)
CREATE DOMAIN plate_number AS varchar(9)
    CONSTRAINT plate_format CHECK (VALUE ~ '^[АВЕКМНОРСТУХ][0-9]{3}[АВЕКМНОРСТУХ]{2}[0-9]{2,3}$');

-- Деньги: не отрицательная сумма в рублях с копейками
CREATE DOMAIN money_amount AS numeric(10,2)
    CONSTRAINT money_not_negative CHECK (VALUE >= 0);

-- Количество: строго больше нуля (масло можно заказать 4.5 литра)
CREATE DOMAIN quantity_amount AS numeric(8,2)
    CONSTRAINT quantity_positive CHECK (VALUE > 0);

-- Статус заказа
CREATE DOMAIN order_status AS varchar(20)
    CONSTRAINT known_status CHECK (VALUE IN ('запись', 'в процессе', 'работа закончена'));

-- Вид позиции склада
CREATE DOMAIN part_kind AS varchar(20)
    CONSTRAINT known_part_kind CHECK (VALUE IN ('запчасть', 'расходник'));

-- Единица измерения
CREATE DOMAIN part_unit AS varchar(10)
    CONSTRAINT known_unit CHECK (VALUE IN ('шт', 'л', 'компл'));

-- ---------------------------------------------------------------------
--  2. Справочники
-- ---------------------------------------------------------------------

-- Клиенты. Телефон хранится здесь и больше нигде.
CREATE TABLE clients (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name  person_name  NOT NULL,
    phone      phone_number NOT NULL,
    CONSTRAINT clients_phone_unique UNIQUE (phone)
);

-- Модели автомобилей. Марка зависит от модели, а не от машины клиента.
CREATE TABLE car_models (
    id     integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    make   title_text NOT NULL,
    model  title_text NOT NULL,
    CONSTRAINT car_models_unique UNIQUE (make, model)
);

-- Автомобили клиентов.
CREATE TABLE cars (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    client_id     integer      NOT NULL REFERENCES clients (id)    ON DELETE RESTRICT,
    model_id      integer      NOT NULL REFERENCES car_models (id) ON DELETE RESTRICT,
    plate         plate_number NOT NULL,
    release_year  integer      NOT NULL,
    CONSTRAINT cars_plate_unique UNIQUE (plate),
    CONSTRAINT car_year_range CHECK (release_year BETWEEN 1950 AND 2100)
);

-- Сотрудники, которые выполняют работы.
CREATE TABLE employees (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name  person_name  NOT NULL,
    position   title_text   NOT NULL,
    phone      phone_number NOT NULL,
    CONSTRAINT employees_phone_unique UNIQUE (phone)
);

-- Прайс работ.
CREATE TABLE services (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        title_text   NOT NULL,
    base_price  money_amount NOT NULL,
    CONSTRAINT services_name_unique UNIQUE (name)
);

-- Запчасти и расходные материалы.
CREATE TABLE parts (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        title_text   NOT NULL,
    kind        part_kind    NOT NULL,
    unit        part_unit    NOT NULL,
    unit_price  money_amount NOT NULL,
    CONSTRAINT parts_name_unique UNIQUE (name)
);

-- ---------------------------------------------------------------------
--  3. Заказы и их строки
-- ---------------------------------------------------------------------

-- Заказ-наряд: какая машина, на какое время записана, в каком статусе.
-- Клиента в заказе нет: он определяется через машину.
CREATE TABLE orders (
    id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    car_id          integer      NOT NULL REFERENCES cars (id) ON DELETE RESTRICT,
    appointment_at  timestamp    NOT NULL,
    status          order_status NOT NULL DEFAULT 'запись',
    finished_at     timestamp,
    CONSTRAINT orders_car_time_unique UNIQUE (car_id, appointment_at),
    -- время окончания есть тогда и только тогда, когда работа закончена
    CONSTRAINT order_finish_time CHECK ((status = 'работа закончена') = (finished_at IS NOT NULL)),
    -- закончить раньше, чем машину приняли, нельзя
    CONSTRAINT order_times CHECK (finished_at IS NULL OR finished_at > appointment_at)
);

-- Работы в заказе: что сделали, кто сделал и за сколько.
CREATE TABLE order_works (
    order_id     integer      NOT NULL REFERENCES orders (id)    ON DELETE RESTRICT,
    service_id   integer      NOT NULL REFERENCES services (id)  ON DELETE RESTRICT,
    employee_id  integer      NOT NULL REFERENCES employees (id) ON DELETE RESTRICT,
    price        money_amount NOT NULL,
    PRIMARY KEY (order_id, service_id)
);

-- Запчасти и расходники, заказанные под машину. Строк может не быть вовсе.
CREATE TABLE order_parts (
    order_id    integer         NOT NULL REFERENCES orders (id) ON DELETE RESTRICT,
    part_id     integer         NOT NULL REFERENCES parts (id)  ON DELETE RESTRICT,
    quantity    quantity_amount NOT NULL,
    unit_price  money_amount    NOT NULL,
    PRIMARY KEY (order_id, part_id)
);

-- ---------------------------------------------------------------------
--  4. Хранимые процедуры и триггеры
-- ---------------------------------------------------------------------

-- 4.1. Цена по прайсу. Если цену строки не указали, она берётся из
--      справочника на момент добавления и дальше живёт сама по себе:
--      смена прайса не меняет старые заказы.
CREATE FUNCTION fill_work_price() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.price IS NULL THEN
        SELECT base_price INTO NEW.price FROM services WHERE id = NEW.service_id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER order_works_fill_price
    BEFORE INSERT ON order_works
    FOR EACH ROW EXECUTE FUNCTION fill_work_price();

CREATE FUNCTION fill_part_price() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.unit_price IS NULL THEN
        SELECT unit_price INTO NEW.unit_price FROM parts WHERE id = NEW.part_id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER order_parts_fill_price
    BEFORE INSERT ON order_parts
    FOR EACH ROW EXECUTE FUNCTION fill_part_price();

-- 4.2. Закрытый заказ не меняется. В заказ со статусом «работа закончена»
--      нельзя добавить, изменить или удалить работу или запчасть.
--      Чтобы что-то поправить, заказ сначала возвращают в «в процессе».
CREATE FUNCTION check_order_open() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    ids integer[];
    o_id integer;
BEGIN
    IF TG_OP = 'INSERT' THEN
        ids := ARRAY[NEW.order_id];
    ELSIF TG_OP = 'UPDATE' THEN
        ids := ARRAY[OLD.order_id, NEW.order_id];
    ELSE
        ids := ARRAY[OLD.order_id];
    END IF;

    FOREACH o_id IN ARRAY ids LOOP
        IF EXISTS (SELECT 1 FROM orders WHERE id = o_id AND status = 'работа закончена') THEN
            RAISE EXCEPTION 'Заказ № % закрыт: работы и запчасти в нём менять нельзя. Сначала верните статус «в процессе».', o_id
                USING ERRCODE = 'P0001';
        END IF;
    END LOOP;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER order_works_open
    BEFORE INSERT OR UPDATE OR DELETE ON order_works
    FOR EACH ROW EXECUTE FUNCTION check_order_open();

CREATE TRIGGER order_parts_open
    BEFORE INSERT OR UPDATE OR DELETE ON order_parts
    FOR EACH ROW EXECUTE FUNCTION check_order_open();

-- 4.3. Заказ нельзя закрыть, если в нём нет ни одной работы.
CREATE FUNCTION check_order_has_works() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'работа закончена'
       AND NOT EXISTS (SELECT 1 FROM order_works WHERE order_id = NEW.id) THEN
        RAISE EXCEPTION 'Заказ № % нельзя закрыть: в нём нет ни одной работы.', NEW.id
            USING ERRCODE = 'P0001';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER orders_finish_check
    BEFORE INSERT OR UPDATE ON orders
    FOR EACH ROW EXECUTE FUNCTION check_order_has_works();

-- ---------------------------------------------------------------------
--  5. Представление: стоимость заказа считается, а не хранится
-- ---------------------------------------------------------------------
CREATE VIEW order_totals AS
SELECT o.id                                   AS order_id,
       cl.full_name                           AS client,
       cl.phone                               AS phone,
       m.make || ' ' || m.model               AS car,
       c.plate                                AS plate,
       o.appointment_at,
       o.status,
       o.finished_at,
       COALESCE(w.works_total, 0)             AS works_total,
       COALESCE(p.parts_total, 0)             AS parts_total,
       (COALESCE(w.works_total, 0) + COALESCE(p.parts_total, 0))::numeric(12,2) AS total
FROM orders o
JOIN cars c        ON c.id  = o.car_id
JOIN clients cl    ON cl.id = c.client_id
JOIN car_models m  ON m.id  = c.model_id
LEFT JOIN (SELECT order_id, SUM(price)::numeric(12,2) AS works_total
           FROM order_works GROUP BY order_id) w ON w.order_id = o.id
LEFT JOIN (SELECT order_id, SUM(quantity * unit_price)::numeric(12,2) AS parts_total
           FROM order_parts GROUP BY order_id) p ON p.order_id = o.id;

-- ---------------------------------------------------------------------
--  6. Учебные данные
-- ---------------------------------------------------------------------
INSERT INTO clients (full_name, phone) VALUES
    ('Иванов Пётр Сергеевич',      '+79123456701'),
    ('Смирнова Елена Викторовна',  '+79123456702'),
    ('Ахметов Ринат Ильдарович',   '+79123456703'),
    ('Ковалёв Дмитрий Андреевич',  '+79123456704'),
    ('Новикова Анна Олеговна',     '+79123456705'),
    ('Белов Сергей Михайлович',    '+79123456706');   -- клиент без машины

INSERT INTO car_models (make, model) VALUES
    ('Toyota', 'Camry'),
    ('Kia', 'Rio'),
    ('Lada', 'Vesta'),
    ('Hyundai', 'Solaris'),
    ('Volkswagen', 'Polo'),
    ('Renault', 'Logan');

INSERT INTO cars (client_id, model_id, plate, release_year) VALUES
    (1, 1, 'А123ВС72', 2018),
    (2, 2, 'Х456ОР72', 2020),
    (2, 3, 'М789КЕ72', 2022),   -- у Смирновой две машины
    (3, 4, 'Т321НА72', 2017),
    (4, 5, 'О654СУ72', 2019),
    (5, 6, 'В987МТ72', 2015);

INSERT INTO employees (full_name, position, phone) VALUES
    ('Петров Алексей Николаевич', 'автослесарь', '+79220000001'),
    ('Сидоров Игорь Валерьевич',  'моторист',    '+79220000002'),
    ('Гаврилов Максим Юрьевич',   'диагност',    '+79220000003');

INSERT INTO services (name, base_price) VALUES
    ('Замена масла в двигателе',       1500),
    ('Компьютерная диагностика',       1200),
    ('Замена передних тормозных колодок', 2000),
    ('Замена ремня ГРМ',               6500),
    ('Замена свечей зажигания',        1000),
    ('Развал-схождение',               2500);

INSERT INTO parts (name, kind, unit, unit_price) VALUES
    ('Масло моторное 5W-30',             'расходник', 'л',     800),
    ('Фильтр масляный',                  'расходник', 'шт',    550),
    ('Колодки тормозные передние',       'запчасть',  'компл', 3500),
    ('Тормозная жидкость DOT-4',         'расходник', 'л',     600),
    ('Комплект ремня ГРМ с роликами',    'запчасть',  'компл', 8900),
    ('Свеча зажигания',                  'запчасть',  'шт',    450);

-- Заказы создаются «в процессе», закрываются после того, как в них есть работы.
INSERT INTO orders (car_id, appointment_at, status) VALUES
    (1, '2026-11-02 10:00', 'в процессе'),   -- 1 Camry
    (2, '2026-11-10 09:00', 'в процессе'),   -- 2 Rio
    (4, '2026-11-18 14:00', 'в процессе'),   -- 3 Solaris
    (5, '2026-11-19 11:00', 'в процессе'),   -- 4 Polo
    (3, '2026-11-24 10:00', 'запись'),       -- 5 Vesta
    (6, '2026-11-25 15:00', 'запись');       -- 6 Logan, работы ещё не назначены

-- Цена не указана: триггер возьмёт её из прайса.
INSERT INTO order_works (order_id, service_id, employee_id) VALUES
    (1, 1, 1),
    (1, 2, 3),
    (2, 3, 1),
    (3, 4, 2),
    (3, 5, 2),
    (4, 6, 1),
    (5, 2, 3);

INSERT INTO order_parts (order_id, part_id, quantity) VALUES
    (1, 1, 4),
    (1, 2, 1),
    (2, 3, 1),
    (2, 4, 1),
    (3, 5, 1),
    (3, 6, 4);
-- У заказа 4 (развал-схождение) запчастей нет.

UPDATE orders SET status = 'работа закончена', finished_at = '2026-11-02 12:30' WHERE id = 1;
UPDATE orders SET status = 'работа закончена', finished_at = '2026-11-10 11:00' WHERE id = 2;
