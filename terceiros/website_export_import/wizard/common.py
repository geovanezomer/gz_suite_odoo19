"""Rotinas compartilhadas entre exportação e importação."""
import json
import re

from odoo.tools import SQL

# /web/image/123, /web/image/123-abcdef/nome.png, /web/content/123?download=1
IMAGE_REF_PATTERN = re.compile(r'/web/image/(\d+)(?!\w)')
CONTENT_REF_PATTERN = re.compile(r'/web/content/(\d+)(?!\w)')
# atributo que o editor usa para recortar/otimizar a imagem de novo
ORIGINAL_ID_PATTERN = re.compile(r'(data-original-id=["\'])(\d+)(["\'])')
# snippet dinâmico: aponta para website.snippet.filter por id
FILTER_ID_PATTERN = re.compile(r'(data-filter-id=["\'])(\d+)(["\'])')

# Campos traduzíveis gravados em JSONB, lidos e escritos em bloco para
# preservar todos os idiomas (o ORM só enxerga o idioma do contexto).
VIEW_TRANSLATED_FIELDS = (
    'arch_db', 'website_meta_title', 'website_meta_description',
    'website_meta_keywords', 'seo_name',
)
MENU_TRANSLATED_FIELDS = ('name', 'mega_menu_content')
FILTER_TRANSLATED_FIELDS = ('name',)


def read_translations(record, fnames):
    """Devolve {campo: {lang: valor}} lendo a coluna JSONB crua."""
    record.ensure_one()
    cols = [f for f in fnames
            if f in record._fields and record._fields[f].translate
            and record._fields[f].store and record._fields[f].model_name == record._name]
    if not cols:
        return {}
    record.flush_recordset(cols)
    record.env.cr.execute(SQL(
        "SELECT %s FROM %s WHERE id = %s",
        SQL(", ").join(SQL.identifier(c) for c in cols),
        SQL.identifier(record._table),
        record.id,
    ))
    row = record.env.cr.fetchone()
    return {c: row[i] for i, c in enumerate(cols) if row[i]}


def write_translations(record, values):
    """Grava {campo: {lang: valor}} direto na coluna JSONB e invalida o cache."""
    record.ensure_one()
    values = {
        f: v for f, v in (values or {}).items()
        if isinstance(v, dict) and v and f in record._fields
        and record._fields[f].translate and record._fields[f].store
        and record._fields[f].model_name == record._name
    }
    if not values:
        return
    record.flush_recordset(list(values))
    record.env.cr.execute(SQL(
        "UPDATE %s SET %s WHERE id = %s",
        SQL.identifier(record._table),
        SQL(", ").join(
            SQL("%s = %s::jsonb", SQL.identifier(f), json.dumps(v))
            for f, v in values.items()
        ),
        record.id,
    ))
    record.invalidate_recordset(list(values))


def xmlid_of(record):
    if not record:
        return False
    return record.get_external_id().get(record.id) or False
