# -*- coding: utf-8 -*-
"""Relatório de fechamento CLT e PJ — filtros + XLSX.

Mesmo padrão dos relatórios contábeis do kit: wizard com filtros,
botões Visualizar / Imprimir / Exportar XLSX / Descartar.
"""
import io
import json
from datetime import date

import xlsxwriter

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzRhRelatorio(models.TransientModel):
    _name = "gz.rh.relatorio"
    _description = "Relatório de Fechamento da Folha"

    # Filtros
    tipo = fields.Selection(
        [("clt", "Fechamento CLT"),
         ("pj", "Fechamento PJ")],
        string="Tipo", required=True, default="clt")
    data_de = fields.Date(
        string="Data inicial",
        default=lambda s: date.today().replace(day=1))
    data_ate = fields.Date(
        string="Data final",
        default=lambda s: date.today())
    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário")
    company_id = fields.Many2one(
        "res.company", string="Empresa",
        default=lambda s: s.env.company)

    # Filtros de status
    filtro_status = fields.Selection(
        [("todos", "Todos"),
         ("pendente", "Pendentes"),
         ("conferido", "Conferidos")],
        string="Situação", default="todos")
    filtro_nota = fields.Selection(
        [("todos", "Todos"),
         ("recebida", "Nota recebida"),
         ("pendente", "Nota pendente"),
         ("convergente", "Convergente"),
         ("divergente", "Divergente")],
        string="Status NF", default="todos",
        help="Apenas para PJ.")

    def _dominio(self):
        """Monta o domínio de busca."""
        d = []
        if self.data_de:
            d.append(("competencia", ">=", self.data_de))
        if self.data_ate:
            d.append(("competencia", "<=", self.data_ate))
        if self.employee_id:
            d.append(("employee_id", "=", self.employee_id.id))
        if self.company_id:
            d.append(("company_id", "=", self.company_id.id))
        # Filtra pela SITUAÇÃO (09/09/2026), que é a fonte única.
        # O `gz_conferido` continua existindo como consequência dela,
        # mas dois caminhos para a mesma pergunta divergem — e este
        # aqui é o que alimenta relatório entregue à contabilidade.
        if self.filtro_status == "pendente":
            if self.tipo == "clt":
                d.append(("situacao", "!=", "ok"))
            else:
                d.append(("state", "!=", "conferido"))
        elif self.filtro_status == "conferido":
            if self.tipo == "clt":
                d.append(("situacao", "=", "ok"))
            else:
                d.append(("state", "=", "conferido"))
        if self.tipo == "pj" and self.filtro_nota != "todos":
            if self.filtro_nota in ("recebida", "pendente"):
                d.append(("gz_nota_status", "=", self.filtro_nota))
            elif self.filtro_nota in ("convergente", "divergente"):
                d.append(("gz_valor_status", "=", self.filtro_nota))
        return d

    def _registros(self):
        modelo = "gz.rh.folha" if self.tipo == "clt" else "gz.repasse"
        return self.env[modelo].search(
            self._dominio(), order="competencia, employee_id")

    # ------------------------------------------------------------------
    # XLSX
    # ------------------------------------------------------------------
    def action_exportar_xlsx(self):
        """Gera XLSX e devolve link de download."""
        registros = self._registros()
        if not registros:
            raise UserError(_("Nenhum registro encontrado com estes filtros."))

        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {"in_memory": True})
        ws = wb.add_worksheet(
            "Folha CLT" if self.tipo == "clt" else "Folha PJ")

        # Formatos
        header = wb.add_format({
            "bold": True, "bg_color": "#4472C4", "font_color": "white",
            "border": 1, "text_wrap": True, "align": "center"})
        moeda = wb.add_format({"num_format": "#,##0.00", "border": 1})
        texto = wb.add_format({"border": 1})
        data_fmt = wb.add_format({"num_format": "mm/yyyy", "border": 1})
        negrito = wb.add_format({
            "bold": True, "num_format": "#,##0.00", "border": 1,
            "bg_color": "#D9E2F3"})

        if self.tipo == "clt":
            colunas = [
                "Nº", "Profissional", "Empresa", "Cargo",
                "Competência", "Salário bruto", "Acréscimos",
                "Descontos", "Benefícios", "Líquido",
                # Só "Situação" (09/09/2026): a coluna "Conferido"
                # repetia o mesmo estado com outras palavras, e na
                # planilha entregue à contabilidade duas colunas
                # discordantes valem menos que uma.
                "Situação", "Quem conferiu", "Título"]
        else:
            colunas = [
                "Profissional", "Empresa", "Cargo",
                "Competência", "Valor bruto", "Acréscimos",
                "Descontos", "Líquido",
                "Status NF", "Conferência", "Situação",
                "Data pagamento"]

        for col, titulo in enumerate(colunas):
            ws.write(0, col, titulo, header)
            ws.set_column(col, col, 15)
        ws.set_column(1, 1, 30)  # Profissional

        row = 1
        totais = {"bruto": 0, "acr": 0, "desc": 0, "liq": 0, "ben": 0}

        for r in registros:
            if self.tipo == "clt":
                ws.write(row, 0, r.numero or "", texto)
                ws.write(row, 1, r.employee_id.name or "", texto)
                ws.write(row, 2, r.company_id.name or "", texto)
                ws.write(row, 3, r.cargo or "", texto)
                ws.write(row, 4, r.competencia, data_fmt)
                ws.write(row, 5, r.salario_bruto or 0, moeda)
                ws.write(row, 6, r.total_acrescimos or 0, moeda)
                ws.write(row, 7, r.total_descontos or 0, moeda)
                ws.write(row, 8, r.total_beneficios or 0, moeda)
                ws.write(row, 9, r.salario_liquido or 0, moeda)
                ws.write(row, 10, dict(r._fields["situacao"].selection
                         ).get(r.situacao, ""), texto)
                # Quem conferiu, não o estado de novo: a coluna 10 já
                # traz a Situação, e duas colunas iguais na planilha
                # entregue à contabilidade só geram pergunta.
                ws.write(row, 11,
                         r.gz_conferido_por.name or "", texto)
                ws.write(row, 12, r.move_id.display_name or "", texto)
                totais["bruto"] += r.salario_bruto or 0
                totais["acr"] += r.total_acrescimos or 0
                totais["desc"] += r.total_descontos or 0
                totais["ben"] += r.total_beneficios or 0
                totais["liq"] += r.salario_liquido or 0
            else:
                ws.write(row, 0, r.employee_id.name or "", texto)
                ws.write(row, 1, r.company_id.name or "", texto)
                ws.write(row, 2, r.cargo or "", texto)
                ws.write(row, 3, r.competencia, data_fmt)
                ws.write(row, 4, r.valor_total or 0, moeda)
                ws.write(row, 5, r.total_acrescimos or 0, moeda)
                ws.write(row, 6, r.total_descontos or 0, moeda)
                ws.write(row, 7, r.valor_liquido or 0, moeda)
                sel_nota = dict(r._fields["gz_nota_status"].selection or [])
                sel_valor = dict(r._fields["gz_valor_status"].selection or [])
                sel_state = dict(r._fields["state"].selection or [])
                ws.write(row, 8, sel_nota.get(r.gz_nota_status, ""), texto)
                ws.write(row, 9, sel_valor.get(r.gz_valor_status, ""), texto)
                ws.write(row, 10, sel_state.get(r.state, ""), texto)
                ws.write(row, 11, r.data_pagamento.strftime("%d/%m/%Y")
                         if r.data_pagamento else "", texto)
                totais["bruto"] += r.valor_total or 0
                totais["acr"] += r.total_acrescimos or 0
                totais["desc"] += r.total_descontos or 0
                totais["liq"] += r.valor_liquido or 0
            row += 1

        # Linha de totais
        col_bruto = 5 if self.tipo == "clt" else 4
        ws.write(row, col_bruto - 1, "TOTAIS", negrito)
        ws.write(row, col_bruto, totais["bruto"], negrito)
        ws.write(row, col_bruto + 1, totais["acr"], negrito)
        ws.write(row, col_bruto + 2, totais["desc"], negrito)
        if self.tipo == "clt":
            ws.write(row, col_bruto + 3, totais["ben"], negrito)
            ws.write(row, col_bruto + 4, totais["liq"], negrito)
        else:
            ws.write(row, col_bruto + 3, totais["liq"], negrito)

        wb.close()
        output.seek(0)

        nome = "fechamento_%s_%s_%s.xlsx" % (
            self.tipo,
            self.data_de.strftime("%Y%m") if self.data_de else "todos",
            self.company_id.name[:10] if self.company_id else "todas")

        attach = self.env["ir.attachment"].create({
            "name": nome,
            "datas": output.read(),
            "mimetype": "application/vnd.openxmlformats-officedocument"
                        ".spreadsheetml.sheet",
        })
        import base64
        attach.datas = base64.b64encode(output.getvalue())
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attach.id,
            "target": "new",
        }

    def action_visualizar(self):
        """Abre a lista filtrada no próprio Odoo."""
        registros = self._registros()
        modelo = "gz.rh.folha" if self.tipo == "clt" else "gz.repasse"
        nome = "Fechamento CLT" if self.tipo == "clt" else "Fechamento PJ"
        return {
            "type": "ir.actions.act_window",
            "name": nome,
            "res_model": modelo,
            "view_mode": "list,form",
            "domain": [("id", "in", registros.ids)],
        }
