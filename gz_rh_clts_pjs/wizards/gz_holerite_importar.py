# -*- coding: utf-8 -*-
"""Importa o PDF de holerites e distribui por funcionário.

O CASAMENTO — onde mora o risco
===============================
O código do funcionário na Domínio **se repete entre filiais**: Aline
é 8 na MFU e Elizangela é 8 na IMB. Casar só pelo código atribuiria o
holerite de uma ao cadastro da outra — e o valor apareceria plausível,
que é o defeito que ninguém contesta.

Por isso o casamento é por **CNPJ da empresa + código**, nessa ordem.
O CNPJ está no cabeçalho de cada página, e um único PDF pode conter
holerites de empresas diferentes.

Quando o código não casar, tenta pelo nome — mas registra que foi por
nome, porque nome tem homônimo e a origem do vínculo importa quando
alguém for auditar.

O QUE NÃO CASOU É ACHADO, NÃO RUÍDO
===================================
Duas situações que o wizard REPORTA em vez de engolir:

* **holerite sem funcionário** — já aconteceu: Cleberson Rodrigues
  está na folha da FOR com pró-labore de R$ 20.000 e não existe no
  Odoo;
* **funcionário sem holerite** — a contabilidade não processou
  alguém, e isso só aparece quando a pessoa reclama que não recebeu.

As duas entram na trava: nada de fatura enquanto houver linha nesses
estados.
"""
import base64
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.gz_holerite_parser import PDFMINER, ler_holerites

_logger = logging.getLogger(__name__)


def _so_digitos(txt):
    return "".join(c for c in (txt or "") if c.isdigit())


class GzHoleriteImportar(models.TransientModel):
    _name = "gz.holerite.importar"
    _description = "Importar holerites em PDF"

    arquivo = fields.Binary("PDF dos holerites", required=True)
    nome_arquivo = fields.Char("Nome do arquivo")
    competencia = fields.Date(
        "Competência", required=True,
        default=lambda s: fields.Date.context_today(s).replace(day=1),
        help="Mês a que os holerites se referem. É por ela que cada "
             "um encontra a folha apurada correspondente.")
    substituir = fields.Boolean(
        "Substituir importação anterior", default=True,
        help="Ligado, apaga os holerites já importados desta "
             "competência antes de importar. Desligado, o arquivo "
             "reenviado criaria linhas duplicadas — e duas linhas para "
             "o mesmo funcionário fazem a conferência mentir.")

    resultado = fields.Text("Resultado", readonly=True)

    def action_gz_importar(self):
        self.ensure_one()
        if not PDFMINER:
            raise UserError(_(
                "A biblioteca de leitura de PDF não está disponível "
                "neste servidor. Sem ela não há como importar o "
                "holerite."))

        conteudo = base64.b64decode(self.arquivo)
        try:
            holerites = ler_holerites(conteudo)
        except Exception as exc:  # noqa: BLE001
            raise UserError(_(
                "Não foi possível ler o PDF: %s") % exc) from exc
        if not holerites:
            raise UserError(_(
                "Nenhum holerite reconhecido no arquivo.\n\n"
                "O parser espera o layout da Domínio Sistemas. Se o "
                "arquivo for de outro sistema, ou for um PDF de "
                "imagem (digitalizado), a leitura não funciona."))

        comp = self.competencia.replace(day=1)
        Holerite = self.env["gz.holerite.importado"]
        if self.substituir:
            Holerite.search([("competencia", "=", comp)]).unlink()

        criados, sem_func, nao_lidos = [], [], 0
        for h in holerites:
            if not h.get("total_confere"):
                nao_lidos += 1
            emp, como = self._gz_achar_funcionario(h)
            if not emp:
                sem_func.append("%s (cód. %s, %s)" % (
                    h.get("nome"), h.get("codigo"),
                    h.get("cnpj_empresa")))
            reg = Holerite.create(self._gz_vals(h, comp, emp))
            reg._gz_anexar_no_chatter(conteudo, como)
            criados.append(reg.id)

        sem_holerite = self._gz_folhas_sem_holerite(comp, criados)
        self.resultado = self._gz_resumo(
            criados, sem_func, sem_holerite, nao_lidos)

        return {
            "type": "ir.actions.act_window",
            "name": _("Holerites de %s") % comp.strftime("%m/%Y"),
            "res_model": "gz.holerite.importado",
            "view_mode": "list,form",
            "domain": [("competencia", "=", comp)],
        }

    # ------------------------------------------------------------------
    def _gz_achar_funcionario(self, h):
        """Devolve (funcionário, como_casou). Nunca levanta."""
        Emp = self.env["hr.employee"]
        cnpj = _so_digitos(h.get("cnpj_empresa"))
        codigo = (h.get("codigo") or "").strip()

        empresa = self.env["res.company"].browse()
        if cnpj:
            # Busca no BANCO, não carregando todas as empresas para
            # filtrar em Python (auditoria 08/09/2026). São cinco hoje;
            # o padrão é que importa, e `filtered` sobre `search([])`
            # é o começo de todo problema de escala.
            #
            # O `vat` é gravado com pontuação, então comparamos pelos
            # dígitos: montamos o padrão com o formato do CNPJ.
            fmt = "%s.%s.%s/%s-%s" % (cnpj[:2], cnpj[2:5], cnpj[5:8],
                                      cnpj[8:12], cnpj[12:14])
            empresa = self.env["res.company"].search(
                ["|", ("vat", "=", fmt), ("vat", "=", cnpj)], limit=1)

        if empresa and codigo:
            achado = Emp.search([
                ("company_id", "=", empresa.id),
                ("gz_codigo_dominio", "=", codigo),
            ], limit=1)
            if achado:
                return achado, "codigo"

        # Fallback por nome. Registrado como tal de propósito: nome tem
        # homônimo, e quem auditar precisa saber que o vínculo é frouxo.
        nome = (h.get("nome") or "").strip()
        if nome:
            dominio = [("name", "=ilike", nome)]
            if empresa:
                dominio.append(("company_id", "=", empresa.id))
            achado = Emp.search(dominio, limit=1)
            if achado:
                return achado, "nome"
        return Emp.browse(), None

    def _gz_vals(self, h, comp, emp):
        # O vínculo é gravado AQUI, num Many2one real (09/09/2026).
        #
        # Passou por duas versões computadas antes desta. A primeira
        # congelava o vínculo no instante da importação; a segunda
        # tentou calcular dos dois lados e esbarrou no fato de
        # `@api.depends` não alcançar a existência de outro registro.
        #
        # Escrita simples, em dois lugares explícitos: aqui, e em
        # `gz.rh.folha.create` para o holerite que chega primeiro.
        # Quando a folha não existe ainda, fica vazio — e a folha o
        # adota ao nascer.
        folha = self.env["gz.rh.folha"]
        if emp:
            folha = folha.search([
                ("employee_id", "=", emp.id),
                ("competencia", "=", comp),
            ], limit=1)
        return {
            "folha_id": folha.id if folha else False,
            "nome": h.get("nome"),
            "codigo": h.get("codigo"),
            "cbo": h.get("cbo"),
            "cnpj_empresa": h.get("cnpj_empresa"),
            "competencia": comp,
            "pagina": h.get("pagina"),
            "company_id": (emp.company_id.id if emp
                           else self.env.company.id),
            "employee_id": emp.id if emp else False,
            "total_vencimentos": h.get("soma_vencimentos") or 0.0,
            "total_descontos": h.get("soma_descontos") or 0.0,
            "liquido": h.get("liquido") or 0.0,
            "parse_ok": bool(h.get("total_confere")),
            "rubrica_ids": [
                (0, 0, {
                    "sequence": (i + 1) * 10,
                    "codigo": r["codigo"],
                    "descricao": r["descricao"],
                    "referencia": r["referencia"] or 0.0,
                    "vencimento": r["vencimento"] or 0.0,
                    "desconto": r["desconto"] or 0.0,
                })
                for i, r in enumerate(h.get("rubricas") or [])
            ],
        }

    def _gz_folhas_sem_holerite(self, comp, criados):
        """Folhas apuradas que o arquivo não cobriu.

        O inverso do "sem funcionário", e igualmente importante: some
        da tela se ninguém procurar, e só aparece quando a pessoa
        reclama que não recebeu.
        """
        Holerite = self.env["gz.holerite.importado"]
        com_holerite = Holerite.browse(criados).mapped("employee_id").ids
        folhas = self.env["gz.rh.folha"].search([
            ("competencia", "=", comp),
            ("employee_id", "not in", com_holerite),
        ])
        return folhas.mapped("employee_id.name")

    def _gz_resumo(self, criados, sem_func, sem_holerite, nao_lidos):
        linhas = [_("%s holerite(s) importado(s).") % len(criados)]
        if nao_lidos:
            linhas.append(_(
                "\n%s NÃO FORAM INTERPRETADOS: a soma das rubricas não "
                "bate com o total impresso. Estes não entram na "
                "conferência — o problema é a leitura, não a folha.")
                % nao_lidos)
        if sem_func:
            linhas.append(_(
                "\nSEM FUNCIONÁRIO no sistema (%s):\n  %s")
                % (len(sem_func), "\n  ".join(sem_func[:10])))
        if sem_holerite:
            linhas.append(_(
                "\nCOM FOLHA E SEM HOLERITE (%s):\n  %s\n"
                "A contabilidade pode não ter processado estes.")
                % (len(sem_holerite), "\n  ".join(sem_holerite[:10])))
        return "\n".join(linhas)
