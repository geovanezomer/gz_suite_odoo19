# -*- coding: utf-8 -*-
"""Rótulo legível para modelos sem campo `name` (26/09/2026).

Sem `name`, `_rec_name` ou `_compute_display_name`, o Odoo mostra o nome
TÉCNICO do registro ("gz.clinica.paciente.convenio,132") em todo campo
que aponta para ele, no breadcrumb e no chatter. Esta função monta o
rótulo a partir de campos escolhidos, cada um no formato de quem lê:
data dd/mm/aaaa, seleção pelo rótulo, relação pelo nome, hora em HH:MM.

Uso, num modelo:

    from odoo.addons.gz_base.rotulo import gz_rotulo

    @api.depends("paciente_id", "data_hora")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["paciente_id", "data_hora"])

Cada item de `campos` é o nome do campo ou uma tupla (nome, formato):
"hora" (float 8.5 → 08:30), ou um texto com %s ("%s dias", "v%s").
"""
from odoo import fields


def _hora(valor):
    horas = int(valor)
    minutos = int(round((valor - horas) * 60))
    if minutos == 60:
        horas, minutos = horas + 1, 0
    return "%02d:%02d" % (horas, minutos)


def gz_rotulo(rec, campos, sep=" — ", prefixo=None):
    partes = [prefixo] if prefixo else []
    for item in campos:
        nome, formato = (item if isinstance(item, tuple) else (item, None))
        campo = rec._fields.get(nome)
        if campo is None:
            continue
        valor = rec[nome]
        if campo.type == "boolean" or valor in (False, None, ""):
            continue
        if campo.type == "many2one":
            texto = valor.display_name
        elif campo.type == "selection":
            texto = dict(campo._description_selection(rec.env)).get(valor, valor)
        elif campo.type == "date":
            texto = valor.strftime("%d/%m/%Y")
        elif campo.type == "datetime":
            texto = fields.Datetime.context_timestamp(rec, valor).strftime(
                "%d/%m/%Y %H:%M")
        elif formato == "hora":
            texto = _hora(valor)
        elif campo.type == "float":
            texto = ("%.2f" % valor).rstrip("0").rstrip(".")
        else:
            texto = str(valor).strip().split("\n")[0][:60]
        if formato and formato != "hora":
            texto = formato % texto
        if texto:
            partes.append(str(texto))
    if len(partes) > (1 if prefixo else 0):
        return sep.join(partes)
    # Nada preenchido ainda: ao menos o nome do tipo de registro.
    return "%s (%s)" % (prefixo or rec._description,
                        rec.id if isinstance(rec.id, int) else "novo")
