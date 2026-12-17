/* update_db_minor.sql

 Copyright (C) 2016 - reuben

 This program is free software, you can redistribute it and/or modify
 it under the terms of the GNU Lesser General Public License as published by
 the Free Software Foundation, either version 3 of the License, or
 (at your option) any later version.

 This program is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY, without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 GNU General Public License for more details.

 You should have received a copy of the GNU General Public License
 along with this program. If not, see <http://www.gnu.org/licenses/>. */


--0.5.37
CREATE OR REPLACE FUNCTION public.invoice_item_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS 
$BODY$  
	BEGIN 
		IF NEW.invoice_id != OLD.invoice_id
			THEN PERFORM pg_notify('invoices', OLD.invoice_id::text);
		END IF; 
		PERFORM pg_notify('invoices', NEW.invoice_id::text); 
		RETURN NEW; 
	END;
$BODY$ ;
--CREATE FUNCTION public.invoice_item_inserted
CREATE OR REPLACE FUNCTION public.invoice_item_inserted() RETURNS trigger
    LANGUAGE plpgsql
    AS 
$BODY$  
	BEGIN 
		PERFORM pg_notify('invoices', NEW.invoice_id::text); 
		RETURN NEW; 
	END;
$BODY$ ;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'invoice_item_update_trigger') THEN
		CREATE TRIGGER invoice_item_update_trigger AFTER UPDATE ON public.invoice_items 
		FOR EACH ROW WHEN (OLD.* <> NEW.*) EXECUTE PROCEDURE public.invoice_item_updated();
	END IF;
END
$$;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'invoice_item_insert_trigger') THEN
		CREATE TRIGGER invoice_item_insert_trigger AFTER INSERT ON public.invoice_items 
		FOR EACH ROW EXECUTE PROCEDURE public.invoice_item_inserted();
	END IF;
END
$$;
CREATE OR REPLACE FUNCTION public.purchase_order_item_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS 
$BODY$  
	BEGIN 
		IF NEW.purchase_order_id != OLD.purchase_order_id
			THEN PERFORM pg_notify('purchase_orders', OLD.purchase_order_id::text);
		END IF; 
		PERFORM pg_notify('purchase_orders', NEW.purchase_order_id::text); 
		RETURN NEW; 
	END;
$BODY$ ;
--CREATE FUNCTION public.purchase_order_item_inserted
CREATE OR REPLACE FUNCTION public.purchase_order_item_inserted() RETURNS trigger
    LANGUAGE plpgsql
    AS 
$BODY$  
	BEGIN 
		PERFORM pg_notify('purchase_orders', NEW.purchase_order_id::text); 
		RETURN NEW; 
	END;
$BODY$ ;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'purchase_order_item_update') THEN
		CREATE TRIGGER purchase_order_item_update AFTER UPDATE ON public.purchase_order_items 
		FOR EACH ROW WHEN (OLD.* <> NEW.*) EXECUTE PROCEDURE public.purchase_order_item_updated();
	END IF;
END
$$;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'purchase_order_item_insert') THEN
		CREATE TRIGGER purchase_order_item_insert AFTER INSERT ON public.purchase_order_items 
		FOR EACH ROW EXECUTE PROCEDURE public.purchase_order_item_inserted();
	END IF;
END
$$;
--0.6.1
ALTER TABLE public.files ALTER COLUMN date_inserted SET DEFAULT now();
--0.6.2
CREATE SCHEMA IF NOT EXISTS inventory;
CREATE TABLE IF NOT EXISTS inventory.count_summaries (
	id bigserial primary key,
	name text NOT NULL,
	fiscal_id bigint NOT NULL REFERENCES fiscal_years,
	date_created date NOT NULL DEFAULT now(),
	date_ended date,
	total_cost numeric(12, 2) NOT NULL DEFAULT 0.00,
	total_retail numeric(12, 2) NOT NULL DEFAULT 0.00,
	active boolean NOT NULL DEFAULT True
);
CREATE TABLE IF NOT EXISTS inventory.count_rows (
	count_summary_id bigint NOT NULL REFERENCES inventory.count_summaries,
	product_id bigint NOT NULL REFERENCES products,
	qty numeric(12, 2) NOT NULL DEFAULT 0.00,
	cost numeric(16, 6) NOT NULL,
	retail numeric(16, 6) NOT NULL,
	date_inserted date NOT NULL DEFAULT now(),
	CONSTRAINT count_summary_id_product_id_unique UNIQUE (count_summary_id, product_id)
);
--CREATE FUNCTION public.product_retail_price
CREATE OR REPLACE FUNCTION public.product_retail_price(
		IN _product_id bigint,
		OUT _price numeric)
	RETURNS numeric(12, 2) 
	LANGUAGE plpgsql AS 
$BODY$ 
	DECLARE _cost numeric(12, 2); _markup_percent numeric(12, 2); 
	BEGIN 
	SELECT price INTO _price FROM products_markup_prices AS pmp 
		JOIN customer_markup_percent AS cmp 
			ON cmp.id = pmp.markup_id 
			AND cmp.standard = True 
		WHERE pmp.product_id = _product_id; 
	IF NOT FOUND THEN 
		SELECT cost INTO _cost FROM products WHERE id = _product_id;
		SELECT markup_percent INTO _markup_percent FROM customer_markup_percent AS cmp
		WHERE standard = True;
		SELECT _cost + (_cost * _markup_percent) / 100 INTO _price; 
	END IF; 
	RETURN; 
	END ;
$BODY$ ;

--CREATE FUNCTION public.customer_product_price
CREATE OR REPLACE FUNCTION public.customer_product_price (
		_customer_id bigint, 
		_product_id bigint, 
		OUT _price numeric)
	RETURNS numeric(12, 2)
    LANGUAGE plpgsql
    AS 
$BODY$ 
    DECLARE _cost numeric(12, 2); _markup_percent numeric(12, 2); 
    BEGIN 
    SELECT pmp.price INTO _price FROM products_markup_prices AS pmp 
        JOIN contacts AS c ON c.markup_percent_id = pmp.markup_id
        WHERE (c.id, pmp.product_id) = (_customer_id, _product_id); 
    IF NOT FOUND THEN 
        SELECT cost INTO _cost FROM products WHERE id = _product_id;
        SELECT markup_percent INTO _markup_percent FROM customer_markup_percent AS cmp
        JOIN contacts AS c ON c.markup_percent_id = cmp.id 
        WHERE c.id = _customer_id;
        SELECT _cost + (_cost * _markup_percent) / 100 INTO _price; 
    END IF; 
    RETURN; 
    END ;
$BODY$ ;
-- 0.6.4
ALTER TABLE loans ADD COLUMN IF NOT EXISTS liability_account bigint REFERENCES gl_accounts ON DELETE RESTRICT ON UPDATE CASCADE;
UPDATE loans SET liability_account = ge.credit_account FROM (SELECT id, credit_account FROM gl_entries) AS ge WHERE loans.gl_entries_id = ge.id AND loans.liability_account IS NULL;
--0.6.5
ALTER TABLE public.time_clock_projects 
	DROP CONSTRAINT time_clock_projects_resource_id_fkey, 
	ADD CONSTRAINT time_clock_projects_resource_id_fkey 
	FOREIGN KEY (resource_id)
	REFERENCES public.resources (id) ON UPDATE CASCADE ON DELETE RESTRICT;
ALTER TABLE public.resources 
	DROP CONSTRAINT resources_parent_id_fkey, 
	ADD CONSTRAINT resources_parent_id_fkey 
	FOREIGN KEY (parent_id)
	REFERENCES public.resources (id) ON UPDATE CASCADE ON DELETE RESTRICT;
ALTER TABLE public.resources 
	DROP CONSTRAINT resources_resource_type_id_fkey, 
	ADD CONSTRAINT resources_resource_type_id_fkey 
	FOREIGN KEY (resource_type_id)
	REFERENCES public.resource_types (id) ON UPDATE CASCADE ON DELETE RESTRICT;
WITH cte AS 
	(SELECT row_number() OVER (ORDER BY id) AS row_num, id FROM resources ORDER BY id) 
	UPDATE resources AS r SET id = cte.row_num FROM cte WHERE r.id = cte.id ;
CREATE TABLE IF NOT EXISTS resource_ids_tag_ids (
	resource_id bigint NOT NULL REFERENCES resources ON UPDATE CASCADE ON DELETE RESTRICT,
	resource_tag_id bigint NOT NULL REFERENCES resource_tags ON UPDATE CASCADE ON DELETE RESTRICT,
	date_inserted date NOT NULL DEFAULT now(),
	CONSTRAINT resource_id_resource_tag_id_unique UNIQUE (resource_id, resource_tag_id)
	);
SELECT setval('resources_id_seq', (SELECT max(id) FROM resources));
WITH cte AS 
	(SELECT id, tag_id, date_created FROM public.resources WHERE tag_id IS NOT NULL) 
	INSERT INTO resource_ids_tag_ids (resource_id, resource_tag_id, date_inserted) 
	SELECT * FROM cte ON CONFLICT (resource_id, resource_tag_id) DO NOTHING;
ALTER TABLE resources ADD COLUMN IF NOT EXISTS posted boolean;
UPDATE resources SET posted = rt.finished FROM (SELECT id, finished FROM resource_tags WHERE finished = True) AS rt WHERE rt.id = resources.tag_id AND posted != True;
UPDATE resources SET posted = False WHERE posted IS NULL;
UPDATE resources SET posted = True WHERE diary = True;
ALTER TABLE resources ALTER COLUMN posted SET DEFAULT False;
ALTER TABLE resources ALTER COLUMN posted SET NOT NULL;
--0.7.1
CREATE INDEX IF NOT EXISTS gl_entries_gl_transaction_id_idx 
	ON public.gl_entries USING btree (gl_transaction_id);
--0.7.2
ALTER TABLE payments_incoming ADD COLUMN IF NOT EXISTS deposit boolean;
ALTER TABLE payments_incoming ALTER COLUMN deposit SET DEFAULT False;
UPDATE payments_incoming SET deposit = False WHERE deposit IS NULL;
UPDATE payments_incoming SET deposit = True WHERE check_deposited = True;
ALTER TABLE payments_incoming ALTER COLUMN deposit SET NOT NULL;
--0.7.3 CREATE FUNCTION public.payment_type
CREATE OR REPLACE FUNCTION public.payment_type(payments_incoming_id bigint) RETURNS character varying
    LANGUAGE plpgsql
    AS 
$BODY$ 
    DECLARE table_record payments_incoming%ROWTYPE; 
    BEGIN SELECT * FROM payments_incoming WHERE id = payments_incoming_id INTO table_record; 
    IF table_record.check_payment = True THEN 
        RETURN 'Check'::varchar; 
    ELSEIF table_record.cash_payment = True THEN 
        RETURN 'Cash'::varchar; 
    ELSEIF table_record.credit_card_payment = True THEN 
        RETURN 'Credit card'::varchar;
    ELSE RETURN ''''; 
    END IF;
    END;
$BODY$ 
--0.7.4 CREATE FUNCTION public.check_tax_rate_id
CREATE OR REPLACE FUNCTION public.check_tax_rate_id() RETURNS trigger
    LANGUAGE plpgsql
    AS 
$BODY$ 
    BEGIN 
    IF (SELECT tax_exemptible FROM products WHERE id = NEW.product_id) = FALSE OR NEW.tax_rate_id IS NULL OR NEW.tax_rate_id = 0 THEN 
        NEW.tax_rate_id = (SELECT tax_rates.id FROM tax_rates JOIN products ON tax_rates.id = products.tax_rate_id WHERE products.id = NEW.product_id);
    END IF;
    RETURN NEW;
    END;
$BODY$ 
--0.7.5
CREATE TABLE IF NOT EXISTS settings.zebra_printers (
	id serial PRIMARY KEY,
	name varchar NOT NULL,
	host inet NOT NULL,
	port int NOT NULL,
	date_created date NOT NULL DEFAULT now()
);
--0.7.6
CREATE TABLE IF NOT EXISTS invoice_reprints (
	id bigserial primary key,
	invoice_id bigint NOT NULL REFERENCES invoices ON UPDATE CASCADE ON DELETE RESTRICT,
	pdf_data bytea NOT NULL,
	time_printed timestamp with time zone NOT NULL DEFAULT now()
);
--0.7.7
CREATE OR REPLACE FUNCTION public.invoice_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('invoices', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
CREATE OR REPLACE FUNCTION public.invoice_inserted() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('invoices', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'invoice_update_trigger') THEN
		CREATE TRIGGER invoice_update_trigger AFTER UPDATE ON public.invoices
		FOR EACH ROW WHEN (
			NEW.paid        IS DISTINCT FROM OLD.paid OR
			NEW.canceled    IS DISTINCT FROM OLD.canceled OR
			NEW.posted      IS DISTINCT FROM OLD.posted OR
			NEW.active      IS DISTINCT FROM OLD.active OR
			NEW.amount_due  IS DISTINCT FROM OLD.amount_due OR
			NEW.customer_id IS DISTINCT FROM OLD.customer_id OR
			NEW.dated_for   IS DISTINCT FROM OLD.dated_for OR
			NEW.name        IS DISTINCT FROM OLD.name
		) EXECUTE PROCEDURE public.invoice_updated();
	END IF;
END
$$;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'invoice_insert_trigger') THEN
		CREATE TRIGGER invoice_insert_trigger AFTER INSERT ON public.invoices
		FOR EACH ROW EXECUTE PROCEDURE public.invoice_inserted();
	END IF;
END
$$;
--0.7.8
ALTER TABLE public.settings ADD COLUMN IF NOT EXISTS finance_rate numeric(12,6) NOT NULL DEFAULT 0.00;
INSERT INTO public.gl_accounts (name, type, number, parent_number)
SELECT 'Finance Charge Income', 4, 4200, 4000
WHERE NOT EXISTS (SELECT 1 FROM public.gl_accounts WHERE number = 4200);
INSERT INTO public.gl_account_flow (function, account)
SELECT 'finance_charge_income', 4200
WHERE NOT EXISTS (SELECT 1 FROM public.gl_account_flow WHERE function = 'finance_charge_income');
ALTER TABLE public.invoices ADD COLUMN IF NOT EXISTS finance_rate numeric(12,6);
--0.7.9
ALTER TABLE public.manufacturing_items
	ADD COLUMN IF NOT EXISTS default_product_id integer,
	ADD COLUMN IF NOT EXISTS vendor_id integer,
	ADD COLUMN IF NOT EXISTS purchase_order_item_id bigint,
	ADD COLUMN IF NOT EXISTS from_bom boolean NOT NULL DEFAULT True;

UPDATE public.manufacturing_items
	SET default_product_id = product_id
	WHERE default_product_id IS NULL;

ALTER TABLE public.manufacturing_items
	ALTER COLUMN default_product_id SET NOT NULL;

ALTER TABLE public.manufacturing_items
	DROP CONSTRAINT IF EXISTS manufacturing_items_product_id_fkey,
	ADD CONSTRAINT manufacturing_items_product_id_fkey
		FOREIGN KEY (product_id) REFERENCES public.products (id);

ALTER TABLE public.manufacturing_items
	DROP CONSTRAINT IF EXISTS manufacturing_items_default_product_id_fkey,
	ADD CONSTRAINT manufacturing_items_default_product_id_fkey
		FOREIGN KEY (default_product_id) REFERENCES public.products (id);

ALTER TABLE public.manufacturing_items
	DROP CONSTRAINT IF EXISTS manufacturing_items_vendor_id_fkey,
	ADD CONSTRAINT manufacturing_items_vendor_id_fkey
		FOREIGN KEY (vendor_id) REFERENCES public.contacts (id);

ALTER TABLE public.manufacturing_items
	DROP CONSTRAINT IF EXISTS manufacturing_items_purchase_order_item_id_fkey,
	ADD CONSTRAINT manufacturing_items_purchase_order_item_id_fkey
		FOREIGN KEY (purchase_order_item_id) REFERENCES public.purchase_order_items (id);

/* Guarded because this whole file re-runs from the top on every upgrade,
   and 0.7.12 below drops manufacturing_items.deleted. Without the guard this
   statement fails to parse on any database already at 0.7.12. EXECUTE keeps
   the inner SQL a string, so it is only parsed when the column is really
   there. */
DO $$
BEGIN
	IF EXISTS (SELECT 1 FROM information_schema.columns
				WHERE table_schema = 'public'
					AND table_name = 'manufacturing_items'
					AND column_name = 'deleted') THEN
		EXECUTE 'CREATE UNIQUE INDEX IF NOT EXISTS manufacturing_items_project_default_product_uq ON public.manufacturing_items (manufacturing_project_id, default_product_id) WHERE deleted = False';
	END IF;
END
$$;
--0.7.10
CREATE OR REPLACE FUNCTION public.purchase_order_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('purchase_orders', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
CREATE OR REPLACE FUNCTION public.purchase_order_inserted() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('purchase_orders', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'purchase_order_update_trigger') THEN
		CREATE TRIGGER purchase_order_update_trigger AFTER UPDATE ON public.purchase_orders
		FOR EACH ROW WHEN (
			NEW.canceled IS DISTINCT FROM OLD.canceled OR
			NEW.invoiced IS DISTINCT FROM OLD.invoiced OR
			NEW.closed   IS DISTINCT FROM OLD.closed OR
			NEW.received IS DISTINCT FROM OLD.received
		) EXECUTE PROCEDURE public.purchase_order_updated();
	END IF;
END
$$;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'purchase_order_insert_trigger') THEN
		CREATE TRIGGER purchase_order_insert_trigger AFTER INSERT ON public.purchase_orders
		FOR EACH ROW EXECUTE PROCEDURE public.purchase_order_inserted();
	END IF;
END
$$;
CREATE OR REPLACE FUNCTION public.job_sheet_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('job_sheets', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
CREATE OR REPLACE FUNCTION public.job_sheet_inserted() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('job_sheets', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'job_sheet_update_trigger') THEN
		CREATE TRIGGER job_sheet_update_trigger AFTER UPDATE ON public.job_sheets
		FOR EACH ROW WHEN (
			NEW.invoiced  IS DISTINCT FROM OLD.invoiced OR
			NEW.completed IS DISTINCT FROM OLD.completed
		) EXECUTE PROCEDURE public.job_sheet_updated();
	END IF;
END
$$;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'job_sheet_insert_trigger') THEN
		CREATE TRIGGER job_sheet_insert_trigger AFTER INSERT ON public.job_sheets
		FOR EACH ROW EXECUTE PROCEDURE public.job_sheet_inserted();
	END IF;
END
$$;
CREATE OR REPLACE FUNCTION public.document_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('documents', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
CREATE OR REPLACE FUNCTION public.document_inserted() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('documents', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'document_update_trigger') THEN
		CREATE TRIGGER document_update_trigger AFTER UPDATE ON public.documents
		FOR EACH ROW WHEN (
			NEW.canceled        IS DISTINCT FROM OLD.canceled OR
			NEW.invoiced        IS DISTINCT FROM OLD.invoiced OR
			NEW.pending_invoice IS DISTINCT FROM OLD.pending_invoice
		) EXECUTE PROCEDURE public.document_updated();
	END IF;
END
$$;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'document_insert_trigger') THEN
		CREATE TRIGGER document_insert_trigger AFTER INSERT ON public.documents
		FOR EACH ROW EXECUTE PROCEDURE public.document_inserted();
	END IF;
END
$$;
CREATE OR REPLACE FUNCTION public.loan_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('loans', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
CREATE OR REPLACE FUNCTION public.loan_inserted() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('loans', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'loan_update_trigger') THEN
		CREATE TRIGGER loan_update_trigger AFTER UPDATE ON public.loans
		FOR EACH ROW WHEN (
			NEW.last_payment_date IS DISTINCT FROM OLD.last_payment_date OR
			NEW.finished           IS DISTINCT FROM OLD.finished OR
			NEW.period             IS DISTINCT FROM OLD.period OR
			NEW.period_amount      IS DISTINCT FROM OLD.period_amount
		) EXECUTE PROCEDURE public.loan_updated();
	END IF;
END
$$;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'loan_insert_trigger') THEN
		CREATE TRIGGER loan_insert_trigger AFTER INSERT ON public.loans
		FOR EACH ROW EXECUTE PROCEDURE public.loan_inserted();
	END IF;
END
$$;
CREATE OR REPLACE FUNCTION public.resource_updated() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('resources', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
CREATE OR REPLACE FUNCTION public.resource_inserted() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('resources', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'resource_update_trigger') THEN
		CREATE TRIGGER resource_update_trigger AFTER UPDATE ON public.resources
		FOR EACH ROW WHEN (
			NEW.posted  IS DISTINCT FROM OLD.posted OR
			NEW.to_do   IS DISTINCT FROM OLD.to_do OR
			NEW.subject IS DISTINCT FROM OLD.subject
		) EXECUTE PROCEDURE public.resource_updated();
	END IF;
END
$$;
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'resource_insert_trigger') THEN
		CREATE TRIGGER resource_insert_trigger AFTER INSERT ON public.resources
		FOR EACH ROW EXECUTE PROCEDURE public.resource_inserted();
	END IF;
END
$$;
--0.7.11
UPDATE public.product_assembly_items SET remark = '' WHERE remark IS NULL;

ALTER TABLE public.product_assembly_items ALTER COLUMN remark SET DEFAULT '';
ALTER TABLE public.product_assembly_items ALTER COLUMN remark SET NOT NULL;
--0.7.12
/* Guarded because this whole file re-runs from the top on every upgrade,
   and the statement three lines below drops manufacturing_items.deleted. On
   the second run the column is gone and this would fail to parse. EXECUTE
   keeps the inner SQL a string, so it is only parsed when the column is
   really there. */
DO $$
BEGIN
	IF EXISTS (SELECT 1 FROM information_schema.columns
				WHERE table_schema = 'public'
					AND table_name = 'manufacturing_items'
					AND column_name = 'deleted') THEN
		EXECUTE 'DELETE FROM public.manufacturing_items WHERE deleted = True';
	END IF;
END
$$;

DROP INDEX IF EXISTS manufacturing_items_project_default_product_uq;

ALTER TABLE public.manufacturing_items DROP COLUMN IF EXISTS deleted;

CREATE UNIQUE INDEX IF NOT EXISTS manufacturing_items_project_default_product_uq
	ON public.manufacturing_items (manufacturing_project_id, default_product_id);
--0.7.13
CREATE TABLE IF NOT EXISTS settings.zebra_templates (
	id serial PRIMARY KEY,
	name varchar NOT NULL UNIQUE,
	label_type varchar NOT NULL DEFAULT 'product',
	template text NOT NULL,
	date_created date NOT NULL DEFAULT now(),
	date_changed timestamp with time zone NOT NULL DEFAULT now(),
	CONSTRAINT zebra_templates_label_type_ck
		CHECK (label_type IN ('product', 'serial'))
);

INSERT INTO settings.zebra_templates (name, label_type, template) VALUES
('Product barcode', 'product', '^XA
^PW182

^FO0,15
^BY2
^A0N,20,20
^BCN,25,Y,N,N,A
^FD%s^FS

^FO0,70
^A0N,40,40
^FB182,4,1,C,0
^FD%s\&^FS

^XZ
'),
('Serial barcode', 'serial', '^XA
^FO45,50^BY3
^A0N,70,70^BCN,100,Y,N,N,A
^FD%s^FS
^XZ
')
ON CONFLICT (name) DO NOTHING;
--0.7.14
/* Serial label templates are filled through LinuxZPL's element IDs now, not
   by formatting a %s: the serial number is the element with the ID 'serial_number'. Only
   rows still holding a %s are touched, because this file re-runs from the top.
   LinuxZPL writes the label size out with the label, so a template that never
   stated one gets the 300 dpi ZT410's usable area rather than the 4x6 inch
   default. */
UPDATE settings.zebra_templates SET
	template = replace(template, '^FD%s^FS', '^FXid:serial_number^FD000000^FS')
	WHERE label_type = 'serial' AND template LIKE '%^FD%s^FS%'
	AND template NOT LIKE '%^FXid:serial_number%';

UPDATE settings.zebra_templates SET
	template = replace(template, '^XA', E'^XA\n^PW255\n^LL215')
	WHERE label_type = 'serial' AND template LIKE '%^FXid:serial_number%'
	AND template NOT LIKE '%^PW%' AND template NOT LIKE '%^LL%';
--0.7.15
/* Product label templates take the same step as the serial ones above: the
   first %s becomes the element with the ID 'barcode' and the second, with its
   \& line break, the one with the ID 'name'. Only rows that still hold exactly
   two %s and no IDs are touched. Label also writes a size out, so a template
   with no ^PW or no ^LL gets the 300 dpi ZT410's usable area instead of the
   4x6 inch default. */
UPDATE settings.zebra_templates SET
	template = regexp_replace(regexp_replace(template,
		'\^FD%s', '^FXid:barcode^FD000000'),
		'\^FD%s(\\&)?', '^FXid:name^FDProduct name')
	WHERE label_type = 'product'
	AND template NOT LIKE '%^FXid:%'
	AND length(template) - length(replace(template, '%s', '')) = 4;

UPDATE settings.zebra_templates SET
	template = replace(template, '^XA', E'^XA\n^PW255')
	WHERE label_type IN ('product', 'serial') AND template LIKE '%^FXid:%'
	AND template NOT LIKE '%^PW%';

UPDATE settings.zebra_templates SET
	template = replace(template, '^XA', E'^XA\n^LL215')
	WHERE label_type IN ('product', 'serial') AND template LIKE '%^FXid:%'
	AND template NOT LIKE '%^LL%';

/* Serial templates saved from the designer while the ID was still called
   'barcode'. */
UPDATE settings.zebra_templates SET
	template = replace(template, '^FXid:barcode', '^FXid:serial_number')
	WHERE label_type = 'serial' AND template LIKE '%^FXid:barcode%';
/* Shipping addresses ship under 0.7.15 rather than claiming a number of their
   own: the inventory branch owns 0.7.16 through 0.7.21, and this file re-runs
   from the top, so a database below 7.15 creates these on its next upgrade. */
CREATE TABLE IF NOT EXISTS public.shipping_carriers (
	id bigserial primary key,
	name character varying NOT NULL,
	standard boolean DEFAULT false NOT NULL,
	deleted boolean DEFAULT false NOT NULL,
	date_created date DEFAULT now() NOT NULL,
	date_edited date DEFAULT now() NOT NULL
);

CREATE TABLE IF NOT EXISTS public.contact_shipping_addresses (
	id bigserial primary key,
	contact_id bigint NOT NULL REFERENCES public.contacts(id) ON UPDATE RESTRICT ON DELETE RESTRICT,
	description character varying DEFAULT '' NOT NULL,
	address character varying DEFAULT '' NOT NULL,
	city character varying DEFAULT '' NOT NULL,
	state character varying DEFAULT '' NOT NULL,
	zip character varying DEFAULT '' NOT NULL,
	shipping_carrier_id bigint REFERENCES public.shipping_carriers(id) ON UPDATE RESTRICT ON DELETE RESTRICT,
	standard boolean DEFAULT false NOT NULL,
	deleted boolean DEFAULT false NOT NULL,
	date_created date DEFAULT now() NOT NULL,
	date_edited date DEFAULT now() NOT NULL
);

ALTER TABLE public.invoices ADD COLUMN IF NOT EXISTS shipping_address_id
	bigint REFERENCES public.contact_shipping_addresses(id) ON UPDATE RESTRICT ON DELETE RESTRICT;

--0.7.16
/* Each manufacturing_items line takes its stock from its own source location
   and the finished product goes to the project's destination location. NULL
   means the first location (lowest id). */
ALTER TABLE manufacturing_items
	ADD COLUMN IF NOT EXISTS source_location_id integer
		REFERENCES locations(id) ON UPDATE RESTRICT ON DELETE RESTRICT;
ALTER TABLE manufacturing_projects
	ADD COLUMN IF NOT EXISTS destination_location_id integer
		REFERENCES locations(id) ON UPDATE RESTRICT ON DELETE RESTRICT;

--0.7.17 CREATE FUNCTION public.process_invoice_barcode
/* A deleted invoice line is only flagged canceled, and the invoice window does
   not show it, so scanning that product again found the hidden line and added a
   quantity to it where nobody could see it. A live line still takes the extra
   quantity; otherwise the scan brings the deleted line back with a quantity of
   one, so the line returns where it was instead of a second one appearing below
   it. The window sets the price afterwards, as it does for a new line. */
CREATE OR REPLACE FUNCTION public.process_invoice_barcode(_barcode character varying, _invoice_id bigint, OUT invoice_item_id bigint) RETURNS bigint
    LANGUAGE plpgsql
    AS 
$BODY$ 
    DECLARE _product_id BIGINT; _tax_rate_id BIGINT; 
    BEGIN 
    SELECT id, tax_rate_id INTO _product_id, _tax_rate_id FROM products WHERE (barcode, deleted) = (_barcode, FALSE); 
        IF FOUND THEN 
            UPDATE invoice_items SET qty = qty + 1 
            WHERE (invoice_id, product_id, canceled) = (_invoice_id, _product_id, FALSE) RETURNING id INTO invoice_item_id; 
            IF invoice_item_id IS NULL THEN 
                UPDATE invoice_items SET (qty, canceled) = (1, FALSE) 
                WHERE id = (SELECT id FROM invoice_items 
                    WHERE (invoice_id, product_id, canceled) = (_invoice_id, _product_id, TRUE) 
                    ORDER BY id LIMIT 1) RETURNING id INTO invoice_item_id; 
            END IF; 
            IF invoice_item_id IS NULL THEN 
                INSERT INTO invoice_items (invoice_id, product_id, tax_rate_id) 
                VALUES (_invoice_id, _product_id, _tax_rate_id) RETURNING id INTO invoice_item_id; 
            END IF; 
        ELSE invoice_item_id = 0; 
        END IF; 
    RETURN; 
    END ;
$BODY$ 

--0.7.18
/* Sale rows recorded the selling price where every other writer records cost,
   and cost of goods sold is valued from this column. Rows already carrying an
   entry are left alone so a later run cannot move the cost out from under one. */
UPDATE inventory_transactions AS it SET price = p.cost
FROM products AS p
WHERE p.id = it.product_id
AND it.invoice_line_id IS NOT NULL
AND it.gl_entries_id IS NULL;

--0.7.19
/* A purchase of a tracked product capitalizes to the product's inventory asset
   account instead of being expensed, so the cost reaches the profit and loss
   when the goods sell rather than when they were bought. */

/* gl_accounts.number is bigint, so an account above 32767 never fitted here.
   Guarded because an unguarded ALTER TYPE rewrites the table on every upgrade,
   and this file runs from the top every time. */
DO $$
BEGIN
	IF EXISTS (SELECT 1 FROM information_schema.columns
				WHERE table_schema = 'public'
					AND table_name = 'purchase_order_items'
					AND column_name = 'expense_account'
					AND data_type = 'smallint') THEN
		EXECUTE 'ALTER TABLE public.purchase_order_items
					ALTER COLUMN expense_account TYPE bigint';
	END IF;
END
$$;

/* Lines on a purchase order that has not been invoiced yet have not reached the
   ledger, so they can still be pointed at the inventory account they will post
   to. A line the user has already overridden by hand is left alone. */
UPDATE purchase_order_items AS poli SET expense_account = p.inventory_account
FROM products AS p, purchase_orders AS po
WHERE p.id = poli.product_id AND po.id = poli.purchase_order_id
AND p.inventory_enabled AND p.inventory_account IS NOT NULL
AND poli.gl_entries_id IS NULL AND po.invoiced = False
AND poli.expense_account = p.default_expense_account;

--0.7.20
/* Posting an invoice now relieves inventory as cost of goods sold, so the cost
   of a sale reaches the profit and loss alongside its revenue. */
ALTER TABLE public.settings
	ADD COLUMN IF NOT EXISTS inventory_capitalized boolean NOT NULL DEFAULT False;

/* Stock on hand was expensed when it was bought. Without this it would be
   charged a second time as it sells, so its value moves out of the expense
   account and onto the inventory asset account once, the first time this
   upgrade runs. The settings flag is the guard, because this file re-runs from
   the top on every upgrade and this statement moves real money. */
DO $$
DECLARE
	_transaction_id bigint;
BEGIN
	IF (SELECT inventory_capitalized FROM settings) THEN
		RETURN;
	END IF;
	INSERT INTO gl_transactions (date_inserted) VALUES (CURRENT_DATE)
		RETURNING id INTO _transaction_id;
	INSERT INTO gl_entries (amount, debit_account, credit_account,
		gl_transaction_id, date_inserted, transaction_description)
	SELECT ROUND(SUM(it.qty_in - it.qty_out) * p.cost, 2),
		p.inventory_account, p.default_expense_account,
		_transaction_id, CURRENT_DATE, 'Opening inventory value'
	FROM inventory_transactions AS it
	JOIN products AS p ON p.id = it.product_id
	WHERE p.inventory_enabled AND p.cost > 0
	GROUP BY p.id, p.inventory_account, p.default_expense_account, p.cost
	HAVING SUM(it.qty_in - it.qty_out) > 0;
	IF NOT EXISTS (SELECT 1 FROM gl_entries
					WHERE gl_transaction_id = _transaction_id) THEN
		DELETE FROM gl_transactions WHERE id = _transaction_id;
	END IF;
	UPDATE settings SET inventory_capitalized = True;
END
$$;

--0.7.21
/* Credit memo restock rows carried nothing but a reason string, so there was no
   way to tell which memo returned them, to stop a second post restocking twice,
   or to hang the entry that reverses the cost of the sale on. reason stays set,
   it is what satisfies check_transaction_not_null. */
ALTER TABLE public.inventory_transactions
	ADD COLUMN IF NOT EXISTS credit_memo_item_id bigint
		REFERENCES public.credit_memo_items(id)
		ON UPDATE RESTRICT ON DELETE CASCADE;

--0.7.22
/* A count is taken in one place. The variance a close corrects is the difference
   between what was counted and what that one location holds, so the location
   belongs to the count's identity rather than being guessed at closing time. A
   count taken over two sittings would otherwise be free to mean a different
   place each sitting. */
ALTER TABLE inventory.count_summaries
	ADD COLUMN IF NOT EXISTS location_id integer
		REFERENCES public.locations(id) ON UPDATE RESTRICT ON DELETE RESTRICT;

/* Counts taken before the column existed were still taken somewhere, and the
   first location is the only answer available. ADD COLUMN NOT NULL would fail on
   a populated table and a default would be a lie, so the column arrives
   nullable, is backfilled, and is promoted below. */
UPDATE inventory.count_summaries SET location_id =
	(SELECT id FROM locations ORDER BY id LIMIT 1)
	WHERE location_id IS NULL;

/* Guarded, because this file runs from the top on every upgrade. A database
   whose locations have all been deleted leaves the backfill with nothing to
   write, and the column stays nullable rather than failing the whole upgrade:
   close_count refuses such a summary instead of inventing a location for it. */
DO $$
BEGIN
	IF EXISTS (SELECT 1 FROM information_schema.columns
				WHERE table_schema = 'inventory'
					AND table_name = 'count_summaries'
					AND column_name = 'location_id'
					AND is_nullable = 'YES')
		AND NOT EXISTS (SELECT 1 FROM inventory.count_summaries
						WHERE location_id IS NULL) THEN
		EXECUTE 'ALTER TABLE inventory.count_summaries
					ALTER COLUMN location_id SET NOT NULL';
	END IF;
END
$$;

/* Closing a count writes a stock correction per counted product. Without a
   pointer back to the count there is no telling a correction from a hand
   adjustment, no stopping a second close correcting twice, and nothing to hang
   the entry that values it on. reason stays set, it is what satisfies
   check_transaction_not_null.

   The pointer is the count, not the count row. count_rows is scratch data that
   inventory_count.delete_activated hard deletes, unlike invoice_items,
   credit_memo_items and purchase_order_items, which are only ever flagged: a
   cascade from there would silently restate stock, and a restrict would make
   that delete raise. product_id is already on this table, so the count and the
   product together point as precisely as count_rows itself does. */
ALTER TABLE public.inventory_transactions
	ADD COLUMN IF NOT EXISTS count_summary_id bigint
		REFERENCES inventory.count_summaries(id)
		ON UPDATE RESTRICT ON DELETE RESTRICT;

/* One correction per product per count, held in the database as well as in the
   close, so two windows closing the same count at once cannot both write. */
CREATE UNIQUE INDEX IF NOT EXISTS inventory_transactions_count_summary_product_uq
	ON public.inventory_transactions (count_summary_id, product_id)
	WHERE count_summary_id IS NOT NULL;

--0.7.23
/* A count summary open in one window could be closed in another, and nothing
   said so: the stale window kept its summary id and went on writing count rows
   into a count that was already corrected and closed. A count created or renamed
   on one machine was invisible on every other one for the same reason, there was
   no notification for the inventory schema at all.

   One function serves both triggers because the bodies would be identical. The
   payload is the summary id as text, which is what every other channel carries. */
CREATE OR REPLACE FUNCTION inventory.count_summary_changed() RETURNS trigger
    LANGUAGE plpgsql
    AS
$BODY$
	BEGIN
		PERFORM pg_notify('inventory_counts', NEW.id::text);
		RETURN NEW;
	END;
$BODY$ ;

/* Guarded, because this file runs from the top on every upgrade. total_cost,
   total_retail and date_ended are deliberately left out of the WHEN clause: the
   close writes them in the same statement as active, so they would add nothing,
   and nothing else writes them at all. */
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_trigger
					WHERE tgname = 'count_summary_insert_trigger') THEN
		CREATE TRIGGER count_summary_insert_trigger
		AFTER INSERT ON inventory.count_summaries
		FOR EACH ROW EXECUTE PROCEDURE inventory.count_summary_changed();
	END IF;
	IF NOT EXISTS (SELECT 1 FROM pg_trigger
					WHERE tgname = 'count_summary_update_trigger') THEN
		CREATE TRIGGER count_summary_update_trigger
		AFTER UPDATE ON inventory.count_summaries
		FOR EACH ROW WHEN (
			NEW.name        IS DISTINCT FROM OLD.name OR
			NEW.fiscal_id   IS DISTINCT FROM OLD.fiscal_id OR
			NEW.location_id IS DISTINCT FROM OLD.location_id OR
			NEW.active      IS DISTINCT FROM OLD.active)
		EXECUTE PROCEDURE inventory.count_summary_changed();
	END IF;
END
$$;

--0.7.24
/* purchase_order_items.received used to be a note to the user: the receive
   window counted what arrived into it and nothing else ever read it. It now
   decides what reaches stock, so it has to hold whatever qty can hold at the
   scale inventory_transactions.qty_in counts in, and the window's spinbutton
   takes its range from the line quantity, so a line of more than 32767 units
   was already reachable. Guarded because this file runs from the top on every
   upgrade, and a type change rewrites the table. */
DO $$
BEGIN
	IF EXISTS (SELECT 1 FROM information_schema.columns
				WHERE (table_schema, table_name, column_name, data_type) =
					('public', 'purchase_order_items', 'received', 'smallint'))
		THEN ALTER TABLE public.purchase_order_items
				ALTER COLUMN received TYPE integer;
	END IF;
END
$$;

--0.7.25
/* Stock could be bought, received, built, counted, sold and adjusted at a
   location, and never moved between two of them: transfer () has been an empty
   stub since the first commit and nothing ever called it. Moving a pallet from
   the shop to the warehouse took two hand adjustments, which charge the expense
   account twice for stock that never left the company, and left nothing to say
   the two halves were one event.

   A move is two stock rows, one leaving the source and one arriving at the
   destination, and this header is what makes them one. Without it there is no
   telling a move from a pair of unrelated adjustments that happen to cancel
   out, and the quantity that left cannot be tied to the quantity that arrived.

   There is no account on this table, because a move posts nothing to the
   ledger. The inventory account is on the product rather than on the location,
   so both sides would debit and credit the one account for the one amount, and
   stock is valued over every location anyway, by the opening valuation above
   and by post_invoice_cogs alike. A move the company holds the same quantity
   after is already value neutral: the entry would say nothing, and would then
   have to be unsaid if the stock were moved back.

   No fiscal_id, which a count summary needs because closing a count posts
   entries into a period and nothing here posts. No active flag either: a count
   is opened, counted into over days and closed, while a transfer is written by
   the post that moves the stock and is complete the moment it exists.

   date_inserted is the date both stock rows take as well, so one move cannot
   straddle two days. */
CREATE TABLE IF NOT EXISTS inventory.transfers (
	id bigserial primary key,
	date_inserted date NOT NULL DEFAULT now(),
	source_location_id integer NOT NULL REFERENCES public.locations(id)
		ON UPDATE RESTRICT ON DELETE RESTRICT,
	destination_location_id integer NOT NULL REFERENCES public.locations(id)
		ON UPDATE RESTRICT ON DELETE RESTRICT,
	notes text,
	CONSTRAINT transfer_locations_differ
		CHECK (source_location_id <> destination_location_id)
);

/* The pointer back, the way a count correction has one. reason stays set, it is
   what satisfies check_transaction_not_null: transfer_id is not one of the
   columns that constraint names, and adding it would mean rebuilding a check
   over the whole table for nothing.

   RESTRICT on delete, like count_summary_id: a transfer that still has stock
   rows is a move that happened, and a cascade from here would silently restate
   stock at two locations at once. */
ALTER TABLE public.inventory_transactions
	ADD COLUMN IF NOT EXISTS transfer_id bigint
		REFERENCES inventory.transfers(id)
		ON UPDATE RESTRICT ON DELETE RESTRICT;

/* One row per product per side of a move. (transfer_id, product_id) is the key
   the count index uses and it cannot be used here, because a move writes two
   rows for the one product and they would collide with each other. location_id
   separates them, and is exactly as strict as the pair would be, because
   transfer_locations_differ keeps the two sides at different locations: nothing
   can write a move from a place to itself, where this key would stop being
   unique per side.

   What it really holds is the shape of a transfer. Its rows pair up one to one,
   so a reader, a report or a later resync can trust that the quantity out of
   the source is the quantity into the destination. transfer () sums its lines
   per product to keep that promise; this is the database refusing to take its
   word for it. */
CREATE UNIQUE INDEX IF NOT EXISTS inventory_transactions_transfer_product_uq
	ON public.inventory_transactions (transfer_id, product_id, location_id)
	WHERE transfer_id IS NOT NULL;

--0.7.26
/* units was the one lookup table the app gave nobody a way to maintain: no
   deleted flag to retire one with, no standard flag for a new product to fall
   back on, and so every product INSERT path hardcoded the literal unit 1. The
   product editor's combo was a hardcoded Glade list whose nine ids happened to
   match insert_basic.sql's seeding order, so a unit added or renamed here never
   reached it. Guarded, because this file runs from the top on every upgrade. */
ALTER TABLE public.units
	ADD COLUMN IF NOT EXISTS standard boolean DEFAULT false NOT NULL;
ALTER TABLE public.units
	ADD COLUMN IF NOT EXISTS deleted boolean DEFAULT false NOT NULL;
ALTER TABLE public.units
	ADD COLUMN IF NOT EXISTS date_created date DEFAULT now() NOT NULL;
ALTER TABLE public.units
	ADD COLUMN IF NOT EXISTS date_edited date DEFAULT now() NOT NULL;

/* One unit has to be standard or a new product has nothing to default to, and
   the lowest id is the one insert_basic.sql seeds as Piece. The NOT EXISTS is
   what keeps this from undoing a later choice every time the file re-runs. */
UPDATE public.units SET standard = True
	WHERE id = (SELECT min(id) FROM public.units)
		AND NOT EXISTS (SELECT 1 FROM public.units WHERE standard = True);

--0.7.27
/* Units carried a name and nothing else: no abbreviation to put beside a
   quantity, and no way to record that a foot is twelve inches. parent_id is the
   same self-referencing shape gl_accounts.parent_number uses. The ratio is
   reference data and nothing converts a quantity by it: qty_in and qty_out are
   integers, and both whole-quantity guards would reject the fractions a real
   conversion produces.

   The whole block is one shot, gated on the column not being there yet, rather
   than the usual per-statement IF NOT EXISTS. Two reasons. The seeded ratios and
   abbreviations must not come back: this file re-runs from the top on every
   upgrade, so a per-row "WHERE parent_id IS NULL" guard would resurrect a
   relationship the user had deliberately cleared. And an ADD COLUMN IF NOT
   EXISTS still takes ACCESS EXCLUSIVE on the table every time it runs, where the
   information_schema probe takes nothing. A longer cycle (foot to inch to foot)
   is deliberately not blocked here; the units window walks the chain before it
   saves, and nothing traverses it yet, so a cycle would be wrong data rather
   than a hang. abbreviation is deliberately not UNIQUE either: it defaults to
   the empty string on every row that already exists. */
DO $$
BEGIN
	IF EXISTS (SELECT 1 FROM information_schema.columns WHERE
						(table_schema, table_name, column_name) =
						('public', 'units', 'abbreviation'))
		THEN RETURN;
	END IF;

	ALTER TABLE public.units
		ADD COLUMN abbreviation varchar NOT NULL DEFAULT '';
	ALTER TABLE public.units
		ADD COLUMN parent_id integer
			REFERENCES public.units (id) ON UPDATE RESTRICT ON DELETE RESTRICT;
	ALTER TABLE public.units
		ADD COLUMN parent_qty numeric(12,4);
	ALTER TABLE public.units
		ADD CONSTRAINT unit_parent_is_another_unit
			CHECK (parent_id IS NULL OR parent_id <> id);
	ALTER TABLE public.units
		ADD CONSTRAINT unit_parent_qty_together
			CHECK ((parent_id IS NULL) = (parent_qty IS NULL)
							AND (parent_qty IS NULL OR parent_qty > 0));

	EXECUTE $q$
		UPDATE public.units SET abbreviation = v.abbr
			FROM (VALUES ('Piece','pc'), ('Hour','hr'), ('Minute','min'),
						('Foot','ft'), ('Inch','in'), ('Ounce','oz'),
						('Pound','lb'), ('Ton','t'), ('Acre','ac')) AS v(name, abbr)
			WHERE units.name = v.name
		$q$;
	EXECUTE $q$
		UPDATE public.units SET (parent_id, parent_qty) =
				((SELECT id FROM public.units WHERE name = 'Inch'), 12)
			WHERE name = 'Foot'
				AND EXISTS (SELECT 1 FROM public.units WHERE name = 'Inch')
		$q$;
	EXECUTE $q$
		UPDATE public.units SET (parent_id, parent_qty) =
				((SELECT id FROM public.units WHERE name = 'Minute'), 60)
			WHERE name = 'Hour'
				AND EXISTS (SELECT 1 FROM public.units WHERE name = 'Minute')
		$q$;
END
$$;

--0.7.28
/* The unit lists were alphabetical, which scatters a category: Foot came
   before Inch and Hour before Minute. category is what groups them, and the
   order inside a group comes from the ratios 0.7.27 recorded rather than a
   second column that could disagree with them, so recording "Yard = 3 Foot"
   is all it takes to slot a yard in after a foot.

   One shot, gated on the column not being there yet, for the reasons 0.7.27
   gives: this file re-runs from the top on every upgrade, and a category the
   user had cleared must not come back. */
DO $$
BEGIN
	IF EXISTS (SELECT 1 FROM information_schema.columns WHERE
						(table_schema, table_name, column_name) =
						('public', 'units', 'category'))
		THEN RETURN;
	END IF;

	ALTER TABLE public.units
		ADD COLUMN category varchar NOT NULL DEFAULT '';

	EXECUTE $q$
		UPDATE public.units SET category = v.cat
			FROM (VALUES ('Piece','Count'), ('Hour','Time'), ('Minute','Time'),
						('Foot','Length'), ('Inch','Length'), ('Ounce','Weight'),
						('Pound','Weight'), ('Ton','Weight'),
						('Acre','Area')) AS v(name, cat)
			WHERE units.name = v.name
		$q$;
END
$$;

--0.7.29
/* The invoice line items grew a Unit column, and which of those columns a user
   sees is driven from settings.invoice_columns: load_settings calls set_visible
   for every row it finds there, and the settings window builds its checkboxes
   from the same table. Without a row the column simply always shows, so this is
   additive and an un-upgraded database is not broken by the new column.

   Guarded on the row being absent rather than on a version, because what the
   user owns here is the visible flag: once the row exists this never fires
   again, so a column they have switched off stays off. */
INSERT INTO settings.invoice_columns (column_id, column_name, visible)
	SELECT 'unit_column', 'Unit', True
		WHERE NOT EXISTS (SELECT 1 FROM settings.invoice_columns
							WHERE column_id = 'unit_column');

--0.7.30
/* City, state and zip were free text with nothing keeping them tidy, and they
   drifted: 114 contacts carried a trailing space in city, so "Geneva " and
   "Geneva" were two cities to every GROUP BY and every autocomplete; states
   were a mix of "NY", "NY " and "Ky"; and on two rows a phone number had been
   typed into the state or zip field.

   Normalizing into city/state lookup tables was considered and rejected. The
   whole address vocabulary is ~192 distinct triples over 1574 contacts, while
   those columns are read by 41 SQL statements across 25 files (13 of them with
   positional SELECT *), 17 print templates, and the XLS import/export column
   contract. Normalizing would touch every one of those to de-duplicate eleven
   values. units.category is the same repeated-free-text shape and was left
   denormalized for the same reason.

   So instead the database keeps the columns clean itself. A BEFORE INSERT OR
   UPDATE trigger normalizes on the way in, which fixes all seven write paths at
   once, including any added later, with no column moving.

   City is trimmed but never case folded: there are no case-only duplicates, and
   initcap would corrupt real values (McLeansville, City of Industry). State is
   only uppercased when it is exactly two letters, or the one Canadian contact's
   "Ontario" would become "ONTARIO". No CHECK on zip format, because ZIP+4 and
   "L6T 5G7" are both legitimate. */

/* This comes first, and must: log.contacts is LIKE public.contacts plus
   date_edited, and the old body was "INSERT INTO log.contacts SELECT NEW.*",
   which maps by position. Appending country to contacts makes it position 27,
   where log.contacts has date_edited, so every contact insert and update would
   fail with "column date_edited is of type timestamp but expression is of type
   character varying" until this is replaced. Matching by name through jsonb
   instead makes the trigger immune to column order and to the next column
   somebody adds. log.save_product_trigger got the same in 0.7.48. */
CREATE OR REPLACE FUNCTION log.save_contact_trigger ()
	RETURNS TRIGGER AS
$BODY$
	BEGIN
	INSERT INTO log.contacts SELECT * FROM jsonb_populate_record(
			NULL::log.contacts,
			to_jsonb(NEW) || jsonb_build_object('date_edited', now()));
	RETURN NEW;
	END;
$BODY$
	LANGUAGE plpgsql VOLATILE
	COST 100;

/* company_info already had country; the other three address tables did not, so
   the one Canadian contact had nowhere to say so. NOT NULL DEFAULT rather than
   nullable on purpose: the contact_update trigger fires WHEN (old.* <> new.*),
   and a row comparison yields NULL when the only differing column is NULL on
   one side, so a nullable country would silently skip the audit row. */
ALTER TABLE public.contacts
	ADD COLUMN IF NOT EXISTS country character varying DEFAULT 'USA' NOT NULL;
ALTER TABLE log.contacts
	ADD COLUMN IF NOT EXISTS country character varying DEFAULT 'USA' NOT NULL;
ALTER TABLE public.contact_individuals
	ADD COLUMN IF NOT EXISTS country character varying DEFAULT 'USA' NOT NULL;
ALTER TABLE public.contact_shipping_addresses
	ADD COLUMN IF NOT EXISTS country character varying DEFAULT 'USA' NOT NULL;

/* One function for all four tables, since every one of them has city, state,
   zip and country under those names. Country is only trimmed, never case
   folded: country names are not two-letter codes. */
CREATE OR REPLACE FUNCTION public.normalize_address_trigger ()
	RETURNS TRIGGER AS
$BODY$
	BEGIN
	NEW.city := btrim(regexp_replace(NEW.city, '\s+', ' ', 'g'));
	NEW.zip := btrim(regexp_replace(NEW.zip, '\s+', ' ', 'g'));
	NEW.country := btrim(regexp_replace(NEW.country, '\s+', ' ', 'g'));
	NEW.state := btrim(regexp_replace(NEW.state, '\s+', ' ', 'g'));
	IF NEW.state ~ '^[A-Za-z]{2}$' THEN
		NEW.state := upper(NEW.state);
	END IF;
	RETURN NEW;
	END;
$BODY$
	LANGUAGE plpgsql VOLATILE
	COST 100;

DROP TRIGGER IF EXISTS contact_normalize_address ON public.contacts;
CREATE TRIGGER contact_normalize_address BEFORE INSERT OR UPDATE
	ON public.contacts FOR EACH ROW
	EXECUTE FUNCTION public.normalize_address_trigger();
DROP TRIGGER IF EXISTS individual_normalize_address ON public.contact_individuals;
CREATE TRIGGER individual_normalize_address BEFORE INSERT OR UPDATE
	ON public.contact_individuals FOR EACH ROW
	EXECUTE FUNCTION public.normalize_address_trigger();
DROP TRIGGER IF EXISTS shipping_normalize_address ON public.contact_shipping_addresses;
CREATE TRIGGER shipping_normalize_address BEFORE INSERT OR UPDATE
	ON public.contact_shipping_addresses FOR EACH ROW
	EXECUTE FUNCTION public.normalize_address_trigger();
DROP TRIGGER IF EXISTS company_normalize_address ON public.company_info;
CREATE TRIGGER company_normalize_address BEFORE INSERT OR UPDATE
	ON public.company_info FOR EACH ROW
	EXECUTE FUNCTION public.normalize_address_trigger();

/* The three fixes trimming cannot make. Each is guarded on the exact bad value,
   not on a version or a loose IS NULL: this file re-runs from the top on every
   upgrade, and a loose guard in 0.7.27 resurrected a relationship the user had
   deliberately cleared. Once these have run they can never fire again, so a
   value the user later corrects by hand stays corrected.

   "canadaigua" under zip 14424 is a misspelling of Canandaigua, which 27 other
   contacts spell correctly under the same zip. The other two are phone numbers
   that landed in the wrong field. Two more rows have a zip with one digit too
   many (id 269 Aurora CO "800111", id 394 Michigan City IN "436360"); correcting
   those is guesswork rather than cleaning, so they are deliberately left for
   somebody to look at. */
UPDATE public.contacts SET city = 'Canandaigua'
	WHERE lower(btrim(city)) = 'canadaigua' AND btrim(zip) = '14424';
UPDATE public.contacts SET state = ''
	WHERE id = 222 AND btrim(state) = '315 536 0648';
UPDATE public.contacts SET zip = '14527'
	WHERE id = 1351 AND btrim(zip) = '14527315 531 4089';

/* Backfill the rows that are already dirty by reusing the trigger: assigning a
   column to itself is a no-op UPDATE that the BEFORE trigger then normalizes,
   so there is exactly one definition of "normalized" rather than a second copy
   of the expressions here. The WHERE is what makes this idempotent and keeps it
   from rewriting all 1574 rows, and so from writing 1574 audit rows; it writes
   roughly 115 the first time, which is a true record of what changed. */
UPDATE public.contacts SET city = city
	WHERE city <> btrim(city) OR state <> btrim(state) OR zip <> btrim(zip)
		OR country <> btrim(country)
		OR (state ~ '^[A-Za-z]{2}$' AND state <> upper(state));
UPDATE public.contact_individuals SET city = city
	WHERE city <> btrim(city) OR state <> btrim(state) OR zip <> btrim(zip)
		OR country <> btrim(country)
		OR (state ~ '^[A-Za-z]{2}$' AND state <> upper(state));
UPDATE public.contact_shipping_addresses SET city = city
	WHERE city <> btrim(city) OR state <> btrim(state) OR zip <> btrim(zip)
		OR country <> btrim(country)
		OR (state ~ '^[A-Za-z]{2}$' AND state <> upper(state));
UPDATE public.company_info SET city = city
	WHERE city <> btrim(city) OR state <> btrim(state) OR zip <> btrim(zip)
		OR country <> btrim(country)
		OR (state ~ '^[A-Za-z]{2}$' AND state <> upper(state));

--0.7.31
/* The shipping window can now bill the freight it just paid to the customer's
   invoice, as a line item of whichever product the user picks. This remembers
   that product so the combo comes up on it next time, the way the rest of the
   company wide preferences live in this one row.

   Nullable, with no default and no backfill: null means "no usual shipping
   product", which is exactly how an un-upgraded database behaves, and the
   window simply opens with an empty combo until someone chooses one. There is
   no sensible product to guess here - which product freight is billed as, and
   through products.revenue_account which income account it lands in, is a
   decision only the user can make.

   0.7.30 is deliberately not used: it belongs to the address normalization
   change being written alongside this one. */
ALTER TABLE public.settings ADD COLUMN IF NOT EXISTS shipping_product_id integer
	REFERENCES public.products(id) ON UPDATE RESTRICT ON DELETE RESTRICT;

--0.7.32
/* "Shipping" was the wrong word for it. What the shipping window bills to the
   customer is the freight it just paid a carrier, and freight is what the rest
   of the window now calls it, so the setting holding that product follows.

   Guarded the way the employee_info renames in update_db_major.sql are, because
   ALTER TABLE ... RENAME COLUMN has no IF EXISTS and this file re-runs from the
   top on every upgrade. A rename rather than a drop and re-add: the column
   already holds whichever product the user has been billing freight as. */
DO $$
BEGIN
	IF EXISTS (SELECT 1 FROM information_schema.columns WHERE
				(table_schema, table_name, column_name) =
				('public', 'settings', 'shipping_product_id'))
		AND NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE
				(table_schema, table_name, column_name) =
				('public', 'settings', 'freight_product_id'))
	THEN
		ALTER TABLE public.settings
			RENAME COLUMN shipping_product_id TO freight_product_id;
	END IF;
END
$$;

--0.7.33
/* What wrote this entry. Twelve tables already hold a pointer the other way,
   from a document line to the entry that values it, and those all stay: three of
   them carry the UNIQUE that enforces one posting per document, four carry a NOT
   NULL, and post_inventory_count, resync_purchase_order_inventory,
   resync_invoice_accounts and cancel_invoice all read them as their idempotency
   guard. They answer "which entry values this line". This pair answers "what
   wrote this entry", which is the question the GL entry lookup window asks and
   which nothing in the database could answer before: that window had to search
   seventeen columns backwards and still came up empty for anything posted
   without a document behind it.

   Deliberately only for those postings - a bank charge, a voided check, a hand
   written journal entry, a bank to credit card transfer, a card fee or reward, a
   cash or check deposit, the payable leg of a vendor payment, miscellaneous
   revenue. Setting it on an entry that already has a pointer the other way would
   create a second truth with no way to tell which one is right once they drift,
   so the lookup window reads the inverse pointers first and only falls back to
   this.

   A type and an id rather than typed foreign key columns because most of these
   have no table to point at: there is no deposits table, no bank_statements
   table, no credit_card_statements table and no journal table. A foreign key
   needs a target relation, so typed columns could not express them at all. And a
   vendor payment settles several purchase orders with one bank entry, so no
   single valued column could hold its source either - that one keeps resolving
   through purchase_orders.gl_transaction_payment_id, which already exists and is
   the better answer because it names the orders.

   source_id therefore stays null for most types; it is here for the ones that do
   have a single document, and the window treats a null as "nothing to open" and
   offers the whole balanced transaction instead.

   Nullable with no backfill, and no backfill is possible: nothing recorded
   whether an existing entry came from the bank charge window or the journal
   window, and transaction_description is user text in both, so matching on it
   would mislabel real rows the way the 0.7.27 seeding guard did. Existing
   entries stay null on purpose and show up as a journal entry whose drill down
   is the whole transaction, which for an old bank charge is everything there is
   to know about it. */
ALTER TABLE public.gl_entries
	ADD COLUMN IF NOT EXISTS source_type character varying;
ALTER TABLE public.gl_entries
	ADD COLUMN IF NOT EXISTS source_id bigint;

/* The enumeration is the only integrity available to a pair with no foreign key,
   and it is the integrity that actually matters here: a mistyped type silently
   sends the lookup window's drill down to the wrong window, whereas a stale id
   merely falls back to the transaction. Dropped and re-added by name rather than
   guarded on absence, because this file re-runs from the top on every upgrade
   and the list grows whenever another window starts posting. */
DO $$
BEGIN
	ALTER TABLE public.gl_entries
		DROP CONSTRAINT IF EXISTS gl_entries_source_type_known;
	ALTER TABLE public.gl_entries
		ADD CONSTRAINT gl_entries_source_type_known CHECK (
			source_type IS NULL OR source_type IN (
				'bank_charge', 'voided_check', 'journal_entry',
				'bank_to_credit_card_transfer', 'credit_card_fee_reward',
				'deposit_cash', 'deposit_check', 'vendor_payment',
				'misc_revenue', 'card_payout', 'card_payout_fee'));
	ALTER TABLE public.gl_entries
		DROP CONSTRAINT IF EXISTS gl_entries_source_id_needs_type;
	ALTER TABLE public.gl_entries
		ADD CONSTRAINT gl_entries_source_id_needs_type CHECK (
			source_type IS NOT NULL OR source_id IS NULL);
END
$$;

/* The one posting already in the ledger that can be named without guessing:
   post_voided_check writes 'Voided check' as a literal, not as anything a user
   typed, on a zero amount entry carrying a check number. Nothing else in the
   code writes that combination, so this cannot claim a row it should not, and
   once it has run it can never match again. Every other existing entry is left
   null deliberately - see above. */
UPDATE public.gl_entries SET source_type = 'voided_check'
	WHERE source_type IS NULL AND amount = 0.00
		AND check_number IS NOT NULL
		AND transaction_description = 'Voided check';

/* 0.7.34, the loan posting's missing debit. No DDL, and the version marker is
   taken so nothing else claims it: create_loan now writes both sides of a new
   loan, and the only repair the loans already in the ledger need from here is
   the 0.6.4 backfill of loans.liability_account above - this file re-runs from
   the top on every upgrade and that UPDATE is guarded on
   liability_account IS NULL, so bumping the version is what applies it to every
   loan entered since, which the loan report's totals join needs.

   The debits those loans never got are deliberately not written here. Nothing
   in the database knows which account the money landed in, and guessing one
   would be a posting the user never made; they are left to the unbalanced
   transactions report, which no longer classifies a loan's entries as the
   document's own and so can repair them one at a time with the account chosen
   each time. */

--0.7.35
/* Mail accounts, so an invoice or a document goes out from Posting itself
   instead of through xdg-email or thunderbird -compose. Those handed the job
   to whichever client the desktop happened to have and then knew nothing: not
   whether the message was sent, not whether the address was usable, and not
   whether the attachment they named still existed. A failed send looked
   exactly like a successful one, and nothing recorded that anything went out.

   There is deliberately no password column here. The mail password lives in
   the workstation's login keyring through libsecret, keyed on service, host
   and user - see credentials.py. A password in this table would be a password
   in every pg_dump of it, in every restore copy somebody made to try
   something out, and in reach of the SQL window. The cost of keeping it out
   is that mail is sent only from workstations where someone has entered it
   once; reading correspondence will need no password at all, because the sync
   writes the headers here.

   imap_host and smtp_host are varchar, not the inet that settings.zebra_printers
   uses for a label printer on the LAN. A mail server is named, not numbered:
   inet would refuse imap.emypeople.net outright, and so would the
   ipaddress.ip_address check that the Zebra printer form does its validating
   with. */
CREATE TABLE IF NOT EXISTS settings.mail_accounts (
	id serial PRIMARY KEY,
	name varchar NOT NULL,
	imap_host varchar NOT NULL DEFAULT '',
	imap_port int NOT NULL DEFAULT 993,
	imap_user varchar NOT NULL DEFAULT '',
	smtp_host varchar NOT NULL DEFAULT '',
	smtp_port int NOT NULL DEFAULT 587,
	smtp_user varchar NOT NULL DEFAULT '',
	smtp_security varchar NOT NULL DEFAULT 'starttls',
	from_name varchar NOT NULL DEFAULT '',
	from_address varchar NOT NULL DEFAULT '',
	sent_folder varchar NOT NULL DEFAULT '',
	active boolean NOT NULL DEFAULT True,
	date_created date NOT NULL DEFAULT now()
);

/* 993 and 465 are implicit TLS, 143, 587 and 25 are STARTTLS, and guessing
   from the port is right nearly everywhere - but 'nearly' is a password sent
   in clear when it is wrong, so the choice is recorded rather than inferred.
   Dropped and re-added by name because this file re-runs from the top on
   every upgrade. */
DO $$
BEGIN
	ALTER TABLE settings.mail_accounts
		DROP CONSTRAINT IF EXISTS mail_accounts_smtp_security_known;
	ALTER TABLE settings.mail_accounts
		ADD CONSTRAINT mail_accounts_smtp_security_known
			CHECK (smtp_security IN ('starttls', 'tls', 'none'));
END
$$;

/* One account at a time, so no send site has to ask which one to use. The
   UPDATE comes first and is not optional: this file re-runs from the top, so
   on a database where two rows had somehow been left active the index below
   would fail, abort the whole upgrade transaction, and leave the user on an
   old version with nothing said about why. Lifting the restriction later is
   one DROP INDEX. */
UPDATE settings.mail_accounts SET active = False
	WHERE active AND id <> (SELECT min(id) FROM settings.mail_accounts
								WHERE active);
CREATE UNIQUE INDEX IF NOT EXISTS mail_accounts_one_active
	ON settings.mail_accounts (active) WHERE active;

--0.7.36
/* The wording of the message an invoice is emailed with, so it can be said
   the way this business says it rather than the way it was written here. The
   message was built in invoice_window and could only be changed by editing
   the source; every customer got the same four lines, and a business with a
   different payment term, a different sign-off or no "please pay at your
   earliest convenience" in it had no way to say so.

   The text is a template. A token in braces is replaced when the message is
   opened - {customer}, {invoice}, {total}, {company} - and anything else in
   braces is left exactly as typed, so a message cannot be broken by writing
   one that does not exist. Nothing here is formatted by Python: a stray brace
   in somebody's wording would raise where it was used, long after it was
   typed, and the window that typed it would be long closed.

   Keyed by name rather than given a column of its own, so the quote and the
   unpaid invoices summary can have their own wording later without a schema
   change.

   The whole block is gated on the table not already existing, rather than
   each statement guarded on its own. This file re-runs from the top on every
   upgrade, and a per-row guard would put the standard wording back under
   somebody who had deliberately rewritten or emptied it - the same trap
   0.7.27 documents for the unit relationships. Once the table is here this
   block never runs again, so what is in it is theirs. */
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM information_schema.tables
					WHERE (table_schema, table_name) =
							('settings', 'email_messages')) THEN
		CREATE TABLE settings.email_messages (
			id serial PRIMARY KEY,
			name varchar NOT NULL UNIQUE,
			subject varchar NOT NULL DEFAULT '',
			body varchar NOT NULL DEFAULT '',
			date_created date NOT NULL DEFAULT now()
		);
		/* the same wording emailing.DEFAULT_MESSAGES holds, which is what the
		   window's "Restore the standard message" button puts back */
		INSERT INTO settings.email_messages (name, subject, body) VALUES
			('invoice', 'Invoice {invoice}',
			'Hi {customer},' || chr(10) || chr(10) ||
			'Your invoice {invoice} for the amount of {total} is attached. '
			'Please pay at your earliest convenience.' || chr(10) || chr(10) ||
			'CONFIDENTIALITY NOTICE: This email and any attachments are '
			'confidential and intended solely for the named recipient(s). '
			'They may contain private or legally privileged information. If '
			'you have received this message in error, please notify the '
			'sender immediately by reply email and permanently delete it, '
			'along with any attachments, from your system. Any review, use, '
			'copying, or distribution of this message by anyone other than '
			'the intended recipient is strictly prohibited.');
	END IF;
END
$$;

--0.7.37
/* A row for every message Posting sends, so that what went out to a customer
   is answerable from the database instead of from whichever workstation the
   person who sent it was sitting at. Until now the only trace of a sent
   invoice was the copy filed in the server's Sent folder, which nobody else
   in the company can see and nothing in Posting can show.

   This is the table the correspondence window reads and the IMAP sync will
   write into, which is why it carries columns nothing fills in yet: an
   incoming message has a folder, a uid and a uidvalidity, and a sent one has
   those too once the copy has been filed in Sent. Written now rather than
   added later so the sync is an insert into a shape already proven by the
   send path.

   message_id is indexed and deliberately NOT unique. The same message
   legitimately sits in two folders at once, in INBOX and in Sent for anything
   self addressed, so a unique index would make the second folder's row a
   constraint violation and abort the sync transaction on every pass. It is
   also not a header a sender is obliged to set, so it can be ''.

   The idempotency key is the partial unique index on (account_id, folder,
   uidvalidity, uid), which is what lets the sync insert a slice with ON
   CONFLICT DO NOTHING and re enumerate a folder as often as it likes.
   Partial because a message composed here has no server uid until the copy is
   filed, and because NULLs are distinct to a plain unique index: a plain one
   would admit the duplicates it claimed to prevent.

   raw_message is left empty by the send path. The document that went out is
   already in the database, in invoices.pdf_data or documents.pdf_data, on the
   record the message is about, and the server's Sent copy holds the message
   itself; keeping a second copy of every attachment here would put the whole
   mailbox in Postgres and in every pg_dump of it. The column is here for the
   one case that needs it, an incoming message deliberately attached to a
   record, where the bytes must survive the server's copy being deleted.

   There is deliberately no NOTIFY trigger, unlike the twelve tables that have
   one. The initial sync inserts around 12,000 rows, and a trigger firing per
   row with a distinct payload is 12,000 notifies Postgres cannot collapse,
   which floods process_notifies. The sync issues one pg_notify per committed
   slice instead. Please do not add the trigger here for consistency.

   account_id goes to NULL rather than refusing the delete when an account is
   removed. The correspondence is the point of the table and outlives the
   account it was sent through; a RESTRICT here would mean an account row that
   can never be deleted once anything has been sent from it. */
CREATE TABLE IF NOT EXISTS public.mail_messages (
	id bigserial PRIMARY KEY,
	message_id varchar NOT NULL DEFAULT '',
	account_id integer REFERENCES settings.mail_accounts(id)
		ON UPDATE RESTRICT ON DELETE SET NULL,
	folder varchar NOT NULL DEFAULT '',
	uid bigint,
	uidvalidity bigint,
	date_sent timestamptz,
	subject varchar NOT NULL DEFAULT '',
	from_address varchar NOT NULL DEFAULT '',
	from_name varchar NOT NULL DEFAULT '',
	to_addresses varchar NOT NULL DEFAULT '',
	cc_addresses varchar NOT NULL DEFAULT '',
	outgoing boolean NOT NULL DEFAULT False,
	has_attachments boolean NOT NULL DEFAULT False,
	raw_message bytea,
	body_text varchar NOT NULL DEFAULT '',
	date_inserted timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS mail_messages_server_copy
	ON public.mail_messages (account_id, folder, uidvalidity, uid)
	WHERE uid IS NOT NULL;
CREATE INDEX IF NOT EXISTS mail_messages_message_id
	ON public.mail_messages (message_id);
CREATE INDEX IF NOT EXISTS mail_messages_from_address
	ON public.mail_messages (from_address);
CREATE INDEX IF NOT EXISTS mail_messages_date_sent
	ON public.mail_messages (date_sent DESC);

--0.7.38
/* What a message is about. Until now a sent message was a row in a flat log:
   the compose window knew which customer and which invoice it was for,
   because somebody had chosen them, and then threw both away. So the record
   of what had been sent to a customer could not be asked for by customer,
   and the attachment could not be got back even though the document was
   still in the database on the record the message was about.

   One row per target, which is why the CHECK insists on exactly one. A
   message about an invoice gets two rows, the invoice and the customer,
   because those are two separate questions and each row answers one of them.
   Pressed twice, Attach is still one link: the partial unique indexes below
   see to that.

   Nullable foreign keys rather than a (record_type, record_id) pair. Here
   every target has a table to point at, so real foreign keys can protect the
   rows; gl_entries could not have them, which is why it carries a source
   type instead.

   Every id is bigint, because every table it points at is a bigserial. It is
   worth saying because files.contact_id is a smallint against one
   (create_db.sql), which stops working at contact 32,768.

   Deleting a message takes its links with it: a link to nothing is not a
   record of anything. Deleting a target is refused instead. No invoice is
   ever deleted anywhere in this program, so that costs nothing and means
   correspondence cannot be quietly orphaned. A contact is deleted in one
   place, the duplicate contact merger, which moves every reference to the
   surviving contact first and has been taught about this table.

   The seam for jobs is here: one ADD COLUMN job_id, and one more term in the
   CHECK below. Nothing else needs to change, and send_and_report already
   takes the pairs that would carry it. */
CREATE TABLE IF NOT EXISTS public.mail_links (
	id bigserial PRIMARY KEY,
	mail_messages_id bigint NOT NULL REFERENCES public.mail_messages(id)
		ON UPDATE RESTRICT ON DELETE CASCADE,
	contact_id bigint REFERENCES public.contacts(id)
		ON UPDATE RESTRICT ON DELETE RESTRICT,
	invoice_id bigint REFERENCES public.invoices(id)
		ON UPDATE RESTRICT ON DELETE RESTRICT,
	purchase_order_id bigint REFERENCES public.purchase_orders(id)
		ON UPDATE RESTRICT ON DELETE RESTRICT,
	date_linked timestamptz NOT NULL DEFAULT now(),
	linked_by varchar NOT NULL DEFAULT CURRENT_USER
);

/* Dropped and re-added by name, because this file re-runs from the top on
   every upgrade and a CHECK cannot be added twice. Maintained the way
   gl_entries_source_type_known is. */
DO $$
BEGIN
	ALTER TABLE public.mail_links
		DROP CONSTRAINT IF EXISTS mail_links_exactly_one_target;
	ALTER TABLE public.mail_links
		ADD CONSTRAINT mail_links_exactly_one_target
			CHECK ((contact_id IS NOT NULL)::int
					+ (invoice_id IS NOT NULL)::int
					+ (purchase_order_id IS NOT NULL)::int = 1);
END
$$;

/* One link per message per target. Partial, because NULLs are distinct to a
   plain unique index: a plain one on (mail_messages_id, contact_id) would
   admit every invoice link as another row with contact_id NULL and so admit
   the duplicates it claimed to prevent. */
CREATE UNIQUE INDEX IF NOT EXISTS mail_links_one_contact
	ON public.mail_links (mail_messages_id, contact_id)
	WHERE contact_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS mail_links_one_invoice
	ON public.mail_links (mail_messages_id, invoice_id)
	WHERE invoice_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS mail_links_one_purchase_order
	ON public.mail_links (mail_messages_id, purchase_order_id)
	WHERE purchase_order_id IS NOT NULL;

/* The way the correspondence window reads it: every message for this
   contact, newest first. Without these it is a scan of the whole table for
   every customer opened. */
CREATE INDEX IF NOT EXISTS mail_links_contact
	ON public.mail_links (contact_id) WHERE contact_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS mail_links_invoice
	ON public.mail_links (invoice_id) WHERE invoice_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS mail_links_purchase_order
	ON public.mail_links (purchase_order_id) WHERE purchase_order_id IS NOT NULL;

--0.7.39
/* Which folders on the server are read, and how far. The row is the resume
   point: it lives in the database rather than in the workstation's sqlite
   file, so whichever workstation takes a pass carries on where the last one
   stopped instead of each keeping a private idea of what it has seen.

   sync defaults to False, so adding this table reads nothing. The initial
   pass over a folder fetches every message in it, around 12,000 in this
   account, and that is not something an upgrade should start on its own.
   Settings, Mail accounts is where a folder is turned on.

   last_uid is a high water mark and only ever moves up, which is what lets a
   pass that was interrupted resume with no other state: the fetch runs
   ascending in slices and the mark advances per slice committed.

   uidvalidity is kept because the server is entitled to renumber a folder.
   When it does, the mark goes back to 0 and the folder is read again, and
   the rows already stored are deliberately left alone: they are the
   correspondence, some of it attached to invoices, and message_id is what
   ties the old numbering to the new.

   ON DELETE CASCADE, unlike mail_messages.account_id which goes to NULL.
   This table is not a record of anything that happened; it is only where to
   resume, and an account that is gone has nowhere to resume. */
CREATE TABLE IF NOT EXISTS settings.mail_folders (
	id serial PRIMARY KEY,
	account_id integer NOT NULL REFERENCES settings.mail_accounts(id)
		ON UPDATE RESTRICT ON DELETE CASCADE,
	folder varchar NOT NULL,
	uidvalidity bigint,
	last_uid bigint NOT NULL DEFAULT 0,
	sync boolean NOT NULL DEFAULT False,
	last_synced timestamptz,
	UNIQUE (account_id, folder)
);

--0.7.40
/* Customer payment's Discounts / cashback box, which was never posted. Below
   zero it is a discount charged to an expense account; above zero it is cash
   handed back from a cash account. Signed as the user typed it, so what the
   payment takes off the customer's receivable is amount - discount_cash_back,
   and every customer balance reads it that way. amount itself stays the money
   received, because deposits bank the check at its face value.

   The pointer is the payment's claim on the adjustment's ledger line, the same
   way gl_entries_id claims the line the payment itself posts. 0.7.35 to 0.7.39
   are the mail work's, which was still on its own branch when this was
   written; skipping them kept the markers unique whichever merged first. */
ALTER TABLE public.payments_incoming
	ADD COLUMN IF NOT EXISTS discount_cash_back numeric(12,2)
		DEFAULT 0.00 NOT NULL;
ALTER TABLE public.payments_incoming
	ADD COLUMN IF NOT EXISTS gl_entries_discount_cash_back_id bigint
		REFERENCES public.gl_entries(id)
		ON UPDATE RESTRICT ON DELETE RESTRICT;

/* 0.7.41 has no block of its own: it is the version the mail work and 0.7.40
   merged at. A database upgraded to 7.39 by the mail branch alone has never run
   0.7.40, and one upgraded to 7.40 without the mail work has never run 0.7.35
   to 0.7.39. Only a version above both makes either of them run this file
   again, and every block in it is guarded, so running it again is what applies
   the half each one is missing. */

--0.7.42
/* Job types' Delete set a deleted column that was never created, so it raised
   and left the connection in an aborted transaction. A deleted type leaves the
   Job Types list and the job sheet's Job list; jobs already made with it keep
   it, which is why it is not a real DELETE (job_sheets references it). */
ALTER TABLE public.job_types
	ADD COLUMN IF NOT EXISTS deleted boolean NOT NULL DEFAULT False;

--0.7.43
/* The loan payment window gave every payment's transaction the loan's id as
   its contact, where transactor.LoanPayment takes the lender's, so the
   transaction named whichever contact had that id (and the payment could not
   post at all if none did). The lender has always been recorded in
   loan_payments.contact_id. Only a transaction still holding its loan's id is
   changed, which is exactly what the bug wrote: a contact set any other way is
   left alone, and running the file again changes nothing. */
UPDATE public.gl_transactions AS gt
	SET contact_id = lp.contact_id
	FROM public.loan_payments AS lp
	JOIN public.gl_entries AS ge ON ge.id = lp.gl_entries_total_id
	WHERE gt.id = ge.gl_transaction_id
		AND gt.contact_id = lp.loan_id
		AND gt.contact_id <> lp.contact_id;

--0.7.44 CREATE FUNCTION public.process_invoice_product
/* The invoice's barcode box also takes a vendor's order number, and one order
   number can be on several products, so the window works out which product was
   meant (asking when it has to) and this puts it on the invoice. The line logic
   is the one process_invoice_barcode had since 0.7.17, moved here unchanged;
   process_invoice_barcode now only finds the product by its barcode and hands
   it on, so there is a single copy of how a scan lands on a line. */
CREATE OR REPLACE FUNCTION public.process_invoice_product(_product_id bigint, _invoice_id bigint, OUT invoice_item_id bigint) RETURNS bigint
    LANGUAGE plpgsql
    AS 
$BODY$ 
    DECLARE _tax_rate_id BIGINT; 
    BEGIN 
    SELECT tax_rate_id INTO _tax_rate_id FROM products WHERE id = _product_id; 
        UPDATE invoice_items SET qty = qty + 1 
        WHERE (invoice_id, product_id, canceled) = (_invoice_id, _product_id, FALSE) RETURNING id INTO invoice_item_id; 
        IF invoice_item_id IS NULL THEN 
            UPDATE invoice_items SET (qty, canceled) = (1, FALSE) 
            WHERE id = (SELECT id FROM invoice_items 
                WHERE (invoice_id, product_id, canceled) = (_invoice_id, _product_id, TRUE) 
                ORDER BY id LIMIT 1) RETURNING id INTO invoice_item_id; 
        END IF; 
        IF invoice_item_id IS NULL THEN 
            INSERT INTO invoice_items (invoice_id, product_id, tax_rate_id) 
            VALUES (_invoice_id, _product_id, _tax_rate_id) RETURNING id INTO invoice_item_id; 
        END IF; 
    RETURN; 
    END ;
$BODY$;
CREATE OR REPLACE FUNCTION public.process_invoice_barcode(_barcode character varying, _invoice_id bigint, OUT invoice_item_id bigint) RETURNS bigint
    LANGUAGE plpgsql
    AS 
$BODY$ 
    DECLARE _product_id BIGINT; 
    BEGIN 
    SELECT id INTO _product_id FROM products WHERE (barcode, deleted) = (_barcode, FALSE); 
        IF FOUND THEN 
            invoice_item_id = public.process_invoice_product(_product_id, _invoice_id); 
        ELSE invoice_item_id = 0; 
        END IF; 
    RETURN; 
    END ;
$BODY$ 

--0.7.45 CREATE FUNCTION public.payment_type
/* A card payment waits in a holding account until the processor pays it out,
   less its fee, and the Card payouts window moves it on to the bank. "Transfer
   to" in the payment windows sets the same credit_card_payment flag and goes
   straight to the bank, so the account the payment was posted to is what tells
   the two apart: one that takes deposits means a transfer.

   The two source types Card payouts posts are in the list in 0.7.33, not here:
   this file runs again from the top on every upgrade, and the shorter list
   would refuse the rows already posted. */
CREATE OR REPLACE FUNCTION public.payment_type(payments_incoming_id bigint) RETURNS character varying
	LANGUAGE plpgsql
	AS
$BODY$
	DECLARE table_record payments_incoming%ROWTYPE;
	BEGIN SELECT * FROM payments_incoming WHERE id = payments_incoming_id INTO table_record;
	IF table_record.check_payment = True THEN
		RETURN 'Check'::varchar;
	ELSEIF table_record.cash_payment = True THEN
		RETURN 'Cash'::varchar;
	ELSEIF table_record.credit_card_payment = True THEN
		IF EXISTS (SELECT 1 FROM gl_entries AS ge
					JOIN gl_accounts AS a ON a.number = ge.debit_account
					WHERE ge.id = table_record.gl_entries_id AND a.deposits) THEN
			RETURN 'Transfer'::varchar;
		END IF;
		RETURN 'Credit card'::varchar;
	ELSE RETURN ''::varchar;
	END IF;
	END;
$BODY$;
CREATE OR REPLACE FUNCTION public.payment_info(payments_incoming_id bigint) RETURNS character varying
	LANGUAGE sql
	AS
$BODY$
	SELECT btrim(payment_type(id) || ' ' || payment_text)::varchar
		FROM payments_incoming WHERE id = payments_incoming_id;
$BODY$;

/* Where card payments were set to go straight into the account deposits go to,
   as a new database had it, there is nowhere for them to wait. They get an
   account of their own beside Checks to Deposit. One that is already separate
   is left as it is, and so is everything posted before. */
DO $$
DECLARE
	holding bigint;
BEGIN
	IF NOT EXISTS (SELECT 1 FROM public.gl_account_flow AS f
					JOIN public.gl_accounts AS a ON a.number = f.account
					WHERE f.function = 'credit_card_payment' AND a.deposits)
		THEN RETURN;
	END IF;
	SELECT number INTO holding FROM public.gl_accounts
		WHERE name = 'Cards to Deposit' AND NOT deposits AND NOT is_parent
		ORDER BY number LIMIT 1;
	IF holding IS NULL THEN
		INSERT INTO public.gl_accounts (name, type, number, parent_number)
			SELECT 'Cards to Deposit', checks.type,
					(SELECT min(n) FROM generate_series(checks.number + 1,
													checks.number + 1000) AS n
						WHERE NOT EXISTS (SELECT 1 FROM public.gl_accounts
											WHERE number = n)),
					checks.parent_number
				FROM public.gl_account_flow AS f
				JOIN public.gl_accounts AS checks ON checks.number = f.account
				WHERE f.function = 'check_payment'
			RETURNING number INTO holding;
	END IF;
	UPDATE public.gl_account_flow SET account = holding
		WHERE function = 'credit_card_payment' AND holding IS NOT NULL;
END
$$;

--0.7.46
/* When a contact or a product was changed is kept without a time zone, in two
   tables where everything else has one. The old times are read in the zone the
   database has now, so this has to come before that zone is changed, which
   Posting offers to do right after the upgrade. Where the server's own zone
   was changed before, older times stay off by the difference; no window shows
   them. */
DO $$
DECLARE
	logged text;
BEGIN
	FOREACH logged IN ARRAY ARRAY['contacts', 'products'] LOOP
		IF EXISTS (SELECT 1 FROM information_schema.columns WHERE
					(table_schema, table_name, column_name, data_type) =
					('log', logged, 'date_edited',
								'timestamp without time zone')) THEN
			EXECUTE format('ALTER TABLE log.%I
								ALTER COLUMN date_edited TYPE timestamptz',
								logged);
		END IF;
	END LOOP;
END
$$;

--0.7.47
/* When something was made, edited or printed is a moment, and was kept as a
   day: filled in by now(), with the time thrown away. The days of the books,
   which somebody chooses, stay days.

   What is there already becomes noon, since the hour is not known. Midnight on
   a server in UTC is the evening before in New York, so a change of the
   database's zone would have moved every old row back a day. Noon stays on its
   day there. What was made today is not put later than now, or what is made
   in the next hours would come before it.

   A column that is converted already is passed over, so this can run again. */
DO $$
DECLARE
	stamp record;
BEGIN
	FOR stamp IN
		SELECT c.table_schema AS s, c.table_name AS t, c.column_name AS c,
				c.column_default IS NOT NULL AS has_default
			FROM information_schema.columns AS c
			JOIN (VALUES
				('public', 'invoices', 'date_printed'),
				('public', 'purchase_orders', 'date_printed'),
				('public', 'documents', 'date_printed'),
				('public', 'documents', 'date_created'),
				('public', 'credit_memos', 'date_printed'),
				('public', 'statements', 'print_date'),
				('public', 'settings', 'last_backup'),
				('public', 'contact_shipping_addresses', 'date_created'),
				('public', 'contact_shipping_addresses', 'date_edited'),
				('public', 'shipping_carriers', 'date_created'),
				('public', 'shipping_carriers', 'date_edited'),
				('public', 'units', 'date_created'),
				('public', 'units', 'date_edited'),
				('public', 'budgets', 'date_created'),
				('public', 'budget_amounts', 'date_created'),
				('public', 'files', 'date_inserted'),
				('public', 'mailing_lists', 'date_inserted'),
				('public', 'mailing_list_register', 'date_inserted'),
				('public', 'manufacturing_projects', 'date_created'),
				('public', 'product_assembly_versions', 'date_created'),
				('public', 'resources', 'date_created'),
				('public', 'resource_ids_tag_ids', 'date_inserted'),
				('public', 'phone_blacklist', 'date_called'),
				('inventory', 'count_summaries', 'date_created'),
				('inventory', 'count_rows', 'date_inserted'),
				('payroll', 'employee_info', 'date_created'),
				('payroll', 'employee_info', 'last_updated'),
				('payroll', 'emp_pdf_archive', 'date_inserted'),
				('settings', 'email_messages', 'date_created'),
				('settings', 'mail_accounts', 'date_created'),
				('settings', 'zebra_printers', 'date_created'),
				('settings', 'zebra_templates', 'date_created'),
				('sql', 'history', 'date_inserted'))
				AS stamps (s, t, c)
				ON (stamps.s, stamps.t, stamps.c) =
					(c.table_schema, c.table_name, c.column_name)
			WHERE c.data_type = 'date'
	LOOP
		EXECUTE format('ALTER TABLE %1$I.%2$I ALTER COLUMN %3$I TYPE timestamptz
						USING CASE WHEN %3$I = CURRENT_DATE
							THEN LEAST((%3$I + time ''12:00'')::timestamptz,
										now())
							ELSE (%3$I + time ''12:00'')::timestamptz END',
						stamp.s, stamp.t, stamp.c);
		IF stamp.has_default THEN
			EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN %I SET DEFAULT now()',
							stamp.s, stamp.t, stamp.c);
		END IF;
	END LOOP;
END
$$;
/* When something went into the books, beside the day it counts for. Nothing
   kept that, so a line dated last year could have been posted last year or
   this morning. What is there already stays empty: the default is set after
   the column is made, because it is not known. */
DO $$
DECLARE
	book text;
BEGIN
	FOREACH book IN ARRAY ARRAY['gl_transactions', 'gl_entries',
								'payments_incoming', 'invoices',
								'purchase_orders', 'incoming_invoices'] LOOP
		IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE
						(table_schema, table_name, column_name) =
						('public', book, 'entered_at')) THEN
			EXECUTE format('ALTER TABLE public.%I
								ADD COLUMN entered_at timestamptz', book);
			EXECUTE format('ALTER TABLE public.%I
								ALTER COLUMN entered_at SET DEFAULT now()',
								book);
		END IF;
	END LOOP;
END
$$;

--0.7.48
/* A line of the ledger that was posted without a date silently got today. The
   trigger meant to give it the date of its transaction ran after the insert,
   and only when the date was empty, which the default never left it. It runs
   before now, and nothing in the ledger is dated by a default. */
CREATE OR REPLACE FUNCTION public.gl_entry_dated_as_transaction()
	RETURNS trigger
	LANGUAGE plpgsql
	AS
$BODY$
	BEGIN
	SELECT date_inserted INTO NEW.date_inserted
		FROM public.gl_transactions WHERE id = NEW.gl_transaction_id;
	RETURN NEW;
	END;
$BODY$;
DROP TRIGGER IF EXISTS gl_entry_dated_as_transaction ON public.gl_entries;
CREATE TRIGGER gl_entry_dated_as_transaction BEFORE INSERT ON public.gl_entries
	FOR EACH ROW WHEN (NEW.date_inserted IS NULL)
	EXECUTE PROCEDURE public.gl_entry_dated_as_transaction();
DROP TRIGGER IF EXISTS after_gl_entries_inserted_trigger ON public.gl_entries;
DROP FUNCTION IF EXISTS public.after_gl_entries_inserted();
ALTER TABLE public.gl_entries ALTER COLUMN date_inserted DROP DEFAULT;
ALTER TABLE public.gl_transactions ALTER COLUMN date_inserted DROP DEFAULT;

/* Nothing stopped a year like 20223, which Postgres takes for a date. The same
   years as dateutils.py. NOT VALID holds what is written from now on to it, and
   does not let an old row stop the upgrade. */
DO $$
DECLARE
	day record;
BEGIN
	FOR day IN
		SELECT s, t, c, t || '_' || c || '_year' AS name FROM (VALUES
			('public', 'gl_transactions', 'date_inserted'),
			('public', 'gl_entries', 'date_inserted'),
			('public', 'gl_entries', 'date_reconciled'),
			('public', 'payments_incoming', 'date_inserted'),
			('public', 'invoices', 'date_created'),
			('public', 'invoices', 'dated_for'),
			('public', 'invoices', 'date_paid'),
			('public', 'purchase_orders', 'date_created'),
			('public', 'purchase_orders', 'date_paid'),
			('public', 'incoming_invoices', 'date_created'),
			('public', 'incoming_invoices', 'date_paid'),
			('public', 'credit_memos', 'date_created'),
			('public', 'credit_memos', 'dated_for'),
			('public', 'credit_memo_items', 'date_returned'),
			('public', 'documents', 'dated_for'),
			('public', 'statements', 'date_inserted'),
			('public', 'inventory_transactions', 'date_inserted'),
			('public', 'fiscal_years', 'start_date'),
			('public', 'fiscal_years', 'end_date'),
			('public', 'loans', 'date_received'),
			('public', 'loans', 'last_payment_date'),
			('payroll', 'pay_stubs', 'date_inserted'),
			('payroll', 'emp_payments', 'date_inserted')) AS days (s, t, c)
	LOOP
		IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = day.name
						AND conrelid = format('%I.%I', day.s, day.t)::regclass)
			THEN
			EXECUTE format('ALTER TABLE %I.%I ADD CONSTRAINT %I CHECK
							(%I BETWEEN ''1900-01-01'' AND ''2100-12-31'')
							NOT VALID', day.s, day.t, day.name, day.c);
		END IF;
	END LOOP;
END
$$;

/* Deactivating a mailing list took everybody off it and left the list itself
   active: a rule that does something INSTEAD swallows the update it is on. */
DROP RULE IF EXISTS on_list_delete_set_list_register_false
	ON public.mailing_lists;
CREATE OR REPLACE FUNCTION public.mailing_list_deactivated() RETURNS trigger
	LANGUAGE plpgsql
	AS
$BODY$
	BEGIN
	UPDATE public.mailing_list_register SET active = False
		WHERE mailing_list_id = NEW.id AND active;
	RETURN NEW;
	END;
$BODY$;
DROP TRIGGER IF EXISTS mailing_list_deactivated ON public.mailing_lists;
CREATE TRIGGER mailing_list_deactivated AFTER UPDATE ON public.mailing_lists
	FOR EACH ROW WHEN (OLD.active AND NOT NEW.active)
	EXECUTE PROCEDURE public.mailing_list_deactivated();

/* Columns too small for what goes into them. A smallint ends at 32767: the next
   check number after that was refused, and so was a file for a contact with a
   higher number. A credit memo kept one decimal of the quantity where the
   invoice it returns from keeps two, so 1.25 came back as 1.3. */
DO $$
BEGIN
	IF (SELECT data_type FROM information_schema.columns WHERE
			(table_schema, table_name, column_name) =
			('public', 'gl_entries', 'check_number')) = 'smallint' THEN
		ALTER TABLE public.gl_entries ALTER COLUMN check_number TYPE integer;
	END IF;
	IF (SELECT data_type FROM information_schema.columns WHERE
			(table_schema, table_name, column_name) =
			('public', 'files', 'contact_id')) = 'smallint' THEN
		ALTER TABLE public.files ALTER COLUMN contact_id TYPE bigint;
	END IF;
	IF (SELECT numeric_scale FROM information_schema.columns WHERE
			(table_schema, table_name, column_name) =
			('public', 'credit_memo_items', 'qty')) < 2 THEN
		ALTER TABLE public.credit_memo_items
			ALTER COLUMN qty TYPE numeric(12,2);
	END IF;
END
$$;

/* loans.liability_account can have two foreign keys to the same account. One
   follows when an account gets another number, the other refuses it, so it was
   always refused. The names differ from one database to the next. */
DO $$
DECLARE
	refusing record;
BEGIN
	FOR refusing IN
		SELECT c.conname FROM pg_constraint AS c
			JOIN pg_attribute AS a ON a.attrelid = c.conrelid
				AND c.conkey = ARRAY[a.attnum]
			WHERE c.conrelid = 'public.loans'::regclass AND c.contype = 'f'
				AND a.attname = 'liability_account' AND c.confupdtype <> 'c'
				AND EXISTS (SELECT 1 FROM pg_constraint AS other
							WHERE (other.conrelid, other.conkey, other.contype,
									other.confupdtype) =
								(c.conrelid, c.conkey, 'f', 'c'))
	LOOP
		EXECUTE format('ALTER TABLE public.loans DROP CONSTRAINT %I',
						refusing.conname);
	END LOOP;
END
$$;

/* The log of products copied by position, so the next column added to products
   would have landed on date_edited and stopped every product from being saved.
   By name, as log.save_contact_trigger has done since 0.7.30. */
CREATE OR REPLACE FUNCTION log.save_product_trigger () RETURNS trigger
	LANGUAGE plpgsql
	AS
$BODY$
	BEGIN
	INSERT INTO log.products SELECT * FROM jsonb_populate_record(
			NULL::log.products,
			to_jsonb(NEW) || jsonb_build_object('date_edited', now()));
	RETURN NEW;
	END;
$BODY$;

/* Rows that were put in with their id, by hand or by an import, leave the
   sequence of a table behind, and then the next ones are refused as duplicates
   until it has caught up. A sequence that is ahead is left as it is. They are
   found by the default of the column, because not every one is OWNED BY it. */
DO $$
DECLARE
	seq record;
	highest bigint;
	upcoming bigint;
BEGIN
	FOR seq IN
		SELECT s.oid::regclass AS name, c.oid::regclass AS of_table,
				a.attname AS of_column
			FROM pg_attrdef AS f
			JOIN pg_depend AS d ON d.objid = f.oid
				AND d.classid = 'pg_attrdef'::regclass
				AND d.refclassid = 'pg_class'::regclass
			JOIN pg_class AS s ON s.oid = d.refobjid AND s.relkind = 'S'
			JOIN pg_class AS c ON c.oid = f.adrelid
			JOIN pg_attribute AS a ON a.attrelid = f.adrelid
				AND a.attnum = f.adnum
			WHERE c.relnamespace::regnamespace::text IN
				('public', 'inventory', 'payroll', 'settings', 'log', 'sql')
	LOOP
		EXECUTE format('SELECT max(%I) FROM %s', seq.of_column, seq.of_table)
			INTO highest;
		EXECUTE format('SELECT CASE WHEN is_called THEN last_value + 1
							ELSE last_value END FROM %s', seq.name) INTO upcoming;
		IF highest >= upcoming THEN
			PERFORM setval(seq.name, highest);
		END IF;
	END LOOP;
END
$$;

--0.7.49
/* The cost of a product kept whole cents, while the price it comes from keeps
   as many decimals as Settings gives purchase orders. A resistor bought at
   0.02456 was carried at 0.02, and being below the price on the bill, it was
   offered for an update every time. The cost is as fine as that price now, and
   never less than cents. Settings keeps them in step when the setting goes up.
   A project copies the cost of its parts, and log.products that of the product.
   16 digits, as inventory.count_rows has, so no cost that fitted before can be
   too large now. */
DO $$
DECLARE
	decimals integer;
	col record;
BEGIN
	SELECT GREATEST(max(price_prec), 2) INTO decimals
		FROM settings.purchase_order;
	FOR col IN
		SELECT table_schema, table_name,
				GREATEST(numeric_scale, decimals) AS scale
			FROM information_schema.columns
			WHERE column_name = 'cost'
				AND (table_schema, table_name) IN
					(('public', 'products'), ('log', 'products'),
					('public', 'manufacturing_items'))
				AND (numeric_precision, numeric_scale) <>
					(16, GREATEST(numeric_scale, decimals))
	LOOP
		EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN cost
							TYPE numeric(16, %s)',
						col.table_schema, col.table_name, col.scale);
	END LOOP;
END
$$;

/* Both worked out a price from the cost in whole cents. */
CREATE OR REPLACE FUNCTION public.product_retail_price (
		IN _product_id bigint,
		OUT _price numeric)
	RETURNS numeric(12, 2)
	LANGUAGE plpgsql
	AS
$BODY$
	DECLARE _cost numeric; _markup_percent numeric(12, 2);
	BEGIN
	SELECT price INTO _price FROM products_markup_prices AS pmp
		JOIN customer_markup_percent AS cmp
			ON cmp.id = pmp.markup_id
			AND cmp.standard = True
		WHERE pmp.product_id = _product_id;
	IF NOT FOUND THEN
		SELECT cost INTO _cost FROM products WHERE id = _product_id;
		SELECT markup_percent INTO _markup_percent
			FROM customer_markup_percent AS cmp WHERE standard = True;
		SELECT _cost + (_cost * _markup_percent) / 100 INTO _price;
	END IF;
	RETURN;
	END;
$BODY$;

CREATE OR REPLACE FUNCTION public.customer_product_price (
		_customer_id bigint,
		_product_id bigint,
		OUT _price numeric)
	RETURNS numeric(12, 2)
	LANGUAGE plpgsql
	AS
$BODY$
	DECLARE _cost numeric; _markup_percent numeric(12, 2);
	BEGIN
	SELECT pmp.price INTO _price FROM products_markup_prices AS pmp
		JOIN contacts AS c ON c.markup_percent_id = pmp.markup_id
		WHERE (c.id, pmp.product_id) = (_customer_id, _product_id);
	IF NOT FOUND THEN
		SELECT cost INTO _cost FROM products WHERE id = _product_id;
		SELECT markup_percent INTO _markup_percent
			FROM customer_markup_percent AS cmp
			JOIN contacts AS c ON c.markup_percent_id = cmp.id
			WHERE c.id = _customer_id;
		SELECT _cost + (_cost * _markup_percent) / 100 INTO _price;
	END IF;
	RETURN;
	END;
$BODY$;

--0.7.50
/* What a loan is paid with, and when. The payment window asked for all of it
   again at every payment, so the interest of one loan is on several accounts.

   interest_rate is per cent a year. next_payment_date is when the to do list
   starts to remind of it. A loan with no period has no schedule: nothing is due
   on a day, and the next payment date is empty as well.

   What the loans there are need is filled in only while the column is made.
   This file runs again from the top at every upgrade, and by then somebody may
   have emptied it on purpose. The columns are asked for first rather than left
   to IF NOT EXISTS, which skips the column and can still add its foreign key a
   second time. */
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE
					(table_schema, table_name, column_name) =
					('public', 'loans', 'interest_account')) THEN
		ALTER TABLE public.loans ADD COLUMN interest_account bigint
			REFERENCES public.gl_accounts(number)
			ON UPDATE CASCADE ON DELETE RESTRICT;
		UPDATE public.loans SET interest_account = latest.debit_account
			FROM (SELECT DISTINCT ON (lp.loan_id) lp.loan_id, ge.debit_account
					FROM public.loan_payments AS lp
					JOIN public.gl_entries AS ge
						ON ge.id = lp.gl_entries_interest_id
					WHERE ge.amount > 0.00 AND ge.debit_account IS NOT NULL
					ORDER BY lp.loan_id, ge.date_inserted DESC, ge.id DESC)
				AS latest
			WHERE latest.loan_id = loans.id;
	END IF;
	IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE
					(table_schema, table_name, column_name) =
					('public', 'loans', 'interest_rate')) THEN
		ALTER TABLE public.loans ADD COLUMN interest_rate numeric(6,3)
			CONSTRAINT loans_interest_rate_not_negative
				CHECK (interest_rate >= 0.000);
	END IF;
	IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE
					(table_schema, table_name, column_name) =
					('public', 'loans', 'payment_amount')) THEN
		ALTER TABLE public.loans ADD COLUMN payment_amount numeric(12,2)
			CONSTRAINT loans_payment_amount_not_negative
				CHECK (payment_amount >= 0.00);
	END IF;
	/* From the first day of the month, or whatever the period is, as the
	   reminder was until now */
	IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE
					(table_schema, table_name, column_name) =
					('public', 'loans', 'next_payment_date')) THEN
		ALTER TABLE public.loans ADD COLUMN next_payment_date date
			CONSTRAINT loans_next_payment_date_year CHECK
				(next_payment_date BETWEEN '1900-01-01' AND '2100-12-31');
		UPDATE public.loans SET next_payment_date =
				(date_trunc(period, last_payment_date::timestamp) +
					(period_amount || ' ' || period)::interval)::date
			WHERE period IN ('day', 'week', 'month', 'year');
	END IF;
	/* The lender works out the interest, and tells it on a statement that can be
	   a year away. Until then what was posted is a guess. */
	IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE
					(table_schema, table_name, column_name) =
					('public', 'loan_payments', 'estimated')) THEN
		ALTER TABLE public.loan_payments
			ADD COLUMN estimated boolean DEFAULT False NOT NULL;
	END IF;
END
$$;
ALTER TABLE public.loans ALTER COLUMN period DROP NOT NULL;
/* A loan that is paid off by another one, or let go, has no interest line */
ALTER TABLE public.loan_payments
	ALTER COLUMN gl_entries_interest_id DROP NOT NULL;
/* Other sessions also hear of a loan whose next payment moved */
DROP TRIGGER IF EXISTS loan_update_trigger ON public.loans;
CREATE TRIGGER loan_update_trigger AFTER UPDATE ON public.loans
	FOR EACH ROW WHEN (
		NEW.last_payment_date IS DISTINCT FROM OLD.last_payment_date OR
		NEW.next_payment_date IS DISTINCT FROM OLD.next_payment_date OR
		NEW.finished          IS DISTINCT FROM OLD.finished OR
		NEW.period            IS DISTINCT FROM OLD.period OR
		NEW.period_amount     IS DISTINCT FROM OLD.period_amount
	) EXECUTE PROCEDURE public.loan_updated();
